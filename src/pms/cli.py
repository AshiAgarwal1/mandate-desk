"""Headless run."""
import json
from . import api

def main():
    res = api.run()
    s = api.summary()
    out = api.ROOT / "out"
    out.mkdir(exist_ok=True)
    slim = {k: v for k, v in s.items() if k not in ("fleet", "bench", "dates", "allocation")}
    (out / "summary.json").write_text(json.dumps(slim, indent=1), encoding="utf-8")
    with open(out / "audit.jsonl", "w", encoding="utf-8") as f:
        for e in res.bus.events:
            f.write(json.dumps(e, default=str) + "\n")
    k, d, p = s["kpi"], s["data"], s["params"]
    print(f"data file: {d['path']}")
    print(f"data source: {p['data_source']} | {d['first_date']} to {d['last_date']} | {d['sessions']} aligned sessions | price field: {d['price_field']}")
    print("observations: " + ", ".join(f"{sym}={v['observations']}" for sym, v in d["instruments"].items()))
    print(f"sha256 (raw bytes): {d['sha256']}")
    print(f"{k['accounts']} accounts x {k['days']} days in {s['runtime_s']}s | trades {k['trades']} | compliance rejections {k['rejected']}")
    print(f"audit checks passed {k['audit_passed']}/{k['audit_checks']} | skipped {k['audit_skipped']} | compliance breaches (limit-exceedance days) {k['exceedance_days']} | post-fill violations {k['postfill_violations']} | NAV parity errors {k['parity_violations']}")
    print(f"median return {k['median_return']:.2%} ({s['benchmark']['name']}: {k['bench_return']:.2%}) | median max-DD {k['median_mdd']:.2%} (benchmark {k['bench_mdd']:.2%})")
    print(f"fees paid {k['fees']:,.0f} | total simulated AUM {k['initial_aum']:,.0f} -> {k['total_aum']:,.0f}")

if __name__ == "__main__":
    main()
