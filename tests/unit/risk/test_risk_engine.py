import numpy as np
from app.agents.risk_agent import RiskAgent
from app.risk.backtest import christoffersen_test, kupiec_test
from app.risk.engine import _stress_scenarios, bond_rate_return, evaluate_portfolio, var_backtest
from app.risk.var import conservative_var, filtered_historical_var, historical_var, parametric_var
from app.schemas.contracts import AgentInput


def test_known_answer_historical_var_uses_loss_quantile():
    returns = np.array([[.01], [-.02], [.03], [-.04], [.02], [-.01], [-.03], [.04], [-.05], [.015]])
    assets = [{"id": "A", "type": "equity", "sector": "tech"}]
    report = evaluate_portfolio([1], returns, assets, 1000, {"max_var_fraction": 1})
    assert report["historical_var"] == max(0, float(np.quantile(-returns[:, 0], .95)))
    assert report["var"] == max(report["parametric_var"], report["historical_var"], report["filtered_historical_var"])
    assert np.isclose(conservative_var(returns[:, 0], 0.95), report["var"])
    assert np.isclose(parametric_var(returns[:, 0], 0.95), report["parametric_var"])
    assert np.isclose(historical_var(returns[:, 0], 0.95), report["historical_var"])
    assert np.isclose(filtered_historical_var(returns[:, 0], 0.95), report["filtered_historical_var"])


def test_filtered_historical_var_scales_with_recent_volatility_cluster():
    calm = np.tile([0.002, -0.002], 40)
    recent_storm = np.array([0.04, -0.05, 0.045, -0.06, 0.05, -0.055])
    series = np.r_[calm, recent_storm]
    fhs = filtered_historical_var(series, 0.95)
    hist = historical_var(series, 0.95)
    assert fhs > hist


def test_euler_components_sum_to_parametric_var():
    rng = np.random.default_rng(7)
    returns = rng.multivariate_normal([0, 0], [[.04, .01], [.01, .01]], size=10000)
    report = evaluate_portfolio([.6, .4], returns, [{"id": "A", "type": "equity"}, {"id": "B", "type": "equity"}], 1000, {})
    assert np.isclose(sum(report["component_var"]), report["parametric_var"], rtol=1e-8)


def test_bond_rate_shock_matches_duration_convexity_hand_calculation():
    assert bond_rate_return(5, 30, .01) == -.05 + .0015
    stress = _stress_scenarios(np.array([.5]), 1000, [{"id": "B", "type": "government_bond", "duration": 5, "convexity": 30}])
    assert stress["rate_shock"]["pnl"] == 1000 * .5 * (-.05 + .0015)


def test_reverse_stress_returns_loss_limit_boundary():
    assets = [{"id": "EQ", "type": "equity"}]
    report = evaluate_portfolio([1], np.zeros((20, 1)), assets, 1000, {"max_loss_fraction": .1})
    reverse = report["reverse_stress"]
    assert reverse["current_worst_stress_loss"] > reverse["limit_loss"]
    assert np.isclose(reverse["current_worst_stress_loss"] * reverse["scale_to_limit"], 100)
    assert reverse["boundary_loss"] == 100


def test_backtest_flags_severely_miscalibrated_var():
    result = var_backtest(np.full(100, -.2), np.full(100, .05))
    assert result["miscalibrated"] and result["kupiec_p_value"] < .05
    kupiec = kupiec_test(20, 100, 0.05)
    assert kupiec["miscalibrated"]


def test_christoffersen_independence_flags_clustered_exceptions():
    # Exact 5% exception rate (10 out of 200) so Kupiec passes, but all 10 exceptions are clustered together.
    seq = [0] * 190 + [1] * 10
    result = christoffersen_test(seq, expected_rate=0.05)
    assert result["kupiec_p_value"] > 0.05
    assert result["christoffersen_independence_lr"] > 10.0
    assert result["christoffersen_independence_p_value"] < 0.01
    assert result["miscalibrated"]


def test_risk_report_contains_diagnostics_and_named_stresses():
    returns = np.random.default_rng(3).normal(0, .01, size=(200, 2))
    assets = [{"id": "EQ", "type": "equity", "sector": "tech"}, {"id": "BOND", "type": "government_bond", "sector": "rates"}]
    report = evaluate_portfolio([.6, .4], returns, assets, 10000, {}, liquidity_inputs={"spread_bps": [4, 2], "impact_bps": [5, 1]})
    assert report["volatility"] > 0 and report["liquidity_adjusted_var"] >= report["var"]
    assert 0.0 <= report["correlation_risk"] <= 1.0
    assert report["exposure_by_class"] == {"equity": .6, "government_bond": .4}
    assert set(report["stress_tests"]) == {
        "equity_crash", "rate_shock", "credit_widening", "liquidity_shock", "correlation_spike", "volatility_spike"
    }

    # Highly correlated assets yield a much higher correlation_risk diagnostic than orthogonal assets.
    base = np.linspace(-0.03, 0.03, 60)
    corr_returns = np.column_stack([base, base * 1.1])
    ortho_returns = np.column_stack([np.sin(np.arange(60)), np.cos(np.arange(60))])
    corr_report = evaluate_portfolio([0.5, 0.5], corr_returns, assets, 10000, {})
    ortho_report = evaluate_portfolio([0.5, 0.5], ortho_returns, assets, 10000, {})
    assert corr_report["correlation_risk"] > 0.99 and ortho_report["correlation_risk"] < 0.1


def test_risk_agent_evaluates_current_and_post_trade_pass_and_block():
    returns = np.random.default_rng(11).normal(0, .01, size=(120, 2))
    assets = [{"id": "EQ", "type": "equity", "sector": "tech"}, {"id": "BOND", "type": "government_bond", "sector": "rates"}]
    pass_out = RiskAgent().run(AgentInput(
        client_id="c1", simulation_id="s1", day=1, snapshot_version="v1",
        payload={
            "current_weights": [0.5, 0.5], "weights": [0.5, 0.5], "returns": returns,
            "asset_metadata": assets, "portfolio_value": 10000,
            "limits": {"max_var_fraction": 0.5, "max_cvar_fraction": 0.5, "max_asset_concentration": 0.8},
        },
    )).payload
    assert pass_out["status"] == "PASS" and pass_out["breached_limits"] == []

    block_out = RiskAgent().run(AgentInput(
        client_id="c1", simulation_id="s1", day=1, snapshot_version="v1",
        payload={
            "current_weights": [0.5, 0.5], "weights": [0.95, 0.05], "returns": returns,
            "asset_metadata": assets, "portfolio_value": 10000,
            "limits": {"max_asset_concentration": 0.70},
        },
    )).payload
    assert block_out["status"] == "BLOCK"
    breach = block_out["breached_limits"][0]
    assert breach["limit"] == "asset_concentration"
    assert np.isclose(breach["measured"], 0.95) and np.isclose(breach["maximum"], 0.70)
    assert "EQ" in breach["suggested_adjustment"]
