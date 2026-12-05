import numpy as np
from scipy.stats import norm
from app.risk.engine import _filtered_historical_var


def historical_var(returns, confidence=0.95):
    values = np.asarray(returns, dtype=float)
    return max(0.0, float(-np.quantile(values, 1 - confidence)))


def parametric_var(returns, confidence=0.95):
    values = np.asarray(returns, dtype=float)
    if len(values) < 2:
        raise ValueError("parametric VaR requires at least two observations")
    z = float(norm.ppf(confidence))
    sigma = float(np.std(values, ddof=1))
    return max(0.0, z * sigma - float(np.mean(values)))


def filtered_historical_var(returns, confidence=0.95, decay=0.94):
    values = np.asarray(returns, dtype=float)
    if len(values) < 2:
        raise ValueError("filtered historical VaR requires at least two observations")
    return _filtered_historical_var(values, confidence=confidence, decay=decay)


def conservative_var(returns, confidence=0.95):
    return max(
        parametric_var(returns, confidence=confidence),
        historical_var(returns, confidence=confidence),
        filtered_historical_var(returns, confidence=confidence),
    )
