"""Pure basket-level compliance decision function. No I/O and no clock reads."""
from datetime import datetime, timedelta
from decimal import Decimal
from app.compliance.approval import sign_approval
from app.compliance.breaches import classify_breach
from app.compliance.governance import ruleset_hash as canonical_ruleset_hash, validate_ruleset
from app.compliance.rules import (
    approval_ttl_valid,
    authorization_valid,
    cash_available,
    check_position_and_exposure_limits,
    circuit_breaker_clear,
    client_ownership_valid,
    duplicate_order_free,
    eligible,
    fresh_market_version,
    kyc_is_valid,
    not_client_restricted,
    not_restricted,
    order_integrity_valid,
    order_quantity_within_limit,
    passive_breach_order_allowed,
    portfolio_risk_report_status,
    portfolio_version_valid,
    post_trade_exposures,
    price_valid,
    price_within_band,
    quantity_valid,
    suitable,
    tradable_data,
)
from app.schemas.contracts import Approval, Basket, Decision, StateSnapshot

DEFAULT_RULESET = {
    "version": "starter-rules-v1",
    "require_approval": True,
    "require_positive_price": True,
    "require_positive_quantity": True,
    "reject_restricted_assets": True,
    "reject_stale_data": True,
    "require_valid_kyc": True,
    "reject_expired_approval": True,
    "approval_ttl_seconds": 300,
    "limits": {},
}
RULESET_HASH = canonical_ruleset_hash(DEFAULT_RULESET)


def _limits_failures(snapshot: StateSnapshot, quantities: dict[str, Decimal], settled_cash: Decimal, hard_limits=None):
    hard_limits = hard_limits or {}
    values, total, by_class, by_sector = post_trade_exposures(
        quantities,
        snapshot.prices,
        settled_cash,
        snapshot.asset_classes,
        snapshot.sectors,
    )
    return check_position_and_exposure_limits(
        values=values,
        total=total,
        by_class=by_class,
        by_sector=by_sector,
        quantities=quantities,
        max_position_value=snapshot.max_position_value,
        min_position_value=snapshot.min_position_value,
        max_position_qty=snapshot.max_position_qty,
        exposure_limits=snapshot.exposure_limits,
        hard_limits=hard_limits,
        settled_cash=settled_cash,
        liquid_assets=snapshot.liquid_assets,
        snapshot_liquidity_floor=snapshot.liquidity_floor,
        snapshot_max_concentration=snapshot.max_concentration,
    )


def _filter_passive_cure_limits(
    snapshot: StateSnapshot,
    basket: Basket,
    pre_failures: list[str],
    post_failures: list[str],
    working_qty: dict[str, Decimal],
) -> tuple[list[str], list[dict]]:
    """Allow risk-reducing sells on passive-breach assets to proceed while classifying existing breaches as PASSIVE."""
    if not snapshot.passive_breach_assets:
        return post_failures, []
    all_reducing = all(
        order.side == "SELL" and order.asset_id in snapshot.passive_breach_assets
        for order in basket.orders
    )
    if not all_reducing:
        return post_failures, []
    strictly_reduced = all(
        working_qty.get(asset, Decimal(0)) < snapshot.quantities.get(asset, Decimal(0))
        for asset in {order.asset_id for order in basket.orders}
    )
    if not strictly_reduced:
        return post_failures, []
    passive_only = {"max_position", "position_limit", "max_exposure", "concentration"}
    remaining: list[str] = []
    classified: list[dict] = []
    pre_set = set(pre_failures)
    for failure in post_failures:
        if failure in passive_only and failure in pre_set:
            classified.append(
                {
                    "rule": failure,
                    "classification": classify_breach(caused_by_trade=False, risk_reducing=True),
                }
            )
        else:
            remaining.append(failure)
    return remaining, classified


def evaluate(
    basket: Basket,
    snapshot: StateSnapshot,
    *,
    now: datetime,
    secret: str,
    ruleset: dict | None = None,
) -> Decision:
    active_rules = ruleset or DEFAULT_RULESET
    try:
        validate_ruleset(active_rules)
    except (ValueError, TypeError):
        return Decision(
            status="REVIEW_REQUIRED",
            passed_rules=[],
            failed_rules=["ruleset_invalid"],
            explanation={"reason": "ruleset did not validate"},
        )
    active_hash = RULESET_HASH if ruleset is None else canonical_ruleset_hash(active_rules)
    ttl = int(active_rules.get("approval_ttl_seconds", 0))
    if not approval_ttl_valid(ttl):
        return Decision(
            status="REVIEW_REQUIRED",
            passed_rules=[],
            failed_rules=["approval_expiry_configuration"],
            explanation={"approval_expiry_configuration": "approval expiry must be positive"},
        )
    passed: list[str] = []
    failed: list[str] = []
    explanations: dict = {}
    approvals: list[Approval] = []
    if not basket.orders:
        return Decision(
            status="REJECTED",
            passed_rules=[],
            failed_rules=["empty_basket"],
            explanation={"empty_basket": "basket must contain at least one order"},
        )
    if not kyc_is_valid(snapshot.kyc_valid):
        failed.append("kyc_validity")
    if not authorization_valid(snapshot.authorization_allowed):
        failed.append("authorization")
    if not circuit_breaker_clear(snapshot.circuit_breaker_active):
        failed.append("circuit_breaker")
    risk_status = portfolio_risk_report_status(snapshot.risk_limits, snapshot.risk_report)
    if risk_status == "REVIEW_REQUIRED":
        return Decision(
            status="REVIEW_REQUIRED",
            passed_rules=[],
            failed_rules=["risk_report_missing_or_invalid"],
            explanation={"risk_report_missing_or_invalid": "configured portfolio limits require a valid independent risk report"},
        )
    if risk_status == "BLOCK":
        failed.append("portfolio_risk_limits")
    if snapshot.passive_breach_assets and snapshot.passive_cure_deadline is None:
        return Decision(
            status="REVIEW_REQUIRED",
            passed_rules=[],
            failed_rules=["passive_breach_cure_deadline_missing"],
        )

    limits = active_rules.get("limits", {})
    pre_failures = _limits_failures(snapshot, snapshot.quantities, snapshot.cash, limits)
    working_cash = snapshot.cash  # settled cash only; sell proceeds are unavailable until T+1 settlement.
    working_qty = dict(snapshot.quantities)
    seen_keys: set[str] = set()
    seen_orders: set[str] = set()

    for order in basket.orders:
        mark = snapshot.prices.get(order.asset_id, Decimal(0))
        tolerance = min(snapshot.price_tolerance, Decimal(str(limits.get("price_tolerance", snapshot.price_tolerance))))
        checks = {
            "client_ownership": client_ownership_valid(order.client_id, snapshot.client_id, basket.client_id),
            "asset_eligibility": eligible(order.asset_id, snapshot.eligible_assets, snapshot.restricted_assets),
            "restricted_asset": not_restricted(order.asset_id, snapshot.restricted_assets),
            "client_restriction": not_client_restricted(order.asset_id, snapshot.client_restricted_assets),
            "suitability": suitable(order.asset_id, snapshot.client_risk_band, snapshot.product_risk_bands),
            "quantity_validity": quantity_valid(order.side, order.quantity, working_qty.get(order.asset_id, Decimal(0))),
            "ruleset_quantity_limit": order_quantity_within_limit(
                order.quantity, Decimal(str(limits.get("max_order_quantity", Decimal("Infinity"))))
            ),
            "price_validity": price_valid(order.limit_price, mark),
            "market_data_quality": tradable_data(order.asset_id, snapshot.stale_assets, snapshot.quarantined_assets),
            "market_version": fresh_market_version(order.market_version, snapshot.market_version),
            "portfolio_version": portfolio_version_valid(order.portfolio_version, snapshot.portfolio_version),
            "ruleset_version": order.ruleset_hash == active_hash,
            "order_integrity": order_integrity_valid(order),
            "duplicate_order": duplicate_order_free(order.order_id, order.idempotency_key, seen_orders, seen_keys),
            "authorization": authorization_valid(snapshot.authorization_allowed),
            "kyc_validity": kyc_is_valid(snapshot.kyc_valid),
            "circuit_breaker": circuit_breaker_clear(snapshot.circuit_breaker_active),
            "passive_breach_risk_reduction": passive_breach_order_allowed(
                snapshot.passive_breach_assets, order.side, order.asset_id
            ),
            "price_band": price_within_band(order.limit_price, mark, tolerance),
            "cash_availability": cash_available(
                order.side, working_cash, order.quantity, order.limit_price, order.fee, order.slippage_cap
            ),
        }
        for name, ok in checks.items():
            if ok:
                passed.append(name)
            else:
                failed.append(name)
                explanations.setdefault(name, []).append(order.order_id)
        seen_keys.add(order.idempotency_key)
        seen_orders.add(order.order_id)
        if checks["quantity_validity"]:
            delta = order.quantity if order.side == "BUY" else -order.quantity
            working_qty[order.asset_id] = working_qty.get(order.asset_id, Decimal(0)) + delta
        if checks["cash_availability"] and order.side == "BUY":
            working_cash -= order.quantity * order.limit_price + order.fee + order.slippage_cap

    raw_post_failures = _limits_failures(snapshot, working_qty, working_cash, limits)
    post_failures, passive_classifications = _filter_passive_cure_limits(
        snapshot, basket, pre_failures, raw_post_failures, working_qty
    )
    failed.extend(post_failures)
    post_rule_names = (
        "max_position",
        "min_position",
        "position_limit",
        "max_exposure",
        "min_exposure",
        "concentration",
        "liquidity_floor",
    )
    passed.extend(name for name in post_rule_names if name not in post_failures)
    if failed:
        return Decision(
            status="REJECTED",
            passed_rules=passed,
            failed_rules=sorted(set(failed)),
            explanation={
                "failed_orders": explanations,
                "post_trade_limits": post_failures,
                "passive_breaches": passive_classifications,
            },
            versions={
                "portfolio": str(snapshot.portfolio_version),
                "market": snapshot.market_version or basket.orders[0].market_version,
                "ruleset": active_hash,
            },
            order_hashes=[o.order_hash for o in basket.orders],
            cure_deadline=snapshot.passive_cure_deadline if snapshot.passive_breach_assets else None,
        )
    for order in basket.orders:
        mark = snapshot.prices[order.asset_id]
        tolerance = min(snapshot.price_tolerance, Decimal(str(limits.get("price_tolerance", snapshot.price_tolerance))))
        fields = dict(
            order_hash=order.order_hash,
            client_id=basket.client_id,
            portfolio_version=snapshot.portfolio_version,
            market_version=order.market_version,
            ruleset_hash=active_hash,
            price_floor=mark * (Decimal(1) - tolerance),
            price_ceiling=mark * (Decimal(1) + tolerance),
            expires_at=now + timedelta(seconds=ttl),
        )
        approvals.append(Approval(**fields, signature=sign_approval(fields, secret)))
    return Decision(
        status="APPROVED",
        passed_rules=passed,
        failed_rules=[],
        explanation={
            "post_trade_cash_settled": str(working_cash),
            "passive_breaches": passive_classifications,
        },
        versions={
            "portfolio": str(snapshot.portfolio_version),
            "market": snapshot.market_version or basket.orders[0].market_version,
            "ruleset": active_hash,
        },
        order_hashes=[o.order_hash for o in basket.orders],
        approval=approvals[0],
        approvals=approvals,
        cure_deadline=snapshot.passive_cure_deadline if snapshot.passive_breach_assets else None,
    )
