"""Seeded regime-switching factor/GARCH/jump market path simulator."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import numpy as np
import yaml
from app.market.bonds import bond_total_return
from app.market.factors import REGIME_PARAMETERS
from app.market.jumps import merton_jump

ASSETS=("ALFA","BRAVO","CHARLIE","DELTA","ECHO","FOXTROT") # Step 1 sample API compatibility
UNIVERSE_PATH=Path(__file__).resolve().parents[3]/"configs"/"asset_universe.yaml"
REGIMES=("normal","bull","bear","high_vol","correction","crash","volatility_spike","liquidity_deterioration")

@dataclass(frozen=True)
class MarketPath:
    seed: int
    asset_ids: tuple[str,...]
    assets: tuple[dict,...]
    prices: np.ndarray                 # day 0 is the initial mark; shape (days+1, assets)
    returns: np.ndarray                # return on day 1 is row 0; shape (days, assets)
    regimes: tuple[str,...]            # one regime per return row
    factor_returns: np.ndarray         # equity, rates, credit spread factors
    yields: np.ndarray                 # shape (days+1, assets)
    spread_bps: np.ndarray
    adv: np.ndarray
    impact: np.ndarray

    @property
    def days(self): return self.returns.shape[0]
    @property
    def content_hash(self):
        h=hashlib.sha256()
        h.update(json.dumps(self.asset_ids,separators=(",",":")).encode())
        h.update("|".join(self.regimes).encode())
        for arr in (self.prices,self.returns,self.factor_returns,self.yields,self.spread_bps,self.adv,self.impact):
            h.update(np.asarray(arr,dtype="<f8").tobytes(order="C"))
        return h.hexdigest()

def load_asset_universe(path=UNIVERSE_PATH):
    config=yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    assets=config.get("assets",[])
    ids=[a["id"] for a in assets]
    if len(ids)!=len(set(ids)) or not assets: raise ValueError("asset ids must be nonempty and unique")
    for asset in assets:
        if asset.get("product_risk_band",0)<1: raise ValueError(f"missing product risk band: {asset['id']}")
        liq=(asset.get("adv",0),asset.get("spread_bps",-1),asset.get("impact",-1),asset.get("fee_bps",-1))
        if liq[0]<=0 or min(liq[1:])<0: raise ValueError(f"invalid trading costs/liquidity: {asset['id']}")
    for asset in assets:
        if asset["type"]=="etf":
            if abs(sum(asset["basket"].values())-1.0)>1e-8: raise ValueError(f"ETF basket weights must sum to one: {asset['id']}")
            if any(a not in ids for a in asset["basket"]): raise ValueError(f"ETF has unknown constituent: {asset['id']}")
    return config

def _regime_path(rng, days, config, scenario_override):
    names=config["regimes"]["names"]
    transitions=config["regimes"]["transition"]
    if any(name not in REGIME_PARAMETERS for name in names): raise ValueError("unknown regime in config")
    if isinstance(scenario_override,str):
        if scenario_override not in names: raise ValueError(f"unknown scenario override: {scenario_override}")
        return [scenario_override]*days
    if scenario_override is not None:
        states=list(scenario_override)
        if len(states)!=days or any(state not in names for state in states):
            raise ValueError("regime override sequence must contain one valid state per day")
        return states
    current="normal"; result=[]
    for _ in range(days):
        probs=np.array([transitions[current][name] for name in names],dtype=float)
        probs/=probs.sum()
        current=str(rng.choice(names,p=probs))
        result.append(current)
    return result

def generate_market_data(seed=7, days=504, scenario_override=None, assets=None):
    if days<2: raise ValueError("at least two trading days are required")
    config=load_asset_universe()
    universe=tuple(dict(a) for a in (assets if assets is not None else config["assets"]))
    ids=tuple(a["id"] for a in universe)
    rng=np.random.default_rng(seed)
    regimes=_regime_path(rng,days,config,scenario_override)
    n=len(universe); index={asset:i for i,asset in enumerate(ids)}
    prices=np.full((days+1,n),100.0,dtype=float)
    returns=np.zeros((days,n),dtype=float)
    factor_returns=np.zeros((days,3),dtype=float)
    yields=np.full((days+1,n),np.nan,dtype=float)
    spread_bps=np.zeros((days+1,n),dtype=float)
    adv=np.zeros((days+1,n),dtype=float)
    impact=np.zeros((days+1,n),dtype=float)
    for j,a in enumerate(universe):
        if a["type"] in ("government_bond","corporate_bond"):
            yields[0,j]=float(a["yield"])
        for out,field in ((spread_bps,"spread_bps"),(adv,"adv"),(impact,"impact")):
            out[:,j]=float(a[field])
    # GARCH(1,1) evolves standardized factor volatility; Student-t shocks are scaled to unit variance.
    conditional_var=np.ones(3,dtype=float)
    previous_shock=np.zeros(3,dtype=float)
    omega,alpha,beta=0.02,0.08,0.90
    df=5.0
    student_scale=np.sqrt((df-2)/df)
    equity_jumps=merton_jump(rng,days,intensity=0.018,mean=-0.060,volatility=0.040)
    short_rate=0.04
    for t,regime in enumerate(regimes):
        spec=REGIME_PARAMETERS[regime]
        corr=np.asarray(spec.correlation,dtype=float)
        chol=np.linalg.cholesky(corr)
        independent=rng.standard_t(df,size=3)*student_scale
        correlated=chol@independent
        conditional_var=omega+alpha*previous_shock**2+beta*conditional_var
        factor=np.asarray(spec.mean)+np.asarray(spec.volatility)*np.sqrt(conditional_var)*correlated
        factor[0]+=equity_jumps[t]
        factor_returns[t]=factor
        previous_shock=correlated
        day_returns=np.zeros(n,dtype=float)
        for j,a in enumerate(universe):
            kind=a["type"]
            if kind=="equity":
                idio_vol=0.0045*(0.72 if regime in ("crash","high_vol","correction","volatility_spike") else 1.0)
                idio=float(rng.standard_t(df)*student_scale*idio_vol)
                day_returns[j]=float(a.get("equity_beta",1))*factor[0]+float(a.get("rate_beta",0))*factor[1]+float(a.get("spread_beta",0))*factor[2]+idio
            elif kind in ("government_bond","corporate_bond"):
                spread_beta=float(a.get("credit_spread_beta",0)) if kind=="corporate_bond" else 0.0
                yield_change=factor[1]+spread_beta*factor[2]
                previous_yield=yields[t,j]
                yields[t+1,j]=max(0.0001,previous_yield+yield_change)
                day_returns[j]=bond_total_return(float(a["duration"]),float(a["convexity"]),yield_change,
                    float(a["coupon"]),price=prices[t,j])
            elif kind=="money_market":
                short_rate=float(np.clip(short_rate+factor[1],0.005,0.12))
                yields[t+1,j]=short_rate
                day_returns[j]=short_rate/252.0
            elif kind=="cash":
                day_returns[j]=0.0
            elif kind=="etf":
                basket=a["basket"]
                basket_return=sum(float(weight)*day_returns[index[constituent]] for constituent,weight in basket.items())
                tracking_vol=0.00025*spec.liquidity_multiplier
                day_returns[j]=basket_return+float(rng.standard_t(df)*student_scale*tracking_vol)
            else:
                raise ValueError(f"unsupported asset type {kind!r}: {a['id']}")
        day_returns=np.clip(day_returns,-0.95,1.50)
        returns[t]=day_returns
        prices[t+1]=np.maximum(0.01,prices[t]*(1+day_returns))
        liquidity_multiplier=spec.liquidity_multiplier
        spread_bps[t+1]=np.array([float(a["spread_bps"])*liquidity_multiplier for a in universe])
        adv[t+1]=np.array([float(a["adv"])/np.sqrt(liquidity_multiplier) for a in universe])
        impact[t+1]=np.array([float(a["impact"])*liquidity_multiplier for a in universe])
    for arr in (prices,returns,factor_returns,yields,spread_bps,adv,impact): arr.setflags(write=False)
    return MarketPath(int(seed),ids,universe,prices,returns,tuple(regimes),factor_returns,yields,spread_bps,adv,impact)

def seeded_prices(seed=7, days=20):
    """Step 1's six-symbol synthetic price API, backed by the full market generator."""
    path=generate_market_data(seed=seed,days=days)
    equity_ids=[a for a in path.asset_ids if a.startswith("EQ")][:len(ASSETS)]
    return {legacy:path.prices[:,path.asset_ids.index(asset)].tolist() for legacy,asset in zip(ASSETS,equity_ids)}
