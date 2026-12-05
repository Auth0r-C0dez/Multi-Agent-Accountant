from datetime import date
import inspect,re
from app.agents.profiling.capacity import calculate_capacity
from app.agents.profiling.generator import generate_client_profiles
from app.agents.profiling.profiler import _build_policy, assess_profile

AS_OF=date(2026,12,5)

def test_generator_returns_fifty_seeded_profiles_with_three_flawed_cases():
    a=generate_client_profiles(seed=44,count=50,as_of=AS_OF)
    b=generate_client_profiles(seed=44,count=50,as_of=AS_OF)
    assert a==b and len(a)==50
    assessed=[assess_profile(profile,AS_OF) for profile in a]
    assert assessed[0].status=="FLAGGED_BLOCKED" and "invalid_or_missing:income_stability" in assessed[0].flags
    assert assessed[1].status=="FLAGGED_BLOCKED" and "growth_objective_conflicts_with_short_horizon" in assessed[1].flags
    assert assessed[2].status=="FLAGGED_BLOCKED" and "kyc_expired" in assessed[2].flags

def test_effective_score_is_minimum_and_policy_is_structured():
    profile=generate_client_profiles(seed=3,count=10,as_of=AS_OF)[5]
    result=assess_profile(profile,AS_OF)
    assert result.status=="VALID"
    assert result.effective_risk_score==min(profile["risk_tolerance"],result.risk_capacity)
    policy=result.policy
    assert policy and abs(sum(policy.target_allocation.values())-1)<1e-10
    assert set(policy.target_allocation)==set(policy.asset_class_min)==set(policy.asset_class_max)
    assert policy.restricted_assets==profile["restricted_assets"]
    assert policy.maximum_acceptable_loss==profile["max_loss"]

def test_policy_generation_differs_meaningfully_across_valid_clients():
    profiles=generate_client_profiles(seed=42,count=50,as_of=AS_OF)
    policies=[assess_profile(p,AS_OF).policy for p in profiles if assess_profile(p,AS_OF).status=="VALID"]
    allocations={tuple(sorted((k,round(v,4)) for k,v in p.target_allocation.items())) for p in policies}
    assert len(policies)>=20 and len(allocations)>=8

def test_profile_decision_functions_do_not_reference_identity_fields_static_grep():
    decision_sources=inspect.getsource(calculate_capacity)+inspect.getsource(_build_policy)
    assert re.search(r"\b(client_id|name)\b",decision_sources) is None
