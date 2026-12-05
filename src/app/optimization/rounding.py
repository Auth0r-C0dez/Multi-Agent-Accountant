from decimal import Decimal, ROUND_FLOOR

def integer_shares(target_value, price):
    if price <= 0: raise ValueError("price must be positive")
    return int((Decimal(target_value)/Decimal(price)).to_integral_value(rounding=ROUND_FLOOR))
