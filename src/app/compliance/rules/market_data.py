from datetime import datetime
from decimal import Decimal


def tradable_data(asset_id, stale_assets, quarantined_assets):
    return asset_id not in stale_assets and asset_id not in quarantined_assets


def price_valid(limit_price: Decimal, market_price: Decimal) -> bool:
    return limit_price > 0 and market_price > 0


def price_within_band(limit_price: Decimal, market_price: Decimal, tolerance: Decimal) -> bool:
    if market_price <= 0 or tolerance < 0:
        return False
    lower = market_price * (Decimal(1) - tolerance)
    upper = market_price * (Decimal(1) + tolerance)
    return lower <= limit_price <= upper


def fresh_market_version(order_market_version: str, snapshot_market_version: str | None) -> bool:
    return snapshot_market_version is None or order_market_version == snapshot_market_version


def approval_ttl_valid(ttl_seconds: int) -> bool:
    return int(ttl_seconds) > 0


def approval_not_expired(expires_at: datetime, now: datetime) -> bool:
    return expires_at > now
