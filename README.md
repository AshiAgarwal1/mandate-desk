# Mandate Desk - Problem 5: Autonomous Portfolio Management System

Six cooperating agents manage **50 simulated client mandates** over **520 aligned NSE trading sessions** (2024-10-18 to 2026-11-30) of historical daily closes for four Indian ETFs: NIFTYBEES, JUNIORBEES, GOLDBEES, GSEC10YEAR. Every decision is a structured message on an audit bus; an independent Auditor re-checks every account at every trusted close. The client accounts are generated and labelled simulated; the prices are real historical data (see *Market data*).

## Quick start

Docker (any OS):

```bash
docker build -t mandate-desk .
docker run --rm -p 8000:8000 mandate-desk      # prints headline numbers, then serves http://localhost:8000
```

Linux / macOS: `make test`, `make local`, `make benchmark`, `make run` (Docker).

**Windows (PowerShell, Python 3.12 recommended - the same version as the Dockerfile):**

```powershell
cd yubi-challenge
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope Process Bypass
python -m pip install -r requirements.txt
python -m pytest -q                    # pytest.ini already sets pythonpath=src
$env:PYTHONPATH = "src"
python -m pms.cli                      # headless run; writes out\summary.json and out\audit.jsonl
python -m uvicorn pms.api:app --port 8000   # dashboard: http://localhost:8000
```

(`cmd.exe`: use `set PYTHONPATH=src` instead of the `$env:` line.) No database, API key or network access is needed at runtime.

## Dashboard

Every number on the page comes from `GET /api/summary`. The header badge is populated from `params.data_source` and re-derived on every re-run:

| `params.data_source` | Badge | When |
|---|---|---|
| `REAL_HISTORICAL` | REAL HISTORICAL DATA | the committed `data/real/prices.csv`, and its SHA-256 matches `PROVENANCE.json` |
| `SYNTHETIC` | SYNTHETIC TEST DATA | `data/synthetic/prices.csv` |
| `CUSTOM` | CUSTOM DATA | anything else, including an edited copy of the real file |

Beside the badge it shows the actual file, date range, aligned sessions, price field and checksum prefix. KPIs: simulated accounts, sessions, total AUM (initial and final), trades, compliance rejections, audit checks passed and skipped, compliance breaches, post-fill violations, NAV parity errors, fees, engine runtime, and median portfolio return/drawdown against the benchmark. Account drill-down, agent traffic, adversarial probes (6 attacks) and re-run controls are unchanged.

## Benchmark definition

**NIFTYBEES ETF Buy-and-Hold Benchmark** = NIFTYBEES close divided by its first close in the window. It is an ETF price series; it is **not** the official NIFTY 50 Total Return Index and no TRI data is used.

## Market data

- **Default:** `data/real/prices.csv` - 2,080 rows = 4 instruments x 520 sessions, 2024-10-18 to 2026-11-30, columns `symbol,date,close`.
- **Fallback:** `data/synthetic/prices.csv` - seeded GBM (`scripts/gen_sample_data.py`), labelled synthetic, never presented as market data.
- **Override:** `DATA_PATH=/path/to.csv` (`symbol,date,close`) - always labelled CUSTOM.
- **Price field:** the CSV stores a column named `close`. The original Yahoo API response was not archived, so whether it is Yahoo's as-traded close or its dividend-adjusted close **cannot be proven from this repository**; Adj Close is not claimed. Twelve NIFTYBEES values spot-checked against public pages match exactly. Full detail: `data/real/INTEGRITY_REPORT.md`, `data/real/PROVENANCE.json`, `data/real/spot_checks.json`.
- **Integrity:** the SHA-256 is recorded (raw bytes and CRLF-normalised, so Windows and Linux checkouts agree) and re-checked at load. Regenerate the report with `python scripts/data_integrity.py --write`.
- **Cleaning at load:** bad/non-positive prices dropped, identical duplicates collapsed, conflicting duplicates dropped, dates intersected across instruments (no forward-fill), moves >25% halt trading and the Auditor records SKIPPED. None of these trigger on the committed data.
- **Optional re-acquisition:** `python scripts/fetch_real_data.py` (needs internet; not used by the app or tests). It writes to `data/fetched/`, archives the raw responses, records which field it stored, and refuses to touch the committed datasets.

## Agent flow

```
Monitor -> Strategist -> Trader -> Compliance (final authority) -> Execution
                                 ^ Auditor (independent, skips untrusted days)
```

Agents run **sequentially in one process** for determinism. HMAC-SHA256 approval tokens use a process-level random secret (local integrity only).

## Layout

```
src/pms/        rules - agents - simulation - data - accounts - api - cli - static/
tests/          invariants, atomicity, data quality, provenance, API, dashboard, adversarial
scripts/        benchmark.py - data_integrity.py - fetch_real_data.py (optional) - gen_sample_data.py
data/real/      prices.csv - PROVENANCE.json - INTEGRITY_REPORT.md - integrity.json - spot_checks.json
data/synthetic/ prices.csv
out/            summary.json - audit.jsonl (generated)
```
