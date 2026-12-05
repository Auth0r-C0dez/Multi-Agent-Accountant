"""Seeded generator for diverse, synthetic client suitability profiles."""
from datetime import date,timedelta
import random

FIRST_NAMES=("Avery","Morgan","Riley","Jordan","Casey","Taylor","Quinn","Reese","Skyler","Rowan")
LAST_NAMES=("Parker","Kim","Shah","Rivera","Patel","Morgan","Chen","Brooks","Singh","Reed")
OBJECTIVES=("growth","income","preservation","balanced")
ASSET_CLASSES=("equity","fixed_income","money_market","cash")

def generate_client_profiles(seed=42,count=50,as_of=date(2026,12,5)):
    if count<3: raise ValueError("at least three profiles are needed to include all deliberate data-quality cases")
    rng=random.Random(seed); profiles=[]
    for i in range(count):
        objective=rng.choice(OBJECTIVES)
        horizon=round(rng.uniform(2,30),1)
        if objective=="growth": horizon=max(3.0,horizon)
        profile={"client_id":f"client-{i+1:03d}","name":f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
            "age":rng.randint(23,82),"capital":round(rng.uniform(25000,2500000),2),"objective":objective,
            "risk_tolerance":rng.randint(1,7),"horizon_years":horizon,
            "liquidity_needs":round(rng.uniform(0.01,0.30)*250000,2),
            "max_loss":round(rng.uniform(0.04,0.35),3),"income_stability":round(rng.uniform(0.2,1.0),2),
            "restricted_assets":["EQ12"] if rng.random()<0.15 else [],
            "permitted_asset_classes":rng.sample(ASSET_CLASSES,k=rng.randint(2,4)),
            "kyc_expiry":(as_of+timedelta(days=rng.randint(30,900))).isoformat()}
        profiles.append(profile)
    # These three cases exercise distinct fail-closed quality rules.
    profiles[0].pop("income_stability")
    profiles[1]["objective"]="growth"; profiles[1]["horizon_years"]=1.0
    profiles[2]["kyc_expiry"]=(as_of-timedelta(days=1)).isoformat()
    return profiles
