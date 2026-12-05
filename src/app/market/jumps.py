"""Merton compound-Poisson jump component for equity factor shocks."""
import numpy as np

def merton_jump(rng, days, intensity=0.015, mean=-0.055, volatility=0.035):
    if intensity<0 or volatility<0: raise ValueError("jump intensity and volatility must be nonnegative")
    counts=rng.poisson(intensity,size=days)
    values=np.zeros(days,dtype=float)
    for day,count in enumerate(counts):
        if count:
            values[day]=rng.normal(mean,volatility,size=count).sum()
    return values
