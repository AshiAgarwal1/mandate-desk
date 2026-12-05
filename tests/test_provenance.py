"""Offline provenance / integrity tests. No network access anywhere in this file."""
import importlib.util, json, sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
REAL = ROOT / "data" / "real"

def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m); return m

integrity = _load("data_integrity")
fetch = _load("fetch_real_data")

def test_committed_checksum_matches_provenance():
    a = integrity.analyse(REAL / "prices.csv")
    assert a["provenance_checksum_ok"] is True

def test_integrity_report_facts():
    a = integrity.analyse(REAL / "prices.csv")
    assert a["aligned_sessions"] == 520 and a["total_rows"] == 2080 and a["union_dates"] == 520
    for v in a["instruments"].values():
        assert v["observations"] == 520 and v["duplicates"] == 0 and v["non_positive"] == 0
        assert v["unparseable_price"] == 0 and v["bad_date"] == 0 and v["missing_vs_union"] == 0
        assert (v["first"], v["last"]) == ("2024-10-18", "2026-11-30") and v["sorted_ascending"]

def test_committed_report_is_current_and_not_stale():
    a = integrity.analyse(REAL / "prices.csv")
    rep = (REAL / "INTEGRITY_REPORT.md").read_text(encoding="utf-8")
    assert a["sha256_raw_bytes"] in rep and a["sha256_lf_normalized"] in rep
    assert integrity.render(a).strip() == rep.strip()      # regenerate with: python scripts/data_integrity.py --write

def test_price_field_is_not_claimed_adjusted_without_evidence():
    prov = json.loads((REAL / "PROVENANCE.json").read_text(encoding="utf-8"))
    assert prov["price_field"] == "close" and prov["adjustment_status"] == "undetermined"
    assert prov["raw_response_archived"] is False
    assert "(Yahoo adjusted)" not in json.dumps(prov).replace("'close (Yahoo adjusted)'", "")

def test_spot_checks_still_match_csv():
    a = integrity.analyse(REAL / "prices.csv")
    assert len(a["spot_checks"]) >= 10 and all(c["match"] for c in a["spot_checks"])

def test_integrity_detects_problems(tmp_path):
    p = tmp_path / "prices.csv"
    rows = ["symbol,date,close"]
    for s in integrity.SYMS:
        rows += [f"{s},2025-01-0{i},10" for i in (1, 2, 3)]
    rows += ["NIFTYBEES,2025-01-02,10", "GOLDBEES,2025-01-04,-1", "GSEC10YEAR,2025-01-05,abc"]
    p.write_text("\n".join(rows))
    a = integrity.analyse(p)
    assert a["instruments"]["NIFTYBEES"]["duplicates"] == 1
    assert a["instruments"]["GOLDBEES"]["non_positive"] == 1
    assert a["instruments"]["GSEC10YEAR"]["unparseable_price"] == 1
    assert a["provenance_checksum_ok"] is None                 # no provenance beside a foreign file

# ---- optional acquisition script: parsing/guards only, never touches the network -------------------------
CHART = {"chart": {"result": [{
    "meta": {"symbol": "X.NS", "currency": "INR", "gmtoffset": 19800, "exchangeTimezoneName": "Asia/Kolkata"},
    "timestamp": [1735696800, 1735783200, 1735869600],      # 03:30 UTC -> 09:00 IST on 2025-01-01 / 02 / 03
    "events": {"dividends": {"1735783200": {"amount": 1.0}}},
    "indicators": {"quote": [{"close": [100.0, None, 102.5]}], "adjclose": [{"adjclose": [99.0, 99.5, 101.5]}]}}],
    "error": None}}

def test_fetch_parse_close_skips_nulls_and_uses_exchange_date():
    out, info = fetch.parse_chart(CHART, "close")
    assert out == {"2025-01-01": 100.0, "2025-01-03": 102.5}      # null skipped, never filled
    assert info["null_or_nonpositive_skipped"] == 1 and info["dividend_events"] == 1

def test_fetch_parse_adjclose_is_a_different_series():
    out, _ = fetch.parse_chart(CHART, "adjclose")
    assert out["2025-01-01"] == 99.0 and len(out) == 3

def test_fetch_parse_rejects_bad_input():
    with pytest.raises(ValueError): fetch.parse_chart({"chart": {"result": None, "error": "x"}})
    with pytest.raises(ValueError): fetch.parse_chart(CHART, "open")

def test_fetch_refuses_to_overwrite_committed_datasets(capsys):
    for protected in ("data/real/prices.csv", "data/synthetic/prices.csv"):
        assert fetch.main(["--out", str(ROOT / protected), "--force"]) == 2
    assert "REFUSED" in capsys.readouterr().err

def test_fetch_refuses_existing_output_without_force(tmp_path):
    p = tmp_path / "x.csv"; p.write_text("keep")
    assert fetch.main(["--out", str(p)]) == 2 and p.read_text() == "keep"

def test_fetch_csv_roundtrips_through_loader(tmp_path):
    from pms.data import load_prices
    series = {s: {f"2025-01-{d:02d}": 10.0 + d for d in range(1, 31)} for s in fetch.TICKERS}
    dates = fetch.align_last(series, 30)
    p = tmp_path / "f.csv"; fetch.write_csv(p, series, dates)
    assert len(load_prices(p).dates) == 30
