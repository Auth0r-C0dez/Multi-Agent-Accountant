"""Regime-dependent equity, yield, and credit spread factor parameters."""
from dataclasses import dataclass
import numpy as np

@dataclass(frozen=True)
class FactorRegime:
    mean: tuple[float,float,float]
    volatility: tuple[float,float,float]
    correlation: tuple[tuple[float,float,float],...]
    liquidity_multiplier: float

_BASE_CORR=((1.0,-0.20,-0.35),(-0.20,1.0,0.15),(-0.35,0.15,1.0))
_STRESS_CORR=((1.0,-0.55,-0.82),(-0.55,1.0,0.35),(-0.82,0.35,1.0))
REGIME_PARAMETERS={
    "normal":FactorRegime((0.00030,0.00000,0.00001),(0.010,0.00045,0.0010),_BASE_CORR,1.0),
    "bull":FactorRegime((0.00075,-0.00001,0.00000),(0.009,0.00042,0.0009),_BASE_CORR,0.9),
    "bear":FactorRegime((-0.00055,-0.00001,0.00012),(0.015,0.00062,0.0018),_STRESS_CORR,1.4),
    "high_vol":FactorRegime((0.00000,0.00000,0.00004),(0.022,0.00085,0.0023),_STRESS_CORR,2.0),
    "correction":FactorRegime((-0.0012,0.00003,0.00016),(0.024,0.00080,0.0028),_STRESS_CORR,2.2),
    "crash":FactorRegime((-0.0040,-0.00010,0.00035),(0.045,0.00125,0.0045),_STRESS_CORR,4.0),
    "volatility_spike":FactorRegime((-0.0004,0.00002,0.00014),(0.035,0.00110,0.0032),_STRESS_CORR,3.2),
    "liquidity_deterioration":FactorRegime((-0.0003,0.00001,0.00018),(0.020,0.00080,0.0030),_STRESS_CORR,5.0),
}

def factor_covariance(regime: str) -> np.ndarray:
    p=REGIME_PARAMETERS[regime]
    vol=np.asarray(p.volatility)
    corr=np.asarray(p.correlation)
    return np.diag(vol)@corr@np.diag(vol)
