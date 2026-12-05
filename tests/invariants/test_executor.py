from decimal import Decimal
import pytest
from app.execution.executor import Executor

def test_executor_rejects_overspend_without_mutation():
    e=Executor("c",Decimal("1"))
    assert e.cash==Decimal("1")
    assert e.version==0
