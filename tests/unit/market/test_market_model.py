import numpy as np
from scipy.stats import kurtosis
from app.market.bonds import bond_total_return
from app.market.generator import generate_market_data
from app.market.stylized_facts import stylized_facts

def test_same_seed_has_identical_hash_and_path():
    a=generate_market_data(seed=42,days=504)
    b=generate_market_data(seed=42,days=504)
    assert a.content_hash==b.content_hash
    assert len(a.asset_ids)==30
    np.testing.assert_array_equal(a.prices,b.prices)

def test_stylized_facts_show_fat_tails_clustering_and_stress_correlation():
    path=generate_market_data(seed=42,days=504)
    facts=stylized_facts(path)
    assert facts["equity_excess_kurtosis"]>0
    assert facts["squared_return_autocorrelation"]>0
    assert facts["stress_equity_correlation"]>facts["normal_equity_correlation"]
    assert facts["equity_left_1pct"] < -0.04

def test_crash_override_and_liquidity_deterioration_are_visible():
    crash=generate_market_data(seed=3,days=30,scenario_override="crash")
    assert set(crash.regimes)=={"crash"}
    normal=generate_market_data(seed=3,days=30,scenario_override="normal")
    liquid=generate_market_data(seed=3,days=30,scenario_override="liquidity_deterioration")
    j=normal.asset_ids.index("EQ01")
    assert liquid.spread_bps[-1,j]>normal.spread_bps[-1,j]
    assert liquid.adv[-1,j]<normal.adv[-1,j]
    assert liquid.impact[-1,j]>normal.impact[-1,j]

def test_bond_return_matches_duration_convexity_formula_plus_carry():
    duration,convexity,dy,coupon,price=6.5,50.0,0.001,0.042,98.0
    expected=-duration*dy+0.5*convexity*dy**2+coupon/252+(100-price)/(duration*252*price)
    assert bond_total_return(duration,convexity,dy,coupon,price)==expected
