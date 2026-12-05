from datetime import datetime, timezone
from decimal import Decimal
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, rule, invariant
from app.compliance.order_hash import order_hash
from app.compliance.ruleset import RULESET_HASH, evaluate
from app.execution.executor import Executor
from app.schemas.contracts import Basket, Order, StateSnapshot

NOW=datetime(2026,1,1,tzinfo=timezone.utc)

class ExecutionStateMachine(RuleBasedStateMachine):
    def __init__(self):
        super().__init__(); self.executor=Executor("c",Decimal("100"),secret="state-machine-key")
        self.price=Decimal("10"); self.current=None; self.approval=None; self.counter=0
    @rule(side=st.sampled_from(["BUY","SELL"]),quantity=st.integers(min_value=1,max_value=15))
    def propose(self,side,quantity):
        self.counter+=1
        order=Order(order_id=f"o{self.counter}",client_id="c",asset_id="A",side=side,quantity=Decimal(quantity),
            limit_price=self.price,idempotency_key=f"k{self.counter}",portfolio_version=self.executor.version,
            market_version="m1",ruleset_hash=RULESET_HASH,order_hash="pending")
        self.current=order.model_copy(update={"order_hash":order_hash(order)}); self.approval=None
    @rule()
    def approve(self):
        if self.current is None:return
        snap=StateSnapshot(client_id="c",portfolio_version=self.executor.version,cash=self.executor.cash,
            quantities=self.executor.quantities,prices={"A":self.price},eligible_assets={"A"},
            product_risk_bands={"A":3},client_risk_band=5,market_version="m1")
        decision=evaluate(Basket(client_id="c",orders=[self.current]),snap,now=NOW,secret="state-machine-key")
        self.approval=decision.approval if decision.status=="APPROVED" else None
    @rule()
    def tamper(self):
        if self.current is not None:self.current=self.current.model_copy(update={"quantity":self.current.quantity+1})
    @rule()
    def execute(self):
        if self.current is None:return
        try:self.executor.execute(self.current,self.approval,fill_price=self.price,restricted=set(),now=NOW)
        except (ValueError,AttributeError):pass
    @rule()
    def retry(self):
        if self.current is None:return
        try:self.executor.execute(self.current,self.approval,fill_price=self.price,restricted=set(),now=NOW)
        except (ValueError,AttributeError):pass
    @rule(move=st.integers(min_value=-5,max_value=5))
    def market_move(self,move):
        self.price=max(Decimal("1"),self.price+Decimal(move)/10)
    @invariant()
    def cash_and_positions_stay_nonnegative(self):
        assert self.executor.cash>=0
        assert all(quantity>=0 for quantity in self.executor.quantities.values())
        assert self.executor.version==len(self.executor.seen)
        cash_from_ledger=Decimal("100")
        qty_from_ledger=Decimal("0")
        for _,side,qty,price,fee in self.executor.ledger:
            if side=="BUY":
                cash_from_ledger-=qty*price+fee
                qty_from_ledger+=qty
            else:
                cash_from_ledger+=qty*price-fee
                qty_from_ledger-=qty
        assert self.executor.cash==cash_from_ledger
        assert self.executor.quantities.get("A",Decimal("0"))==qty_from_ledger

TestExecutionStateMachine=ExecutionStateMachine.TestCase
