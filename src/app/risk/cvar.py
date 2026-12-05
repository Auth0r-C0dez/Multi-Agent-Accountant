import numpy as np

def historical_cvar(returns, confidence=0.95):
    losses=-np.asarray(returns,dtype=float)
    tail=losses[losses>=np.quantile(losses,confidence)]
    return float(tail.mean())
