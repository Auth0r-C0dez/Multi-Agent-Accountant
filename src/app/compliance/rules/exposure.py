from decimal import Decimal


def post_trade_exposures(quantities, prices, cash, asset_classes, sectors):
    values = {asset: qty * prices.get(asset, Decimal(0)) for asset, qty in quantities.items()}
    total = Decimal(cash) + sum(values.values(), Decimal(0))
    by_class = {}
    by_sector = {}
    for asset, value in values.items():
        cls = asset_classes.get(asset, "unknown")
        sector = sectors.get(asset, "unknown")
        by_class[cls] = by_class.get(cls, Decimal(0)) + value
        by_sector[sector] = by_sector.get(sector, Decimal(0)) + value
    if total > 0:
        by_class = {k: v / total for k, v in by_class.items()}
        by_sector = {k: v / total for k, v in by_sector.items()}
    return values, total, by_class, by_sector


def cash_available(
    side: str,
    settled_cash: Decimal,
    quantity: Decimal,
    limit_price: Decimal,
    fee: Decimal,
    slippage_cap: Decimal,
) -> bool:
    if side != "BUY":
        return True
    worst_case = quantity * limit_price + fee + slippage_cap
    return settled_cash >= worst_case


def liquidity_floor_satisfied(
    values: dict[str, Decimal],
    total: Decimal,
    settled_cash: Decimal,
    liquid_assets: set[str],
    required_floor: Decimal,
) -> bool:
    if required_floor <= 0 or total <= 0:
        return True
    liquid_holdings = sum((val for asset, val in values.items() if asset in liquid_assets), Decimal(0))
    liquid_ratio = (settled_cash + liquid_holdings) / total
    return liquid_ratio >= required_floor


def check_position_and_exposure_limits(
    values: dict[str, Decimal],
    total: Decimal,
    by_class: dict[str, Decimal],
    by_sector: dict[str, Decimal],
    quantities: dict[str, Decimal],
    max_position_value: Decimal,
    min_position_value: Decimal,
    max_position_qty: dict[str, Decimal],
    exposure_limits: dict[str, dict[str, dict[str, Decimal]]],
    hard_limits: dict,
    settled_cash: Decimal,
    liquid_assets: set[str],
    snapshot_liquidity_floor: Decimal,
    snapshot_max_concentration: Decimal,
) -> list[str]:
    failures: list[str] = []
    max_pos = min(max_position_value, Decimal(str(hard_limits.get("max_position_value", max_position_value))))
    for asset, value in values.items():
        if value > max_pos:
            failures.append("max_position")
        if Decimal(0) < value < min_position_value:
            failures.append("min_position")
        max_qty = max_position_qty.get(asset)
        if max_qty is not None and quantities.get(asset, Decimal(0)) > max_qty:
            failures.append("position_limit")
    global_cap = min(
        snapshot_max_concentration,
        Decimal(str(hard_limits.get("max_concentration", snapshot_max_concentration))),
    )
    for group_name, exposures in (("asset_class", by_class), ("sector", by_sector)):
        configured = exposure_limits.get(group_name, {})
        for key, limits in configured.items():
            value = exposures.get(key, Decimal(0))
            configured_max = limits.get("max", Decimal(1))
            ruleset_max = hard_limits.get(f"max_{group_name}_{key}_exposure", Decimal(1))
            if value > min(Decimal(str(configured_max)), Decimal(str(ruleset_max)), global_cap):
                failures.append("max_exposure")
            if "min" in limits and value < limits["min"]:
                failures.append("min_exposure")
    if total > 0 and global_cap < 1:
        max_asset = max(values.values(), default=Decimal(0)) / total
        max_sector = max(by_sector.values(), default=Decimal(0))
        if max_asset > global_cap or max_sector > global_cap:
            failures.append("concentration")
            failures.append("max_exposure")
    required_floor = max(
        snapshot_liquidity_floor,
        Decimal(str(hard_limits.get("liquidity_floor", snapshot_liquidity_floor))),
    )
    if not liquidity_floor_satisfied(values, total, settled_cash, liquid_assets, required_floor):
        failures.append("liquidity_floor")
    return failures
