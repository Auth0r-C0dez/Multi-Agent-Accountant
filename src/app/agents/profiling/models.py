from datetime import date
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

class ClientProfile(BaseModel):
    model_config=ConfigDict(extra="forbid")
    client_id: str
    name: str
    age: int=Field(ge=18,le=100)
    capital: float=Field(gt=0)
    objective: Literal["growth","income","preservation","balanced"]
    risk_tolerance: int=Field(ge=1,le=7)
    horizon_years: float=Field(gt=0,le=80)
    liquidity_needs: float=Field(ge=0)
    max_loss: float=Field(gt=0,le=1)
    income_stability: float=Field(ge=0,le=1)
    restricted_assets: list[str]=Field(default_factory=list)
    permitted_asset_classes: list[Literal["equity","fixed_income","money_market","cash"]]
    kyc_expiry: date

class InvestmentPolicy(BaseModel):
    target_allocation: dict[str,float]
    asset_class_min: dict[str,float]
    asset_class_max: dict[str,float]
    concentration_cap: float
    liquidity_floor: float
    permitted_asset_classes: list[str]
    restricted_assets: list[str]
    maximum_acceptable_loss: float
    horizon_glide_path: dict[str,float]
    rebalance_band: float

class ProfileAssessment(BaseModel):
    client_id: str
    status: Literal["VALID","FLAGGED_BLOCKED"]
    flags: list[str]
    risk_capacity: int | None = None
    effective_risk_score: int | None = None
    risk_category: str | None = None
    policy: InvestmentPolicy | None = None
