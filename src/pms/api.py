"""FastAPI backend."""
from __future__ import annotations
import os
from contextlib import asynccontextmanager
from pathlib import Path
import numpy as np
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from .accounts import generate_accounts
from .agents import Config
from .data import load_prices, resolve_data_path, BENCHMARK_NAME, BENCHMARK_DEFINITION
from .simulation import simulate, adversarial_probe
from .rules import SYMS

ROOT = Path(__file__).resolve().parents[2]
STATE = {}

def run(fee_bps=5.0, rf=0.065, seed=42):
    path = resolve_data_path(os.environ.get("DATA_PATH"))
    market = load_prices(path)
    accounts = generate_accounts(seed)
    cfg = Config(fee=fee_bps/1e4, rf=rf)
    res = simulate(market, accounts, cfg)
    meta = market.meta
    STATE.update(res=res, accounts=accounts,
                 params=dict(fee_bps=fee_bps, rf=rf, seed=seed, data=path.name,
                             data_source=meta["data_source"],            # REAL_HISTORICAL | SYNTHETIC | CUSTOM
                             data_source_detail=meta["data_source_detail"],
                             data_path=meta["path"]))
    return res

@asynccontextmanager
async def lifespan(_):
    run(); yield

app = FastAPI(
    title="Mandate Desk - Autonomous Portfolio Management",
    description=("Six cooperating agents manage 50 SIMULATED client mandates over the committed market-data window. "
                 "`params.data_source` is REAL_HISTORICAL, SYNTHETIC or CUSTOM and is derived from the file actually loaded. "
                 f"The benchmark everywhere is the **{BENCHMARK_NAME}**: NIFTYBEES close / first close. "
                 "It is not the official NIFTY 50 Total Return Index."),
    lifespan=lifespan)

class RunParams(BaseModel):
    fee_bps: float = Field(5.0, ge=0, le=100)
    rf: float = Field(0.065, ge=0, le=0.25)
    seed: int = 42

def r4(x): return [round(float(v), 4) for v in x]

@app.get("/")
def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")

@app.get("/api/summary", summary="Run summary: data source, KPIs, fleet vs benchmark, agents, accounts")
def summary():
    """Everything the dashboard shows. `data` describes the loaded market data (source code, file, date range,
    per-instrument observation counts, checksum, price-field). `benchmark` names the comparison series
    (NIFTYBEES ETF Buy-and-Hold Benchmark). `kpi.audit_passed` = audit checks - breaches; `kpi.audit_skipped` counts
    halted (untrusted-valuation) days that were not audited."""
    res = STATE["res"]
    navs = np.array([a.navs for a in res.accts])
    idx = navs / navs[:, :1]
    rows = res.rows
    weights = np.array([a.w for a in res.accts])
    med_w = np.median(weights, axis=0)
    return {
        "params": STATE["params"], "data": res.market.meta,
        "benchmark": {"name": BENCHMARK_NAME, "definition": BENCHMARK_DEFINITION},
        "dates": res.market.dates, "issues": res.market.issues,
        "runtime_s": round(res.runtime, 3),
        "fleet": r4(np.median(idx, axis=0)), "bench": r4(res.bench),
        "allocation": {"syms": list(SYMS)+["CASH"], "median": [[round(float(x),4) for x in row] for row in med_w]},
        "kpi": {"accounts": len(rows), "days": len(res.market.dates),
                "trades": sum(r["trades"] for r in rows), "rejected": sum(r["rejects"] for r in rows),
                "events": len(res.bus.events), "audit_checks": res.auditor.checks,
                "audit_passed": res.auditor.checks - res.auditor.exceedances,
                "audit_skipped": res.auditor.skipped, "exceedance_days": res.auditor.exceedances,
                "postfill_violations": res.execution.postfill_violations,
                "parity_violations": res.execution.parity_violations,
                "fees": round(sum(r["fees"] for r in rows), 2),
                "median_return": float(np.median([r["ret"] for r in rows])),
                "bench_return": float(res.bench[-1]-1),
                "median_mdd": float(np.median([r["mdd"] for r in rows])),
                "bench_mdd": float((res.bench/np.maximum.accumulate(res.bench)-1).min()),
                "median_vol": float(np.median([r["vol"] for r in rows])),
                "median_sharpe": float(np.median([r["sharpe"] for r in rows])),
                "total_aum": round(sum(r["final"] for r in rows), 2),
                "initial_aum": round(sum(r["capital"] for r in rows), 2),
                "data_source": STATE["params"]["data_source"]},
        "agents": [{"agent": k[0], "kind": k[1], "n": v} for k,v in sorted(res.bus.counts.items())],
        "reasons": dict(res.bus.reasons), "accounts": rows,
    }

@app.get("/api/accounts/{aid}", summary="Account drill-down: mandate, NAV, weights, decision trail")
def account(aid: int):
    res = STATE["res"]
    a = next((x for x in res.accts if x.id == aid), None)
    if not a: raise HTTPException(404, "no such account")
    row = next(r for r in res.rows if r["id"] == aid)
    ev = [e for e in res.bus.events if e["acct"] == aid]
    return {"row": row, "mandate": a.m.__dict__ | {"permitted": list(a.m.permitted)},
            "syms": list(SYMS)+["CASH"], "nav": r4(np.array(a.navs)/a.capital),
            "weights": [[round(x,4) for x in w] for w in a.w], "events": ev[-300:], "n_events": len(ev)}

@app.get("/api/audit", summary="Filterable agent event log")
def audit(agent: str|None=None, kind: str|None=None, acct: int|None=None, limit: int=Query(100, le=1000)):
    ev = [e for e in STATE["res"].bus.events
          if (not agent or e["from"]==agent) and (not kind or e["kind"]==kind) and (not acct or e["acct"]==acct)]
    return ev[-limit:]

@app.post("/api/run", summary="Re-run the simulation (reloads market data, so the source label is re-derived)")
def rerun(p: RunParams):
    run(p.fee_bps, p.rf, p.seed); return {"ok": True}

@app.get("/api/probe", summary="Adversarial probes against a fresh conservative account")
def probe():
    res = STATE["res"]
    return adversarial_probe(res.market, STATE["accounts"], res.cfg)
