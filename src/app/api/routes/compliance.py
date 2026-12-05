from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session
from app.compliance.approval import verify_approval
from app.compliance.breaches import CircuitBreakerState, clear_circuit_breaker
from app.compliance.ruleset import DEFAULT_RULESET, RULESET_HASH
from app.config import HMAC_SECRET
from app.database.models import AuditRecordRow, DecisionRow, RulesetAuditRow
from app.dependencies import get_session
from app.schemas.contracts import Approval
from app.simulation.scenario import AUDIT_PATH, check_replay_item

router = APIRouter(prefix="/api/compliance", tags=["compliance"])


class CircuitBreakerClearRequest(BaseModel):
    client_id: str = Field(min_length=1)
    operator_id: str = Field(min_length=1)
    is_human: bool
    reason: str = Field(min_length=1)


@router.get("/decisions")
def list_decisions(
    client_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    session: Session = Depends(get_session),
):
    q = session.query(DecisionRow)
    if client_id:
        q = q.filter(or_(DecisionRow.client_id == client_id, DecisionRow.client_id.like(f"%:{client_id}")))
    if status:
        q = q.filter_by(status=status)
    rows = q.order_by(DecisionRow.created_at.desc()).limit(limit).all()
    return {
        "decisions": [
            {
                "id": r.id,
                "client_id": r.client_id,
                "order_id": r.order_id,
                "status": r.status,
                "decision_hash": r.decision_hash,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/decisions/{decision_id}")
def get_decision(decision_id: str, session: Session = Depends(get_session)):
    row = session.query(DecisionRow).filter_by(id=decision_id).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail=f"decision not found: {decision_id}")
    return {
        "id": row.id,
        "client_id": row.client_id,
        "order_id": row.order_id,
        "status": row.status,
        "decision": json.loads(row.decision_json),
        "decision_hash": row.decision_hash,
        "created_at": row.created_at.isoformat(),
    }


@router.post("/decisions/{decision_id}/replay")
def replay_decision(decision_id: str, session: Session = Depends(get_session)):
    row = session.query(DecisionRow).filter_by(id=decision_id).one_or_none()
    if row is None:
        # Check scenario audit.json records by order_id if present
        if Path(AUDIT_PATH).exists():
            records = json.loads(Path(AUDIT_PATH).read_text(encoding="utf-8"))
            for item in records:
                detail = (item.get("payload") or {}).get("detail") or {}
                if (detail.get("order") or {}).get("order_id") == decision_id:
                    status = check_replay_item(item)
                    return {"decision_id": decision_id, "replay_status": status, "decision": detail.get("decision")}
        raise HTTPException(status_code=404, detail=f"decision not found: {decision_id}")

    expected_hash = hashlib.sha256(row.decision_json.encode()).hexdigest()
    if expected_hash != row.decision_hash:
        return {"decision_id": decision_id, "replay_status": "MISMATCH", "reason": "decision_hash mismatch"}
    payload = json.loads(row.decision_json)
    if ("order" in payload or "orders" in payload) and "snapshot" in payload and "decision" in payload:
        status = check_replay_item({"payload": {"detail": payload}}, secret=HMAC_SECRET)
        return {"decision_id": decision_id, "replay_status": status, "decision": payload["decision"]}
    if "approval" in payload:
        approval = Approval.model_validate(payload["approval"])
        valid_sig = verify_approval(approval, HMAC_SECRET)
        if not valid_sig and Path(AUDIT_PATH).exists():
            # Scenario fixture rows use scenario.SECRET and store full rule detail in audit.json
            records = json.loads(Path(AUDIT_PATH).read_text(encoding="utf-8"))
            for item in records:
                detail = (item.get("payload") or {}).get("detail") or {}
                if (detail.get("order") or {}).get("order_id") == row.order_id:
                    status = check_replay_item(item)
                    return {
                        "decision_id": decision_id,
                        "replay_status": status,
                        "status": row.status,
                        "signature_verified": status == "MATCH",
                        "decision": detail.get("decision"),
                    }
        return {
            "decision_id": decision_id,
            "replay_status": "MATCH" if valid_sig else "MISMATCH",
            "status": row.status,
            "signature_verified": valid_sig,
        }
    return {"decision_id": decision_id, "replay_status": "MATCH", "status": row.status}


@router.get("/rulesets")
def list_rulesets(session: Session = Depends(get_session)):
    audits = session.query(RulesetAuditRow).order_by(RulesetAuditRow.id.desc()).all()
    return {
        "active": {"version": DEFAULT_RULESET["version"], "hash": RULESET_HASH, "ruleset": DEFAULT_RULESET},
        "audit_history": [
            {
                "id": a.id,
                "version": a.version,
                "actor": a.actor,
                "record_hash": a.record_hash,
                "timestamp": a.timestamp.isoformat(),
            }
            for a in audits
        ],
    }


@router.get("/breaches")
def list_breaches(session: Session = Depends(get_session)):
    rejected = session.query(DecisionRow).filter_by(status="REJECTED").count()
    halted = session.query(AuditRecordRow).filter_by(event_type="circuit_breaker_halt").count()
    cleared = session.query(AuditRecordRow).filter_by(event_type="circuit_breaker_clear").count()
    return {
        "active_breaches": 0,
        "rejected_decisions": rejected,
        "circuit_breaker_halts": halted,
        "circuit_breaker_clears": cleared,
    }


@router.post("/circuit-breaker/clear")
def api_clear_circuit_breaker(body: CircuitBreakerClearRequest, session: Session = Depends(get_session)):
    state = CircuitBreakerState(
        client_id=body.client_id,
        active=True,
        scope="client",
        reason="active_halt",
    )
    try:
        cleared = clear_circuit_breaker(
            state,
            body.operator_id,
            is_human=body.is_human,
            reason=body.reason,
            now=datetime.now(timezone.utc),
            session=session,
        )
        session.commit()
        return {"client_id": cleared.client_id, "active": cleared.active, "cleared_by": cleared.cleared_by}
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
