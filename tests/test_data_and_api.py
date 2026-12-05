import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from pms import api
from pms.data import load_prices, resolve_data_path, source_label_for, classify_source, REAL_PATH, SYNTHETIC_PATH, REAL, SYNTHETIC, CUSTOM, BENCHMARK_NAME
from pms.simulation import simulate
from pms.accounts import generate_accounts

def _csv(tmp_path, rows):
    p=tmp_path/"p.csv"; p.write_text("symbol,date,close\n"+"\n".join(rows)); return p

def _base(n=40, skip=None, bad=None):
    rows=[]
    for s,p0 in (("NIFTYBEES",250),("JUNIORBEES",700),("GOLDBEES",60),("GSEC10YEAR",30)):
        for i in range(n):
            if skip==(s,i): continue
            c=p0*(1+.001*i)
            if bad and bad[0]==(s,i): c=bad[1]
            rows.append(f"{s},2025-01-{i+1:02d}" if i<28 else f"{s},2025-02-{i-27:02d}")
            rows[-1]+=f",{c}"
    return rows

def test_bad_and_missing_ticks_are_dropped_not_filled(tmp_path):
    m=load_prices(_csv(tmp_path,_base(skip=("GOLDBEES",10),bad=(("NIFTYBEES",12),-5))))
    assert len(m.dates)==38 and any("dropped" in i for i in m.issues)

def test_outlier_day_halts_trading_and_nothing_breaks(tmp_path):
    m=load_prices(_csv(tmp_path,_base(bad=(("GOLDBEES",20),600))))
    assert 20 in m.halted
    r=simulate(m, generate_accounts(42))
    assert r.auditor.exceedances==0 and r.execution.postfill_violations==0
    assert r.auditor.skipped>0

def test_missing_instrument_is_fatal(tmp_path):
    with pytest.raises(ValueError):
        load_prices(_csv(tmp_path,[r for r in _base() if not r.startswith("GOLD")]))

def test_default_data_resolves_to_committed_real_dataset(monkeypatch):
    monkeypatch.delenv("DATA_PATH", raising=False)
    p=resolve_data_path()
    assert p.resolve()==REAL_PATH.resolve() and p.as_posix().endswith("data/real/prices.csv")
    assert classify_source(p)==(REAL,[])
    assert source_label_for(p).startswith("REAL_HISTORICAL")

def test_api_end_to_end():
    with TestClient(api.app) as c:
        s=c.get("/api/summary").json()
        assert s["kpi"]["accounts"]==50 and s["kpi"]["exceedance_days"]==0
        assert "data_source" in s["kpi"]
        a=c.get("/api/accounts/7").json()
        assert len(a["nav"])==s["kpi"]["days"]
        assert c.get("/api/accounts/999").status_code==404
        assert all(p["blocked"] for p in c.get("/api/probe").json())
        assert c.post("/api/run",json={"fee_bps":25}).status_code==200
        assert c.get("/api/summary").json()["params"]["fee_bps"]==25
        assert c.post("/api/run",json={"fee_bps":-1}).status_code==422
        assert c.get("/").status_code==200

def test_market_source_label_present(result):
    assert result.market.source_label.startswith("REAL_HISTORICAL")
    assert result.market.meta["data_source"]==REAL

def test_real_dataset_shape(market):
    m=market.meta
    assert (m["first_date"],m["last_date"],m["sessions"])==("2024-10-18","2026-11-30",520)
    assert {s:v["observations"] for s,v in m["instruments"].items()}=={"NIFTYBEES":520,"JUNIORBEES":520,"GOLDBEES":520,"GSEC10YEAR":520}
    assert m["file"]=="prices.csv" and m["path"]=="data/real/prices.csv" and market.issues==[]

def test_synthetic_fallback_is_labelled_and_runs(accounts):
    m=load_prices(SYNTHETIC_PATH)
    assert m.meta["data_source"]==SYNTHETIC and m.source_label.startswith("SYNTHETIC")
    r=simulate(m,accounts)
    assert r.auditor.exceedances==0 and r.execution.parity_violations==0

def test_custom_file_in_a_folder_named_real_is_not_labelled_real(tmp_path):
    d=tmp_path/"real"/"data"; d.mkdir(parents=True)
    p=d/"prices.csv"; p.write_text("symbol,date,close\n"+"\n".join(_base()))
    assert classify_source(p)[0]==CUSTOM and load_prices(p).meta["data_source"]==CUSTOM

def test_modified_copy_of_real_file_is_not_labelled_real(tmp_path):
    # same bytes except one price: must never be presented as REAL_HISTORICAL
    p=tmp_path/"prices.csv"; txt=REAL_PATH.read_text()
    p.write_text(txt.replace("NIFTYBEES,2024-10-18,277.5300","NIFTYBEES,2024-10-18,277.9900"))
    assert p.read_text()!=txt and classify_source(p)[0]==CUSTOM

def test_real_label_survives_crlf_vs_lf_checkout(tmp_path, monkeypatch):
    # the committed checksum is over LF-normalised bytes, so a Windows/Linux line-ending difference is harmless
    import pms.data as data
    lf=tmp_path/"prices.csv"; lf.write_bytes(REAL_PATH.read_bytes().replace(b"\r\n",b"\n"))
    monkeypatch.setattr(data,"REAL_PATH",lf)
    assert data.classify_source(lf)[0]==REAL

def test_duplicates_and_bad_dates_are_reported_not_silent(tmp_path):
    rows=_base()
    rows.append(rows[0])                                   # identical duplicate
    rows.append(rows[1].rsplit(",",1)[0]+",999.0")         # conflicting duplicate
    rows.append("NIFTYBEES,2025-13-45,250")                # impossible date
    m=load_prices(_csv(tmp_path,rows))
    txt=" | ".join(m.issues)
    assert "duplicate" in txt and "conflicting" in txt and "unparseable date" in txt
    assert len(m.dates)==39                                # the conflicting date is dropped, not guessed

def test_api_end_to_end():
    with TestClient(api.app) as c:
        s=c.get("/api/summary").json()
        assert s["kpi"]["accounts"]==50 and s["kpi"]["exceedance_days"]==0
        assert s["kpi"]["data_source"]=="REAL_HISTORICAL"=="%s"%s["params"]["data_source"]
        assert s["kpi"]["audit_passed"]==s["kpi"]["audit_checks"]-s["kpi"]["exceedance_days"]
        assert s["kpi"]["initial_aum"]>0 and s["kpi"]["total_aum"]>0 and "audit_skipped" in s["kpi"]
        assert s["data"]["path"]=="data/real/prices.csv" and s["data"]["sessions"]==520
        assert s["benchmark"]["name"]==BENCHMARK_NAME and len(s["bench"])==520
        assert abs(s["kpi"]["bench_return"]-(s["bench"][-1]-1))<1e-3
        a=c.get("/api/accounts/7").json()
        assert len(a["nav"])==s["kpi"]["days"]
        assert c.get("/api/accounts/999").status_code==404
        assert len(c.get("/api/audit?limit=5").json())==5
        pr=c.get("/api/probe").json(); assert len(pr)==6 and all(p["blocked"] for p in pr)
        assert c.post("/api/run",json={"fee_bps":25}).status_code==200
        assert c.get("/api/summary").json()["params"]["fee_bps"]==25
        assert c.post("/api/run",json={"fee_bps":-1}).status_code==422
        assert c.get("/").status_code==200

def test_source_label_follows_the_data_after_rerun(monkeypatch, tmp_path):
    with TestClient(api.app) as c:
        assert c.get("/api/summary").json()["params"]["data_source"]=="REAL_HISTORICAL"
        monkeypatch.setenv("DATA_PATH",str(SYNTHETIC_PATH))
        assert c.post("/api/run",json={}).status_code==200
        s=c.get("/api/summary").json()
        assert s["params"]["data_source"]=="SYNTHETIC" and s["data"]["path"]=="data/synthetic/prices.csv"
        monkeypatch.setenv("DATA_PATH",str(_csv(tmp_path,_base())))
        assert c.post("/api/run",json={}).status_code==200
        assert c.get("/api/summary").json()["params"]["data_source"]=="CUSTOM"
        monkeypatch.delenv("DATA_PATH")
        assert c.post("/api/run",json={}).status_code==200
        assert c.get("/api/summary").json()["params"]["data_source"]=="REAL_HISTORICAL"

def test_dashboard_has_dynamic_badge_and_no_hardcoded_source_claim():
    html=(Path(api.__file__).parent/"static"/"index.html").read_text(encoding="utf-8")
    assert "SAMPLE PRICES ARE SYNTHETIC" not in html
    assert 'id="srcbadge"' in html and "S.params.data_source" in html
    for label in ("REAL HISTORICAL DATA","SYNTHETIC TEST DATA","CUSTOM DATA"): assert label in html

def test_benchmark_terminology_is_consistent_everywhere():
    root=Path(api.__file__).resolve().parents[2]
    for f in ("README.md","SUBMISSION.md"):
        assert BENCHMARK_NAME in (root/f).read_text(encoding="utf-8"), f
    assert BENCHMARK_NAME in api.app.description
    for f in ("README.md","SUBMISSION.md","src/pms/static/index.html"):
        for line in (root/f).read_text(encoding="utf-8").splitlines():
            if "TRI" in line.split() or "TRI)" in line or "Total Return" in line:
                assert "not" in line.lower(), f"{f}: possible TRI claim: {line.strip()}"
