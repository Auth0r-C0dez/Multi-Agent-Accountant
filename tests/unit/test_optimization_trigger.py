import pytest
from app.simulation.triggers import optimization_trigger

def test_optimizer_runs_only_for_explicit_triggers():
    assert optimization_trigger(initial=True)==(True,("initial",))
    assert optimization_trigger(drift=0.02)==(False,())
    assert optimization_trigger(drift=0.08)==(True,("drift",))
    assert optimization_trigger(policy_changed=True)==(True,("policy_change",))

def test_negative_rebalance_threshold_is_invalid():
    with pytest.raises(ValueError): optimization_trigger(threshold=-0.01)
