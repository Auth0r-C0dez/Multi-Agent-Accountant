"""Robust MAD-based return anomaly detection and quarantine."""
import numpy as np

def mad_z_scores(returns):
    x=np.asarray(returns,dtype=float)
    if x.ndim!=2: raise ValueError("returns must be a two-dimensional array")
    median=np.nanmedian(x,axis=0)
    mad=np.nanmedian(np.abs(x-median),axis=0)
    scale=1.4826*mad
    fallback=np.nanstd(x,axis=0)
    scale=np.where(scale>1e-12,scale,np.maximum(fallback,1e-12))
    return (x-median)/scale

def quarantine_assets(returns, asset_ids, threshold=8.0):
    x=np.asarray(returns,dtype=float)
    if x.ndim!=2 or x.shape[1]!=len(asset_ids): raise ValueError("return columns must match asset ids")
    if threshold<=0: raise ValueError("threshold must be positive")
    scores=mad_z_scores(x)
    worst=np.nanmax(np.abs(scores),axis=0)
    return [str(asset_ids[i]) for i in range(len(asset_ids)) if worst[i]>threshold],worst
