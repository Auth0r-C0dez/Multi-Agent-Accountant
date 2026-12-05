from datetime import datetime, timezone
from decimal import Decimal
import json
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.compliance.order_hash import order_hash
from app.compliance.ruleset import RULESET_HASH, evaluate
from app.database.audit_chain import verify_chain
from app.database.models import AuditRecordRow, Base, Client, Holding, LedgerPosting, OrderRow, Portfolio
from app.execution.executor import Executor
from app.schemas.contracts import AgentMessage, Basket, Order, StateSnapshot

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_messages_require_client_id():
    assert (
        AgentMessage(
            message_id="m",
            simulation_id="s",
            client_id="c",
            agent_name="a",
            task_id="t",
            input_version="1",
            output_version="1",
            timestamp=datetime.now(timezone.utc),
            status="SUCCEEDED",
        ).client_id
        == "c"
    )


def test_db_execution_has_zero_cross_client_effect():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.add_all([
        Client(id="c1"),
        Client(id="c2"),
        Portfolio(id="p1", client_id="c1", cash=Decimal("1000"), version=0),
        Portfolio(id="p2", client_id="c2", cash=Decimal("500"), version=0),
        Holding(portfolio_id="p2", asset_id="A", quantity=Decimal("7"), version=0),
    ])
    session.commit()

    order_c1 = Order(
        order_id="o-c1",
        client_id="c1",
        asset_id="A",
        side="BUY",
        quantity=Decimal("10"),
        limit_price=Decimal("10"),
        idempotency_key="k-c1",
        portfolio_version=0,
        market_version="m1",
        ruleset_hash=RULESET_HASH,
        order_hash="pending",
    )
    order_c1 = order_c1.model_copy(update={"order_hash": order_hash(order_c1)})
    snap_c1 = StateSnapshot(
        client_id="c1",
        portfolio_version=0,
        cash=Decimal("1000"),
        quantities={},
        prices={"A": Decimal("10")},
        eligible_assets={"A"},
        product_risk_bands={"A": 4},
        market_version="m1",
    )
    approval_c1 = evaluate(Basket(client_id="c1", orders=[order_c1]), snap_c1, now=NOW, secret="iso-secret").approval

    exec_c1 = Executor("c1", Decimal("1000"), secret="iso-secret")
    exec_c2 = Executor("c2", Decimal("500"), {"A": Decimal("7")}, secret="iso-secret")

    # c2 cannot execute c1's order/approval.
    with pytest.raises(ValueError, match="ownership"):
        exec_c2.execute_persisted(session, order_c1, approval_c1, fill_price=Decimal("10"), restricted=set(), now=NOW)

    assert exec_c1.execute_persisted(session, order_c1, approval_c1, fill_price=Decimal("10"), restricted=set(), now=NOW) == "EXECUTED"
    session.commit()

    p1 = session.query(Portfolio).filter_by(client_id="c1").one()
    p2 = session.query(Portfolio).filter_by(client_id="c2").one()
    h2 = session.query(Holding).filter_by(portfolio_id="p2", asset_id="A").one()
    assert p1.cash == Decimal("900") and p1.version == 1
    assert p2.cash == Decimal("500") and p2.version == 0 and h2.quantity == Decimal("7")
    assert session.query(OrderRow).filter_by(client_id="c2").count() == 0
    assert session.query(LedgerPosting).filter_by(client_id="c2").count() == 0
    c1_audits = session.query(AuditRecordRow).filter_by(client_id="c1").order_by(AuditRecordRow.id).all()
    assert len(c1_audits) == 1
    assert verify_chain([{"payload": json.loads(r.payload), "previous_hash": r.previous_hash, "record_hash": r.record_hash} for r in c1_audits])
