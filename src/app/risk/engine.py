"""Independent portfolio risk measurement; estimators are isolated from optimization."""
from __future__ import annotations
import numpy as np
from scipy.stats import chi2, norm

def bond_rate_return(duration, convexity, yield_change):
    return -float(duration)*float(yield_change)+0.5*float(convexity)*float(yield_change)**2

def _cvar(losses, confidence):
    q=float(np.quantile(losses,confidence)); tail=losses[losses>=q]
    return float(tail.mean()) if len(tail) else q

def var_backtest(realized_returns, var_forecasts, expected_rate=.05):
    r=np.asarray(realized_returns,dtype=float); f=np.asarray(var_forecasts,dtype=float)
    if r.shape!=f.shape or r.ndim!=1 or not len(r) or not np.isfinite(r).all() or not np.isfinite(f).all():
        raise ValueError("returns and VaR forecasts must be equal nonempty finite vectors")
    exceptions=(r < -f).astype(int); n=len(r); x=int(exceptions.sum()); rate=x/n
    eps=1e-12; p0=np.clip(expected_rate,eps,1-eps); phat=np.clip(rate,eps,1-eps)
    lr_pof=max(0.0,-2*(x*np.log(p0)+(n-x)*np.log(1-p0)-x*np.log(phat)-(n-x)*np.log(1-phat)))
    n00=n01=n10=n11=0
    for a,b in zip(exceptions[:-1],exceptions[1:]):
        if a==0 and b==0:n00+=1
        elif a==0 and b==1:n01+=1
        elif a==1 and b==0:n10+=1
        else:n11+=1
    def ll(success,total):
        p=np.clip(success/max(total,1),eps,1-eps)
        return success*np.log(p)+(total-success)*np.log(1-p)
    ll_unrestricted=ll(n01,n00+n01)+ll(n11,n10+n11)
    ll_restricted=ll(n01+n11,n00+n01+n10+n11)
    lr_ind=max(0.0,2.0*(ll_unrestricted-ll_restricted))
    lr_cc=lr_pof+lr_ind
    return {"exceptions":x,"observations":n,"exception_rate":rate,"expected_rate":expected_rate,
            "kupiec_lr":float(lr_pof),"kupiec_p_value":float(chi2.sf(lr_pof,1)),
            "christoffersen_independence_lr":float(lr_ind),"christoffersen_independence_p_value":float(chi2.sf(lr_ind,1)),
            "conditional_coverage_lr":float(lr_cc),"conditional_coverage_p_value":float(chi2.sf(lr_cc,2)),
            "miscalibrated":bool(chi2.sf(lr_pof,1)<.05 or chi2.sf(lr_ind,1)<.05)}

def _filtered_historical_var(port: np.ndarray, confidence: float, decay: float = 0.94) -> float:
    if np.allclose(port, 0.0):
        return 0.0
    init_window = port[:min(20, len(port))]
    var_t = float(np.var(init_window, ddof=1)) if len(init_window) > 1 else float(init_window[0] ** 2)
    var_t = max(var_t, 1e-16)
    vols = np.empty(len(port), dtype=float)
    for idx, ret in enumerate(port):
        vols[idx] = np.sqrt(var_t)
        var_t = max(decay * var_t + (1.0 - decay) * float(ret) ** 2, 1e-16)
    current_vol = np.sqrt(var_t)
    standardized = port / np.maximum(vols, 1e-12)
    filtered = standardized * current_vol
    return max(0.0, float(np.quantile(-filtered, confidence)))

def _portfolio_metrics(weights, returns, confidence, assets, portfolio_value, liquidity_inputs):
    w=np.asarray(weights,dtype=float); x=np.asarray(returns,dtype=float)
    if x.ndim!=2 or x.shape[1]!=len(w) or x.shape[0]<2 or not np.isfinite(x).all():
        raise ValueError("returns must be a finite day-by-asset matrix with at least two rows")
    if np.any(w<0) or not np.isfinite(w).all(): raise ValueError("weights must be finite and nonnegative")
    if w.sum()<=0:
        zeros=[0.0]*len(w)
        return {"weights":w.tolist(),"portfolio_returns":np.zeros(x.shape[0]).tolist(),"volatility":0.0,"parametric_var":0.0,
            "historical_var":0.0,"filtered_historical_var":0.0,"var":0.0,"cvar":0.0,"component_var":zeros,
            "max_drawdown":0.0,"asset_concentration":{assets[i]["id"]:0.0 for i in range(len(w))},
            "max_asset_concentration":0.0,"sector_concentration":{},"max_sector_concentration":0.0,
            "correlation_risk":0.0,"liquidity_cost_fraction":0.0,"liquidity_adjusted_var":0.0,
            "exposure_by_class":{"cash":1.0},"portfolio_value":portfolio_value}
    w=w/w.sum(); port=x@w; losses=-port
    z=float(norm.ppf(confidence)); cov=np.atleast_2d(np.cov(x,rowvar=False)); port_var=float(max(w@cov@w,0)); sigma=float(np.sqrt(port_var))
    mean_port=float(np.mean(port))
    parametric=max(0.0,z*sigma-mean_port)
    historical=max(0.0,float(np.quantile(losses,confidence)))
    fhs=_filtered_historical_var(port, confidence)
    if parametric<=0.0:
        components=np.zeros_like(w)
    elif port_var>0.0:
        components=z*w*(cov@w)/sigma-w*mean_port
    else:
        components=-w*mean_port
    cvar=max(0.0,_cvar(losses,confidence))
    wealth=np.r_[1.0,np.cumprod(1+port)]
    drawdown=float(np.max(1-wealth/np.maximum.accumulate(wealth)))
    if len(w)>1:
        with np.errstate(divide="ignore", invalid="ignore"):
            abs_corr=np.atleast_2d(np.abs(np.nan_to_num(np.corrcoef(x,rowvar=False),nan=0.0)))
        tri=abs_corr[np.triu_indices(len(w),1)]
    else: tri=np.array([0.])
    asset_conc={assets[i]["id"]:float(w[i]) for i in range(len(w))}
    sector_conc={}
    class_exp={}
    for i,a in enumerate(assets):
        sector=a.get("sector",a.get("type","unknown")); sector_conc[sector]=sector_conc.get(sector,0)+float(w[i])
        cls=a.get("asset_class",a.get("type","unknown")); class_exp[cls]=class_exp.get(cls,0)+float(w[i])
    spread=np.asarray(liquidity_inputs.get("spread_bps",np.zeros(len(w))),dtype=float)
    impact=np.asarray(liquidity_inputs.get("impact_bps",np.zeros(len(w))),dtype=float)
    liq_cost=float(np.sum(w*(spread+impact))/10000)
    return {"weights":w.tolist(),"portfolio_returns":port.tolist(),"volatility":sigma,"parametric_var":parametric,
        "historical_var":historical,"filtered_historical_var":fhs,"var":max(parametric,historical,fhs),
        "cvar":cvar,"component_var":components.tolist(),"max_drawdown":drawdown,
        "asset_concentration":asset_conc,"max_asset_concentration":max(asset_conc.values()),
        "sector_concentration":sector_conc,"max_sector_concentration":max(sector_conc.values()),
        "correlation_risk":float(np.mean(tri)),"liquidity_cost_fraction":liq_cost,
        "liquidity_adjusted_var":max(parametric,historical,fhs)+liq_cost,
        "exposure_by_class":class_exp,"portfolio_value":portfolio_value}

def _stress_scenarios(weights, portfolio_value, assets, shocks=None):
    shocks=shocks or {}
    named={"equity_crash":{},"rate_shock":{},"credit_widening":{},"liquidity_shock":{},"correlation_spike":{},"volatility_spike":{}}
    for i,a in enumerate(assets):
        aid=a["id"]; typ=a.get("type",""); w=float(weights[i])
        if typ=="equity":
            named["equity_crash"][aid]=-.40; named["correlation_spike"][aid]=-.28; named["volatility_spike"][aid]=-.15
        elif typ in ("government_bond","corporate_bond"):
            dy=.01
            named["rate_shock"][aid]=bond_rate_return(a.get("duration",0),a.get("convexity",0),dy)
            named["credit_widening"][aid]=bond_rate_return(a.get("duration",0),a.get("convexity",0),.005*float(a.get("credit_spread_beta",1)))
            named["correlation_spike"][aid]=-.08
            named["volatility_spike"][aid]=-.05
        else:
            named["liquidity_shock"][aid]=-.02
            named["correlation_spike"][aid]=-.02
            named["volatility_spike"][aid]=-.01
        named["liquidity_shock"].setdefault(aid,-.01 if typ not in ("cash","money_market") else 0)
        if aid in shocks:
            named.setdefault("custom",{})[aid]=float(shocks[aid])
    results={}
    for name,shock_map in named.items():
        pnl=sum(float(weights[i])*float(shock_map.get(a["id"],0)) for i,a in enumerate(assets))*portfolio_value
        results[name]={"pnl":pnl,"loss":max(0.0,-pnl),"shocks":shock_map}
    return results

def evaluate_portfolio(weights, returns, assets, portfolio_value, limits, *, confidence=.95,
                       liquidity_inputs=None, scenario_shocks=None):
    if len(weights)!=len(assets): raise ValueError("weights and asset metadata dimensions differ")
    metrics=_portfolio_metrics(weights,returns,confidence,assets,float(portfolio_value),liquidity_inputs or {})
    metrics["stress_tests"]=_stress_scenarios(np.asarray(metrics["weights"],dtype=float),float(portfolio_value),assets,scenario_shocks)
    max_loss=float(limits.get("max_loss_fraction",1.0)); stress=max((s["loss"] for s in metrics["stress_tests"].values()),default=0)
    allowed_loss=max_loss*float(portfolio_value)
    metrics["reverse_stress"]={"current_worst_stress_loss":stress,"limit_loss":allowed_loss,
        "scale_to_limit":(allowed_loss/stress if stress else float("inf")),
        "boundary_loss":min(stress,allowed_loss)}
    breached=[]
    checks={"var":metrics["var"]<=limits.get("max_var_fraction",1.0),
        "cvar":metrics["cvar"]<=limits.get("max_cvar_fraction",1.0),
        "max_drawdown":metrics["max_drawdown"]<=limits.get("max_drawdown_fraction",1.0),
        "asset_concentration":metrics["max_asset_concentration"]<=limits.get("max_asset_concentration",1.0),
        "sector_concentration":metrics["max_sector_concentration"]<=limits.get("max_sector_concentration",1.0),
        "liquidity_adjusted_var":metrics["liquidity_adjusted_var"]<=limits.get("max_liquidity_var_fraction",1.0),
        "stress_loss":stress<=allowed_loss}
    for name,ok in checks.items():
        if not ok:
            limit=(allowed_loss if name=="stress_loss" else limits.get({"asset_concentration":"max_asset_concentration","sector_concentration":"max_sector_concentration"}.get(name,"max_"+name+"_fraction"),1.0))
            measured=(stress if name=="stress_loss" else metrics["max_asset_concentration"] if name=="asset_concentration" else metrics["max_sector_concentration"] if name=="sector_concentration" else metrics["var"] if name=="var" else metrics["cvar"] if name=="cvar" else metrics["max_drawdown"] if name=="max_drawdown" else metrics["liquidity_adjusted_var"])
            top_asset=max(metrics["asset_concentration"], key=metrics["asset_concentration"].get, default="")
            top_sector=max(metrics["sector_concentration"], key=metrics["sector_concentration"].get, default="")
            top_comp_idx=int(np.argmax(metrics["component_var"])) if metrics["component_var"] else 0
            top_comp_asset=assets[top_comp_idx]["id"] if assets else ""
            if name=="asset_concentration":
                suggestion=f"reduce weight in {top_asset} below {float(limit):.2%}"
            elif name=="sector_concentration":
                suggestion=f"reduce exposure to sector {top_sector} below {float(limit):.2%}"
            elif name=="liquidity_adjusted_var":
                suggestion="shift allocation toward liquid assets with lower spread and impact"
            elif name=="stress_loss":
                worst_name=max(metrics["stress_tests"], key=lambda k: metrics["stress_tests"][k]["loss"], default="stress")
                suggestion=f"hedge or reduce exposure driving {worst_name} loss"
            else:
                suggestion=f"reduce exposure to top risk contributor {top_comp_asset} or raise cash/bond buffer"
            breached.append({"limit":name,"measured":float(measured),"maximum":float(limit),"suggested_adjustment":suggestion})
    metrics["status"]="BLOCK" if breached else "PASS"; metrics["breached_limits"]=breached
    return metrics
