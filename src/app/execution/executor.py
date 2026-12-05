from datetime import date, datetime, time, timezone
from decimal import Decimal
import hashlib
import json
from threading import RLock
from uuid import uuid4
from app.compliance.approval import verify_approval
from app.compliance.order_hash import order_hash
from app.compliance.ruleset import RULESET_HASH
from app.config import HMAC_SECRET
from app.schemas.contracts import Approval, Order


class Executor:
    def __init__(
        self,
        client_id,
        cash,
        quantities=None,
        version=0,
        secret=HMAC_SECRET,
        ruleset_hash=RULESET_HASH,
    ):
        self.client_id = client_id
        self.cash = cash
        self.quantities = quantities or {}
        self.version = version
        self.secret = secret
        self.expected_ruleset_hash = ruleset_hash
        self.seen = set()
        self.lock = RLock()
        self.ledger = []

    def execute(
        self,
        order: Order,
        approval: Approval,
        *,
        fill_price: Decimal,
        restricted: set[str],
        now=None,
        quarantined: set[str] | None = None,
        ruleset_hash: str | None = None,
    ):
        with self.lock:
            now = now or datetime.now(timezone.utc)
            if order.client_id != self.client_id:
                raise ValueError("client ownership mismatch")
            key = (order.client_id, order.idempotency_key)
            if key in self.seen:
                return "DUPLICATE_NOOP"
            if not isinstance(approval, Approval):
                raise ValueError("approval required")
            if approval.client_id != self.client_id:
                raise ValueError("client ownership mismatch")
            if not verify_approval(approval, self.secret):
                raise ValueError("invalid approval signature")
            if approval.expires_at <= now:
                raise ValueError("approval expired")
            if (
                order.order_hash != approval.order_hash
                or order.asset_id in restricted
                or order.asset_id in (quarantined or set())
            ):
                raise ValueError("order integrity, restriction, or quarantine failure")
            expected_ruleset = ruleset_hash or self.expected_ruleset_hash
            if (
                order.ruleset_hash != expected_ruleset
                or approval.ruleset_hash != expected_ruleset
                or order.market_version != approval.market_version
            ):
                raise ValueError("order version mismatch")
            if order.order_hash != order_hash(order):
                raise ValueError("tampered order hash")
            if order.portfolio_version != self.version or approval.portfolio_version != self.version:
                raise ValueError("stale portfolio version")
            fill_price = Decimal(str(fill_price))
            if (
                not fill_price.is_finite()
                or fill_price <= 0
                or not approval.price_floor <= fill_price <= approval.price_ceiling
            ):
                raise ValueError("fill outside approved price band")
            if order.side == "BUY" and order.quantity * (fill_price - order.limit_price) > order.slippage_cap:
                raise ValueError("buy fill exceeds slippage cap")
            if order.side == "SELL" and order.quantity * (order.limit_price - fill_price) > order.slippage_cap:
                raise ValueError("sell fill exceeds slippage cap")
            notional = order.quantity * fill_price
            if order.side == "BUY":
                worst_case = order.quantity * order.limit_price + order.fee + order.slippage_cap
                if self.cash < worst_case:
                    raise ValueError("insufficient cash")
                self.cash -= notional + order.fee
                self.quantities[order.asset_id] = self.quantities.get(order.asset_id, Decimal(0)) + order.quantity
            else:
                if notional < order.fee:
                    raise ValueError("fee exceeds sell proceeds")
                if self.quantities.get(order.asset_id, Decimal(0)) < order.quantity:
                    raise ValueError("insufficient holdings")
                self.quantities[order.asset_id] -= order.quantity
                self.cash += notional - order.fee
            self.ledger.append((order.asset_id, order.side, order.quantity, fill_price, order.fee))
            self.seen.add(key)
            self.version += 1
            return "EXECUTED"

    def execute_persisted(
        self,
        session,
        order: Order,
        approval: Approval,
        *,
        fill_price: Decimal,
        restricted: set[str],
        now: datetime,
        quarantined: set[str] | None = None,
        fill_quantity: Decimal | None = None,
        settle_on: date | None = None,
        ruleset_hash: str | None = None,
        decision_metadata: dict | None = None,
    ):
        """One savepoint inside the caller transaction; all writes roll back together."""
        with self.lock:
            prior = (self.cash, self.version, dict(self.quantities))
            savepoint = session.begin_nested()
            try:
                result = self._execute_persisted(
                    session,
                    order,
                    approval,
                    fill_price=fill_price,
                    restricted=restricted,
                    now=now,
                    quarantined=quarantined or set(),
                    fill_quantity=fill_quantity,
                    settle_on=settle_on,
                    expected_ruleset=ruleset_hash or self.expected_ruleset_hash,
                    decision_metadata=decision_metadata,
                )
                savepoint.commit()
                return result
            except Exception:
                if savepoint.is_active:
                    savepoint.rollback()
                # Flush failures can invalidate the outer transaction as well;
                # ordinary validation failures roll back only the execution savepoint.
                if not session.is_active:
                    session.rollback()
                self.cash, self.version, self.quantities = prior
                raise

    def execute_basket_persisted(
        self,
        session,
        orders,
        approvals,
        *,
        fill_prices,
        restricted,
        now,
        quarantined=None,
        ruleset_hash: str | None = None,
        decision_metadata: dict[str, dict] | None = None,
    ):
        """Execute a compliant basket atomically against one locked starting version."""
        if not orders or len(orders) != len(approvals) or len(orders) != len(fill_prices):
            raise ValueError("basket orders, approvals, and fills must be nonempty and aligned")
        from app.database.models import Holding, Portfolio

        with self.lock:
            prior = (self.cash, self.version, dict(self.quantities))
            savepoint = session.begin_nested()
            try:
                portfolio = (
                    session.query(Portfolio)
                    .filter_by(client_id=self.client_id)
                    .with_for_update()
                    .one_or_none()
                )
                if portfolio is None:
                    raise ValueError("portfolio not found")
                starting_version = portfolio.version
                outcomes = []
                for order, approval, fill_price in zip(orders, approvals, fill_prices):
                    result = self._execute_persisted(
                        session,
                        order,
                        approval,
                        fill_price=fill_price,
                        restricted=restricted,
                        now=now,
                        quarantined=quarantined or set(),
                        fill_quantity=None,
                        settle_on=None,
                        expected_version=starting_version,
                        increment_version=False,
                        expected_ruleset=ruleset_hash or self.expected_ruleset_hash,
                        decision_metadata=(decision_metadata or {}).get(order.order_id),
                    )
                    outcomes.append(result)
                if any(result in ("EXECUTED", "PARTIAL") for result in outcomes):
                    portfolio.version = starting_version + 1
                session.flush()
                self.cash = Decimal(portfolio.cash)
                self.version = portfolio.version
                for order in orders:
                    holding = (
                        session.query(Holding)
                        .filter_by(portfolio_id=portfolio.id, asset_id=order.asset_id)
                        .one_or_none()
                    )
                    if holding is not None:
                        self.quantities[order.asset_id] = Decimal(holding.quantity)
                savepoint.commit()
                return outcomes
            except Exception:
                if savepoint.is_active:
                    savepoint.rollback()
                if not session.is_active:
                    session.rollback()
                self.cash, self.version, self.quantities = prior
                raise

    def _execute_persisted(
        self,
        session,
        order,
        approval,
        *,
        fill_price,
        restricted,
        now,
        quarantined,
        fill_quantity,
        settle_on,
        expected_version=None,
        increment_version=True,
        expected_ruleset=None,
        decision_metadata=None,
    ):
        from app.database.audit_chain import record_hash
        from app.database.models import (
            AuditRecordRow,
            DecisionRow,
            ExecutionRow,
            Holding,
            LedgerPosting,
            OrderRow,
            Portfolio,
            SettlementRow,
        )
        from app.execution.settlement import settlement_date

        if order.client_id != self.client_id:
            raise ValueError("client ownership mismatch")
        portfolio = (
            session.query(Portfolio)
            .filter_by(client_id=order.client_id)
            .with_for_update()
            .one_or_none()
        )
        duplicate = (
            session.query(OrderRow)
            .filter_by(client_id=order.client_id, idempotency_key=order.idempotency_key)
            .first()
        )
        if duplicate:
            if duplicate.order_hash != order.order_hash:
                raise ValueError("idempotency key reused with different order")
            return "DUPLICATE_NOOP"
        if not isinstance(approval, Approval):
            raise ValueError("approval required")
        if portfolio is None or approval.client_id != self.client_id:
            raise ValueError("client ownership mismatch")
        if not verify_approval(approval, self.secret) or approval.expires_at <= now:
            raise ValueError("invalid or expired approval")
        if order.order_hash != approval.order_hash or order.order_hash != order_hash(order):
            raise ValueError("tampered order hash")
        if order.asset_id in restricted:
            raise ValueError("restricted asset")
        if order.asset_id in quarantined:
            raise ValueError("quarantined asset")
        ruleset_target = expected_ruleset or self.expected_ruleset_hash
        if order.ruleset_hash != ruleset_target or approval.ruleset_hash != ruleset_target:
            raise ValueError("ruleset mismatch")
        expected = portfolio.version if expected_version is None else expected_version
        if order.portfolio_version != expected or approval.portfolio_version != expected or portfolio.version != expected:
            raise ValueError("stale portfolio version")
        if order.market_version != approval.market_version:
            raise ValueError("market version mismatch")
        try:
            fill_price = Decimal(str(fill_price))
        except (TypeError, ValueError, ArithmeticError) as exc:
            raise ValueError("missing or invalid price") from exc
        if not order.limit_price.is_finite() or order.limit_price <= 0 or not fill_price.is_finite() or fill_price <= 0:
            raise ValueError("missing or invalid price")
        if not approval.price_floor <= fill_price <= approval.price_ceiling:
            raise ValueError("fill outside approved price band")
        qty = order.quantity if fill_quantity is None else Decimal(fill_quantity)
        if not qty.is_finite() or qty <= 0 or qty > order.quantity:
            raise ValueError("invalid fill quantity")
        prorated_slippage_cap = order.slippage_cap * (qty / order.quantity)
        if order.side == "BUY" and qty * (fill_price - order.limit_price) > prorated_slippage_cap:
            raise ValueError("buy fill exceeds slippage cap")
        if order.side == "SELL" and qty * (order.limit_price - fill_price) > prorated_slippage_cap:
            raise ValueError("sell fill exceeds slippage cap")
        holding = (
            session.query(Holding)
            .filter_by(portfolio_id=portfolio.id, asset_id=order.asset_id)
            .with_for_update()
            .one_or_none()
        )
        held = holding.quantity if holding else Decimal(0)
        notional = qty * fill_price
        fee = order.fee * (qty / order.quantity)
        if order.side == "BUY":
            worst = qty * order.limit_price + fee + prorated_slippage_cap
            if portfolio.cash < worst:
                raise ValueError("insufficient cash")
            portfolio.cash -= notional + fee
            if holding is None:
                holding = Holding(portfolio_id=portfolio.id, asset_id=order.asset_id, quantity=qty, version=0)
                session.add(holding)
            else:
                holding.quantity += qty
                holding.version += 1
            cash_account = "cash"
            cash_posting = -notional - fee
            asset_posting = notional
        else:
            if notional < fee:
                raise ValueError("fee exceeds sell proceeds")
            if held < qty:
                raise ValueError("insufficient holdings")
            holding.quantity -= qty
            holding.version += 1
            due_day = settle_on or settlement_date(now.date(), 1)
            due_dt = datetime.combine(due_day, time.min, tzinfo=timezone.utc)
            cash_account = "unsettled_proceeds"
            cash_posting = notional - fee
            asset_posting = -notional
            session.add(
                SettlementRow(
                    id=f"settlement-{order.order_id}",
                    client_id=order.client_id,
                    portfolio_id=portfolio.id,
                    order_id=order.order_id,
                    amount=notional - fee,
                    due_date=due_dt,
                    settled=False,
                )
            )
        if increment_version:
            portfolio.version += 1
        status = "EXECUTED" if qty == order.quantity else "PARTIAL"
        session.add(
            OrderRow(
                id=order.order_id,
                client_id=order.client_id,
                idempotency_key=order.idempotency_key,
                order_hash=order.order_hash,
                status=status,
            )
        )
        session.flush()
        decision_payload = {"status": "APPROVED", "approval": approval.model_dump(mode="json")}
        if decision_metadata:
            decision_payload.update(decision_metadata)
        decision_json = json.dumps(decision_payload, sort_keys=True)
        decision_hash = hashlib.sha256(decision_json.encode()).hexdigest()
        session.add(
            DecisionRow(
                id=f"decision-{order.order_id}",
                client_id=order.client_id,
                order_id=order.order_id,
                status="APPROVED",
                decision_json=decision_json,
                decision_hash=decision_hash,
                created_at=now,
            )
        )
        execution_id = f"execution-{uuid4().hex}"
        session.add(
            ExecutionRow(
                id=execution_id,
                client_id=order.client_id,
                order_id=order.order_id,
                quantity=qty,
                fill_price=fill_price,
                fee=fee,
                created_at=now,
            )
        )
        transaction_id = order.idempotency_key
        session.add_all(
            [
                LedgerPosting(
                    client_id=order.client_id,
                    order_id=order.order_id,
                    account=cash_account,
                    amount=cash_posting,
                    transaction_id=transaction_id,
                ),
                LedgerPosting(
                    client_id=order.client_id,
                    order_id=order.order_id,
                    account="asset",
                    amount=asset_posting,
                    transaction_id=transaction_id,
                ),
                LedgerPosting(
                    client_id=order.client_id,
                    order_id=order.order_id,
                    account="fees",
                    amount=fee,
                    transaction_id=transaction_id,
                ),
            ]
        )
        session.flush()
        previous = (
            session.query(AuditRecordRow)
            .filter_by(client_id=order.client_id)
            .order_by(AuditRecordRow.id.desc())
            .first()
        )
        prev_hash = previous.record_hash if previous else "0" * 64
        audit_payload = {
            "event": "trade_executed",
            "order_id": order.order_id,
            "order_hash": order.order_hash,
            "execution_id": execution_id,
            "quantity": str(qty),
            "fill_price": str(fill_price),
            "status": status,
        }
        session.add(
            AuditRecordRow(
                client_id=order.client_id,
                event_type="execution",
                payload=json.dumps(audit_payload, sort_keys=True),
                previous_hash=prev_hash,
                record_hash=record_hash(prev_hash, audit_payload),
                created_at=now,
            )
        )
        session.flush()
        self.cash = Decimal(portfolio.cash)
        self.version = portfolio.version
        self.quantities[order.asset_id] = Decimal(holding.quantity)
        return status
