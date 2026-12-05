# Problem 5 – Autonomous Portfolio Management System
**Candidate Name:** Ashi Agarwal
**Institution & Roll Identifier:** VIT Bhopal University | 23BCE10206
**GitHub Repository Link:** https://github.com/AshiAgarwal1/mandate-desk 
**Target Commit Hash:** 8059823fa90fb431e6584e876a086f450991d63b

## 1. Problem Definition
Manage 50 client portfolios over 520 trading sessions with zero compliance breaches and zero unsuitable trades. Each client has a mandate: instrument whitelist, equity/gold/single-name caps, minimum cash, rebalance band, drawdown guard. No client data was supplied, so 50 accounts are generated (seed 42) and labelled simulated.

## 2. Solution Approach
Flow: `docker build` + `docker run` (or the Windows steps in README) → headless simulation → dashboard with fleet performance, agent traffic, rejections, per-account allocation and decision trail; live fee changes and adversarial probe.

Trade-offs: deterministic rules over ML; T+1 fills (no look-ahead; 90%-of-cap targets); in-memory event bus with JSONL audit export. Agents run sequentially in one process, not as microservices.

## 3. User Interface
Single-page FastAPI dashboard, no CDN. Every value comes from `/api/summary`, including a data-source badge (REAL HISTORICAL DATA / SYNTHETIC TEST DATA / CUSTOM DATA) derived from the file actually loaded, with file name and date range, re-evaluated on every re-run. Also KPIs (AUM, trades, rejections, audit checks passed/skipped, breaches, NAV parity errors, fees, runtime), fleet vs benchmark, sortable account table, drill-down, probes.

## 4. System Architecture
Six agents: Monitor → Strategist → Trader → Compliance (sole HMAC token issuer, process-level random secret) → Execution (token-gated, atomic, NAV-parity before commit). Auditor independent; halted days recorded as SKIPPED. Events carry event_id, correlation_id, state_version, decision, rejection reasons, retry, orders.

**Market data:** `data/real/prices.csv`, daily closes for NIFTYBEES, JUNIORBEES, GOLDBEES, GSEC10YEAR (Yahoo Finance chart API, retrieved 2026-12-05): 4 × 520 observations, 520 aligned sessions, 2024-10-18 to 2026-11-30, no missing, duplicate or non-positive values. The CSV stores a `close` column; the raw API response was not archived, so adjusted-versus-unadjusted cannot be proven and Adj Close is not claimed. Twelve NIFTYBEES closes matched public sources exactly. SHA-256 is recorded and verified at load; an altered file is labelled CUSTOM. See `data/real/INTEGRITY_REPORT.md`. A labelled synthetic fallback is retained.

**Benchmark:** the *NIFTYBEES ETF Buy-and-Hold Benchmark* (NIFTYBEES close ÷ first close). It is not the NIFTY 50 Total Return Index.

## 5. Invariants, Concurrency & Edge Conditions
Tested guarantees: no fill without valid token; no reuse of tampered approvals; no double execution; post-trade state always compliant; no shorts, negative cash or unpermitted holdings; NAV parity; a failed post-fill or parity check leaves cash, holdings, version, fees and trade count unchanged; invalid prices rejected; no look-ahead; determinism; missing prices never enter execution; halted days suspend trading and flag untrusted audits. Single-threaded by design; token binds order to state version.

## 6. Empirical Benchmarks
Default run on committed real data (5 bps fee): 50 accounts × 520 days in about 1.118 s; 2,198 trades; 25,950 audit checks, all passed, 0 skipped; 0 breaches, 0 NAV parity errors; 0 compliance rejections (rejection paths are exercised by probes and tests, not by this price path). Median account return 10.92% vs 6.67% for the benchmark; median max drawdown −7.21% vs −14.82%; one historical path, no alpha claim. `scripts/benchmark.py` (tracemalloc on, 1 CPU, Python 3.12.3, Linux sandbox): 50 accounts p50 3.05 s; 500 accounts 30.4 s; zero breaches in both. The 5,000-account tier was not run to completion in the validation environment and is unreported.

## 7. Trade-Offs & Scalability
Runtime linear in accounts × days. Bottlenecks: Python loop and in-memory events. Scale by sharding independent accounts. Passive breaches between decision and fill bounded by 10% buffer. Flat bps fees, no market impact. HMAC is local integrity only. Prices are ETF closes, not index total returns.

## 8. AI Assistance Audit Log
Tools: Grok (architecture review, real-data integration, event-schema enrichment, compliance hardening, test expansion, benchmark harness). Claude (final pre-submission audit: provenance correction, integrity report, dynamic data-source badge, benchmark terminology, atomicity and provenance tests, documentation).

Corrected issues: (1) hardcoded public signing secret → process-level random secret; (2) Auditor counted halted days as successful checks → explicit SKIPPED; (3) synthetic-only prices → real NSE series with provenance; (4) flat events → structured schema with correlation IDs; (5) NAV parity failure now aborts before commit; (6) dashboard hardcoded “synthetic prices” → backend-derived badge; (7) unsupported “Yahoo adjusted” claim withdrawn; (8) data source inferred from folder name → exact path plus checksum; (9) benchmark renamed from NIFTY 50 to NIFTYBEES ETF buy-and-hold. Validated by pytest and headless simulation.
