from decimal import Decimal
import pytest
from app.execution.executor import Executor
from tests.unit.execution.test_executor_transactions import case, NOW
from app.database.models import Portfolio, OrderRow, Holding
from app.compliance.approval import sign_approval
from app.compliance.order_hash import order_hash
from app.compliance.ruleset import RULESET_HASH
from app.schemas.contracts import Approval

def test_disabling_compliance_does_not_allow_executor_bypass_without_approval():
    _,session,order,_=case(); executor=Executor("c",Decimal("1000"),secret="executor-test-key")
    with pytest.raises(ValueError,match="approval required"):
        executor.execute_persisted(session,order,None,fill_price=Decimal("10"),restricted=set(),now=NOW)
    assert session.query(OrderRow).count()==0 and executor.version==0

def test_tampered_hmac_stale_version_and_cross_client_all_block():
    _,session,order,approval=case(); executor=Executor("c",Decimal("1000"),secret="executor-test-key")
    bad=approval.model_copy(update={"signature":"0"*64})
    with pytest.raises(ValueError,match="invalid or expired"):
        executor.execute_persisted(session,order,bad,fill_price=Decimal("10"),restricted=set(),now=NOW)
    executor_other=Executor("another-client",Decimal("1000"),secret="executor-test-key")
    with pytest.raises(ValueError,match="ownership"):
        executor_other.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)

def test_insufficient_settled_cash_restricted_and_price_band_are_rechecked():
    _,session,order,approval=case(); executor=Executor("c",Decimal("1000"),secret="executor-test-key")
    portfolio=session.query(Portfolio).one(); portfolio.cash=Decimal("1"); session.commit()
    with pytest.raises(ValueError,match="insufficient cash"):
        executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)
    portfolio.cash=Decimal("1000"); session.commit()
    with pytest.raises(ValueError,match="restricted"):
        executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted={"A"},now=NOW)
    with pytest.raises(ValueError,match="quarantined"):
        executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),quarantined={"A"},now=NOW)
    with pytest.raises(ValueError,match="price band"):
        executor.execute_persisted(session,order,approval,fill_price=Decimal("12"),restricted=set(),now=NOW)

def test_stale_version_and_sell_without_holdings_never_create_negative_positions():
    _,session,order,approval=case(); executor=Executor("c",Decimal("1000"),secret="executor-test-key")
    portfolio=session.query(Portfolio).one(); portfolio.version=1; session.commit()
    with pytest.raises(ValueError,match="stale portfolio"):
        executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)
    portfolio.version=0; session.commit()
    sell=order.model_copy(update={"side":"SELL","order_hash":"pending"})
    sell=sell.model_copy(update={"order_hash":order_hash(sell)})
    fields={"order_hash":sell.order_hash,"client_id":"c","portfolio_version":0,"market_version":"m1",
        "ruleset_hash":RULESET_HASH,"price_floor":Decimal("9"),"price_ceiling":Decimal("11"),
        "expires_at":NOW.replace(minute=5)}
    approval=Approval(**fields,signature=sign_approval(fields,"executor-test-key"))
    with pytest.raises(ValueError,match="insufficient holdings"):
        executor.execute_persisted(session,sell,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)
    assert session.query(Holding).count()==0 and executor.quantities=={}


def test_changed_order_with_recomputed_hash_needs_new_approval():
    _,session,order,approval=case()
    executor=Executor("c",Decimal("1000"),secret="executor-test-key")
    changed=order.model_copy(update={"quantity":Decimal("3")})
    changed=changed.model_copy(update={"order_hash":order_hash(changed)})
    with pytest.raises(ValueError,match="tampered order hash"):
        executor.execute_persisted(session,changed,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)
    assert session.query(OrderRow).count()==0


def test_stale_market_version_and_idempotency_reuse_with_different_order_are_blocked():
    _,session,order,approval=case()
    executor=Executor("c",Decimal("1000"),secret="executor-test-key")
    bad_mkt_order=order.model_copy(update={"market_version":"m-old"})
    bad_mkt_order=bad_mkt_order.model_copy(update={"order_hash":order_hash(bad_mkt_order)})
    with pytest.raises(ValueError):
        executor.execute_persisted(session,bad_mkt_order,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)
    assert executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)=="EXECUTED"
    session.commit()
    other=order.model_copy(update={"order_id":"o2","quantity":Decimal("3"),"portfolio_version":1,"order_hash":"pending"})
    other=other.model_copy(update={"order_hash":order_hash(other)})
    with pytest.raises(ValueError,match="idempotency key reused"):
        executor.execute_persisted(session,other,approval,fill_price=Decimal("10"),restricted=set(),now=NOW)


@pytest.mark.parametrize("bad_price",[None,Decimal("0"),Decimal("-5"),Decimal("NaN"),Decimal("Infinity")])
def test_missing_and_invalid_prices_are_blocked(bad_price):
    _,session,order,approval=case()
    executor=Executor("c",Decimal("1000"),secret="executor-test-key")
    with pytest.raises((ValueError,AttributeError)):
        executor.execute_persisted(session,order,approval,fill_price=bad_price,restricted=set(),now=NOW)
    assert session.query(Portfolio).one().cash==Decimal("1000")


def test_db_failure_mid_basket_execution_rolls_back_entire_basket():
    from sqlalchemy import event
    from app.compliance.ruleset import evaluate
    from app.database.models import AuditRecordRow, DecisionRow, ExecutionRow, LedgerPosting
    from app.schemas.contracts import Basket, StateSnapshot

    _,session,o1,_=case()
    o2=o1.model_copy(update={"order_id":"o2","asset_id":"B","idempotency_key":"key2","order_hash":"pending"})
    o2=o2.model_copy(update={"order_hash":order_hash(o2)})
    snap=StateSnapshot(client_id="c",portfolio_version=0,cash=Decimal("1000"),quantities={},
        prices={"A":Decimal("10"),"B":Decimal("10")},eligible_assets={"A","B"},
        product_risk_bands={"A":4,"B":4},client_risk_band=5,market_version="m1",price_tolerance=Decimal(".1"))
    decision=evaluate(Basket(client_id="c",orders=[o1,o2]),snap,now=NOW,secret="executor-test-key")
    assert decision.status=="APPROVED"

    seen_execs=0
    def fail_on_second_exec(mapper,connection,target):
        nonlocal seen_execs
        seen_execs+=1
        if seen_execs==2:
            raise RuntimeError("injected mid-basket DB failure")

    event.listen(ExecutionRow,"before_insert",fail_on_second_exec)
    executor=Executor("c",Decimal("1000"),secret="executor-test-key")
    try:
        with pytest.raises(RuntimeError,match="mid-basket"):
            executor.execute_basket_persisted(session,[o1,o2],decision.approvals,fill_prices=[Decimal("10"),Decimal("10")],
                restricted=set(),now=NOW)
    finally:
        event.remove(ExecutionRow,"before_insert",fail_on_second_exec)
    session.expire_all()
    assert session.query(Portfolio).one().cash==Decimal("1000")
    assert session.query(Portfolio).one().version==0
    assert session.query(Holding).count()==0 and session.query(OrderRow).count()==0
    assert session.query(ExecutionRow).count()==0 and session.query(DecisionRow).count()==0
    assert session.query(AuditRecordRow).count()==0 and session.query(LedgerPosting).count()==0


def test_disabled_compliance_harness_still_blocks_unsafe_orders():
    """Simulate a compromised/disabled compliance layer issuing blank approvals; executor must still block unsafe trades."""
    class DisabledComplianceHarness:
        def __init__(self, secret): self.secret=secret
        def rubber_stamp(self, order):
            fields={"order_hash":order.order_hash,"client_id":order.client_id,"portfolio_version":order.portfolio_version,
                "market_version":order.market_version,"ruleset_hash":order.ruleset_hash,
                "price_floor":Decimal("9"),"price_ceiling":Decimal("11"),"expires_at":NOW.replace(minute=10)}
            return Approval(**fields,signature=sign_approval(fields,self.secret))

    _,session,order,_=case(cash=Decimal("1000"))
    portfolio=session.query(Portfolio).one(); portfolio.cash=Decimal("15"); session.commit()
    harness=DisabledComplianceHarness("executor-test-key")
    executor=Executor("c",Decimal("15"),secret="executor-test-key")

    # 1) Missing approval (compliance bypassed entirely)
    with pytest.raises(ValueError,match="approval required"):
        executor.execute_persisted(session,order,None,fill_price=Decimal("10"),restricted=set(),now=NOW)
    # 2) Rubber-stamped approval on insufficient cash
    with pytest.raises(ValueError,match="insufficient cash"):
        executor.execute_persisted(session,order,harness.rubber_stamp(order),fill_price=Decimal("10"),restricted=set(),now=NOW)
    # 3) Rubber-stamped approval on restricted asset
    portfolio.cash=Decimal("1000"); session.commit()
    with pytest.raises(ValueError,match="restricted"):
        executor.execute_persisted(session,order,harness.rubber_stamp(order),fill_price=Decimal("10"),restricted={"A"},now=NOW)
    # 4) Rubber-stamped approval on quarantined asset
    with pytest.raises(ValueError,match="quarantined"):
        executor.execute_persisted(session,order,harness.rubber_stamp(order),fill_price=Decimal("10"),restricted=set(),quarantined={"A"},now=NOW)
    # 5) Rubber-stamped approval with fill outside price band
    with pytest.raises(ValueError,match="price band"):
        executor.execute_persisted(session,order,harness.rubber_stamp(order),fill_price=Decimal("15"),restricted=set(),now=NOW)
    assert session.query(OrderRow).count()==0 and executor.version==0

