"""Reusable DPP-parameterized constrained portfolio optimizer."""
from __future__ import annotations
from decimal import Decimal, ROUND_FLOOR
import hashlib, json
import cvxpy as cp
import numpy as np
from scipy.cluster.hierarchy import linkage,leaves_list
from scipy.spatial.distance import squareform
from app.optimization.cache import cache_key

class OptimizationResult(dict):
    """Mapping result with status, method, target weights, orders, and review reasons."""

def client_risk_multipliers(effective_score, horizon_years):
    """Map profile score and horizon to risk aversion; short horizons raise risk cost."""
    score=float(effective_score); horizon=float(horizon_years)
    if not 1<=score<=7 or horizon<=0: raise ValueError("profile score or horizon is outside policy bounds")
    return max(0.25,1.0+(4.0-score)*0.25), max(0.75,1.0+(5.0-min(horizon,20.0))*0.025)

def psd_factor(covariance):
    sigma=np.asarray(covariance,dtype=float)
    sigma=(sigma+sigma.T)*0.5
    values,vectors=np.linalg.eigh(sigma)
    return np.diag(np.sqrt(np.maximum(values,0)))@vectors.T

def empirical_cvar(weights, scenario_returns, confidence=0.95):
    losses=-np.asarray(scenario_returns,dtype=float)@np.asarray(weights,dtype=float)
    eta=float(np.quantile(losses,confidence))
    return eta+float(np.maximum(losses-eta,0).mean())/(1-confidence)

def hard_constraint_violations(weights, request, tolerance=1e-5):
    w=np.asarray(weights,dtype=float); ids=list(request["asset_ids"]); reasons=[]
    if w.shape!=(len(ids),) or not np.isfinite(w).all(): return ["invalid_weight_vector"]
    if abs(float(w.sum())-1)>tolerance: reasons.append("weights_do_not_sum_to_one")
    if np.min(w)<-tolerance: reasons.append("short_position")
    lo=np.asarray(request.get("asset_min",np.zeros(len(ids))),dtype=float)
    hi=np.asarray(request.get("asset_max",np.ones(len(ids))*request.get("single_position_cap",1.0)),dtype=float)
    hi=np.minimum(hi,float(request.get("single_position_cap",1.0)))
    if np.any(w<lo-tolerance): reasons.append("asset_minimum_breached")
    if np.any(w>hi+tolerance): reasons.append("asset_or_concentration_maximum_breached")
    permitted=set(request.get("permitted_assets",ids)); restricted=set(request.get("restricted_assets",[]))
    if any(w[i]>tolerance for i,a in enumerate(ids) if a not in permitted or a in restricted): reasons.append("restricted_or_unpermitted_asset")
    classes=list(request["asset_classes"])
    for cls in set(classes):
        value=float(sum(w[i] for i,c in enumerate(classes) if c==cls))
        if value<request.get("class_min",{}).get(cls,0)-tolerance: reasons.append(f"class_minimum_breached:{cls}")
        if value>request.get("class_max",{}).get(cls,1)+tolerance: reasons.append(f"class_maximum_breached:{cls}")
    initial=np.asarray(request.get("initial_weights",np.zeros(len(ids))),dtype=float)
    if np.abs(w-initial).sum()>request.get("turnover_cap",1.0)+tolerance: reasons.append("turnover_cap_breached")
    liquid=np.asarray(request.get("liquid_asset_mask",np.ones(len(ids))),dtype=float)
    if float(liquid@w)<request.get("liquidity_floor",0)-tolerance: reasons.append("liquidity_floor_breached")
    cvar=empirical_cvar(w,request["scenario_returns"],request.get("cvar_confidence",0.95))
    if cvar>request.get("cvar_limit",1.0)+tolerance: reasons.append("cvar_limit_breached")
    return reasons

def hierarchical_risk_parity(covariance):
    cov=np.asarray(covariance,dtype=float); n=len(cov)
    if cov.shape!=(n,n) or n==0: raise ValueError("covariance must be nonempty and square")
    if n==1: return np.ones(1)
    vol=np.sqrt(np.maximum(np.diag(cov),1e-12))
    corr=cov/np.outer(vol,vol); corr=np.clip((corr+corr.T)*0.5,-1,1)
    distances=np.sqrt(np.maximum((1-corr)/2,0)); np.fill_diagonal(distances,0)
    tree=linkage(squareform(distances,checks=False),method="single")
    order=leaves_list(tree).tolist()
    weights=np.ones(n); clusters=[order]
    while clusters:
        next_clusters=[]
        for cluster in clusters:
            if len(cluster)<=1: continue
            mid=len(cluster)//2; left,right=cluster[:mid],cluster[mid:]
            def cluster_var(indices):
                sub=cov[np.ix_(indices,indices)]
                inverse=1/np.maximum(np.diag(sub),1e-12); local=inverse/inverse.sum()
                return float(local@sub@local)
            lv,rv=cluster_var(left),cluster_var(right)
            left_share=1-lv/(lv+rv) if lv+rv>0 else 0.5
            weights[left]*=left_share; weights[right]*=(1-left_share)
            next_clusters.extend((left,right))
        clusters=next_clusters
    return weights/weights.sum()

def round_target_weights(weights, request):
    ids=request["asset_ids"]
    prices={a:Decimal(str(request["current_prices"][a])) for a in ids}
    current={a:int(request.get("current_shares",{}).get(a,0)) for a in ids}
    total=Decimal(str(request["portfolio_value"])); cash=Decimal(str(request["cash"]))
    fees=request.get("fee_bps",{}); slippage=request.get("slippage_bps",{})
    target={a:int((total*Decimal(str(weights[i]))/prices[a]).to_integral_value(rounding=ROUND_FLOOR)) for i,a in enumerate(ids)}
    deltas={a:target[a]-current[a] for a in ids}
    orders=[]; required=Decimal(0)
    for asset in ids:
        qty=deltas[asset]
        if qty>=0 or request.get("asset_classes",[])[ids.index(asset)]=="cash": continue
        orders.append({"asset_id":asset,"side":"SELL","quantity":str(-qty),"limit_price":str(prices[asset]),"estimated_fee":str(Decimal(-qty)*prices[asset]*Decimal(str(fees.get(asset,0)))/Decimal(10000))})
    for asset in ids:
        qty=deltas[asset]
        if qty<=0 or request.get("asset_classes",[])[ids.index(asset)]=="cash": continue
        notional=Decimal(qty)*prices[asset]
        fee=notional*Decimal(str(fees.get(asset,0)))/Decimal(10000)
        slip=notional*Decimal(str(slippage.get(asset,0)))/Decimal(10000)
        required+=notional+fee+slip
        orders.append({"asset_id":asset,"side":"BUY","quantity":str(qty),"limit_price":str(prices[asset]),
            "estimated_fee":str(fee),"slippage_cap":str(slip),"worst_case_cost":str(notional+fee+slip)})
    reasons=[] if required<=cash else ["rounded_orders_exceed_available_cash"]
    return orders,reasons

class ParameterizedOptimizer:
    def __init__(self, asset_ids, asset_classes, scenario_count, confidence=0.95, solver="CLARABEL"):
        if len(asset_ids)!=len(asset_classes) or not asset_ids or scenario_count<2:
            raise ValueError("optimizer dimensions are invalid")
        self.asset_ids=tuple(asset_ids); self.asset_classes=tuple(asset_classes); self.classes=tuple(sorted(set(asset_classes)))
        self.scenario_count=scenario_count; self.confidence=confidence; self.solver=solver
        n=len(asset_ids); m=scenario_count; k=len(self.classes)
        self.w=cp.Variable(n,name="target_weights")
        self.delta=cp.Variable(n,name="trade_delta")
        self.eta=cp.Variable(name="cvar_eta")
        self.tail=cp.Variable(m,nonneg=True,name="cvar_excess")
        self.mu=cp.Parameter(n,name="expected_returns")
        self.risk_factor=cp.Parameter((n,n),name="scaled_covariance_factor")
        self.robust_factor=cp.Parameter((n,n),name="scaled_estimation_factor")
        self.initial=cp.Parameter(n,name="initial_weights")
        self.cost=cp.Parameter(n,nonneg=True,name="linear_trading_cost")
        self.impact=cp.Parameter(n,nonneg=True,name="market_impact")
        self.asset_lower=cp.Parameter(n,nonneg=True,name="asset_lower")
        self.asset_upper=cp.Parameter(n,nonneg=True,name="asset_upper")
        self.class_lower=cp.Parameter(k,nonneg=True,name="class_lower")
        self.class_upper=cp.Parameter(k,nonneg=True,name="class_upper")
        self.liquidity=cp.Parameter(n,nonneg=True,name="liquid_asset_mask")
        self.liquidity_floor=cp.Parameter(nonneg=True,name="liquidity_floor")
        self.turnover_cap=cp.Parameter(nonneg=True,name="turnover_cap")
        self.cvar_limit=cp.Parameter(nonneg=True,name="cvar_limit")
        self.scenario_returns=cp.Parameter((m,n),name="scenario_returns")
        class_matrix=np.array([[1.0 if cls==c else 0.0 for c in self.asset_classes] for cls in self.classes])
        constraints=[cp.sum(self.w)==1,self.w>=0,self.w>=self.asset_lower,self.w<=self.asset_upper,
            self.delta==self.w-self.initial,cp.norm1(self.delta)<=self.turnover_cap,
            class_matrix@self.w>=self.class_lower,class_matrix@self.w<=self.class_upper,
            self.liquidity@self.w>=self.liquidity_floor,
            self.tail>=-self.scenario_returns@self.w-self.eta,
            self.eta+cp.sum(self.tail)/((1-confidence)*m)<=self.cvar_limit]
        self.constraints=constraints
        objective=cp.Maximize(self.mu@self.w-cp.norm(self.robust_factor@self.w,2)
            -cp.sum_squares(self.risk_factor@self.w)-self.cost@cp.abs(self.delta)
            -cp.sum(cp.multiply(self.impact,cp.power(cp.abs(self.delta),1.5))) )
        self.problem=cp.Problem(objective,constraints)
        if not self.problem.is_dpp(): raise ValueError("optimizer model is not DPP compliant")
        self.cache={}; self.cache_hits=0; self.solve_count=0

    def _validate_request(self, request):
        n=len(self.asset_ids)
        if tuple(request["asset_ids"])!=self.asset_ids or tuple(request["asset_classes"])!=self.asset_classes:
            raise ValueError("request universe differs from compiled optimizer")
        for field in ("expected_returns","initial_weights","trading_costs","impact_coefficients","asset_min","asset_max"):
            if len(request[field])!=n: raise ValueError(f"{field} length mismatch")
        if np.asarray(request["scenario_returns"]).shape!=(self.scenario_count,n): raise ValueError("scenario return matrix shape mismatch")
        if np.asarray(request["covariance"]).shape!=(n,n) or np.asarray(request["uncertainty_covariance"]).shape!=(n,n):
            raise ValueError("covariance dimensions mismatch")

    def _set_values(self, request, minimum_variance=False):
        n=len(self.asset_ids); ids=self.asset_ids
        self.mu.value=np.zeros(n) if minimum_variance else np.asarray(request["expected_returns"],dtype=float)
        covariance_factor=psd_factor(request["covariance"])
        lam=float(request.get("lambda_client",1.0))*float(request.get("regime_multiplier",1.0))*float(request.get("horizon_multiplier",1.0))
        self.risk_factor.value=np.sqrt(max(lam,1e-12))*covariance_factor
        self.robust_factor.value=np.zeros((n,n)) if minimum_variance else float(request.get("robustness",0.0))*psd_factor(request["uncertainty_covariance"])
        self.initial.value=np.asarray(request["initial_weights"],dtype=float)
        self.cost.value=np.zeros(n) if minimum_variance else np.asarray(request["trading_costs"],dtype=float)
        self.impact.value=np.zeros(n) if minimum_variance else np.asarray(request["impact_coefficients"],dtype=float)
        lower=np.asarray(request["asset_min"],dtype=float)
        upper=np.asarray(request["asset_max"],dtype=float).copy()
        upper=np.minimum(upper,float(request.get("single_position_cap",1.0)))
        permitted=set(request.get("permitted_assets",ids)); restricted=set(request.get("restricted_assets",[]))
        for i,asset in enumerate(ids):
            if asset not in permitted or asset in restricted: upper[i]=0.0
        self.asset_lower.value=lower; self.asset_upper.value=upper
        self.class_lower.value=np.array([request.get("class_min",{}).get(cls,0.0) for cls in self.classes])
        self.class_upper.value=np.array([request.get("class_max",{}).get(cls,1.0) for cls in self.classes])
        self.liquidity.value=np.asarray(request.get("liquid_asset_mask",np.ones(n)),dtype=float)
        self.liquidity_floor.value=float(request.get("liquidity_floor",0.0))
        self.turnover_cap.value=float(request.get("turnover_cap",1.0))
        self.cvar_limit.value=float(request.get("cvar_limit",1.0))
        self.scenario_returns.value=np.asarray(request["scenario_returns"],dtype=float)

    def _solve(self, request, minimum_variance=False):
        self._set_values(request,minimum_variance)
        self.solve_count+=1
        try:
            self.problem.solve(solver=self.solver,warm_start=True,verbose=False)
        except cp.error.SolverError:
            return None,str(self.problem.status or "solver_error")
        if self.w.value is None or self.problem.status not in (cp.OPTIMAL,cp.OPTIMAL_INACCURATE):
            return None,str(self.problem.status)
        weights=np.asarray(self.w.value,dtype=float).reshape(-1)
        violations=hard_constraint_violations(weights,request)
        return (weights if not violations else None),("optimal" if not violations else ";".join(violations))

    def _make_result(self, weights, request, method):
        orders,rounding_errors=round_target_weights(weights,request)
        if rounding_errors:
            return OptimizationResult(status="REVIEW_REQUIRED",method=method,target_weights={},proposed_orders=[],
                reasons=rounding_errors,objective_value=None)
        return OptimizationResult(status="OPTIMAL",method=method,
            target_weights={asset:float(weights[i]) for i,asset in enumerate(self.asset_ids)},
            proposed_orders=orders,reasons=[],objective_value=float(self.problem.value) if self.problem.value is not None else None)

    def optimize(self, request):
        self._validate_request(request)
        constraint_fields={key:request.get(key) for key in ("asset_ids","asset_classes","asset_min","asset_max","class_min","class_max",
            "permitted_assets","restricted_assets","liquid_asset_mask","liquidity_floor","turnover_cap","cvar_limit","single_position_cap")}
        constraint_hash=hashlib.sha256(json.dumps(constraint_fields,sort_keys=True,separators=(",",":"),default=str).encode()).hexdigest()
        key=cache_key(constraint_hash,request["market_data_version"],request["holdings_version"])
        if key in self.cache:
            self.cache_hits+=1
            return self.cache[key]
        attempts=[]
        weights,reason=self._solve(request,minimum_variance=False)
        if weights is not None:
            result=self._make_result(weights,request,"MVO")
            if result["status"]=="OPTIMAL": self.cache[key]=result; return result
            attempts.append(f"MVO:{','.join(result['reasons'])}")
        else: attempts.append(f"MVO:{reason}")
        weights,reason=self._solve(request,minimum_variance=True)
        if weights is not None:
            result=self._make_result(weights,request,"MINIMUM_VARIANCE")
            if result["status"]=="OPTIMAL": self.cache[key]=result; return result
            attempts.append(f"MINIMUM_VARIANCE:{','.join(result['reasons'])}")
        else: attempts.append(f"MINIMUM_VARIANCE:{reason}")
        hrp=hierarchical_risk_parity(request["covariance"])
        violations=hard_constraint_violations(hrp,request)
        if not violations:
            result=self._make_result(hrp,request,"HRP")
            if result["status"]=="OPTIMAL": self.cache[key]=result; return result
            attempts.extend(result["reasons"])
        else: attempts.append(f"HRP:{','.join(violations)}")
        hold=np.asarray(request["initial_weights"],dtype=float)
        violations=hard_constraint_violations(hold,request)
        if not violations:
            result=self._make_result(hold,request,"HOLD_CURRENT")
            if result["status"]=="OPTIMAL": self.cache[key]=result; return result
        attempts.append(f"HOLD_CURRENT:{','.join(violations)}")
        result=OptimizationResult(status="REVIEW_REQUIRED",method="NONE",target_weights={},proposed_orders=[],
            reasons=attempts,objective_value=None)
        self.cache[key]=result
        return result
