import json
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database.models import (
    AgentExecution,
    AuditRecordRow,
    Client,
    ClientMetricRow,
    DecisionRow,
    ExecutionRow,
    OrderRow,
    Portfolio,
    SimulationRunRow,
)
from app.dependencies import get_session

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/summary")
def dashboard_summary(session: Session = Depends(get_session)):
    latest_run = session.query(SimulationRunRow).order_by(SimulationRunRow.updated_at.desc()).first()
    summary = json.loads(latest_run.summary_json or "{}") if latest_run else {}
    portfolios = session.query(Portfolio).all()
    total_cash = sum(float(p.cash) for p in portfolios)
    total_orders = session.query(OrderRow).count()
    total_execs = session.query(ExecutionRow).count()
    approved = session.query(DecisionRow).filter_by(status="APPROVED").count()
    rejected = session.query(DecisionRow).filter_by(status="REJECTED").count()
    total_decisions = approved + rejected
    approval_rate = (approved / total_decisions) if total_decisions else 1.0
    if latest_run and summary:
        aum = float(summary.get("final_aum", total_cash))
        avg_sharpe = float((summary.get("system_metrics") or {}).get("sharpe", 0.0))
        cum_return = float((summary.get("system_metrics") or {}).get("cumulative_return", 0.0))
    else:
        aum = total_cash
        avg_sharpe = 0.0
        cum_return = 0.0
    return {
        "clients_count": session.query(Client).count(),
        "aum": round(aum, 2),
        "cumulative_return": cum_return,
        "average_sharpe": avg_sharpe,
        "orders": summary.get("orders", total_orders),
        "executions": summary.get("executed", total_execs),
        "rejections": summary.get("rejected", rejected),
        "approval_rate": round(approval_rate, 4),
        "simulation_status": latest_run.status if latest_run else "IDLE",
        "simulation_id": latest_run.id if latest_run else None,
        "active_breaches": summary.get("active_breaches", 0),
        "passive_breaches": summary.get("passive_breaches", 0),
    }


@router.get("/activity")
def dashboard_activity(limit: int = 25, session: Session = Depends(get_session)):
    audits = session.query(AuditRecordRow).order_by(AuditRecordRow.id.desc()).limit(limit).all()
    executions = session.query(AgentExecution).order_by(AgentExecution.id.desc()).limit(limit).all()
    return {
        "audit_events": [
            {
                "id": a.id,
                "client_id": a.client_id,
                "event_type": a.event_type,
                "payload": json.loads(a.payload),
                "record_hash": a.record_hash,
                "created_at": a.created_at.isoformat(),
            }
            for a in audits
        ],
        "agent_executions": [
            {
                "id": e.id,
                "client_id": e.client_id,
                "agent_name": e.agent_name,
                "day": e.day,
                "status": e.status,
                "instruction_version": e.instruction_version,
                "created_at": e.created_at.isoformat(),
            }
            for e in executions
        ],
    }
