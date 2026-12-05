from copy import deepcopy
from hypothesis import HealthCheck, given, settings, strategies as st
from app.optimization.optimizer import hard_constraint_violations

@given(st.floats(min_value=0,max_value=1,allow_nan=False,allow_infinity=False),
       st.floats(min_value=0,max_value=1,allow_nan=False,allow_infinity=False))
@settings(max_examples=20,deadline=None,suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_optimizer_never_returns_weights_that_relax_random_caps(optimizer_case, equity_cap, turnover):
    optimizer,base=optimizer_case; request=deepcopy(base)
    request["class_max"]["equity"]=equity_cap
    request["turnover_cap"]=turnover
    result=optimizer.optimize(request)
    if result["status"]=="OPTIMAL":
        weights=[result["target_weights"][a] for a in request["asset_ids"]]
        assert hard_constraint_violations(weights,request)==[]
    else:
        assert result["status"]=="REVIEW_REQUIRED" and result["reasons"]
