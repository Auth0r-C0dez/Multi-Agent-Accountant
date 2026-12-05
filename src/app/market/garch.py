"""Simulation-only GARCH(1,1) conditional factor variance."""
from dataclasses import dataclass
import numpy as np

@dataclass(frozen=True)
class GarchParameters:
    omega: float=0.000002
    alpha: float=0.08
    beta: float=0.90
    def __post_init__(self):
        if self.omega<=0 or self.alpha<0 or self.beta<0 or self.alpha+self.beta>=1:
            raise ValueError("GARCH parameters must be positive and covariance-stationary")

def simulate_garch_innovations(rng, days, base_volatility, parameters=GarchParameters()):
    """Return unit-variance clustered innovations and their conditional volatilities."""
    if days<1: raise ValueError("days must be positive")
    z=rng.standard_normal(days)
    variance=np.empty(days,dtype=float)
    long_run=parameters.omega/(1-parameters.alpha-parameters.beta)
    previous_variance=long_run
    previous_shock=0.0
    for i in range(days):
        previous_variance=parameters.omega+parameters.alpha*previous_shock**2+parameters.beta*previous_variance
        variance[i]=previous_variance
        previous_shock=z[i]*np.sqrt(previous_variance)
    sigma=np.sqrt(variance/long_run)*base_volatility
    return z*sigma,sigma
