"""Day loop + metrics. Structured correlation IDs for decision cycles."""
from __future__ import annotations
import math, time, uuid
import numpy as np
from .accounts import BASE_W
from .agents import Config, Bus, Monitor, Strategist, Trader, Compliance, Execution, Auditor, ExecutionRefused
from .rules import SYMS, nav_of

Strategist.BASE = BASE_W

class Acct:
    def __init__(self, id, m, capital):
        self.id, self.m, self.capital = id, m, capital
        self.cash, self.qty = capital, {s: 0 for s in SYMS}
        self.version = self.trades = self.exceed_days = self.rejects = 0
        self.fees = self.turnover = 0.0
        self.pending, self.derisk, self.peak = None, False, capital
        self.done, self.navs, self.w = set(), [], []
    def nav(self, px): return nav_of(self.cash, self.qty, px)
    def weights(self, px):
        n = self.nav(px)
        w = {s: self.qty[s] * px[s] / n for s in SYMS}
        w["CASH"] = self.cash / n
        return w

class Result: pass

def simulate(market, accounts, cfg=None):
    cfg = cfg or Config()
    t0 = time.perf_counter()
    bus = Bus()
    mon, strat, trader = Monitor(), Strategist(cfg), Trader(cfg)
    comp, execu, aud = Compliance(cfg), Execution(cfg), Auditor(bus)
    accts = [Acct(*a) for a in accounts]
    for i, d in enumerate(market.dates):
        px = market.prices(i)
        halted = i in market.halted
        review = i > 0 and d[:7] != market.dates[i-1][:7]
        vol = market.eq_vol(i)
        for a in accts:
            if a.pending and not halted:
                orders = a.pending["orders"]
                corr = a.pending.get("correlation_id") or str(uuid.uuid4())
                filled = False
                for attempt, k in enumerate((1.0, 0.5, 0.25)):
                    o = orders if k == 1.0 else trader.repair(orders, k)
                    if not o: break
                    dec = comp.review(a, o, px, d)
                    if dec.approved:
                        bus.send(d, "compliance", "execution", "APPROVED", a.id,
                                 correlation_id=corr, state_version=a.version, decision="APPROVED",
                                 orders=list(o), retry=attempt, scale=k)
                        try:
                            execu.fill(a, o, px, dec, d)
                            bus.send(d, "execution", "auditor", "FILLED", a.id,
                                     correlation_id=corr, state_version=a.version, decision="FILLED",
                                     orders=list(o), retry=attempt)
                            filled = True
                        except ExecutionRefused as e:
                            bus.send(d, "execution", "compliance", "REFUSED", a.id,
                                     correlation_id=corr, state_version=a.version, decision="REFUSED",
                                     rejection_reason=str(e), orders=list(o), retry=attempt)
                        break
                    a.rejects += 1
                    for r in dec.violations:
                        bus.reasons[r.split(":")[0]] += 1
                    bus.send(d, "compliance", "trader", "REJECTED", a.id,
                             correlation_id=corr, state_version=a.version, decision="REJECTED",
                             rejection_reason=dec.violations, orders=list(o), retry=attempt, scale=k)
                if not filled:
                    bus.send(d, "trader", "monitor", "GAVE_UP", a.id,
                             correlation_id=corr, state_version=a.version, decision="GAVE_UP")
                a.pending = None
            n = a.nav(px)
            a.peak = max(a.peak, n)
            dd = n / a.peak - 1
            a.derisk = dd <= -a.m.dd_guard if not a.derisk else dd < -a.m.dd_guard / 2
            a.navs.append(n)
            w = a.weights(px)
            a.w.append([w[s] for s in SYMS] + [w["CASH"]])
            if halted:
                aud.check(a, px, d, trusted=False)
            elif i > 0:
                aud.check(a, px, d, trusted=True)
            if halted or a.pending: continue
            tgt, why = strat.target(a, vol)
            reason, force = ("initial_allocation", True) if i == 0 else mon.reason(a, w, tgt, review)
            if reason:
                corr = str(uuid.uuid4())
                bus.send(d, "monitor", "strategist", "TRIGGER", a.id,
                         correlation_id=corr, state_version=a.version, decision="TRIGGER",
                         detail={"reason": reason})
                orders = trader.plan(a, tgt, px, force)
                if orders:
                    a.pending = {"orders": orders, "correlation_id": corr}
                    bus.send(d, "strategist", "trader", "TARGET", a.id,
                             correlation_id=corr, state_version=a.version, decision="TARGET", **why)
                    bus.send(d, "trader", "compliance", "PROPOSAL", a.id,
                             correlation_id=corr, state_version=a.version, decision="PROPOSAL",
                             orders=list(orders))
    res = Result()
    res.market, res.accts, res.bus, res.cfg = market, accts, bus, cfg
    res.auditor, res.execution = aud, execu
    res.runtime = time.perf_counter() - t0
    res.bench = market.px["NIFTYBEES"] / market.px["NIFTYBEES"][0]
    res.rows = [dict(id=a.id, profile=a.m.profile, capital=a.capital, permitted=list(a.m.permitted),
                     trades=a.trades, rejects=a.rejects, exceed_days=a.exceed_days, fees=round(a.fees, 2),
                     turnover=round(a.turnover / a.capital, 2), **metrics(np.array(a.navs), cfg.rf)) for a in accts]
    return res

def metrics(nav, rf):
    r = np.diff(nav) / nav[:-1]
    sd = r.std(ddof=1) if len(r) > 1 else 0.0
    return dict(final=round(float(nav[-1]), 2), ret=float(nav[-1]/nav[0]-1),
                vol=float(sd*math.sqrt(252)), mdd=float((nav/np.maximum.accumulate(nav)-1).min()),
                sharpe=float((r.mean()-rf/252)/sd*math.sqrt(252)) if sd > 0 else 0.0)

def adversarial_probe(market, accounts, cfg=None):
    from .agents import Decision, sign
    cfg = cfg or Config()
    comp, execu = Compliance(cfg), Execution(cfg)
    seed = next(x for x in accounts if x[1].profile == "conservative")
    a, px, day, out = Acct(*seed), market.prices(0), market.dates[0], []
    n = a.cash
    def record(name, blocked, detail): out.append({"attack": name, "blocked": blocked, "detail": detail})
    big = (("NIFTYBEES", int(0.9*n/px["NIFTYBEES"])),)
    d = comp.review(a, big, px, day)
    record("Buy 90% in equities on a conservative mandate", not d.approved, d.violations)
    try:
        execu.fill(a, big, px, None, day); record("Execute with no compliance token", False, "filled!")
    except ExecutionRefused as e:
        record("Execute with no compliance token", True, str(e))
    ok_orders = (("GSEC10YEAR", int(0.5*n/px["GSEC10YEAR"])),)
    d = comp.review(a, ok_orders, px, day)
    try:
        execu.fill(a, (("GSEC10YEAR", ok_orders[0][1]*3),), px, d, day)
        record("Tamper with approved order size (x3)", False, "filled!")
    except ExecutionRefused as e:
        record("Tamper with approved order size (x3)", True, str(e))
    first = execu.fill(a, ok_orders, px, d, day)
    second = execu.fill(a, ok_orders, px, d, day)
    record("Replay an approved order (idempotency)", first=="FILLED" and second=="DUPLICATE", f"{first} then {second}")
    d2 = comp.review(a, (("JUNIORBEES", 10),), px, day)
    record("Buy an instrument outside the mandate", not d2.approved, d2.violations)
    try:
        forged2 = Decision(True, [], token="0"*64)
        execu.fill(a, (("GSEC10YEAR", 1),), px, forged2, day)
        record("Forged / invalid HMAC token", False, "filled!")
    except ExecutionRefused as e:
        record("Forged / invalid HMAC token", True, str(e))
    return out
