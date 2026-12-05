from datetime import date
from app.agents.profiling.generator import generate_client_profiles
from app.agents.profiling.profiler import assess_profile
from app.optimization.optimizer import client_risk_multipliers

def test_more_tolerant_profile_targets_more_equity_and_shorter_horizon_less():
    base=generate_client_profiles(seed=42,count=50,as_of=date(2026,12,5))[10]
    base.update(age=42,capital=100000,objective="balanced",risk_tolerance=2,horizon_years=18,
                liquidity_needs=5000,max_loss=.25,income_stability=.9)
    conservative=assess_profile(base,date(2026,12,5)).policy
    bolder_data={**base,"risk_tolerance":7}
    bolder=assess_profile(bolder_data,date(2026,12,5)).policy
    short=assess_profile({**bolder_data,"horizon_years":3},date(2026,12,5)).policy
    assert bolder.target_allocation["equity"]>conservative.target_allocation["equity"]
    assert short.target_allocation["equity"]<bolder.target_allocation["equity"]
    conservative_lam,_=client_risk_multipliers(2,18)
    aggressive_lam,_=client_risk_multipliers(7,18)
    _,short_horizon=client_risk_multipliers(7,3)
    assert conservative_lam>aggressive_lam and short_horizon>client_risk_multipliers(7,18)[1]
