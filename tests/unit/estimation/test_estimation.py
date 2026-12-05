import numpy as np
from app.estimation.covariance import ewma_covariance, ledoit_wolf_covariance
from app.estimation.returns import black_litterman_posterior, james_stein_mean
from app.estimation.regime import RegimeDetector
from app.market.analysis import MarketAnalysisEngine
from app.market.generator import generate_market_data
from app.market.pit_view import PointInTimeView
from app.market.quality import quarantine_assets

def test_covariance_estimators_are_positive_semidefinite():
    rng=np.random.default_rng(5); returns=rng.standard_t(5,size=(120,12))*0.01
    for covariance in (ewma_covariance(returns),ledoit_wolf_covariance(returns)):
        assert np.linalg.eigvalsh(covariance).min()>=-1e-12

def test_market_snapshot_is_versioned_cached_and_point_in_time():
    path=generate_market_data(seed=42,days=30)
    view=PointInTimeView(path,day=20)
    engine=MarketAnalysisEngine(minimum_regime_dwell=3)
    first=engine.build_snapshot(view); second=engine.build_snapshot(view)
    assert first is second
    assert first.data_version and first.day==20 and len(first.asset_ids)==30
    assert engine.build_count==1
    assert len(first.covariance)==30 and len(first.expected_returns)==30

def test_bad_price_return_is_quarantined_by_mad():
    rng=np.random.default_rng(17); returns=rng.standard_normal((200,3))*0.01
    returns[-1,1]=0.30
    quarantined,_=quarantine_assets(returns,["A","BAD","C"],threshold=8)
    assert quarantined==["BAD"]

def test_regime_requires_persistent_candidate_and_minimum_dwell():
    detector=RegimeDetector(minimum_dwell_days=3)
    assert detector.update(0.5,0.0,0.01)=="bull"
    assert detector.update(0.99,0.0,-0.01)=="bull"
    assert detector.update(0.5,0.0,0.01)=="bull"
    assert detector.update(0.99,0.0,-0.01)=="bull"
    assert detector.update(0.99,0.0,-0.01)=="bull"
    assert detector.update(0.99,0.0,-0.01)=="high_vol"
    assert detector.update(0.5,0.0,0.01)=="high_vol"

def test_shrinkage_and_black_litterman_return_finite_vector():
    rng=np.random.default_rng(21); returns=rng.normal(0.0002,0.01,size=(100,5))
    cov=ledoit_wolf_covariance(returns)
    mean=james_stein_mean(returns)
    posterior=black_litterman_posterior(cov,np.ones(5),mean,np.eye(5))
    assert posterior.shape==(5,) and np.isfinite(posterior).all()


def test_market_snapshot_is_shared_once_per_day_across_fifty_clients():
    from app.agents.simple_agents import MarketAgent
    from app.schemas.contracts import AgentInput
    path=generate_market_data(seed=42,days=30)
    view=PointInTimeView(path,day=20)
    shared_engine=MarketAnalysisEngine(minimum_regime_dwell=3)
    market_agent=MarketAgent(analysis_engine=shared_engine)
    versions=set()
    for idx in range(50):
        out=market_agent.run(AgentInput(
            client_id=f"client-{idx:03d}",
            simulation_id="sim-shared",
            day=20,
            snapshot_version=view.data_version,
            payload={"point_in_time_view":view},
        ))
        assert out.status=="SUCCEEDED"
        versions.add(out.payload["data_version"])
    assert shared_engine.build_count==1
    assert len(versions)==1
