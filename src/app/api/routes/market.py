from fastapi import APIRouter
import numpy as np
from app.market.analysis import MarketAnalysisEngine
from app.market.generator import generate_market_data
from app.market.pit_view import PointInTimeView

router = APIRouter(prefix="/api/market", tags=["market"])


def _latest_market_snapshot(seed: int = 42, days: int = 30):
    path = generate_market_data(seed=seed, days=days)
    view = PointInTimeView(path, day=days)
    snap = MarketAnalysisEngine(minimum_regime_dwell=5).build_snapshot(view)
    return path, snap


@router.get("/snapshot")
def get_market_snapshot(seed: int = 42, day: int = 30):
    _, snap = _latest_market_snapshot(seed=seed, days=max(2, min(day, 504)))
    return {
        "day": snap.day,
        "data_version": snap.data_version,
        "regime": snap.regime,
        "quarantined_assets": snap.quarantined_assets,
        "prices": snap.prices,
        "expected_returns": snap.expected_returns,
        "liquidity": snap.liquidity,
    }


@router.get("/regime")
def get_market_regime(seed: int = 42, day: int = 30):
    path, snap = _latest_market_snapshot(seed=seed, days=max(2, min(day, 504)))
    return {"day": snap.day, "regime": snap.regime, "history": list(path.regimes[-10:])}


@router.get("/correlation")
def get_market_correlation(seed: int = 42, day: int = 30):
    _, snap = _latest_market_snapshot(seed=seed, days=max(2, min(day, 504)))
    cov = np.asarray(snap.covariance, dtype=float)
    std = np.sqrt(np.maximum(np.diag(cov), 1e-12))
    corr = cov / np.outer(std, std)
    corr = np.clip(corr, -1.0, 1.0)
    return {"asset_ids": snap.asset_ids[:10], "matrix": corr[:10, :10].tolist()}


@router.get("/quarantined")
def get_quarantined_assets(seed: int = 42, day: int = 30):
    _, snap = _latest_market_snapshot(seed=seed, days=max(2, min(day, 504)))
    return {"day": snap.day, "quarantined_assets": snap.quarantined_assets}
