"""Decision signals that accept only the prefix-limited point-in-time view."""
import numpy as np

def point_in_time_momentum(view, lookback=20, selection_count=5):
    if lookback<1 or selection_count<1: raise ValueError("lookback and selection count must be positive")
    assets=[a for a in view.asset_ids if a.startswith("EQ")]
    start=max(0,view.day-lookback)
    scores=[]
    for asset in assets:
        history=view.history(asset,start=start,end=view.day)
        scores.append((asset,float(history[-1]/history[0]-1)))
    return tuple(asset for asset,_ in sorted(scores,key=lambda pair:(-pair[1],pair[0]))[:selection_count])
