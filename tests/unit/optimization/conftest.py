import numpy as np
import pytest
from app.optimization.optimizer import ParameterizedOptimizer

@pytest.fixture
def optimizer_case():
    assets=["EQ_A","EQ_B","BOND","CASH"]
    classes=["equity","equity","fixed_income","cash"]
    rng=np.random.default_rng(9)
    std=np.array([0.020,0.016,0.006,0.0001])
    covariance=np.diag(std**2)
    scenarios=rng.normal(np.array([0.0005,0.00035,0.00015,0.0]),std,size=(80,4))
    request={"asset_ids":assets,"asset_classes":classes,"expected_returns":[0.0007,0.00045,0.00015,0.0],
        "covariance":covariance,"uncertainty_covariance":covariance/80,
        "initial_weights":[0.25]*4,"trading_costs":[0.0002,0.0002,0.0001,0.0],
        "impact_coefficients":[0.0008,0.0008,0.0003,0.0],"asset_min":[0.0]*4,"asset_max":[0.55,0.55,0.55,0.55],
        "single_position_cap":0.55,"class_min":{"equity":0.0,"fixed_income":0.0,"cash":0.0},
        "class_max":{"equity":0.75,"fixed_income":0.70,"cash":1.0},"permitted_assets":assets,"restricted_assets":[],
        "liquid_asset_mask":[1.0,1.0,1.0,1.0],"liquidity_floor":0.5,"turnover_cap":0.8,
        "cvar_limit":0.20,"scenario_returns":scenarios,"cvar_confidence":0.95,
        "lambda_client":1.0,"regime_multiplier":1.0,"horizon_multiplier":1.0,"robustness":0.1,
        "market_data_version":"market-v1","holdings_version":"holdings-v1",
        "current_prices":{"EQ_A":10,"EQ_B":20,"BOND":100,"CASH":1},
        "current_shares":{"EQ_A":2500,"EQ_B":1250,"BOND":250,"CASH":25000},
        "portfolio_value":100000,"cash":100000,"fee_bps":{},"slippage_bps":{}}
    optimizer=ParameterizedOptimizer(assets,classes,scenario_count=80)
    return optimizer,request
