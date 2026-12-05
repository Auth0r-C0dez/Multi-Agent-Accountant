from pathlib import Path
import argparse, sys, time
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))

def optimizer_case():
    from app.optimization.optimizer import ParameterizedOptimizer
    assets=[f"A{i}" for i in range(8)]; classes=["equity"]*6+["fixed_income","cash"]
    rng=np.random.default_rng(42); std=np.array([.02]*6+[.006,.0001]); cov=np.diag(std**2)
    request={"asset_ids":assets,"asset_classes":classes,"expected_returns":[.0006]*6+[.0002,0],
        "covariance":cov,"uncertainty_covariance":cov/100,"initial_weights":[.125]*8,
        "trading_costs":[.0002]*7+[0],"impact_coefficients":[.0005]*7+[0],"asset_min":[0]*8,
        "asset_max":[.4]*8,"single_position_cap":.4,"class_max":{"equity":.8,"fixed_income":.5,"cash":1},
        "class_min":{},"permitted_assets":assets,"restricted_assets":[],"liquid_asset_mask":[1]*8,
        "liquidity_floor":.5,"turnover_cap":.8,"cvar_limit":.2,
        "scenario_returns":rng.normal(0,std,size=(100,8)),"cvar_confidence":.95,"robustness":.1,
        "market_data_version":"benchmark-v1","holdings_version":"holdings-v1",
        "current_prices":{a:10 for a in assets},"current_shares":{a:1250 for a in assets},
        "portfolio_value":100000,"cash":100000,"fee_bps":{},"slippage_bps":{}}
    return ParameterizedOptimizer(assets,classes,100),request

if __name__=="__main__":
    parser=argparse.ArgumentParser(); parser.add_argument("--target",choices=["optimizer","scenario"],default="scenario")
    args=parser.parse_args()
    if args.target=="optimizer":
        optimizer,request=optimizer_case()
        started=time.perf_counter(); cold=optimizer.optimize(request); cold_s=time.perf_counter()-started
        started=time.perf_counter(); cached=optimizer.optimize(request); cached_s=time.perf_counter()-started
        print(f"optimizer cold_seconds={cold_s:.6f} cached_seconds={cached_s:.6f} status={cold['status']} cache_hit={cached is cold}")
    else:
        from app.simulation.scenario import run
        started=time.perf_counter(); result=run(); elapsed=time.perf_counter()-started
        print(f"{result}; elapsed_seconds={elapsed:.3f}")
