#!/usr/bin/env python3
"""OPTIONAL: re-acquire NSE ETF history from the Yahoo Finance chart API.

Not needed to run, test or demo the project: the committed data/real/prices.csv is used offline.
Nothing here is called by the application or the test-suite, and the tests never touch the network.

    python scripts/fetch_real_data.py                       # -> data/fetched/prices.csv (+ raw JSON + provenance)
    python scripts/fetch_real_data.py --field adjclose      # store Adj Close instead of Close
    DATA_PATH=data/fetched/prices.csv python -m pms.cli     # run the engine on it (labelled CUSTOM)

Safety properties
  * Never overwrites or replaces data/real/prices.csv or data/synthetic/prices.csv (hard refusal, even with --force).
  * Refuses to overwrite any existing output unless --force.
  * Archives every raw API response and its SHA-256 so price-field semantics can be proven later.
  * Records which field was stored ('close' = quote.close, 'adjclose' = indicators.adjclose) and any
    dividend/split events returned, which is the evidence needed to say whether adjustment matters.
  * Uses only the standard library. Yahoo's endpoint is unofficial and may change or rate-limit;
    check Yahoo's terms of use before redistributing data.
"""
from __future__ import annotations
import argparse, csv, datetime as dt, hashlib, json, sys, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TICKERS = {"NIFTYBEES": "NIFTYBEES.NS", "JUNIORBEES": "JUNIORBEES.NS",
           "GOLDBEES": "GOLDBEES.NS", "GSEC10YEAR": "GSEC10YEAR.NS"}
PROTECTED = [ROOT / "data" / "real" / "prices.csv", ROOT / "data" / "synthetic" / "prices.csv"]
URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{tk}?period1={p1}&period2={p2}"
       "&interval=1d&events=div%2Csplits&includeAdjustedClose=true")


def parse_chart(doc: dict, field: str = "close") -> tuple[dict, dict]:
    """Pure function (unit-tested offline). Returns ({date: price}, info). Null prices are skipped, never filled."""
    if field not in ("close", "adjclose"):
        raise ValueError("field must be 'close' or 'adjclose'")
    res = (doc.get("chart") or {}).get("result")
    if not res:
        raise ValueError(f"no result in response: {(doc.get('chart') or {}).get('error')}")
    r = res[0]
    ts, ind, meta = r.get("timestamp") or [], r.get("indicators") or {}, r.get("meta") or {}
    series = (ind.get("quote") or [{}])[0].get("close") if field == "close" else (ind.get("adjclose") or [{}])[0].get("adjclose")
    if series is None:
        raise ValueError(f"response has no '{field}' series")
    off = int(meta.get("gmtoffset", 19800))          # exchange-local date (IST = +19800 s)
    out, nulls = {}, 0
    for t, p in zip(ts, series):
        if p is None or not (p > 0):
            nulls += 1; continue
        out[dt.datetime.fromtimestamp(t + off, dt.timezone.utc).date().isoformat()] = round(float(p), 4)
    ev = r.get("events") or {}
    return out, dict(symbol=meta.get("symbol"), longName=meta.get("longName"), currency=meta.get("currency"),
                     exchangeTimezoneName=meta.get("exchangeTimezoneName"), null_or_nonpositive_skipped=nulls,
                     dividend_events=len(ev.get("dividends") or {}), split_events=len(ev.get("splits") or {}))


def align_last(series_by_sym: dict, sessions: int | None) -> list[str]:
    common = sorted(set.intersection(*(set(v) for v in series_by_sym.values())))
    return common[-sessions:] if sessions else common


def write_csv(path: Path, series_by_sym: dict, dates: list[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "date", "close"])
        for s, v in series_by_sym.items():
            for d in dates:
                w.writerow([s, d, f"{v[d]:.4f}"])


def fetch(tk: str, p1: int, p2: int, timeout: int = 30) -> bytes:
    req = urllib.request.Request(URL.format(tk=tk, p1=p1, p2=p2), headers={"User-Agent": "Mozilla/5.0 mandate-desk-fetch"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:   # noqa: S310 - fixed https host
        return resp.read()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / "data" / "fetched" / "prices.csv"))
    ap.add_argument("--field", choices=["close", "adjclose"], default="close")
    ap.add_argument("--start", default="2024-01-01")
    ap.add_argument("--end", default=dt.date.today().isoformat())
    ap.add_argument("--sessions", type=int, default=520, help="keep last N aligned sessions (0 = all)")
    ap.add_argument("--force", action="store_true", help="overwrite an existing output (never the protected datasets)")
    a = ap.parse_args(argv)
    out = Path(a.out).resolve()
    if any(out == p.resolve() for p in PROTECTED):
        print("REFUSED: this script never writes to data/real/prices.csv or data/synthetic/prices.csv.", file=sys.stderr)
        return 2
    if out.exists() and not a.force:
        print(f"REFUSED: {out} exists (use --force to overwrite this non-protected file).", file=sys.stderr)
        return 2
    raw_dir = out.parent / "raw"
    out.parent.mkdir(parents=True, exist_ok=True); raw_dir.mkdir(exist_ok=True)
    p1 = int(dt.datetime.fromisoformat(a.start).replace(tzinfo=dt.timezone.utc).timestamp())
    p2 = int(dt.datetime.fromisoformat(a.end).replace(tzinfo=dt.timezone.utc).timestamp()) + 86400
    series, info, hashes = {}, {}, {}
    for sym, tk in TICKERS.items():
        body = fetch(tk, p1, p2)
        (raw_dir / f"{tk}.json").write_bytes(body)
        hashes[tk] = hashlib.sha256(body).hexdigest()
        series[sym], info[sym] = parse_chart(json.loads(body), a.field)
        info[sym]["yahoo_symbol"] = tk; info[sym]["n_raw"] = len(series[sym])
        time.sleep(1.0)
    dates = align_last(series, a.sessions or None)
    write_csv(out, series, dates)
    prov = dict(retrieval_timestamp_utc=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                source="Yahoo Finance chart API (unofficial)", price_field=a.field,
                price_field_semantics=("quote.close: as-traded, split-adjusted only" if a.field == "close"
                                       else "indicators.adjclose: split- AND dividend-adjusted"),
                aligned_sessions=len(dates), date_range=[dates[0], dates[-1]] if dates else None,
                instruments=info, raw_response_sha256=hashes,
                csv_sha256_raw_bytes=hashlib.sha256(out.read_bytes()).hexdigest(),
                note="Written beside the CSV; never replaces the committed dataset. Run scripts/data_integrity.py --csv on it.")
    (out.parent / "PROVENANCE.json").write_text(json.dumps(prov, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out} ({len(dates)} aligned sessions, field={a.field}); raw responses in {raw_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
