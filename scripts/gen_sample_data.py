"""Writes data/synthetic/prices.csv: SYNTHETIC two-year ETF closes (seeded correlated GBM + a crash regime).
This is the labelled TEST FALLBACK, never real market data. The real dataset is data/real/prices.csv.
Use another CSV (symbol,date,close) via DATA_PATH."""
import sys
import numpy as np

n, seed = 520, 7
rng = np.random.default_rng(seed)
mu = np.array([.13, .15, .07, .075]) / 252
sig = np.array([.14, .19, .13, .035]) / np.sqrt(252)
corr = [[1, .88, -.05, -.15], [.88, 1, -.02, -.12], [-.05, -.02, 1, .1], [-.15, -.12, .1, 1]]
z = rng.standard_normal((n, 4)) @ np.linalg.cholesky(corr).T
r = mu - .5 * sig ** 2 + sig * z
r[250:270] += np.array([-.014, -.019, .003, .0006])   # equity crash, gold/gsec flight to safety
px = np.array([250., 700., 60., 30.]) * np.exp(np.cumsum(r, axis=0))
dates = np.busday_offset("2025-01-01", np.arange(n), roll="forward")
syms = ["NIFTYBEES", "JUNIORBEES", "GOLDBEES", "GSEC10YEAR"]
out = sys.argv[1] if len(sys.argv) > 1 else "data/synthetic/prices.csv"
with open(out, "w") as f:
    f.write("symbol,date,close\n")
    for j, s in enumerate(syms):
        for d, p in zip(dates, px[:, j]):
            f.write(f"{s},{d},{p:.4f}\n")
print("wrote", out)
