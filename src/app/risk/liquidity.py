def liquidity_adjusted_var(var_value, spread_bps, impact_bps, position_value):
    if min(var_value,spread_bps,impact_bps,position_value)<0: raise ValueError("inputs must be nonnegative")
    cost=position_value*(spread_bps+impact_bps)/10000
    return var_value+cost
