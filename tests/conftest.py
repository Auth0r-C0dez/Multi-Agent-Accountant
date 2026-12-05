import numpy as np
import pytest
from app.optimization.optimizer import ParameterizedOptimizer

@pytest.fixture
def optimizer_case():
    assets=["EQ_A","EQ_B","BOND","CASH"]; classes=["equity","equity","fixed_income","cash"]
    rng=np.random.default_rng(9); std=np.array([.020,.016,.006,.0001]); covariance=np.diag(std**2)
    scenarios=rng.normal(np.array([.0005,.00035,.00015,0]),std,size=(80,4))
    request={"asset_ids":assets,"asset_classes":classes,"expected_returns":[.0007,.00045,.00015,0],
        "covariance":covariance,"uncertainty_covariance":covariance/80,"initial_weights":[.25]*4,
        "trading_costs":[.0002,.0002,.0001,0],"impact_coefficients":[.0008,.0008,.0003,0],
        "asset_min":[0]*4,"asset_max":[.55]*4,"single_position_cap":.55,
        "class_min":{"equity":0,"fixed_income":0,"cash":0},"class_max":{"equity":.75,"fixed_income":.70,"cash":1},
        "permitted_assets":assets,"restricted_assets":[],"liquid_asset_mask":[1]*4,"liquidity_floor":.5,
        "turnover_cap":.8,"cvar_limit":.20,"scenario_returns":scenarios,"cvar_confidence":.95,
        "lambda_client":1,"regime_multiplier":1,"horizon_multiplier":1,"robustness":.1,
        "market_data_version":"market-v1","holdings_version":"holdings-v1",
        "current_prices":{"EQ_A":10,"EQ_B":20,"BOND":100,"CASH":1},
        "current_shares":{"EQ_A":2500,"EQ_B":1250,"BOND":250,"CASH":25000},
        "portfolio_value":100000,"cash":100000,"fee_bps":{},"slippage_bps":{}}
    return ParameterizedOptimizer(assets,classes,80),request
