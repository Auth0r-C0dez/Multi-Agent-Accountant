from __future__ import annotations
from pydantic import BaseModel, ConfigDict, Field

REQUIRED_SECTIONS: tuple[str, ...] = (
    "identity",
    "purpose",
    "responsibilities",
    "input",
    "output",
    "workflow",
    "decision rules",
    "validation",
    "error handling",
    "communication",
    "prohibited actions",
    "dependencies",
)

FORBIDDEN_OVERRIDE_KEYS: frozenset[str] = frozenset(
    {
        "require_approval",
        "require_positive_price",
        "require_positive_quantity",
        "reject_restricted_assets",
        "reject_stale_data",
        "require_valid_kyc",
        "reject_expired_approval",
        "bypass_compliance",
        "skip_executor_checks",
        "allow_negative_cash",
    }
)


class AgentParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rebalance_threshold: float = Field(default=0.05, ge=0.01, le=0.25)
    lambda_multiplier: float = Field(default=1.0, ge=0.25, le=4.0)
    turnover_cap: float = Field(default=0.20, ge=0.01, le=0.50)
    regime_hysteresis_days: int = Field(default=5, ge=1, le=30)


class ClampedAdjustment(BaseModel):
    field: str
    requested: float | int
    clamped: float | int
    minimum: float | int
    maximum: float | int


class ParsedInstruction(BaseModel):
    parameters: AgentParameters
    clamped: list[ClampedAdjustment] = Field(default_factory=list)
    sections: dict[str, str]
    body: str
    content_hash: str
