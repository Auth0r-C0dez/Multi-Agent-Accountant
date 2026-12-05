from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import json


def classify_breach(*, caused_by_trade: bool, risk_reducing: bool):
    if not caused_by_trade:
        return "PASSIVE"
    return "ACTIVE_RISK_REDUCING" if risk_reducing else "ACTIVE"


@dataclass(frozen=True)
class PassiveBreachNotice:
    client_id: str
    assets: tuple[str, ...]
    detected_at: datetime
    cure_deadline: datetime
    reason: str


def register_passive_breach(
    client_id: str,
    assets: set[str] | list[str],
    detected_at: datetime,
    cure_days: int = 3,
    reason: str = "market_drift",
) -> PassiveBreachNotice:
    if cure_days <= 0:
        raise ValueError("cure_days must be positive")
    return PassiveBreachNotice(
        client_id=client_id,
        assets=tuple(sorted(set(assets))),
        detected_at=detected_at,
        cure_deadline=detected_at + timedelta(days=cure_days),
        reason=reason,
    )


def is_cure_overdue(cure_deadline: datetime, now: datetime) -> bool:
    return now > cure_deadline


@dataclass(frozen=True)
class CircuitBreakerState:
    client_id: str
    active: bool
    scope: str
    reason: str
    triggered_at: datetime | None = None
    cleared_by: str | None = None
    cleared_at: datetime | None = None


def _append_audit(session, client_id: str, event_type: str, payload: dict, now: datetime) -> None:
    if session is None:
        return
    from app.database.audit_chain import record_hash
    from app.database.models import AuditRecordRow

    previous = (
        session.query(AuditRecordRow)
        .filter_by(client_id=client_id)
        .order_by(AuditRecordRow.id.desc())
        .first()
    )
    prev_hash = previous.record_hash if previous else "0" * 64
    session.add(
        AuditRecordRow(
            client_id=client_id,
            event_type=event_type,
            payload=json.dumps(payload, sort_keys=True, default=str),
            previous_hash=prev_hash,
            record_hash=record_hash(prev_hash, payload),
            created_at=now,
        )
    )
    session.flush()


def trigger_circuit_breaker(
    client_id: str,
    reason: str,
    now: datetime,
    *,
    scope: str = "client",
    session=None,
) -> CircuitBreakerState:
    state = CircuitBreakerState(
        client_id=client_id,
        active=True,
        scope=scope,
        reason=reason,
        triggered_at=now,
    )
    _append_audit(
        session,
        client_id,
        "circuit_breaker_halt",
        {"event": "circuit_breaker_halt", "scope": scope, "reason": reason},
        now,
    )
    return state


def clear_circuit_breaker(
    state: CircuitBreakerState,
    operator_id: str,
    *,
    is_human: bool,
    reason: str,
    now: datetime,
    session=None,
) -> CircuitBreakerState:
    if not is_human or not operator_id or operator_id.startswith("agent:"):
        raise PermissionError("only a human operator may clear a circuit breaker halt")
    cleared = CircuitBreakerState(
        client_id=state.client_id,
        active=False,
        scope=state.scope,
        reason=reason,
        triggered_at=state.triggered_at,
        cleared_by=operator_id,
        cleared_at=now,
    )
    _append_audit(
        session,
        state.client_id,
        "circuit_breaker_clear",
        {
            "event": "circuit_breaker_clear",
            "scope": state.scope,
            "cleared_by": operator_id,
            "reason": reason,
        },
        now,
    )
    return cleared
