"""Invariants and adversarial tests."""
import random, numpy as np, pytest
from pms.agents import Compliance, Config, Execution, ExecutionRefused, Decision, sign
from pms.rules import SYMS, state_violations
from pms.simulation import Acct, simulate, adversarial_probe

def test_fifty_accounts_two_years(result):
    assert len(result.accts)==50 and len(result.market.dates)>=500

def test_zero_breaches_everywhere(result):
    assert result.execution.postfill_violations==0
    assert result.execution.parity_violations==0
    assert result.auditor.exceedances==0

def test_state_is_always_physical(result):
    for a in result.accts:
        for w in a.w:
            assert min(w)>=-1e-9 and abs(sum(w)-1)<1e-9
        assert all(isinstance(q,int) and q>=0 for q in a.qty.values())
        for s in SYMS:
            if s not in a.m.permitted: assert a.qty[s]==0

def test_every_fill_has_a_compliance_approval(result):
    fills={(e["day"],e["acct"]) for e in result.bus.events if e["kind"]=="FILLED"}
    approvals={(e["day"],e["acct"]) for e in result.bus.events if e["kind"]=="APPROVED"}
    assert fills and fills<=approvals

def test_deterministic(market, accounts, result):
    again=simulate(market, accounts)
    assert [a.navs for a in again.accts]==[a.navs for a in result.accts]

def test_no_look_ahead(market, accounts, result):
    k=min(300, len(market.dates)-10)
    short=simulate(market.truncated(k), accounts)
    for a,b in zip(result.accts, short.accts):
        assert a.navs[:k]==b.navs

def test_random_orders_never_approved_unsafely(market, accounts):
    cfg, rnd = Config(), random.Random(1)
    comp=Compliance(cfg); approved=0
    for _ in range(4000):
        _,m,cap=rnd.choice(accounts)
        a,i=Acct(0,m,cap), rnd.randrange(len(market.dates))
        px=market.prices(i)
        for s in SYMS:
            a.qty[s]=rnd.randrange(0,int(0.4*cap/px[s])+1) if s in m.permitted else 0
        a.cash=max(0.0,cap-sum(a.qty[s]*px[s] for s in SYMS))
        orders=tuple((s,rnd.randint(-2000,2000)) for s in rnd.sample(list(SYMS),rnd.randint(1,4)))
        d=comp.review(a,orders,px,"d")
        if d.approved:
            approved+=1
            cash,qty=a.cash,dict(a.qty)
            for s,u in orders:
                cash-=u*px[s]*(1+cfg.fee*np.sign(u)); qty[s]+=u
            assert state_violations(m,cash,qty,px)==[]
    assert approved>50

def test_execution_needs_valid_token(market, accounts):
    probe=adversarial_probe(market, accounts)
    assert len(probe)>=5 and all(p["blocked"] for p in probe)

def test_rejected_order_leaves_account_untouched(market, accounts):
    cfg=Config()
    _,m,cap=next(x for x in accounts if x[1].profile=="conservative")
    a,px=Acct(1,m,cap), market.prices(0)
    bad=(("NIFTYBEES",int(0.9*cap/px["NIFTYBEES"])),)
    d=Compliance(cfg).review(a,bad,px,"d")
    assert not d.approved
    with pytest.raises(ExecutionRefused):
        Execution(cfg).fill(a,bad,px,d,"d")
    assert a.cash==cap and all(q==0 for q in a.qty.values()) and a.version==0

def test_tampered_order_rejected(market, accounts):
    cfg=Config()
    _,m,cap=next(x for x in accounts if x[1].profile=="conservative")
    a,px=Acct(1,m,cap), market.prices(0)
    ok=(("GSEC10YEAR",int(0.3*cap/px["GSEC10YEAR"])),)
    d=Compliance(cfg).review(a,ok,px,"d"); assert d.approved
    with pytest.raises(ExecutionRefused):
        Execution(cfg).fill(a,(("GSEC10YEAR",ok[0][1]*5),),px,d,"d")

def test_idempotent_fill(market, accounts):
    cfg=Config()
    _,m,cap=next(x for x in accounts if x[1].profile=="conservative")
    a,px=Acct(1,m,cap), market.prices(0)
    ok=(("GSEC10YEAR",int(0.3*cap/px["GSEC10YEAR"])),)
    d=Compliance(cfg).review(a,ok,px,"d")
    assert Execution(cfg).fill(a,ok,px,d,"d")=="FILLED"
    assert Execution(cfg).fill(a,ok,px,d,"d")=="DUPLICATE"

def test_event_schema_has_correlation_ids(result):
    triggers=[e for e in result.bus.events if e["kind"]=="TRIGGER"]
    assert triggers
    for t in triggers[:10]:
        assert "correlation_id" in t and "event_id" in t

def test_forged_token_rejected(market, accounts):
    cfg=Config()
    _,m,cap=next(x for x in accounts if x[1].profile=="conservative")
    a,px=Acct(1,m,cap), market.prices(0)
    with pytest.raises(ExecutionRefused):
        Execution(cfg).fill(a,(("GSEC10YEAR",1),),px,Decision(True,[],token="0"*64),"d")

def test_secret_is_not_hardcoded_default():
    c1,c2=Config(),Config()
    assert c1.secret!=b"pms-demo-secret" and c1.secret!=c2.secret and len(c1.secret)>=16


def _snapshot(a):
    return (a.cash, dict(a.qty), a.version, a.fees, a.turnover, a.trades, set(a.done))

def _conservative(market, accounts):
    _,m,cap=next(x for x in accounts if x[1].profile=="conservative")
    return Acct(1,m,cap), market.prices(0)

def test_failed_post_fill_check_leaves_state_completely_untouched(market, accounts):
    # A validly SIGNED order that would breach the mandate (bypassing Compliance): Execution's own
    # post-fill check must refuse it atomically - no cash, quantity, version, fee, turnover or trade change.
    cfg=Config(); a,px=_conservative(market, accounts)
    bad=(("NIFTYBEES",int(0.9*a.cash/px["NIFTYBEES"])),)
    d=Decision(True,[],token=sign(cfg.secret,a.id,"d",a.version,bad))
    ex=Execution(cfg); before=_snapshot(a)
    with pytest.raises(ExecutionRefused, match="post-fill"): ex.fill(a,bad,px,d,"d")
    assert _snapshot(a)==before and ex.postfill_violations==1

def test_failed_nav_parity_check_leaves_state_untouched(market, accounts, monkeypatch):
    import pms.agents as agents
    cfg=Config(); a,px=_conservative(market, accounts)
    ok=(("GSEC10YEAR",int(0.3*a.cash/px["GSEC10YEAR"])),)
    d=Compliance(cfg).review(a,ok,px,"d"); assert d.approved
    real=agents.nav_of
    def skewed(cash,qty,p):                     # Execution's post-trade valuation disagrees with pre-trade NAV - fees
        return real(cash,qty,p)+1000.0
    monkeypatch.setattr(agents,"nav_of",skewed)
    ex=Execution(cfg); before=_snapshot(a)
    with pytest.raises(ExecutionRefused, match="parity"): ex.fill(a,ok,px,d,"d")
    monkeypatch.undo()
    assert _snapshot(a)==before and ex.parity_violations==1

def test_refused_fill_is_not_recorded_as_done_so_nothing_is_blocked_later(market, accounts):
    cfg=Config(); a,px=_conservative(market, accounts)
    bad=(("NIFTYBEES",int(0.9*a.cash/px["NIFTYBEES"])),)
    d=Decision(True,[],token=sign(cfg.secret,a.id,"d",a.version,bad))
    with pytest.raises(ExecutionRefused): Execution(cfg).fill(a,bad,px,d,"d")
    assert a.done==set()

def test_compliance_rejects_invalid_prices_and_unknown_instruments(market, accounts):
    cfg=Config(); a,px=_conservative(market, accounts)
    for bad_px in (0.0,-5.0,float("nan")):
        p=dict(px); p["GSEC10YEAR"]=bad_px
        d=Compliance(cfg).review(a,(("GSEC10YEAR",10),),p,"d")
        assert not d.approved and d.token=="" and any(v.startswith("bad_price") for v in d.violations)
    d=Compliance(cfg).review(a,(("BITCOIN",1),),px,"d")
    assert not d.approved and any(v.startswith("unknown_instrument") for v in d.violations)
