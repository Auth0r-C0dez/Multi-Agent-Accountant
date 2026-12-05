from decimal import Decimal
from app.compliance.order_hash import order_hash


def client_ownership_valid(order_client_id: str, snapshot_client_id: str, basket_client_id: str) -> bool:
    return order_client_id == snapshot_client_id == basket_client_id


def quantity_valid(side: str, quantity: Decimal, held_quantity: Decimal) -> bool:
    return quantity > 0 and (side != "SELL" or held_quantity >= quantity)


def order_quantity_within_limit(quantity: Decimal, max_order_quantity: Decimal) -> bool:
    return quantity <= max_order_quantity


def portfolio_version_valid(order_version: int, snapshot_version: int) -> bool:
    return order_version == snapshot_version


def duplicate_order_free(order_id: str, idempotency_key: str, seen_orders: set[str], seen_keys: set[str]) -> bool:
    return idempotency_key not in seen_keys and order_id not in seen_orders


def order_integrity_valid(order) -> bool:
    return order.order_hash == order_hash(order)


def authorization_valid(authorization_allowed: bool) -> bool:
    return bool(authorization_allowed)


def kyc_is_valid(kyc_valid: bool) -> bool:
    return bool(kyc_valid)


def circuit_breaker_clear(circuit_breaker_active: bool) -> bool:
    return not bool(circuit_breaker_active)


def passive_breach_order_allowed(passive_breach_assets: set[str], side: str, asset_id: str) -> bool:
    return not passive_breach_assets or (side == "SELL" and asset_id in passive_breach_assets)


def portfolio_risk_report_status(risk_limits: dict, risk_report: dict) -> str:
    if not risk_limits:
        return "PASS"
    status = (risk_report or {}).get("status")
    if status not in ("PASS", "BLOCK"):
        return "REVIEW_REQUIRED"
    return status
