"""50 reproducible SIMULATED client profiles. Nothing here is real customer data."""
import numpy as np
from .rules import Mandate, SYMS

LIMITS = {
    "conservative": (.30, .15, .70, .05, .04, .08),
    "moderate":     (.60, .20, .45, .03, .05, .12),
    "aggressive":   (.85, .20, .60, .02, .06, .18),
}
BASE_W = {
    "conservative": {"NIFTYBEES": .20, "JUNIORBEES": 0, "GOLDBEES": .08, "GSEC10YEAR": .65},
    "moderate":     {"NIFTYBEES": .38, "JUNIORBEES": .12, "GOLDBEES": .10, "GSEC10YEAR": .35},
    "aggressive":   {"NIFTYBEES": .55, "JUNIORBEES": .20, "GOLDBEES": .08, "GSEC10YEAR": .12},
}

def generate_accounts(seed=42, n=50):
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        prof = str(rng.choice(list(LIMITS), p=[.30, .45, .25]))
        capital = float(np.clip(round(rng.lognormal(np.log(2.5e6), .6), -4), 3e5, 2e7))
        banned = set()
        if prof == "conservative" or (prof == "moderate" and rng.random() < .2):
            banned.add("JUNIORBEES")
        if rng.random() < .25:
            banned.add("GOLDBEES")
        eq, gd, sg, mc, band, dd = LIMITS[prof]
        m = Mandate(prof, eq, gd, sg, mc, band, dd, tuple(s for s in SYMS if s not in banned))
        out.append((i + 1, m, capital))
    return out
