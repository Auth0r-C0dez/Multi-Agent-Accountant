"""Total-return approximation for coupon bonds from yield changes."""

def bond_total_return(duration, convexity, yield_change, coupon_rate, price=100.0,
                     par=100.0, periods_per_year=252):
    if duration<0 or convexity<0 or price<=0 or periods_per_year<=0:
        raise ValueError("invalid bond pricing inputs")
    pull_to_par=(par-price)/(max(duration,0.25)*periods_per_year*price)
    coupon_accrual=coupon_rate/periods_per_year
    return -duration*yield_change+0.5*convexity*yield_change**2+coupon_accrual+pull_to_par

def next_bond_price(price, duration, convexity, yield_change, coupon_rate, periods_per_year=252):
    return max(0.01,price*(1+bond_total_return(duration,convexity,yield_change,coupon_rate,price,
        periods_per_year=periods_per_year)))
