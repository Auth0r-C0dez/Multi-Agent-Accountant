"""Point-in-time shared MarketSnapshot construction and per-day cache."""
import hashlib
import numpy as np
from app.estimation.covariance import estimate_covariance
from app.estimation.regime import RegimeDetector
from app.estimation.returns import black_litterman_posterior, james_stein_mean
from app.market.quality import quarantine_assets
from app.schemas.contracts import MarketSnapshot

class MarketAnalysisEngine:
    def __init__(self, minimum_regime_dwell=5):
        self.regime_detector=RegimeDetector(minimum_dwell_days=minimum_regime_dwell)
        self._snapshots={}
        self.build_count=0

    def build_snapshot(self, view):
        cached=self._snapshots.get(view.data_version)
        if cached is not None: return cached
        ids=list(view.asset_ids)
        returns_by_asset={asset:view.returns(asset) for asset in ids}
        observations=max((len(x) for x in returns_by_asset.values()),default=0)
        returns=np.column_stack([returns_by_asset[a] for a in ids]) if observations else np.zeros((0,len(ids)))
        if observations>=2:
            covariance=estimate_covariance(returns,method="ledoit_wolf")
            shrunk=james_stein_mean(returns)
            vol=np.sqrt(np.maximum(np.diag(covariance),1e-12))
            market_weights=(1/vol); market_weights/=market_weights.sum()
            # The shrunken market-analysis signals are explicit Black-Litterman views.
            posterior=black_litterman_posterior(covariance,market_weights,shrunk,np.eye(len(ids)))
            quarantined,_=quarantine_assets(returns,ids,threshold=8.0) if observations>=5 else ([],None)
        else:
            covariance=np.eye(len(ids))*1e-8
            posterior=np.zeros(len(ids))
            quarantined=[]
        equities=[i for i,a in enumerate(ids) if view.asset_types.get(a)=="equity"]
        if observations>=3 and equities:
            portfolio_returns=np.mean(returns[:,equities],axis=1)
            rolling=[]
            for end in range(3,len(portfolio_returns)+1):
                window=portfolio_returns[max(0,end-20):end]
                rolling.append(float(np.std(window,ddof=1)))
            current_vol=rolling[-1] if rolling else 0.0
            volatility_percentile=float(np.mean(np.asarray(rolling)<=current_vol)) if rolling else 0.5
            cumulative=np.cumprod(1+portfolio_returns)
            drawdown=float(cumulative[-1]/np.max(cumulative)-1)
            trend=float(np.prod(1+portfolio_returns[-min(20,len(portfolio_returns)):])-1)
        else:
            volatility_percentile=0.5; drawdown=0.0; trend=0.0
        regime=self.regime_detector.update(volatility_percentile,drawdown,trend)
        prefix=hashlib.sha256()
        prefix.update(view.data_version.encode())
        prefix.update(np.asarray(covariance,dtype="<f8").tobytes())
        prefix.update(np.asarray(posterior,dtype="<f8").tobytes())
        prefix.update(regime.encode()); prefix.update("|".join(quarantined).encode())
        snapshot=MarketSnapshot(day=view.day,asset_ids=ids,prices=view.prices,
            returns={a:returns_by_asset[a].tolist() for a in ids},covariance=covariance.tolist(),
            expected_returns={a:float(posterior[i]) for i,a in enumerate(ids)},regime=regime,
            quarantined_assets=quarantined,liquidity=view.liquidity,data_version=prefix.hexdigest())
        self._snapshots[view.data_version]=snapshot
        self.build_count+=1
        return snapshot
