import numpy as np
from app.estimation.returns import james_stein_mean

def long_only_weights(prices):
    matrix=np.asarray(prices,dtype=float)
    if matrix.ndim!=2 or matrix.shape[0]<1: raise ValueError("prices must be a nonempty day by asset matrix")
    returns=np.diff(matrix,axis=0)/matrix[:-1,:] if len(matrix)>1 else np.empty((0,matrix.shape[1]))
    # The legacy vertical slice can call this after its first observed return.
    # A one-row sample is insufficient for shrinkage, so hold equal weights.
    score=np.maximum(james_stein_mean(returns), 0) if len(returns)>=2 else np.ones(matrix.shape[1])
    if score.sum() == 0: score=np.ones_like(score)
    return score/score.sum()
