import inspect
import numpy as np
from app.agents.risk_agent import RiskAgent
from app.schemas.contracts import AgentInput
from app.optimization.optimizer import ParameterizedOptimizer

def test_risk_blocks_over_limit_portfolio_proposed_by_optimizer():
    assets=["EQ1","EQ2"]; classes=["equity","equity"]; scenarios=np.tile([[-.1,.02],[.01,-.02]],(20,1))
    optimizer=ParameterizedOptimizer(assets,classes,40)
    request={"asset_ids":assets,"asset_classes":classes,"expected_returns":[.04,0],
        "covariance":np.diag([.04,.0001]),"uncertainty_covariance":np.diag([.001,.00001]),
        "initial_weights":[.5,.5],"trading_costs":[0,0],"impact_coefficients":[0,0],"asset_min":[0,0],
        "asset_max":[1,1],"class_min":{},"class_max":{"equity":1},"permitted_assets":assets,
        "restricted_assets":[],"liquid_asset_mask":[1,1],"liquidity_floor":0,"turnover_cap":1,
        "cvar_limit":1,"scenario_returns":scenarios,"robustness":0,"market_data_version":"m",
        "holdings_version":"h","current_prices":{"EQ1":10,"EQ2":10},"current_shares":{"EQ1":50,"EQ2":50},
        "portfolio_value":1000,"cash":1000}
    proposal=optimizer.optimize(request)
    assert proposal["status"]=="OPTIMAL"
    risk_data=AgentInput(client_id="c",simulation_id="s",day=1,snapshot_version="v",payload={
        "weights":[proposal["target_weights"][a] for a in assets],"current_weights":[.5,.5],
        "returns":scenarios,"asset_metadata":[{"id":"EQ1","type":"equity"},{"id":"EQ2","type":"equity"}],
        "portfolio_value":1000,"limits":{"max_var_fraction":.001,"max_cvar_fraction":.001,
        "max_drawdown_fraction":1,"max_loss_fraction":1}})
    report=RiskAgent().run(risk_data).payload
    assert report["status"]=="BLOCK"
    assert report["breached_limits"] and report["post_trade"]["breached_limits"]

def test_risk_agent_has_no_optimizer_import_boundary():
    from pathlib import Path
    source=Path(inspect.getsourcefile(RiskAgent)).read_text(encoding="utf-8")
    assert "app.optimization" not in source and "from app.optimization" not in source


def test_entire_risk_package_has_no_optimizer_import_boundary():
    import ast
    from pathlib import Path
    root=Path(__file__).resolve().parents[2]/"src"/"app"
    targets=list((root/"risk").rglob("*.py"))+[root/"agents"/"risk_agent.py"]+list((root/"agents"/"risk_management").rglob("*.py"))
    assert targets
    for path in targets:
        tree=ast.parse(path.read_text(encoding="utf-8"),filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):
                for alias in node.names:
                    assert "optimization" not in alias.name,f"{path} imports {alias.name}"
            elif isinstance(node,ast.ImportFrom):
                mod=node.module or ""
                assert "optimization" not in mod,f"{path} imports from {mod}"
