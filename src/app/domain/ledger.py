from dataclasses import dataclass
from decimal import Decimal

@dataclass(frozen=True)
class LedgerEntry:
    account: str
    amount: Decimal

@dataclass(frozen=True)
class LedgerTransaction:
    entries: tuple[LedgerEntry, ...]

    def __post_init__(self):
        if not self.entries or sum((e.amount for e in self.entries), Decimal("0")) != 0:
            raise ValueError("double-entry transaction must sum to zero")

def trade_entries(quantity: Decimal, price: Decimal, fee: Decimal, side: str):
    notional = quantity * price
    sign = Decimal("1") if side == "BUY" else Decimal("-1")
    return LedgerTransaction((
        LedgerEntry("cash", -sign * notional - fee),
        LedgerEntry("asset", sign * notional),
        LedgerEntry("fees", fee),
    ))
