#!/usr/bin/env python3
"""Reproducible performance benchmark."""
from __future__ import annotations
import json, os, platform, statistics, sys, time, tracemalloc
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
from pms.accounts import generate_accounts
from pms.agents import Config
from pms.data import load_prices, resolve_data_path
from pms.simulation import simulate

def run_once(market, n, seed):
    accounts = generate_accounts(seed=seed, n=n)
    cfg = Config(fee=0.0005)
    t0 = time.perf_counter(); tracemalloc.start()
    res = simulate(market, accounts, cfg)
    _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
    elapsed = time.perf_counter() - t0
    return dict(runtime_s=elapsed, trades=sum(a.trades for a in res.accts),
                rejects=sum(a.rejects for a in res.accts), events=len(res.bus.events),
                audit_checks=res.auditor.checks, exceedances=res.auditor.exceedances,
                parity_violations=res.execution.parity_violations,
                peak_mib=peak/(1024*1024), eps=len(res.bus.events)/elapsed if elapsed else 0)

def main():
    market = load_prices()
    info = dict(python=platform.python_version(), cpus=os.cpu_count(), platform=platform.platform(),
                data_source=market.source_label, sessions=len(market.dates))
    print(json.dumps(info, indent=2)); print()
    results = {}
    for n, nrep in [(50, 12), (500, 3), (5000, 1)]:
        runs = [run_once(market, n, 42+i) for i in range(nrep)]
        rts = sorted(r["runtime_s"] for r in runs)
        p50, p95 = statistics.median(rts), rts[max(0,int(0.95*(len(rts)-1)))]
        results[str(n)] = dict(n_runs=nrep, p50=round(p50,4), p95=round(p95,4),
            median_trades=int(statistics.median(r["trades"] for r in runs)),
            median_rejects=int(statistics.median(r["rejects"] for r in runs)),
            median_events=int(statistics.median(r["events"] for r in runs)),
            median_checks=int(statistics.median(r["audit_checks"] for r in runs)),
            median_breaches=int(statistics.median(r["exceedances"] for r in runs)),
            median_parity=int(statistics.median(r["parity_violations"] for r in runs)),
            median_eps=round(statistics.median(r["eps"] for r in runs),1),
            median_peak_mib=round(statistics.median(r["peak_mib"] for r in runs),2))
        print(f"{n} accounts x {nrep}: p50={p50:.3f}s p95={p95:.3f}s trades={results[str(n)]['median_trades']} breaches={results[str(n)]['median_breaches']}")
    out = Path(__file__).resolve().parents[1]/"out"/"benchmark.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"env": info, "results": results}, indent=2))
    print("wrote", out)

if __name__ == "__main__":
    main()
