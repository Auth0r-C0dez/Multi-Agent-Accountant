from datetime import datetime, timedelta, timezone
from decimal import Decimal
from app.compliance.order_hash import order_hash
from app.compliance.ruleset import RULESET_HASH, evaluate
from app.schemas.contracts import Basket, Order, StateSnapshot

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _make_order(asset="A", side="BUY", qty="1", price="10", key="k", version=0):
    order = Order(
        order_id=f"o-{key}",
        client_id="c",
        asset_id=asset,
        side=side,
        quantity=Decimal(qty),
        limit_price=Decimal(price),
        idempotency_key=key,
        portfolio_version=version,
        market_version="m",
        ruleset_hash=RULESET_HASH,
        order_hash="pending",
    )
    return order.model_copy(update={"order_hash": order_hash(order)})


def test_restricted_asset_is_rejected():
    order = Order(
        order_id="o",
        client_id="c",
        asset_id="A",
        side="BUY",
        quantity=1,
        limit_price=1,
        idempotency_key="k",
        portfolio_version=0,
        market_version="m",
        ruleset_hash=RULESET_HASH,
        order_hash="h",
    )
    snap = StateSnapshot(
        client_id="c",
        portfolio_version=0,
        cash=10,
        quantities={},
        prices={"A": 1},
        eligible_assets={"A"},
        restricted_assets={"A"},
    )
    d = evaluate(Basket(client_id="c", orders=[order]), snap, now=NOW, secret="test")
    assert d.status == "REJECTED" and "restricted_asset" in d.failed_rules


def test_two_orders_that_jointly_breach_limit_are_rejected():
    o1 = _make_order(asset="A", qty="40", key="joint-1")
    o2 = _make_order(asset="B", qty="40", key="joint-2")
    snap = StateSnapshot(
        client_id="c",
        portfolio_version=0,
        cash=Decimal("1000"),
        quantities={},
        prices={"A": Decimal("10"), "B": Decimal("10")},
        eligible_assets={"A", "B"},
        product_risk_bands={"A": 4, "B": 4},
        asset_classes={"A": "equity", "B": "equity"},
        sectors={"A": "tech", "B": "tech"},
        exposure_limits={"sector": {"tech": {"max": Decimal("0.7")}}},
        market_version="m",
    )
    assert evaluate(Basket(client_id="c", orders=[o1]), snap, now=NOW, secret="test").status == "APPROVED"
    assert evaluate(Basket(client_id="c", orders=[o2]), snap, now=NOW, secret="test").status == "APPROVED"
    joint = evaluate(Basket(client_id="c", orders=[o1, o2]), snap, now=NOW, secret="test")
    assert joint.status == "REJECTED" and "max_exposure" in joint.failed_rules


def test_passive_breach_blocks_risk_increasing_order_and_allows_reducing_order():
    deadline = NOW + timedelta(days=3)
    snap = StateSnapshot(
        client_id="c",
        portfolio_version=0,
        cash=Decimal("100"),
        quantities={"A": Decimal("5")},
        prices={"A": Decimal("10")},
        eligible_assets={"A"},
        product_risk_bands={"A": 4},
        passive_breach_assets={"A"},
        passive_cure_deadline=deadline,
        market_version="m",
    )
    buy = _make_order(asset="A", side="BUY", qty="1", key="inc")
    sell = _make_order(asset="A", side="SELL", qty="1", key="dec")
    rejected = evaluate(Basket(client_id="c", orders=[buy]), snap, now=NOW, secret="test")
    approved = evaluate(Basket(client_id="c", orders=[sell]), snap, now=NOW, secret="test")
    assert rejected.status == "REJECTED" and "passive_breach_risk_reduction" in rejected.failed_rules
    assert rejected.cure_deadline == deadline
    assert approved.status == "APPROVED" and approved.cure_deadline == deadline


def test_every_decision_type_replays_identically():
    cases = [
        (
            Basket(client_id="c", orders=[_make_order(asset="A", qty="2", key="rep-1")]),
            StateSnapshot(
                client_id="c",
                portfolio_version=0,
                cash=Decimal("1000"),
                quantities={},
                prices={"A": Decimal("10")},
                eligible_assets={"A"},
                market_version="m",
            ),
        ),
        (
            Basket(client_id="c", orders=[_make_order(asset="A", qty="2", key="rep-2")]),
            StateSnapshot(
                client_id="c",
                portfolio_version=0,
                cash=Decimal("1000"),
                quantities={},
                prices={"A": Decimal("10")},
                eligible_assets={"A"},
                restricted_assets={"A"},
                market_version="m",
            ),
        ),
        (
            Basket(client_id="c", orders=[_make_order(asset="A", qty="2", key="rep-3")]),
            StateSnapshot(
                client_id="c",
                portfolio_version=0,
                cash=Decimal("1000"),
                quantities={},
                prices={"A": Decimal("10")},
                eligible_assets={"A"},
                risk_limits={"max_var": Decimal("0.1")},
                market_version="m",
            ),
        ),
    ]
    for basket, snap in cases:
        d1 = evaluate(basket, snap, now=NOW, secret="replay-secret").model_dump(mode="json")
        d2 = evaluate(basket, snap, now=NOW, secret="replay-secret").model_dump(mode="json")
        assert d1 == d2


def test_replay_matches_older_decisions_after_ruleset_change_and_detects_tamper():
    from copy import deepcopy
    from app.compliance.governance import RulesetRegistry, ruleset_hash
    from app.compliance.ruleset import DEFAULT_RULESET
    from app.database.audit_chain import record_hash
    from app.simulation.scenario import check_replay_item, replay_records

    rules_v1 = {**DEFAULT_RULESET, "version": "r1-v1", "limits": {"max_concentration": Decimal("0.8")}}
    registry = RulesetRegistry(rules_v1)
    h_v1 = ruleset_hash(rules_v1)

    order_v1 = Order(
        order_id="o-v1",
        client_id="c",
        asset_id="A",
        side="BUY",
        quantity=Decimal("4"),
        limit_price=Decimal("10"),
        idempotency_key="k-v1",
        portfolio_version=0,
        market_version="m",
        ruleset_hash=h_v1,
        order_hash="pending",
    )
    order_v1 = order_v1.model_copy(update={"order_hash": order_hash(order_v1)})
    snap_v1 = StateSnapshot(
        client_id="c",
        portfolio_version=0,
        cash=Decimal("100"),
        quantities={},
        prices={"A": Decimal("10")},
        eligible_assets={"A"},
        product_risk_bands={"A": 4},
        market_version="m",
    )
    dec_v1 = evaluate(Basket(client_id="c", orders=[order_v1]), snap_v1, now=NOW, secret="replay-secret", ruleset=rules_v1)
    assert dec_v1.status == "APPROVED"

    # Advance ruleset to v2 (much stricter concentration cap that would reject order_v1 if applied erroneously).
    rules_v2 = {**DEFAULT_RULESET, "version": "r1-v2", "limits": {"max_concentration": Decimal("0.1")}}
    registry.update(rules_v2, "risk-admin", NOW)

    detail_v1 = {
        "order": order_v1.model_dump(mode="json"),
        "snapshot": snap_v1.model_dump(mode="json"),
        "decision": dec_v1.model_dump(mode="json"),
        "ruleset": deepcopy(rules_v1),
        "decision_time": NOW.isoformat(),
    }
    payload_v1 = {"event_type": "decision", "client_id": "c", "day": 1, "detail": detail_v1}
    rec_v1 = {
        "payload": payload_v1,
        "previous_hash": "0" * 64,
        "record_hash": record_hash("0" * 64, payload_v1),
    }

    # Even with current active ruleset = v2 passed as fallback, recorded v1 decision must still MATCH.
    assert check_replay_item(rec_v1, secret="replay-secret", fallback_ruleset=registry.current) == "MATCH"
    assert replay_records([rec_v1], secret="replay-secret", fallback_ruleset=registry.current) == "MATCH 1 decisions"

    # Deliberately alter an audit record (both chain-tampered and re-hashed decision tamper) -> MISMATCH.
    tampered_chain = deepcopy(rec_v1)
    tampered_chain["payload"]["detail"]["decision"]["status"] = "REJECTED"
    assert replay_records([tampered_chain], secret="replay-secret") == "MISMATCH"
    assert check_replay_item(tampered_chain, secret="replay-secret") == "MISMATCH"
