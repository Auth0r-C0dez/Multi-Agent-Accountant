def optimization_trigger(
    *,
    initial=False,
    drift=0.0,
    threshold=0.05,
    policy_changed=False,
    regime_changed=False,
    scheduled_review=False,
    passive_breach=False,
    monitoring_recommended=False,
):
    if threshold < 0:
        raise ValueError("drift threshold cannot be negative")
    reasons = []
    if initial:
        reasons.append("initial")
    if abs(drift) > threshold:
        reasons.append("drift")
    if policy_changed:
        reasons.append("policy_change")
    if regime_changed:
        reasons.append("regime_change")
    if scheduled_review:
        reasons.append("scheduled_review")
    if passive_breach:
        reasons.append("passive_breach_cure")
    if monitoring_recommended and not reasons:
        reasons.append("monitoring_recommendation")
    return bool(reasons), tuple(reasons)
