"""The six agents. Structured event bus. Process-level random HMAC secret.

Monitor -> Strategist -> Trader -> Compliance (final authority) -> Execution.
Auditor watches independently. Sequential in one process — not a distributed deployment.
HMAC token is local integrity only.
"""
from __future__ import annotations
import hashlib, hmac, secrets, time, uuid
from collections import Counter
from dataclasses import dataclass, field
from typing import Any
from .rules import SYMS, EQ, project, state_violations, nav_of

@dataclass
class Config:
    fee: float = 0.0005
    max_turnover: float = 0.35
    min_trade: float = 0.005
    vol_target: float = 0.16
    rf: float = 0.065
    secret: bytes = field(default_factory=lambda: secrets.token_bytes(32))

class Bus:
    def __init__(self):
        self.events, self.counts, self.reasons = [], Counter(), Counter()
        self._seq = 0
    def send(self, day, sender, receiver, kind, acct, *, correlation_id=None, state_version=None,
             decision=None, rejection_reason=None, retry=0, orders=None, **detail):
        self._seq += 1
        eid = str(uuid.uuid4())
        cid = correlation_id or eid
        payload = {"event_id": eid, "correlation_id": cid, "seq": self._seq, "day": day,
                   "from": sender, "to": receiver, "kind": kind, "acct": acct,
                   "timestamp": time.time(), "state_version": state_version, "decision": decision,
                   "rejection_reason": rejection_reason, "retry": retry, "orders": orders, "detail": detail}
        payload = {k: v for k, v in payload.items() if v is not None}
        self.events.append(payload)
        self.counts[(sender, kind)] += 1
        return cid

class Strategist:
    BASE = None
    def __init__(self, cfg): self.cfg = cfg
    def target(self, a, vol):
        scale = round(min(1.0, max(0.4, self.cfg.vol_target / vol)) * 10) / 10
        if a.derisk: scale *= 0.5
        w = dict(self.BASE[a.m.profile])
        for s in EQ:
            freed = w[s] * (1 - scale)
            w[s] -= freed
            w["GSEC10YEAR"] += freed
        return project(w, a.m), {"vol": round(vol, 4), "equity_scale": round(scale, 3), "derisk": a.derisk}

class Monitor:
    def reason(self, a, w, tgt, review):
        m = a.m
        eq = sum(w[s] for s in EQ)
        if (eq > .97 * m.max_equity or w["GOLDBEES"] > .97 * m.max_gold or
                max(w[s] for s in SYMS) > .97 * m.max_single or w["CASH"] < m.min_cash + .003):
            return "limit_proximity", True
        drift = max(abs(w[s] - tgt[s]) for s in (*SYMS, "CASH"))
        if drift > m.band:
            return f"drift {drift:.3f} > band {m.band}", False
        return ("monthly_review", False) if review and drift > m.band / 2 else (None, False)

class Trader:
    def __init__(self, cfg): self.cfg = cfg
    def plan(self, a, tgt, px, force=False):
        n, fee = a.nav(px), self.cfg.fee
        sells, buys = [], []
        for s in SYMS:
            u = int((tgt[s] * n - a.qty[s] * px[s]) / px[s])
            if u == 0 or (abs(u) * px[s] < self.cfg.min_trade * n and not force): continue
            (buys if u > 0 else sells).append([s, u])
        avail = a.cash + sum(-u * px[s] for s, u in sells) * (1 - fee) - (a.m.min_cash + .01) * n
        need = sum(u * px[s] for s, u in buys) * (1 + fee)
        if need > avail:
            k = max(avail, 0) / need if need > 0 else 0
            buys = [[s, int(u * k)] for s, u in buys]
        return tuple((s, u) for s, u in sells + buys if u != 0)
    @staticmethod
    def repair(orders, factor):
        return tuple((s, int(u * factor)) for s, u in orders if int(u * factor) != 0)

@dataclass
class Decision:
    approved: bool
    violations: list
    token: str = ""

def sign(secret, acct_id, day, version, orders):
    msg = f"{acct_id}|{day}|{version}|{sorted(orders)}".encode()
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()

class Compliance:
    def __init__(self, cfg): self.cfg = cfg
    def review(self, a, orders, px, day):
        n, fee, v = a.nav(px), self.cfg.fee, []
        cash, qty, traded = a.cash, dict(a.qty), 0.0
        for s, u in orders:
            if s not in SYMS: v.append(f"unknown_instrument:{s}"); continue
            if not isinstance(u, int): v.append(f"fractional_units:{s}")
            if not (px.get(s, 0) > 0): v.append(f"bad_price:{s}"); continue
            if u > 0 and s not in a.m.permitted: v.append(f"buy_not_permitted:{s}")
            cash -= u * px[s] + fee * abs(u) * px[s]
            qty[s] += u
            traded += abs(u) * px[s]
        if a.version > 0 and traded / n > self.cfg.max_turnover + 1e-12: v.append("turnover_cap")
        if not v: v += state_violations(a.m, cash, qty, px)
        tok = "" if v else sign(self.cfg.secret, a.id, day, a.version, orders)
        return Decision(not v, v, tok)

class ExecutionRefused(Exception): pass

class Execution:
    def __init__(self, cfg):
        self.cfg = cfg
        self.parity_violations = self.postfill_violations = 0
    def fill(self, a, orders, px, decision, day):
        key = f"{a.id}:{day}:{hashlib.sha1(repr(sorted(orders)).encode()).hexdigest()[:12]}"
        if key in a.done: return "DUPLICATE"
        good = sign(self.cfg.secret, a.id, day, a.version, orders)
        if not (decision and decision.approved and hmac.compare_digest(decision.token, good)):
            raise ExecutionRefused("missing or invalid compliance token")
        nav0 = a.nav(px)
        cash, qty, fees = a.cash, dict(a.qty), 0.0
        for s, u in orders:
            cash -= u * px[s]
            qty[s] += u
            fees += abs(u) * px[s] * self.cfg.fee
        cash -= fees
        if abs(nav_of(cash, qty, px) - (nav0 - fees)) > 1e-6 * max(nav0, 1.0):
            self.parity_violations += 1
            raise ExecutionRefused("NAV parity check failed")
        if state_violations(a.m, cash, qty, px):
            self.postfill_violations += 1
            raise ExecutionRefused("post-fill state violates mandate")
        a.cash, a.qty, a.version = cash, qty, a.version + 1
        a.fees += fees
        a.turnover += sum(abs(u) * px[s] for s, u in orders)
        a.trades += len(orders)
        a.done.add(key)
        return "FILLED"

class Auditor:
    def __init__(self, bus):
        self.bus, self.checks, self.exceedances, self.skipped, self.data_quality = bus, 0, 0, 0, 0
    def check(self, a, px, day, *, trusted=True):
        if not trusted:
            self.skipped += 1
            self.bus.send(day, "auditor", "monitor", "AUDIT_SKIPPED", a.id, state_version=a.version,
                          decision="SKIPPED", detail={"reason": "untrusted_valuation_halted_day"})
            return ["untrusted_valuation"]
        self.checks += 1
        v = state_violations(a.m, a.cash, a.qty, px)
        if v:
            self.exceedances += 1
            a.exceed_days += 1
            self.bus.send(day, "auditor", "monitor", "LIMIT_EXCEEDED", a.id, state_version=a.version,
                          decision="BREACH", rejection_reason=v)
        return v
