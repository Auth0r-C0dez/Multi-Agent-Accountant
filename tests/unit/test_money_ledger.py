from decimal import Decimal
import pytest
from app.domain.money import money
from app.domain.ledger import LedgerEntry, LedgerTransaction, trade_entries

def test_money_uses_decimal_minor_unit():
    assert money("1.005") == Decimal("1.00")

def test_trade_ledger_balances():
    tx=trade_entries(Decimal("2"),Decimal("10"),Decimal("1"),"BUY")
    assert sum((e.amount for e in tx.entries),Decimal(0)) == 0

def test_unbalanced_ledger_fails():
    with pytest.raises(ValueError): LedgerTransaction((LedgerEntry("cash",Decimal("1")),))
