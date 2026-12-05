from datetime import datetime, timezone
from decimal import Decimal
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.compliance.ruleset import RULESET_HASH, evaluate
from app.database.models import Base, Client, Holding, LedgerPosting, Portfolio
from app.execution.executor import Executor
from app.schemas.contracts import Basket, Order, StateSnapshot
from app.compliance.order_hash import order_hash

NOW=datetime(2026,1,1,tzinfo=timezone.utc)

def setup_case():
    engine=create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session=Session(engine)
    session.add(Client(id="c")); session.add(Portfolio(id="p",client_id="c",cash=Decimal("1000"),version=0)); session.flush()
    order=Order(order_id="o",client_id="c",asset_id="A",side="BUY",quantity=Decimal("2"),limit_price=Decimal("10"),
        idempotency_key="key",portfolio_version=0,market_version="m1",ruleset_hash=RULESET_HASH,order_hash="pending")
    order=order.model_copy(update={"order_hash":order_hash(order)})
    snap=StateSnapshot(client_id="c",portfolio_version=0,cash=Decimal("1000"),quantities={},prices={"A":Decimal("10")},eligible_assets={"A"})
    snap.product_risk_bands["A"]=7
    decision=evaluate(Basket(client_id="c",orders=[order]),snap,now=NOW,secret="test-secret")
    assert decision.status=="APPROVED"
    return engine,session,order,decision.approval

def test_executor_rejects_modified_order_hash():
    _,session,order,approval=setup_case()
    executor=Executor("c",Decimal("1000"),secret="test-secret")
    tampered=order.model_copy(update={"quantity":Decimal("3")})
    with pytest.raises(ValueError,match="tampered order hash"):
        executor.execute_persisted(session,tampered,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)
    assert session.query(Portfolio).one().cash==Decimal("1000")

def test_persisted_execution_is_idempotent_and_ledger_balances():
    _,session,order,approval=setup_case()
    executor=Executor("c",Decimal("1000"),secret="test-secret")
    assert executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)=="EXECUTED"
    session.commit()
    assert executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)=="DUPLICATE_NOOP"
    rows=session.query(LedgerPosting).all()
    assert sum((r.amount for r in rows),Decimal(0))==0
    assert session.query(Portfolio).one().cash==Decimal("980")
    assert session.query(Portfolio).one().cash+session.query(Holding).one().quantity*Decimal("10")==Decimal("1000")

def test_executor_rechecks_cash_after_approval():
    _,session,order,approval=setup_case()
    portfolio=session.query(Portfolio).one()
    portfolio.cash=Decimal("15")
    session.flush()
    executor=Executor("c",Decimal("15"),secret="test-secret")
    with pytest.raises(ValueError,match="insufficient cash"):
        executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)
    assert portfolio.cash==Decimal("15") and executor.version==0

def test_expired_approval_is_rejected():
    _,session,order,approval=setup_case()
    executor=Executor("c",Decimal("1000"),secret="test-secret")
    later=datetime(2026,1,1,0,6,tzinfo=timezone.utc)
    with pytest.raises(ValueError,match="expired"):
        executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),now=later)


def test_multi_trade_ledger_reconciles_and_audit_chain_verifies():
    import json
    from app.database.audit_chain import verify_chain
    from app.database.models import AuditRecordRow, SettlementRow
    _,session,buy1,app1=setup_case()
    executor=Executor("c",Decimal("1000"),secret="test-secret")
    assert executor.execute_persisted(session,buy1,app1,fill_price=Decimal("10"),restricted=set(),now=NOW)=="EXECUTED"
    session.commit()

    sell=Order(order_id="o-sell",client_id="c",asset_id="A",side="SELL",quantity=Decimal("1"),limit_price=Decimal("10"),
        fee=Decimal("1"),slippage_cap=Decimal("0"),idempotency_key="key-sell",portfolio_version=1,market_version="m1",
        ruleset_hash=RULESET_HASH,order_hash="pending")
    sell=sell.model_copy(update={"order_hash":order_hash(sell)})
    snap2=StateSnapshot(client_id="c",portfolio_version=1,cash=Decimal("980"),quantities={"A":Decimal("2")},
        prices={"A":Decimal("10")},eligible_assets={"A"},product_risk_bands={"A":4},client_risk_band=5,market_version="m1")
    app2=evaluate(Basket(client_id="c",orders=[sell]),snap2,now=NOW,secret="test-secret").approval
    assert executor.execute_persisted(session,sell,app2,fill_price=Decimal("10"),restricted=set(),now=NOW)=="EXECUTED"
    session.commit()

    postings=session.query(LedgerPosting).all()
    assert sum((p.amount for p in postings),Decimal(0))==0
    by_acct={}
    for p in postings:
        by_acct[p.account]=by_acct.get(p.account,Decimal(0))+p.amount
    portfolio=session.query(Portfolio).one()
    holding=session.query(Holding).one()
    unsettled=session.query(SettlementRow).one()
    assert portfolio.cash==Decimal("1000")+by_acct["cash"]
    assert unsettled.amount==by_acct["unsettled_proceeds"]
    assert holding.quantity*Decimal("10")==by_acct["asset"]
    assert portfolio.cash+holding.quantity*Decimal("10")+unsettled.amount+by_acct["fees"]==Decimal("1000")
    audits=session.query(AuditRecordRow).filter_by(client_id="c").order_by(AuditRecordRow.id).all()
    assert len(audits)==2
    assert verify_chain([{"payload":json.loads(r.payload),"previous_hash":r.previous_hash,"record_hash":r.record_hash} for r in audits])
