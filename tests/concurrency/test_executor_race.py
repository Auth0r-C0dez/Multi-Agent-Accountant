from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.compliance.order_hash import order_hash
from app.compliance.ruleset import RULESET_HASH, evaluate
from app.database.models import Base, Client, Portfolio, OrderRow, ExecutionRow
from app.execution.executor import Executor
from app.schemas.contracts import Basket, Order, StateSnapshot

def test_twenty_workers_racing_for_same_cash_order_and_portfolio_have_one_winner(tmp_path):
    engine=create_engine(f"sqlite:///{tmp_path/'race.db'}",connect_args={"check_same_thread":False})
    Base.metadata.create_all(engine); factory=sessionmaker(engine,expire_on_commit=False)
    with factory() as setup:
        setup.add(Client(id="race-client")); setup.add(Portfolio(id="race-portfolio",client_id="race-client",cash=100,version=0)); setup.commit()
    order=Order(order_id="race-order",client_id="race-client",asset_id="A",side="BUY",quantity=5,limit_price=10,
        idempotency_key="race-key",portfolio_version=0,market_version="m1",ruleset_hash=RULESET_HASH,order_hash="pending")
    order=order.model_copy(update={"order_hash":order_hash(order)})
    snapshot=StateSnapshot(client_id="race-client",portfolio_version=0,cash=100,quantities={},prices={"A":10},
        eligible_assets={"A"},product_risk_bands={"A":3},client_risk_band=5,market_version="m1")
    approval=evaluate(Basket(client_id="race-client",orders=[order]),snapshot,
        now=datetime(2026,1,1,tzinfo=timezone.utc),secret="race-secret").approval
    executor=Executor("race-client",Decimal(100),secret="race-secret")
    def work(_):
        with factory() as session:
            try:
                result=executor.execute_persisted(session,order,approval,fill_price=Decimal(10),restricted=set(),
                    now=datetime(2026,1,1,tzinfo=timezone.utc))
                session.commit(); return result
            except Exception:
                session.rollback(); raise
    with ThreadPoolExecutor(max_workers=20) as pool: outcomes=list(pool.map(work,range(20)))
    assert outcomes.count("EXECUTED")==1
    assert outcomes.count("DUPLICATE_NOOP")==19
    with factory() as session:
        assert session.query(ExecutionRow).count()==1
        assert session.query(OrderRow).one().status=="EXECUTED"
        assert session.query(Portfolio).one().cash==Decimal("50")


def test_twenty_workers_with_distinct_orders_racing_for_same_cash_have_one_winner(tmp_path):
    engine=create_engine(f"sqlite:///{tmp_path/'race_distinct.db'}",connect_args={"check_same_thread":False})
    Base.metadata.create_all(engine); factory=sessionmaker(engine,expire_on_commit=False)
    with factory() as setup:
        setup.add(Client(id="race-client")); setup.add(Portfolio(id="race-portfolio",client_id="race-client",cash=Decimal("50"),version=0)); setup.commit()
    snapshot=StateSnapshot(client_id="race-client",portfolio_version=0,cash=Decimal("50"),quantities={},prices={"A":Decimal("10")},
        eligible_assets={"A"},product_risk_bands={"A":3},client_risk_band=5,market_version="m1")
    orders_and_approvals=[]
    for idx in range(20):
        order=Order(order_id=f"race-order-{idx}",client_id="race-client",asset_id="A",side="BUY",quantity=Decimal("5"),limit_price=Decimal("10"),
            idempotency_key=f"race-key-{idx}",portfolio_version=0,market_version="m1",ruleset_hash=RULESET_HASH,order_hash="pending")
        order=order.model_copy(update={"order_hash":order_hash(order)})
        approval=evaluate(Basket(client_id="race-client",orders=[order]),snapshot,
            now=datetime(2026,1,1,tzinfo=timezone.utc),secret="race-secret").approval
        orders_and_approvals.append((order,approval))
    executor=Executor("race-client",Decimal("50"),secret="race-secret")
    def work(item):
        order,approval=item
        with factory() as session:
            try:
                result=executor.execute_persisted(session,order,approval,fill_price=Decimal("10"),restricted=set(),
                    now=datetime(2026,1,1,tzinfo=timezone.utc))
                session.commit(); return result
            except ValueError as exc:
                session.rollback(); return f"REJECTED:{exc}"
    with ThreadPoolExecutor(max_workers=20) as pool:
        outcomes=list(pool.map(work,orders_and_approvals))
    assert outcomes.count("EXECUTED")==1
    assert sum(1 for item in outcomes if item.startswith("REJECTED:"))==19
    with factory() as session:
        assert session.query(ExecutionRow).count()==1
        assert session.query(OrderRow).count()==1
        assert session.query(Portfolio).one().cash==Decimal("0")
        assert session.query(Portfolio).one().version==1
