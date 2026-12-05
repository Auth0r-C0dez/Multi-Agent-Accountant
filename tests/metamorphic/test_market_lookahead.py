from dataclasses import replace
import numpy as np
from app.market.generator import generate_market_data
from app.market.pit_view import PointInTimeView
from app.market.signals import point_in_time_momentum

def test_scrambling_every_price_after_t_does_not_change_decision_at_t():
    path=generate_market_data(seed=7,days=80)
    t=40
    scrambled=path.prices.copy()
    rng=np.random.default_rng(101)
    scrambled[t+1:]=np.exp(rng.uniform(-4,4,size=scrambled[t+1:].shape))*path.prices[t]
    altered=replace(path,prices=scrambled)
    original_decision=point_in_time_momentum(PointInTimeView(path,t),lookback=20,selection_count=5)
    altered_decision=point_in_time_momentum(PointInTimeView(altered,t),lookback=20,selection_count=5)
    assert altered_decision==original_decision
