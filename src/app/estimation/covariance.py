"""Demeaned EWMA and Ledoit-Wolf covariance estimators (estimation-only floats)."""
import numpy as np
from sklearn.covariance import LedoitWolf

def _returns_matrix(returns):
    x=np.asarray(returns,dtype=float)
    if x.ndim!=2 or x.shape[0]<2 or not np.isfinite(x).all():
        raise ValueError("at least two finite return observations are required")
    return x

def ewma_covariance(returns, lam=0.94):
    x=_returns_matrix(returns)
    if not 0<lam<1: raise ValueError("lambda must be between zero and one")
    weights=np.power(lam,np.arange(len(x)-1,-1,-1,dtype=float))
    weights/=weights.sum()
    mean=weights@x
    centered=x-mean
    cov=(centered*weights[:,None]).T@centered
    return (cov+cov.T)*0.5

def ledoit_wolf_covariance(returns):
    x=_returns_matrix(returns)
    return LedoitWolf(assume_centered=False).fit(x).covariance_

def estimate_covariance(returns, method="ledoit_wolf", lam=0.94):
    if method=="ewma": return ewma_covariance(returns,lam)
    if method=="ledoit_wolf": return ledoit_wolf_covariance(returns)
    raise ValueError(f"unknown covariance method: {method}")
