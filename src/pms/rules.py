"""Pure mandate rules. No I/O, no state: shared by Compliance (pre-trade) and Auditor (end-of-day)."""
from dataclasses import dataclass

SYMS = ("NIFTYBEES", "JUNIORBEES", "GOLDBEES", "GSEC10YEAR")
EQ = ("NIFTYBEES", "JUNIORBEES")
TOL = 1e-9


@dataclass(frozen=True)
class Mandate:
    profile: str
    max_equity: float
    max_gold: float
    max_single: float
    min_cash: float
    band: float
    dd_guard: float
    permitted: tuple


def nav_of(cash, qty, px):
    return cash + sum(qty[s] * px[s] for s in SYMS)


def state_violations(m: Mandate, cash, qty, px):
    n = nav_of(cash, qty, px)
    if n <= 0:
        return ["non_positive_nav"]
    v = []
    if cash < -TOL * n:
        v.append("negative_cash")
    if cash / n < m.min_cash - TOL:
        v.append("min_cash")
    for s in SYMS:
        if qty[s] < 0:
            v.append(f"short:{s}")
        if qty[s] > 0 and s not in m.permitted:
            v.append(f"not_permitted:{s}")
        if qty[s] * px[s] / n > m.max_single + TOL:
            v.append(f"max_single:{s}")
    if sum(qty[s] * px[s] for s in EQ) / n > m.max_equity + TOL:
        v.append("max_equity")
    if qty["GOLDBEES"] * px["GOLDBEES"] / n > m.max_gold + TOL:
        v.append("max_gold")
    return v


def project(w, m: Mandate, buf=0.9):
    w = {s: (max(0.0, w.get(s, 0.0)) if s in m.permitted else 0.0) for s in SYMS}
    for s in SYMS:
        w[s] = min(w[s], m.max_single * buf)
    eq, ecap = sum(w[s] for s in EQ), m.max_equity * buf
    if eq > ecap:
        for s in EQ:
            w[s] *= ecap / eq
    w["GOLDBEES"] = min(w["GOLDBEES"], m.max_gold * buf)
    floor = m.min_cash + 0.01
    over = sum(w.values()) - (1 - floor)
    if over > 0:
        cut = min(over, w["GSEC10YEAR"])
        w["GSEC10YEAR"] -= cut
        over -= cut
        if over > 1e-12:
            total = sum(w.values())
            if total > 0:
                k = (1 - floor) / total
                w = {s: v * k for s, v in w.items()}
    w["CASH"] = 1 - sum(w.values())
    return w
