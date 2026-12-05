from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.agents.profiling.profiler import assess_profile
from app.compliance.governance import RulesetRegistry, ruleset_hash
from app.compliance.order_hash import order_hash
from app.compliance.ruleset import DEFAULT_RULESET, RULESET_HASH, evaluate
from app.database.models import Base, Client, Portfolio
from app.execution.executor import Executor
from app.schemas.contracts import Basket, Order, StateSnapshot


def _setup_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.add(Client(id="c1"))
    session.add(Portfolio(id="p1", client_id="c1", cash=Decimal("1000"), version=0))
    session.commit()
    return session


def _make_order(asset="EQ01", qty="40", rhash=RULESET_HASH, key="k1"):
    o = Order(
        order_id=f"ord-{key}",
        client_id="c1",
        asset_id=asset,
        side="BUY",
        quantity=Decimal(qty),
        limit_price=Decimal("10"),
        idempotency_key=key,
        portfolio_version=0,
        market_version="m1",
        ruleset_hash=rhash,
        order_hash="pending",
    )
    return o.model_copy(update={"order_hash": order_hash(o)})


def test_drill_lower_concentration_limit_mid_run_invalidates_open_approval():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    session = _setup_db()
    registry = RulesetRegistry({**DEFAULT_RULESET, "version": "v1", "limits": {"max_concentration": Decimal("0.8")}})
    h1 = ruleset_hash(registry.current)
    order1 = _make_order(qty="40", rhash=h1, key="conc-1")
    snap = StateSnapshot(
        client_id="c1",
        portfolio_version=0,
        cash=Decimal("1000"),
        quantities={},
        prices={"EQ01": Decimal("10")},
        eligible_assets={"EQ01"},
        product_risk_bands={"EQ01": 4},
        market_version="m1",
    )
    dec1 = evaluate(Basket(client_id="c1", orders=[order1]), snap, now=now, secret="drill-sec", ruleset=registry.current)
    assert dec1.status == "APPROVED"

    # Mid-run limit tightened to 0.15
    v2 = {**DEFAULT_RULESET, "version": "v2", "limits": {"max_concentration": Decimal("0.15")}}
    registry.update(v2, "risk-committee", now, session=session)
    h2 = ruleset_hash(registry.current)

    # Executor configured with active ruleset v2 refuses v1 open approval
    ex = Executor("c1", Decimal("1000"), secret="drill-sec", ruleset_hash=h2)
    with pytest.raises(ValueError, match="ruleset mismatch"):
        ex.execute_persisted(session, order1, dec1.approval, fill_price=Decimal("10"), restricted=set(), now=now)

    # Revalidating order under v2 is rejected for concentration/max_exposure
    order2 = _make_order(qty="40", rhash=h2, key="conc-2")
    dec2 = evaluate(Basket(client_id="c1", orders=[order2]), snap, now=now, secret="drill-sec", ruleset=registry.current)
    assert dec2.status == "REJECTED" and "concentration" in dec2.failed_rules


def test_drill_add_restricted_asset_mid_run_blocks_open_approval_and_revalidation():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    session = _setup_db()
    order = _make_order(asset="EQ01", qty="5", key="rest-1")
    snap = StateSnapshot(
        client_id="c1",
        portfolio_version=0,
        cash=Decimal("1000"),
        quantities={},
        prices={"EQ01": Decimal("10")},
        eligible_assets={"EQ01"},
        product_risk_bands={"EQ01": 4},
        market_version="m1",
    )
    dec = evaluate(Basket(client_id="c1", orders=[order]), snap, now=now, secret="drill-sec")
    assert dec.status == "APPROVED"

    # Mid-run restriction added on EQ01: executor blocks open approval independently
    ex = Executor("c1", Decimal("1000"), secret="drill-sec")
    with pytest.raises(ValueError, match="restricted asset"):
        ex.execute_persisted(session, order, dec.approval, fill_price=Decimal("10"), restricted={"EQ01"}, now=now)

    # Revalidation in compliance also rejects
    snap_restricted = snap.model_copy(update={"restricted_assets": {"EQ01"}})
    reval = evaluate(Basket(client_id="c1", orders=[order]), snap_restricted, now=now, secret="drill-sec")
    assert reval.status == "REJECTED" and "restricted_asset" in reval.failed_rules


def test_drill_change_risk_profile_mid_run_revalidates_suitability():
    as_of = date(2026, 1, 1)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    base_profile = {
        "client_id": "c1",
        "name": "Alice",
        "age": 35,
        "capital": 200000.0,
        "objective": "growth",
        "risk_tolerance": 6,
        "horizon_years": 20.0,
        "liquidity_needs": 10000.0,
        "max_loss": 0.25,
        "income_stability": 0.9,
        "restricted_assets": [],
        "permitted_asset_classes": ["equity", "fixed_income", "money_market", "cash"],
        "kyc_expiry": date(2028, 1, 1),
    }
    high_assess = assess_profile(base_profile, as_of=as_of)
    assert high_assess.effective_risk_score >= 5

    order = _make_order(asset="EQ_HIGH", qty="5", key="prof-1")
    snap = StateSnapshot(
        client_id="c1",
        portfolio_version=0,
        cash=Decimal("1000"),
        quantities={},
        prices={"EQ_HIGH": Decimal("10")},
        eligible_assets={"EQ_HIGH"},
        client_risk_band=high_assess.effective_risk_score,
        product_risk_bands={"EQ_HIGH": 5},
        market_version="m1",
    )
    assert evaluate(Basket(client_id="c1", orders=[order]), snap, now=now, secret="drill-sec").status == "APPROVED"

    # Client reduces risk tolerance mid-run to 2
    low_assess = assess_profile({**base_profile, "risk_tolerance": 2, "objective": "income"}, as_of=as_of)
    assert low_assess.effective_risk_score == 2
    reval = evaluate(
        Basket(client_id="c1", orders=[order]),
        snap.model_copy(update={"client_risk_band": low_assess.effective_risk_score}),
        now=now,
        secret="drill-sec",
    )
    assert reval.status == "REJECTED" and "suitability" in reval.failed_rules


def test_drill_expire_kyc_mid_run_blocks_trading():
    as_of = date(2026, 6, 1)
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    profile = {
        "client_id": "c1",
        "name": "Bob",
        "age": 45,
        "capital": 150000.0,
        "objective": "balanced",
        "risk_tolerance": 4,
        "horizon_years": 15.0,
        "liquidity_needs": 10000.0,
        "max_loss": 0.15,
        "income_stability": 0.8,
        "restricted_assets": [],
        "permitted_asset_classes": ["equity", "fixed_income", "money_market", "cash"],
        "kyc_expiry": date(2026, 5, 31),
    }
    assessment = assess_profile(profile, as_of=as_of)
    assert assessment.status == "FLAGGED_BLOCKED" and "kyc_expired" in assessment.flags

    order = _make_order(asset="EQ01", qty="2", key="kyc-1")
    snap = StateSnapshot(
        client_id="c1",
        portfolio_version=0,
        cash=Decimal("1000"),
        quantities={},
        prices={"EQ01": Decimal("10")},
        eligible_assets={"EQ01"},
        product_risk_bands={"EQ01": 3},
        kyc_valid=False,
        market_version="m1",
    )
    dec = evaluate(Basket(client_id="c1", orders=[order]), snap, now=now, secret="drill-sec")
    assert dec.status == "REJECTED" and "kyc_validity" in dec.failed_rules
