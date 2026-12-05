from datetime import date
from pydantic import ValidationError
from app.agents.profiling.capacity import calculate_capacity
from app.agents.profiling.models import ClientProfile, InvestmentPolicy, ProfileAssessment

def _risk_category(score):
    return "conservative" if score<=2 else "moderate" if score<=4 else "growth" if score<=6 else "aggressive"

def _build_policy(profile, effective_score):
    score=effective_score
    horizon_factor=min(1.0,max(0.25,profile.horizon_years/20.0))
    equity=min(0.82,(0.10+0.10*score)*horizon_factor)
    liquidity_ratio=min(1.0,profile.liquidity_needs/profile.capital)
    cash=min(0.35,max(0.02,liquidity_ratio*0.55))
    money=min(0.35,max(0.04,liquidity_ratio*0.30+(7-score)*0.018))
    permitted=set(profile.permitted_asset_classes)
    targets={"equity":equity,"fixed_income":max(0.0,1-equity-cash-money),"money_market":money,"cash":cash}
    # A prohibited class receives no target; redistribute only among classes explicitly permitted.
    for class_name in targets:
        if class_name not in permitted: targets[class_name]=0.0
    total=sum(targets.values())
    if total<=0: raise ValueError("profile permits no investable asset class")
    targets={key:value/total for key,value in targets.items()}
    band=0.025+0.006*score
    minima={key:max(0.0,value-band) for key,value in targets.items()}
    maxima={key:min(1.0,value+band) for key,value in targets.items()}
    # Explicitly disallowed classes remain fixed at zero.
    for class_name in set(targets)-permitted: minima[class_name]=0.0; maxima[class_name]=0.0
    return InvestmentPolicy(target_allocation=targets,asset_class_min=minima,asset_class_max=maxima,
        concentration_cap=min(0.50,0.10+0.045*score),liquidity_floor=min(0.50,max(0.02,liquidity_ratio*0.5)),
        permitted_asset_classes=sorted(permitted),restricted_assets=sorted(set(profile.restricted_assets)),
        maximum_acceptable_loss=profile.max_loss,
        horizon_glide_path={"current_equity_ceiling":maxima["equity"],"equity_ceiling_at_five_years":max(0.05,maxima["equity"]-0.20)},
        rebalance_band=band)

def assess_profile(raw_profile, as_of=None):
    as_of=as_of or date.today()
    if isinstance(raw_profile,ClientProfile):
        profile=raw_profile
    else:
        data=dict(raw_profile)
        try:
            profile=ClientProfile.model_validate(data)
        except ValidationError as exc:
            client_id=str(data.get("client_id","unknown"))
            errors=getattr(exc,"errors",lambda:[])()
            flags=[f"invalid_or_missing:{'.'.join(map(str,e['loc']))}" for e in errors]
            if not flags: flags=["invalid_profile"]
            return ProfileAssessment(client_id=client_id,status="FLAGGED_BLOCKED",flags=flags)
    flags=[]
    if profile.kyc_expiry<=as_of: flags.append("kyc_expired")
    if profile.liquidity_needs>profile.capital: flags.append("liquidity_needs_exceed_capital")
    if profile.objective=="growth" and profile.horizon_years<3: flags.append("growth_objective_conflicts_with_short_horizon")
    if profile.objective=="preservation" and profile.horizon_years>30: flags.append("preservation_objective_conflicts_with_long_horizon")
    if len(set(profile.permitted_asset_classes))!=len(profile.permitted_asset_classes): flags.append("duplicate_permitted_class")
    capacity=calculate_capacity(profile.age,profile.horizon_years,profile.liquidity_needs/profile.capital,
        profile.income_stability,profile.max_loss)
    effective=min(profile.risk_tolerance,capacity)
    if not profile.permitted_asset_classes: flags.append("no_permitted_asset_classes")
    policy=None if flags else _build_policy(profile,effective)
    return ProfileAssessment(client_id=profile.client_id,status="FLAGGED_BLOCKED" if flags else "VALID",
        flags=flags,risk_capacity=capacity,effective_risk_score=effective,risk_category=_risk_category(effective),policy=policy)
