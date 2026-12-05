from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
from app.compliance.governance import RulesetRegistry, ruleset_hash, validate_ruleset
from app.compliance.order_hash import order_hash
from app.compliance.ruleset import DEFAULT_RULESET, RULESET_HASH, evaluate
from app.database.models import Base, RulesetAuditRow
from app.schemas.contracts import Basket, Order, StateSnapshot
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

NOW=datetime(2026,1,1,tzinfo=timezone.utc)

def make_order(asset="A",side="BUY",qty=1,price=10,key="k",version=0,market="m1",rh=RULESET_HASH,fee=0,slippage=0):
    order=Order(order_id=f"o-{key}",client_id="c",asset_id=asset,side=side,quantity=Decimal(str(qty)),
        limit_price=Decimal(str(price)),fee=Decimal(str(fee)),slippage_cap=Decimal(str(slippage)),idempotency_key=key,
        portfolio_version=version,market_version=market,ruleset_hash=rh,order_hash="pending")
    return order.model_copy(update={"order_hash":order_hash(order)})

def make_snapshot(**kwargs):
    base=dict(client_id="c",portfolio_version=0,cash=Decimal("1000"),quantities={},prices={"A":Decimal("10"),"B":Decimal("10")},
        eligible_assets={"A","B"},product_risk_bands={"A":4,"B":5},client_risk_band=5,market_version="m1",
        asset_classes={"A":"equity","B":"equity"},sectors={"A":"technology","B":"technology"},price_tolerance=Decimal(".02"))
    base.update(kwargs); return StateSnapshot(**base)

def decision(*orders,snapshot=None,ruleset=None):
    return evaluate(Basket(client_id="c",orders=list(orders)),snapshot or make_snapshot(),now=NOW,secret="compliance-test-key",ruleset=ruleset)

def test_approved_decision_binds_order_versions_price_band_and_expiry():
    order=make_order()
    result=decision(order)
    assert result.status=="APPROVED" and result.approval.order_hash==order.order_hash
    assert result.approval.price_floor==Decimal("9.80") and result.approval.price_ceiling==Decimal("10.20")
    assert result.approval.expires_at==NOW+timedelta(seconds=300)
    assert result.versions["market"]=="m1" and result.order_hashes==[order.order_hash]

@pytest.mark.parametrize("snapshot,expected",[
    ({"product_risk_bands":{"A":6,"B":5},"client_risk_band":5},"suitability"),
    ({"restricted_assets":{"A"},"product_risk_bands":{"A":4,"B":5}},"restricted_asset"),
    ({"client_restricted_assets":{"A"},"product_risk_bands":{"A":4,"B":5}},"client_restriction"),
    ({"quarantined_assets":{"A"},"product_risk_bands":{"A":4,"B":5}},"market_data_quality"),
    ({"stale_assets":{"A"},"product_risk_bands":{"A":4,"B":5}},"market_data_quality"),
    ({"portfolio_version":3,"product_risk_bands":{"A":4,"B":5}},"portfolio_version"),
    ({"market_version":"m2","product_risk_bands":{"A":4,"B":5}},"market_version"),
    ({"kyc_valid":False,"product_risk_bands":{"A":4,"B":5}},"kyc_validity"),
    ({"authorization_allowed":False,"product_risk_bands":{"A":4,"B":5}},"authorization"),
    ({"circuit_breaker_active":True,"product_risk_bands":{"A":4,"B":5}},"circuit_breaker"),
])
def test_order_and_client_rules_fail_closed(snapshot,expected):
    result=decision(make_order(),snapshot=make_snapshot(**snapshot))
    assert result.status=="REJECTED" and expected in result.failed_rules

def test_cash_uses_settled_funds_and_includes_fee_and_slippage_cap():
    result=decision(make_order(qty=10,fee=2,slippage=1),snapshot=make_snapshot(cash=Decimal("102")))
    assert result.status=="REJECTED" and "cash_availability" in result.failed_rules

def test_duplicate_orders_and_post_trade_basket_exposure_are_rejected():
    first=make_order(asset="A",qty=40,key="1"); second=make_order(asset="B",qty=40,key="2")
    snap=make_snapshot(cash=Decimal("1000"),exposure_limits={"sector":{"technology":{"max":Decimal(".7")}}})
    assert decision(first,snapshot=snap).status=="APPROVED"
    assert decision(second,snapshot=snap).status=="APPROVED"
    result=decision(first,second,snapshot=snap)
    assert result.status=="REJECTED" and "max_exposure" in result.failed_rules
    duplicate=decision(first,make_order(asset="A",qty=1,key="1"))
    assert "duplicate_order" in duplicate.failed_rules

def test_passive_breach_allows_only_reducing_orders_and_carries_cure_deadline():
    snap=make_snapshot(cash=Decimal("0"),quantities={"A":Decimal("5")},passive_breach_assets={"A"},
        passive_cure_deadline=NOW+timedelta(days=3))
    sell=make_order(asset="A",side="SELL",qty=1)
    assert decision(sell,snapshot=snap).status=="APPROVED"
    buy=make_order(asset="A",side="BUY",qty=1,key="buy")
    result=decision(buy,snapshot=snap)
    assert result.status=="REJECTED" and "passive_breach_risk_reduction" in result.failed_rules
    assert result.cure_deadline==snap.passive_cure_deadline

def test_risk_report_blocks_and_missing_report_requires_review():
    blocked=decision(make_order(),snapshot=make_snapshot(risk_limits={"max_var":Decimal(".1")},risk_report={"status":"BLOCK"}))
    assert blocked.status=="REJECTED" and "portfolio_risk_limits" in blocked.failed_rules
    review=decision(make_order(),snapshot=make_snapshot(risk_limits={"max_var":Decimal(".1")}))
    assert review.status=="REVIEW_REQUIRED"
    invalid=decision(make_order(),snapshot=make_snapshot(risk_limits={"max_var":Decimal(".1")},risk_report={"status":"SKIPPED"}))
    assert invalid.status=="REVIEW_REQUIRED"

def test_ruleset_governance_is_versioned_hashed_and_audited():
    registry=RulesetRegistry(DEFAULT_RULESET)
    updated={**DEFAULT_RULESET,"version":"v2","limits":{"max_concentration":.25}}
    entry=registry.update(updated,"risk-admin",NOW)
    assert registry.current["version"]=="v2" and entry["new_hash"]==ruleset_hash(updated)
    assert len(registry.audit)==1 and entry["previous_hash"]==ruleset_hash(DEFAULT_RULESET)
    with pytest.raises(ValueError,match="protected rule"):
        registry.update({**updated,"version":"v3","reject_restricted_assets":False},"risk-admin",NOW)
    with pytest.raises(ValueError,match="must advance"):
        registry.update(updated,"risk-admin",NOW)
    engine=create_engine("sqlite:///:memory:"); Base.metadata.create_all(engine); session=Session(engine)
    persistent=RulesetRegistry(DEFAULT_RULESET)
    entry=persistent.update(updated,"risk-admin",NOW,session=session); session.commit()
    row=session.query(RulesetAuditRow).one()
    assert row.version=="v2" and row.actor=="risk-admin" and row.previous_hash=="0"*64
    assert row.record_hash==entry["record_hash"] and persistent.current["version"]=="v2"
    with pytest.raises(ValueError,match="append-only"):
        row.payload="tampered"; session.flush()
    session.rollback()
    with pytest.raises(ValueError,match="protected limit"):
        validate_ruleset({**updated,"limits":{"max_var_fraction":1.1}})

def test_invalid_expiry_configuration_returns_review_required():
    result=decision(make_order(),ruleset={**DEFAULT_RULESET,"version":"ttl0","approval_ttl_seconds":0})
    assert result.status=="REVIEW_REQUIRED" and "approval_expiry_configuration" in result.failed_rules

def test_versioned_ruleset_numeric_floor_changes_actual_compliance_behavior():
    configured={**DEFAULT_RULESET,"version":"concentration-v2","limits":{"max_concentration":Decimal(".2")}}
    order=make_order(qty=40,rh=ruleset_hash(configured))
    result=decision(order,ruleset=configured)
    assert result.status=="REJECTED" and "max_exposure" in result.failed_rules and "concentration" in result.failed_rules


def test_liquidity_floor_rejects_excessive_illiquid_allocation():
    snap=make_snapshot(cash=Decimal("1000"),liquid_assets={"B"},liquidity_floor=Decimal("0.5"))
    # Buying 800 of illiquid asset A leaves only 200 cash (20% liquid < 50% floor).
    illiquid_buy=make_order(asset="A",qty=80,price=10,key="liq1")
    rejected=decision(illiquid_buy,snapshot=snap)
    assert rejected.status=="REJECTED" and "liquidity_floor" in rejected.failed_rules
    # Buying 300 of illiquid asset A leaves 700 cash (70% liquid >= 50% floor).
    ok_buy=make_order(asset="A",qty=30,price=10,key="liq2")
    approved=decision(ok_buy,snapshot=snap)
    assert approved.status=="APPROVED" and "liquidity_floor" in approved.passed_rules


def test_passive_breach_partial_cure_sell_is_classified_passive_and_approved():
    snap=make_snapshot(
        cash=Decimal("0"),
        quantities={"A":Decimal("60")},
        max_position_value=Decimal("400"),
        passive_breach_assets={"A"},
        passive_cure_deadline=NOW+timedelta(days=2),
    )
    # Selling 10 shares reduces A from 600 to 500 (still > 400, but strictly reducing the passive breach).
    partial_cure=make_order(asset="A",side="SELL",qty=10,key="cure1")
    result=decision(partial_cure,snapshot=snap)
    assert result.status=="APPROVED"
    assert result.cure_deadline==snap.passive_cure_deadline
    assert result.explanation["passive_breaches"][0]["classification"]=="PASSIVE"


def test_circuit_breaker_halt_and_human_only_clear_are_audited():
    from app.compliance.breaches import clear_circuit_breaker, trigger_circuit_breaker
    from app.database.audit_chain import verify_chain
    from app.database.models import AuditRecordRow, Client

    engine=create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session=Session(engine)
    session.add(Client(id="c"))
    session.flush()
    halted=trigger_circuit_breaker("c","drawdown_limit_exceeded",NOW,session=session)
    assert halted.active
    with pytest.raises(PermissionError,match="human"):
        clear_circuit_breaker(halted,"agent:risk",is_human=False,reason="auto",now=NOW,session=session)
    cleared=clear_circuit_breaker(halted,"ops-lead",is_human=True,reason="verified_recovery",now=NOW+timedelta(hours=1),session=session)
    session.commit()
    assert not cleared.active and cleared.cleared_by=="ops-lead"
    rows=session.query(AuditRecordRow).order_by(AuditRecordRow.id).all()
    assert len(rows)==2
    import json
    assert verify_chain([{"payload":json.loads(r.payload),"previous_hash":r.previous_hash,"record_hash":r.record_hash} for r in rows])


def test_hmac_approval_verification_and_expiry_rule():
    from app.compliance.approval import verify_approval
    from app.compliance.rules import approval_not_expired
    order=make_order()
    approved=decision(order)
    assert verify_approval(approved.approval,"compliance-test-key")
    assert not verify_approval(approved.approval,"wrong-key")
    assert not verify_approval(approved.approval,"")
    assert approval_not_expired(approved.approval.expires_at,NOW+timedelta(seconds=299))
    assert not approval_not_expired(approved.approval.expires_at,NOW+timedelta(seconds=301))


def test_profiling_effective_score_enforces_product_risk_band_suitability():
    from datetime import date
    from app.agents.profiling.profiler import assess_profile
    profile={
        "client_id":"c",
        "name":"Client C",
        "age":68,
        "horizon_years":3,
        "income_stability":0.2,
        "liquidity_needs":40000.0,
        "capital":100000.0,
        "risk_tolerance":6,
        "max_loss":0.10,
        "objective":"income",
        "permitted_asset_classes":["fixed_income","money_market","cash","equity"],
        "restricted_assets":[],
        "kyc_expiry":date(2028,1,1),
    }
    assessment=assess_profile(profile,as_of=date(2026,12,5))
    assert assessment.status=="VALID"
    effective_band=assessment.effective_risk_score
    assert effective_band<6  # capacity constrains risk_tolerance=6

    snap=make_snapshot(
        client_risk_band=effective_band,
        product_risk_bands={"A":effective_band,"B":effective_band+1},
    )
    assert decision(make_order(asset="A",key="suit-ok"),snapshot=snap).status=="APPROVED"
    bad=decision(make_order(asset="B",key="suit-bad"),snapshot=snap)
    assert bad.status=="REJECTED" and "suitability" in bad.failed_rules


def test_eligibility_position_exposure_quantity_and_price_validity_rules():
    # Eligibility (unlisted asset that is not in restricted_assets)
    ineligible=decision(make_order(asset="UNLISTED",key="elig"),snapshot=make_snapshot(
        prices={"A":Decimal("10"),"UNLISTED":Decimal("10")},
        product_risk_bands={"A":4,"UNLISTED":4},
    ))
    assert ineligible.status=="REJECTED" and "asset_eligibility" in ineligible.failed_rules

    # Min exposure (post-trade equity exposure below 0.5)
    min_exp=decision(make_order(asset="A",qty=1,key="minexp"),snapshot=make_snapshot(
        cash=Decimal("1000"),
        exposure_limits={"asset_class":{"equity":{"min":Decimal("0.5")}}},
    ))
    assert min_exp.status=="REJECTED" and "min_exposure" in min_exp.failed_rules

    # Max position value, min position value, and position quantity limit
    max_pos=decision(make_order(asset="A",qty=6,key="maxpos"),snapshot=make_snapshot(max_position_value=Decimal("50")))
    assert max_pos.status=="REJECTED" and "max_position" in max_pos.failed_rules
    min_pos=decision(make_order(asset="A",qty=1,key="minpos"),snapshot=make_snapshot(min_position_value=Decimal("20")))
    assert min_pos.status=="REJECTED" and "min_position" in min_pos.failed_rules
    qty_cap=decision(make_order(asset="A",qty=5,key="qtycap"),snapshot=make_snapshot(max_position_qty={"A":Decimal("4")}))
    assert qty_cap.status=="REJECTED" and "position_limit" in qty_cap.failed_rules

    # Quantity validity (sell > held, zero qty, ruleset max_order_quantity)
    oversell=decision(make_order(asset="A",side="SELL",qty=3,key="oversell"),snapshot=make_snapshot(quantities={"A":Decimal("1")}))
    assert oversell.status=="REJECTED" and "quantity_validity" in oversell.failed_rules
    zero_qty=decision(make_order(asset="A",qty=0,key="zeroqty"))
    assert zero_qty.status=="REJECTED" and "quantity_validity" in zero_qty.failed_rules
    max_order_rules={**DEFAULT_RULESET,"version":"qty-limit-v1","limits":{"max_order_quantity":Decimal("2")}}
    over_ord=decision(make_order(asset="A",qty=3,key="overord",rh=ruleset_hash(max_order_rules)),ruleset=max_order_rules)
    assert over_ord.status=="REJECTED" and "ruleset_quantity_limit" in over_ord.failed_rules

    # Price validity (missing or zero mark price)
    bad_price=decision(make_order(asset="A",key="badpx"),snapshot=make_snapshot(prices={"A":Decimal("0")}))
    assert bad_price.status=="REJECTED" and "price_validity" in bad_price.failed_rules
