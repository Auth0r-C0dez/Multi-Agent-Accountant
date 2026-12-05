from pydantic import BaseModel, ConfigDict
from decimal import Decimal

class ImmutableState(BaseModel):
    model_config = ConfigDict(frozen=True)
    client_id: str
    portfolio_version: int
    cash: Decimal
    quantities: dict[str, Decimal]
