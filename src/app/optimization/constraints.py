def validate_long_only(weights, tolerance=1e-9):
    return all(w >= -tolerance for w in weights) and abs(sum(weights)-1) <= tolerance
