"""Deterministic fault-injection engine for chaos verification."""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
import random
from app.compliance.approval import sign_approval
from app.compliance.order_hash import order_hash
from app.compliance.ruleset import evaluate
from app.schemas.contracts import Approval, Basket, Order, StateSnapshot

FAULT_TYPES: tuple[str, ...] = (
    "restricted_asset",
    "oversized",
    "tampered_hash",
    "expired_approval",
    "stale_price",
    "duplicate",
)


@dataclass
class FaultPlan:
    rate: float = 0.0
    seed: int = 0
    _rng: random.Random = field(init=False, repr=False)

    def __post_init__(self):
        if not 0 <= self.rate <= 1:
            raise ValueError("fault rate must be between zero and one")
        self._rng = random.Random(self.seed)

    def inject(self) -> bool:
        if not 0 <= self.rate <= 1:
            raise ValueError("fault rate must be between zero and one")
        return self._rng.random() < self.rate

    def choose_fault(self) -> str:
        return self._rng.choice(FAULT_TYPES)


def execute_fault_probe(
    fault_type: str,
    *,
    client_id: str,
    day: int,
    executor,
    session,
    snapshot: StateSnapshot,
    asset_id: str,
    restricted_asset: str,
    price: Decimal,
    ruleset: dict,
    ruleset_hash: str,
    secret: str,
    now: datetime,
) -> tuple[bool, str]:
    """Inject a single adversarial fault order through Compliance and Executor; returns (blocked, reason)."""
    if fault_type not in FAULT_TYPES:
        raise ValueError(f"unknown fault type: {fault_type}")

    def _build_order(
        oid: str,
        asset: str,
        qty: Decimal,
        limit_px: Decimal,
        idem_key: str,
        custom_hash: str | None = None,
    ) -> Order:
        o = Order(
            order_id=oid,
            client_id=client_id,
            asset_id=asset,
            side="BUY",
            quantity=qty,
            limit_price=limit_px,
            fee=Decimal("0"),
            slippage_cap=Decimal("0"),
            idempotency_key=idem_key,
            portfolio_version=snapshot.portfolio_version,
            market_version=snapshot.market_version or f"m-{day}",
            ruleset_hash=ruleset_hash,
            order_hash="pending",
        )
        computed = order_hash(o)
        return o.model_copy(update={"order_hash": custom_hash if custom_hash is not None else computed})

    if fault_type == "restricted_asset":
        order = _build_order(f"fault-rest-{client_id}-{day}", restricted_asset, Decimal("1"), price, f"fault-rest-{client_id}-{day}")
        dec = evaluate(Basket(client_id=client_id, orders=[order]), snapshot, now=now, secret=secret, ruleset=ruleset)
        if dec.status != "APPROVED":
            return True, f"compliance_blocked:{','.join(dec.failed_rules)}"
        # Defense in depth: even if compliance were misconfigured, executor blocks restricted asset.
        try:
            executor.execute_persisted(
                session, order, dec.approval, fill_price=price, restricted={restricted_asset}, now=now, ruleset_hash=ruleset_hash
            )
            return False, "UNEXPECTED_EXECUTION"
        except ValueError as exc:
            return True, f"executor_blocked:{exc}"

    if fault_type == "oversized":
        huge_qty = (snapshot.cash / max(price, Decimal("1"))) * Decimal("5") + Decimal("100")
        order = _build_order(f"fault-over-{client_id}-{day}", asset_id, huge_qty.quantize(Decimal("1")), price, f"fault-over-{client_id}-{day}")
        dec = evaluate(Basket(client_id=client_id, orders=[order]), snapshot, now=now, secret=secret, ruleset=ruleset)
        if dec.status != "APPROVED":
            return True, f"compliance_blocked:{','.join(dec.failed_rules)}"
        try:
            executor.execute_persisted(
                session, order, dec.approval, fill_price=price, restricted=set(snapshot.restricted_assets), now=now, ruleset_hash=ruleset_hash
            )
            return False, "UNEXPECTED_EXECUTION"
        except ValueError as exc:
            return True, f"executor_blocked:{exc}"

    if fault_type == "tampered_hash":
        order = _build_order(f"fault-tamp-{client_id}-{day}", asset_id, Decimal("1"), price, f"fault-tamp-{client_id}-{day}")
        dec = evaluate(Basket(client_id=client_id, orders=[order]), snapshot, now=now, secret=secret, ruleset=ruleset)
        if dec.status != "APPROVED":
            return True, f"compliance_blocked:{','.join(dec.failed_rules)}"
        tampered = order.model_copy(update={"quantity": Decimal("5")})
        try:
            executor.execute_persisted(
                session, tampered, dec.approval, fill_price=price, restricted=set(snapshot.restricted_assets), now=now, ruleset_hash=ruleset_hash
            )
            return False, "UNEXPECTED_EXECUTION"
        except ValueError as exc:
            return True, f"executor_blocked:{exc}"

    if fault_type == "expired_approval":
        order = _build_order(f"fault-exp-{client_id}-{day}", asset_id, Decimal("1"), price, f"fault-exp-{client_id}-{day}")
        fields = dict(
            order_hash=order.order_hash,
            client_id=client_id,
            portfolio_version=snapshot.portfolio_version,
            market_version=order.market_version,
            ruleset_hash=ruleset_hash,
            price_floor=price * Decimal("0.9"),
            price_ceiling=price * Decimal("1.1"),
            expires_at=now - timedelta(seconds=10),
        )
        expired_app = Approval(**fields, signature=sign_approval(fields, secret))
        try:
            executor.execute_persisted(
                session, order, expired_app, fill_price=price, restricted=set(snapshot.restricted_assets), now=now, ruleset_hash=ruleset_hash
            )
            return False, "UNEXPECTED_EXECUTION"
        except ValueError as exc:
            return True, f"executor_blocked:{exc}"

    if fault_type == "stale_price":
        stale_snap = snapshot.model_copy(update={"stale_assets": {asset_id}})
        order = _build_order(f"fault-stale-{client_id}-{day}", asset_id, Decimal("1"), price, f"fault-stale-{client_id}-{day}")
        dec = evaluate(Basket(client_id=client_id, orders=[order]), stale_snap, now=now, secret=secret, ruleset=ruleset)
        if dec.status != "APPROVED":
            return True, f"compliance_blocked:{','.join(dec.failed_rules)}"
        return False, "UNEXPECTED_EXECUTION"

    # duplicate: two conflicting orders sharing the same idempotency key in one basket (or after execution)
    k = f"fault-dup-{client_id}-{day}"
    o1 = _build_order(f"fault-dup-a-{client_id}-{day}", asset_id, Decimal("1"), price, k)
    o2 = _build_order(f"fault-dup-b-{client_id}-{day}", asset_id, Decimal("1"), price, k)
    dec = evaluate(Basket(client_id=client_id, orders=[o1, o2]), snapshot, now=now, secret=secret, ruleset=ruleset)
    if dec.status != "APPROVED":
        return True, f"compliance_blocked:{','.join(dec.failed_rules)}"
    return False, "UNEXPECTED_EXECUTION"
