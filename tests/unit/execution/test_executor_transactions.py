from datetime import datetime, timezone, timedelta
from decimal import Decimal
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from app.compliance.order_hash import order_hash
from app.compliance.ruleset import RULESET_HASH, evaluate
from app.database.models import (AuditRecordRow, Base, Client, DecisionRow, ExecutionRow, Holding, LedgerPosting,
    OrderRow, Portfolio, SettlementRow)
from app.execution.executor import Executor
from app.execution.settlement import settle_due
from app.schemas.contracts import Basket, Order, StateSnapshot

NOW=datetime(2026,1,1,tzinfo=timezone.utc)

def case(side="BUY",cash=Decimal("1000"),held=Decimal(0),qty=Decimal("2"),slippage=Decimal("1")):
    engine=create_engine("sqlite:///:memory:"); Base.metadata.create_all(engine); session=Session(engine)
    session.add(Client(id="c")); session.add(Portfolio(id="p",client_id="c",cash=cash,version=0)); session.flush()
    if held: session.add(Holding(portfolio_id="p",asset_id="A",quantity=held,version=0)); session.flush()
    order=Order(order_id="o1",client_id="c",asset_id="A",side=side,quantity=qty,limit_price=10,fee=1,
        slippage_cap=slippage,idempotency_key="key1",portfolio_version=0,market_version="m1",
        ruleset_hash=RULESET_HASH,order_hash="pending")
    order=order.model_copy(update={"order_hash":order_hash(order)})
    snapshot=StateSnapshot(client_id="c",portfolio_version=0,cash=cash,quantities={"A":held} if held else {},
        prices={"A":Decimal("10")},eligible_assets={"A"},product_risk_bands={"A":4},client_risk_band=5,
        market_version="m1",price_tolerance=Decimal(".1"))
    decision=evaluate(Basket(client_id="c",orders=[order]),snapshot,now=NOW,secret="executor-test-key")
    assert decision.status=="APPROVED"
    session.commit()
    return engine,session,order,decision.approval

def test_partial_fill_is_recorded_with_fee_and_slippage_and_is_idempotent():
    _,session,order,approval=case()
    executor=Executor("c",Decimal("1000"),secret="executor-test-key")
    assert executor.execute_persisted(session,order,approval,fill_price=Decimal("10.5"),fill_quantity=Decimal("1"),
        restricted=set(),now=NOW)=="PARTIAL"
    session.commit()
    assert session.query(Holding).one().quantity==Decimal("1")
    assert session.query(ExecutionRow).one().quantity==Decimal("1")
    assert session.query(OrderRow).one().status=="PARTIAL"
    assert session.query(Portfolio).one().cash==Decimal("989")
    assert sum((row.amount for row in session.query(LedgerPosting)),Decimal(0))==0
    assert executor.execute_persisted(session,order,approval,fill_price=Decimal("10.5"),restricted=set(),now=NOW)=="DUPLICATE_NOOP"

def test_sell_proceeds_are_unsettled_until_t_plus_one():
    _,session,order,approval=case(side="SELL",cash=Decimal("0"),held=Decimal("5"),qty=Decimal("2"))
    executor=Executor("c",Decimal(0),{"A":Decimal("5")},secret="executor-test-key")
    assert executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)=="EXECUTED"
    session.commit()
    settlement=session.query(SettlementRow).one()
    assert settlement.due_date.date().isoformat()=="2026-01-02"
    assert session.query(Portfolio).one().cash==0
    assert settle_due(session,"c",NOW)==0
    assert settle_due(session,"c",NOW+timedelta(days=1))==Decimal("19")
    session.commit()
    assert session.query(Portfolio).one().cash==Decimal("19") and settlement.settled

def test_approved_basket_executes_atomically_and_increments_version_once():
    _,session,base_order,_=case()
    second=base_order.model_copy(update={"order_id":"o2","asset_id":"B","idempotency_key":"key2","order_hash":"pending"})
    second=second.model_copy(update={"order_hash":order_hash(second)})
    snapshot=StateSnapshot(client_id="c",portfolio_version=0,cash=1000,quantities={},prices={"A":10,"B":10},
        eligible_assets={"A","B"},product_risk_bands={"A":4,"B":4},client_risk_band=5,market_version="m1",
        price_tolerance=Decimal(".1"))
    from app.schemas.contracts import Basket
    from app.compliance.ruleset import evaluate
    decision=evaluate(Basket(client_id="c",orders=[base_order,second]),snapshot,now=NOW,secret="executor-test-key")
    assert decision.status=="APPROVED"
    executor=Executor("c",Decimal(1000),secret="executor-test-key")
    outcomes=executor.execute_basket_persisted(session,[base_order,second],decision.approvals,
        fill_prices=[Decimal(10),Decimal(10)],restricted=set(),now=NOW)
    session.commit()
    assert outcomes==["EXECUTED","EXECUTED"] and session.query(Portfolio).one().version==1
    assert session.query(Holding).count()==2 and session.query(ExecutionRow).count()==2

def test_db_failure_mid_execution_rolls_back_all_rows_and_memory():
    _,session,order,approval=case()
    executor=Executor("c",Decimal("1000"),secret="executor-test-key")
    def fail_posting(mapper,connection,target): raise RuntimeError("injected ledger storage failure")
    event.listen(LedgerPosting,"before_insert",fail_posting)
    try:
        with pytest.raises(RuntimeError,match="injected"):
            executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)
    finally: event.remove(LedgerPosting,"before_insert",fail_posting)
    session.expire_all()
    assert session.query(Portfolio).one().cash==Decimal("1000") and session.query(Portfolio).one().version==0
    assert session.query(Holding).count()==0 and session.query(OrderRow).count()==0
    assert session.query(ExecutionRow).count()==0 and session.query(DecisionRow).count()==0
    assert session.query(AuditRecordRow).count()==0 and session.query(LedgerPosting).count()==0
    assert executor.cash==Decimal("1000") and executor.version==0 and executor.quantities=={}

@pytest.mark.parametrize("target",["audit","decision","execution"])
def test_financial_decision_and_audit_rows_are_append_only(target):
    _,session,order,approval=case()
    executor=Executor("c",Decimal("1000"),secret="executor-test-key")
    executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)
    session.commit()
    models={"audit":AuditRecordRow,"decision":DecisionRow,"execution":ExecutionRow}
    row=session.query(models[target]).one()
    with pytest.raises(ValueError,match="append-only"):
        if target=="audit": row.payload="tampered"
        elif target=="decision": row.status="REJECTED"
        else: row.fee=Decimal("0")
        session.flush()
    session.rollback()

def test_executor_rejects_quarantined_or_invalid_fill_without_mutation():
    _,session,order,approval=case()
    executor=Executor("c",Decimal("1000"),secret="executor-test-key")
    with pytest.raises(ValueError,match="quarantined"):
        executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),quarantined={"A"},now=NOW)
    with pytest.raises((ValueError,AttributeError)):
        executor.execute_persisted(session,order,approval,fill_price=None,restricted=set(),now=NOW)
    assert executor.cash==Decimal("1000") and session.query(OrderRow).count()==0


def test_total_slippage_cap_prevents_negative_cash_on_tight_balance():
    # Cash = 22 exactly covers 2 * 10 + 1 fee + 1 slippage_cap = 22.
    # Fill at 10.8 is within the 10% price band (<= 11) but total slippage 2*(10.8-10)=1.6 > 1.
    _,session,order,approval=case(cash=Decimal("22"),qty=Decimal("2"),slippage=Decimal("1"))
    executor=Executor("c",Decimal("22"),secret="executor-test-key")
    with pytest.raises(ValueError,match="slippage cap"):
        executor.execute_persisted(session,order,approval,fill_price=Decimal("10.8"),restricted=set(),now=NOW)
    assert session.query(Portfolio).one().cash==Decimal("22")


def test_custom_ruleset_hash_executes_when_configured_and_blocks_mismatch():
    from app.compliance.governance import ruleset_hash
    from app.compliance.ruleset import DEFAULT_RULESET
    custom_rules={**DEFAULT_RULESET,"version":"custom-v2","limits":{"max_concentration":Decimal("0.8")}}
    custom_hash=ruleset_hash(custom_rules)
    engine=create_engine("sqlite:///:memory:"); Base.metadata.create_all(engine); session=Session(engine)
    session.add(Client(id="c")); session.add(Portfolio(id="p",client_id="c",cash=Decimal("1000"),version=0)); session.flush()
    order=Order(order_id="o-custom",client_id="c",asset_id="A",side="BUY",quantity=Decimal("2"),limit_price=Decimal("10"),
        fee=Decimal("1"),slippage_cap=Decimal("1"),idempotency_key="k-custom",portfolio_version=0,market_version="m1",
        ruleset_hash=custom_hash,order_hash="pending")
    order=order.model_copy(update={"order_hash":order_hash(order)})
    snap=StateSnapshot(client_id="c",portfolio_version=0,cash=Decimal("1000"),quantities={},prices={"A":Decimal("10")},
        eligible_assets={"A"},product_risk_bands={"A":4},client_risk_band=5,market_version="m1",price_tolerance=Decimal(".1"))
    decision=evaluate(Basket(client_id="c",orders=[order]),snap,now=NOW,secret="executor-test-key",ruleset=custom_rules)
    assert decision.status=="APPROVED"
    session.commit()
    # Default executor expects DEFAULT_RULESET and rejects custom ruleset hash unless configured.
    with pytest.raises(ValueError,match="ruleset mismatch"):
        Executor("c",Decimal("1000"),secret="executor-test-key").execute_persisted(
            session,order,decision.approval,fill_price=Decimal("10"),restricted=set(),now=NOW
        )
    custom_executor=Executor("c",Decimal("1000"),secret="executor-test-key",ruleset_hash=custom_hash)
    assert custom_executor.execute_persisted(session,order,decision.approval,fill_price=Decimal("10"),restricted=set(),now=NOW)=="EXECUTED"


def test_migration_revokes_update_and_delete_on_audit_decision_and_execution_tables():
    from pathlib import Path
    migration_sql=Path("migrations/versions/0002_execution_records.py").read_text(encoding="utf-8")
    assert "REVOKE UPDATE, DELETE ON decisions, executions, audit_records, agent_executions FROM yubi_app" in migration_sql
    assert "REVOKE UPDATE, DELETE ON ruleset_audit FROM yubi_app" in migration_sql


def test_postgresql_application_role_blocks_update_and_delete_on_financial_tables():
    from sqlalchemy import text
    from sqlalchemy.exc import ProgrammingError
    from app.database.models import engine as app_engine
    if app_engine.dialect.name!="postgresql":
        pytest.skip("PostgreSQL role privilege test runs when DATABASE_URL points to PostgreSQL")
    for table in ("audit_records","decisions","executions"):
        for verb in ("UPDATE","DELETE"):
            stmt=f"UPDATE {table} SET client_id='tamper' WHERE false" if verb=="UPDATE" else f"DELETE FROM {table} WHERE false"
            with app_engine.begin() as conn:
                with pytest.raises(ProgrammingError):
                    conn.execute(text(stmt))
