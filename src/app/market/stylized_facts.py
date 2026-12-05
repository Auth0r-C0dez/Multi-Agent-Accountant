"""Statistics used by generator verification and the CLI report."""
import numpy as np
from scipy.stats import kurtosis

def _autocorrelation(values):
    x=np.asarray(values,dtype=float)
    if len(x)<3 or np.std(x)==0: return 0.0
    return float(np.corrcoef(x[:-1],x[1:])[0,1])

def stylized_facts(path):
    equity_indices=[i for i,a in enumerate(path.assets) if a["type"]=="equity"]
    eq=path.returns[:,equity_indices]
    squared_ac=[_autocorrelation(eq[:,j]**2) for j in range(eq.shape[1])]
    normal=np.array([r=="normal" for r in path.regimes])
    crash=np.array([r in ("crash","volatility_spike","correction") for r in path.regimes])
    corr_normal=float(np.nanmean(np.corrcoef(eq[normal],rowvar=False))) if normal.sum()>3 else float("nan")
    corr_crash=float(np.nanmean(np.corrcoef(eq[crash],rowvar=False))) if crash.sum()>3 else float("nan")
    return {"equity_excess_kurtosis":float(np.nanmean(kurtosis(eq,axis=0,fisher=True,nan_policy="omit"))),
            "squared_return_autocorrelation":float(np.nanmean(squared_ac)),
            "normal_equity_correlation":corr_normal,"stress_equity_correlation":corr_crash,
            "equity_left_1pct":float(np.nanquantile(eq,0.01)),"equity_minimum":float(np.nanmin(eq))}
