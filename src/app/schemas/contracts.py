from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field

class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")

class AgentInput(Contract):
    client_id: str
    simulation_id: str
    day: int
    snapshot_version: str
    payload: dict[str, Any] = Field(default_factory=dict)

class AgentOutput(Contract):
    status: Literal["SUCCEEDED", "FAILED"]
    payload: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None

class ProfilingInput(AgentInput): pass
class ProfilingOutput(AgentOutput): pass
class MarketInput(AgentInput): pass
class MarketOutput(AgentOutput): pass
class OptimizationInput(AgentInput): pass
class OptimizationOutput(AgentOutput): pass
class RiskInput(AgentInput): pass
class RiskOutput(AgentOutput): pass
class ComplianceInput(AgentInput): pass
class ComplianceOutput(AgentOutput): pass
class ExecutionInput(AgentInput): pass
class ExecutionOutput(AgentOutput): pass
class MonitoringInput(AgentInput): pass
class MonitoringOutput(AgentOutput): pass

class MarketSnapshot(Contract):
    day: int
    asset_ids: list[str]
    prices: dict[str,float]
    returns: dict[str,list[float]]
    covariance: list[list[float]]
    expected_returns: dict[str,float]
    regime: str
    quarantined_assets: list[str]
    liquidity: dict[str,dict[str,float]]
    data_version: str

class Order(Contract):
    order_id: str
    client_id: str
    asset_id: str
    side: Literal["BUY", "SELL"]
    quantity: Decimal = Field(ge=0)
    limit_price: Decimal = Field(gt=0)
    fee: Decimal = Field(default=Decimal("0"), ge=0)
    slippage_cap: Decimal = Field(default=Decimal("0"), ge=0)
    idempotency_key: str
    portfolio_version: int
    market_version: str
    ruleset_hash: str
    order_hash: str

class Basket(Contract):
    client_id: str
    orders: list[Order]

class StateSnapshot(Contract):
    client_id: str
    portfolio_version: int
    cash: Decimal
    quantities: dict[str, Decimal]
    prices: dict[str, Decimal]
    restricted_assets: set[str] = set()
    eligible_assets: set[str] = set()
    stale_assets: set[str] = set()
    quarantined_assets: set[str] = set()
    max_position_value: Decimal = Field(default=Decimal("Infinity"), allow_inf_nan=True)
    min_position_value: Decimal = Decimal("0")
    max_position_qty: dict[str, Decimal] = Field(default_factory=dict)
    client_risk_band: int = Field(default=7, ge=1, le=7)
    product_risk_bands: dict[str, int] = Field(default_factory=dict)
    client_restricted_assets: set[str] = Field(default_factory=set)
    market_version: str | None = None
    price_tolerance: Decimal = Decimal("0")
    asset_classes: dict[str, str] = Field(default_factory=dict)
    sectors: dict[str, str] = Field(default_factory=dict)
    exposure_limits: dict[str, dict[str, dict[str, Decimal]]] = Field(default_factory=dict)
    risk_limits: dict[str, Decimal] = Field(default_factory=dict)
    risk_report: dict[str, Any] = Field(default_factory=dict)
    kyc_valid: bool = True
    authorization_allowed: bool = True
    circuit_breaker_active: bool = False
    passive_breach_assets: set[str] = Field(default_factory=set)
    passive_cure_deadline: datetime | None = None
    liquid_assets: set[str] = Field(default_factory=set)
    liquidity_floor: Decimal = Decimal("0")
    max_concentration: Decimal = Decimal("1")

class Approval(Contract):
    order_hash: str
    client_id: str
    portfolio_version: int
    market_version: str
    ruleset_hash: str
    price_floor: Decimal
    price_ceiling: Decimal
    expires_at: datetime
    signature: str

class Decision(Contract):
    status: Literal["APPROVED", "REJECTED", "REVIEW_REQUIRED"]
    passed_rules: list[str]
    failed_rules: list[str]
    explanation: dict[str, Any] = Field(default_factory=dict)
    versions: dict[str, str] = Field(default_factory=dict)
    order_hashes: list[str] = Field(default_factory=list)
    approval: Approval | None = None
    approvals: list[Approval] = Field(default_factory=list)
    cure_deadline: datetime | None = None

class AgentMessage(Contract):
    message_id: str
    simulation_id: str
    client_id: str
    agent_name: str
    task_id: str
    input_version: str
    output_version: str
    timestamp: datetime
    status: Literal["SUCCEEDED", "FAILED"]
    payload: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None

class AuditRecord(Contract):
    record_id: str
    client_id: str
    event_type: str
    payload: dict[str, Any]
    previous_hash: str
    record_hash: str
    timestamp: datetime
