import numpy as np

def component_var(weights, covariance, z_score=1.645):
    w=np.asarray(weights,dtype=float); sigma=np.asarray(covariance,dtype=float)
    variance=float(w@sigma@w)
    if variance<=0: return np.zeros_like(w)
    marginal=sigma@w/np.sqrt(variance)
    return z_score*w*marginal
