from copy import deepcopy
from decimal import Decimal
import numpy as np
from app.optimization.optimizer import hard_constraint_violations, round_target_weights

def test_optimizer_model_is_dpp_and_returns_separate_weights_and_orders(optimizer_case):
    optimizer,request=optimizer_case
    assert optimizer.problem.is_dpp()
    result=optimizer.optimize(request)
    assert result["status"]=="OPTIMAL"
    assert result["method"] in {"MVO","MINIMUM_VARIANCE","HRP","HOLD_CURRENT"}
    assert set(result["target_weights"])==set(request["asset_ids"])
    assert isinstance(result["proposed_orders"],list)
    assert hard_constraint_violations([result["target_weights"][a] for a in request["asset_ids"]],request)==[]

def test_cache_returns_the_identical_solution_for_versions(optimizer_case):
    optimizer,request=optimizer_case
    first=optimizer.optimize(request); solve_count=optimizer.solve_count
    second=optimizer.optimize(request)
    assert second is first
    assert optimizer.cache_hits==1 and optimizer.solve_count==solve_count
    changed=deepcopy(request); changed["holdings_version"]="holdings-v2"
    third=optimizer.optimize(changed)
    assert third is not first and optimizer.solve_count>solve_count

def test_small_expected_gain_below_cost_stays_in_no_trade_zone(optimizer_case):
    optimizer,request=optimizer_case
    request["expected_returns"]=[1e-7,0.0,0.0,0.0]
    request["trading_costs"]=[0.02,0.02,0.02,0.0]
    request["impact_coefficients"]=[0.02,0.02,0.02,0.0]
    result=optimizer.optimize(request)
    assert result["status"]=="OPTIMAL"
    drift=sum(abs(result["target_weights"][a]-request["initial_weights"][i]) for i,a in enumerate(request["asset_ids"]))
    assert drift<1e-3

def test_conflicting_policy_returns_review_required_without_relaxing(optimizer_case):
    optimizer,request=optimizer_case
    request["class_min"]={"equity":0.80,"fixed_income":0.80,"cash":0.0}
    result=optimizer.optimize(request)
    assert result["status"]=="REVIEW_REQUIRED"
    assert result["target_weights"]=={} and result["proposed_orders"]==[] and result["reasons"]

def test_cash_check_after_integer_rounding_never_accepts_overspend(optimizer_case):
    _,request=optimizer_case
    request["current_shares"]={asset:0 for asset in request["asset_ids"]}
    request["cash"]=Decimal("10")
    orders,reasons=round_target_weights([0.5,0.5,0,0],request)
    assert "rounded_orders_exceed_available_cash" in reasons
    request["cash"]=Decimal("100000")
    acceptable,_=round_target_weights([0.001,0.001,0.001,0.997],request)
    assert not acceptable or sum(Decimal(o.get("worst_case_cost","0")) for o in acceptable)<=Decimal("100000")
