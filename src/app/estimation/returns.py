"""Expected-return estimators with explicit shrinkage and Black-Litterman views."""
import numpy as np

def james_stein_mean(returns):
    x=np.asarray(returns,dtype=float)
    if x.ndim!=2 or x.shape[0]<2 or not np.isfinite(x).all():
        raise ValueError("at least two finite return observations are required")
    mean=x.mean(axis=0)
    target=float(mean.mean())
    centered=mean-target
    variance=float(np.mean(np.var(x,axis=0,ddof=1))/x.shape[0])
    p=x.shape[1]
    shrink=max(0.0,1.0-((max(p-2,1)*variance)/(float(centered@centered)+1e-18)))
    return target+shrink*centered

def black_litterman_posterior(covariance, market_weights, views=None, view_matrix=None,
                              risk_aversion=2.5, tau=0.05, view_uncertainty=None):
    sigma=np.asarray(covariance,dtype=float)
    weights=np.asarray(market_weights,dtype=float)
    if sigma.ndim!=2 or sigma.shape[0]!=sigma.shape[1] or weights.shape!=(sigma.shape[0],):
        raise ValueError("covariance and market weights dimensions differ")
    if not np.isfinite(sigma).all() or not np.isfinite(weights).all() or weights.sum()<=0:
        raise ValueError("Black-Litterman inputs must be finite with positive weights")
    weights=weights/weights.sum()
    sigma=(sigma+sigma.T)*0.5
    prior=float(risk_aversion)*sigma@weights
    if views is None or len(views)==0: return prior
    q=np.asarray(views,dtype=float)
    p=np.asarray(view_matrix,dtype=float)
    if p.ndim!=2 or p.shape[1]!=len(weights) or q.shape!=(p.shape[0],):
        raise ValueError("view matrix and views dimensions differ")
    omega=np.asarray(view_uncertainty,dtype=float) if view_uncertainty is not None else np.diag(np.diag(p@(tau*sigma)@p.T))
    if omega.shape!=(len(q),len(q)): raise ValueError("view uncertainty dimensions differ")
    prior_cov=tau*sigma
    middle=p@prior_cov@p.T+omega+np.eye(len(q))*1e-12
    adjustment=prior_cov@p.T@np.linalg.solve(middle,q-p@prior)
    return prior+adjustment
