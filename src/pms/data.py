"""Market data intake. Prefer the committed real NSE dataset; labelled synthetic fallback.

Rules: never forward-fill, never guess. Unparseable dates/prices, non-positive prices and
conflicting duplicate rows are dropped and reported in ``Market.issues``. The data-source
code (REAL_HISTORICAL / SYNTHETIC / CUSTOM) is derived from the resolved file path AND, for
the committed real file, its checksum in data/real/PROVENANCE.json - never from folder names.
"""
from __future__ import annotations
import csv, datetime as dt, hashlib, json, math, os
from pathlib import Path
import numpy as np
from .rules import SYMS

HALT_MOVE = 0.25
ROOT = Path(__file__).resolve().parents[2]
REAL_PATH = ROOT / "data" / "real" / "prices.csv"
SYNTHETIC_PATH = ROOT / "data" / "synthetic" / "prices.csv"
PROVENANCE_PATH = ROOT / "data" / "real" / "PROVENANCE.json"

REAL, SYNTHETIC, CUSTOM = "REAL_HISTORICAL", "SYNTHETIC", "CUSTOM"
BENCHMARK_NAME = "NIFTYBEES ETF Buy-and-Hold Benchmark"
BENCHMARK_DEFINITION = ("NIFTYBEES close divided by its first close in the window. It is an ETF price series, "
                        "not the official NIFTY 50 Total Return Index.")
DETAIL = {
    REAL: "NSE ETF daily closes (Yahoo Finance chart API, column 'close'); see data/real/INTEGRITY_REPORT.md",
    SYNTHETIC: "Seeded correlated GBM with an injected crash; see scripts/gen_sample_data.py. NOT market data",
    CUSTOM: "User-provided file; provenance not verified by this project",
}


class Market:
    def __init__(self, dates, px, issues, source_label="unknown", meta=None):
        self.dates, self.px, self.issues, self.source_label = dates, px, issues, source_label
        self.meta = meta or {}
        self.halted = {i for i in range(1, len(dates))
                       if any(abs(px[s][i] / px[s][i-1] - 1) > HALT_MOVE for s in SYMS)}
        for i in sorted(self.halted):
            self.issues.append(f"{dates[i]}: >{HALT_MOVE:.0%} move, trading halted")

    def prices(self, i):
        return {s: float(self.px[s][i]) for s in SYMS}

    def eq_vol(self, i, win=20, default=0.14):
        if i < win: return default
        p = self.px["NIFTYBEES"][i-win:i+1]
        return float(np.std(np.diff(p)/p[:-1], ddof=1) * math.sqrt(252))

    def truncated(self, k):
        return Market(self.dates[:k], {s: v[:k] for s, v in self.px.items()}, [],
                      source_label=self.source_label, meta=self.meta)


def resolve_data_path(explicit=None):
    if explicit:
        p = Path(explicit)
        if p.exists(): return p
        raise FileNotFoundError(f"DATA_PATH not found: {p}")
    env = os.environ.get("DATA_PATH")
    if env:
        p = Path(env)
        if p.exists(): return p
        raise FileNotFoundError(f"DATA_PATH env not found: {p}")
    if REAL_PATH.exists(): return REAL_PATH
    if SYNTHETIC_PATH.exists(): return SYNTHETIC_PATH
    raise FileNotFoundError("No market data under data/real or data/synthetic")


def sha256_file(path, normalize_eol=False):
    """SHA-256 of the file bytes. With normalize_eol, CRLF is folded to LF first so the digest
    is identical for a Windows (CRLF) and a Linux (LF) checkout of the same data."""
    b = Path(path).read_bytes()
    if normalize_eol: b = b.replace(b"\r\n", b"\n")
    return hashlib.sha256(b).hexdigest()


def load_provenance():
    try:
        return json.loads(PROVENANCE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def classify_source(path):
    """Return (code, notes). REAL only for the committed real file whose checksum matches provenance."""
    path = Path(path)
    try:
        same = lambda q: path.resolve() == q.resolve()
    except OSError:
        same = lambda q: False
    if same(REAL_PATH):
        want = (load_provenance().get("checksums") or {}).get("sha256_lf_normalized")
        have = sha256_file(path, normalize_eol=True)
        if want and have == want: return REAL, []
        why = "no checksum in provenance" if not want else "checksum differs from data/real/PROVENANCE.json"
        return CUSTOM, [f"data/real/prices.csv failed integrity check ({why}); treated as CUSTOM, not REAL_HISTORICAL"]
    if same(SYNTHETIC_PATH): return SYNTHETIC, []
    return CUSTOM, []


def source_label_for(path):
    code, _ = classify_source(path)
    return f"{code} ({DETAIL[code]})"


def _rel(path):
    path = Path(path)
    try: return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError: return str(path)


def load_prices(path=None):
    path = resolve_data_path(path)
    code, issues = classify_source(path)
    rows, conflicts, dup_same, dup_conflict, raw_rows = {}, {}, 0, 0, 0
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            sym = (r.get("symbol") or "").strip()
            d = (r.get("date") or r.get("observation_date") or "").strip()
            if sym not in SYMS: continue
            raw_rows += 1
            try: dt.date.fromisoformat(d)
            except ValueError:
                issues.append(f"{sym} {d!r}: unparseable date dropped"); continue
            try: p = float(r["close"])
            except (TypeError, ValueError, KeyError):
                issues.append(f"{sym} {d}: unparseable close"); continue
            if not math.isfinite(p) or p <= 0:
                issues.append(f"{sym} {d}: non-positive close dropped"); continue
            seen = rows.setdefault(sym, {})
            if d in seen:
                if seen[d] == p: dup_same += 1
                else: dup_conflict += 1; conflicts.setdefault(sym, set()).add(d)
                continue
            seen[d] = p
    for sym, ds in conflicts.items():          # conflicting duplicates: ambiguous, so drop - never guess
        for d in ds: rows[sym].pop(d, None)
    if dup_same: issues.append(f"{dup_same} exact duplicate rows collapsed")
    if dup_conflict: issues.append(f"{dup_conflict} conflicting duplicate rows: those dates dropped for that instrument")
    missing = [s for s in SYMS if not rows.get(s)]
    if missing: raise ValueError(f"no usable prices for {missing}")
    common = sorted(set.intersection(*(set(v) for v in rows.values())))
    total = len(set.union(*(set(v) for v in rows.values())))
    if total > len(common):
        issues.append(f"{total-len(common)} dates dropped: not every instrument had a valid close (no forward-fill)")
    if len(common) < 30: raise ValueError("need at least 30 aligned trading days")
    meta = dict(
        data_source=code, data_source_detail=DETAIL[code], file=path.name, path=_rel(path),
        first_date=common[0], last_date=common[-1], sessions=len(common), raw_rows=raw_rows,
        instruments={s: dict(observations=len(rows[s]), first=min(rows[s]), last=max(rows[s])) for s in SYMS},
        price_field="close", sha256=sha256_file(path), sha256_lf_normalized=sha256_file(path, True))
    if code == REAL:
        prov = load_provenance()
        meta["price_field_semantics"] = prov.get("price_field_semantics", "")
        meta["adjustment_status"] = prov.get("adjustment_status", "undetermined")
    return Market(common, {s: np.array([rows[s][d] for d in common]) for s in SYMS}, issues,
                  source_label=f"{code} ({DETAIL[code]})", meta=meta)
