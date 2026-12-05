def apply_shock(weights, shocks):
    if set(weights) != set(shocks): raise ValueError("shock universe mismatch")
    return sum(weights[a]*shocks[a] for a in weights)
