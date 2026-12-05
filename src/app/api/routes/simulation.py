from datetime import datetime, timezone
import json
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.database.models import SimulationEventRow, SimulationRunRow
from app.dependencies import get_instruction_manager, get_session
from app.instructions.versioning import InstructionManager
from app.simulation.simulator import run_simulation_eval

router = APIRouter(prefix="/api/simulation", tags=["simulation"])


class SimulationStartRequest(BaseModel):
    seed: int = 42
    scenario: str = "default"
    clients: int = Field(default=5, ge=1, le=50)
    days: int = Field(default=20, ge=2, le=504)
    speed: float = Field(default=1.0, gt=0)
    fault_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    stop_after_day: int | None = Field(default=None, ge=1)
    simulation_id: str | None = None


class SimulationControlRequest(BaseModel):
    simulation_id: str | None = None
    days: int | None = None


def _latest_run(session: Session, simulation_id: str | None = None) -> SimulationRunRow | None:
    if simulation_id:
        return session.query(SimulationRunRow).filter_by(id=simulation_id).one_or_none()
    return session.query(SimulationRunRow).order_by(SimulationRunRow.updated_at.desc()).first()


@router.get("/status")
def simulation_status(simulation_id: str | None = None, session: Session = Depends(get_session)):
    row = _latest_run(session, simulation_id)
    if row is None:
        return {"status": "IDLE", "simulation_id": None, "last_committed_day": 0}
    return {
        "simulation_id": row.id,
        "status": row.status,
        "seed": row.seed,
        "scenario": row.scenario,
        "clients": row.client_count,
        "total_days": row.total_days,
        "last_committed_day": row.last_committed_day,
        "fault_rate": row.fault_rate,
        "summary": json.loads(row.summary_json or "{}"),
    }


def _resolved_db_url(session: Session) -> str:
    return session.get_bind().url.render_as_string(hide_password=False)


@router.post("/start")
def simulation_start(
    body: SimulationStartRequest,
    mgr: InstructionManager = Depends(get_instruction_manager),
    session: Session = Depends(get_session),
):
    frozen = mgr.snapshot()
    db_url = _resolved_db_url(session)
    session.close()
    return run_simulation_eval(
        seed=body.seed,
        clients=body.clients,
        days=body.days,
        scenario=body.scenario,
        fault_rate=body.fault_rate,
        simulation_id=body.simulation_id,
        db_url=db_url,
        stop_after_day=body.stop_after_day,
        instruction_snapshot=frozen,
        export_results=False,
    )


@router.post("/pause")
def simulation_pause(body: SimulationControlRequest = SimulationControlRequest(), session: Session = Depends(get_session)):
    row = _latest_run(session, body.simulation_id)
    if row is None:
        raise HTTPException(status_code=404, detail="no simulation run found")
    row.status = "PAUSED"
    row.updated_at = datetime.now(timezone.utc)
    session.commit()
    return {"simulation_id": row.id, "status": row.status, "last_committed_day": row.last_committed_day}


@router.post("/resume")
def simulation_resume(
    body: SimulationControlRequest = SimulationControlRequest(),
    mgr: InstructionManager = Depends(get_instruction_manager),
    session: Session = Depends(get_session),
):
    row = _latest_run(session, body.simulation_id)
    if row is None:
        raise HTTPException(status_code=404, detail="no simulation run found")
    if row.last_committed_day >= row.total_days:
        return json.loads(row.summary_json or "{}")
    db_url = _resolved_db_url(session)
    run_id = row.id
    seed = row.seed
    client_count = row.client_count
    total_days = row.total_days
    scenario = row.scenario
    fault_rate = row.fault_rate
    session.close()
    return run_simulation_eval(
        seed=seed,
        clients=client_count,
        days=total_days,
        scenario=scenario,
        fault_rate=fault_rate,
        resume_from_simulation_id=run_id,
        stop_after_day=body.days,
        db_url=db_url,
        instruction_snapshot=mgr.snapshot(),
        export_results=False,
    )


@router.post("/stop")
def simulation_stop(body: SimulationControlRequest = SimulationControlRequest(), session: Session = Depends(get_session)):
    row = _latest_run(session, body.simulation_id)
    if row is None:
        raise HTTPException(status_code=404, detail="no simulation run found")
    row.status = "STOPPED"
    row.updated_at = datetime.now(timezone.utc)
    session.commit()
    return {"simulation_id": row.id, "status": row.status, "last_committed_day": row.last_committed_day}


@router.post("/reset")
def simulation_reset(body: SimulationControlRequest = SimulationControlRequest(), session: Session = Depends(get_session)):
    if body.simulation_id:
        session.query(SimulationEventRow).filter_by(simulation_id=body.simulation_id).delete()
        session.query(SimulationRunRow).filter_by(id=body.simulation_id).delete()
    else:
        session.query(SimulationEventRow).delete()
        session.query(SimulationRunRow).delete()
    session.commit()
    return {"status": "RESET"}


@router.get("/events")
def simulation_events(simulation_id: str | None = None, limit: int = 100, session: Session = Depends(get_session)):
    q = session.query(SimulationEventRow)
    if simulation_id:
        q = q.filter_by(simulation_id=simulation_id)
    rows = q.order_by(SimulationEventRow.id.desc()).limit(limit).all()
    return {
        "events": [
            {
                "id": r.id,
                "simulation_id": r.simulation_id,
                "day": r.day,
                "event_type": r.event_type,
                "payload": json.loads(r.payload_json),
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/stream")
def simulation_stream(simulation_id: str | None = None, session: Session = Depends(get_session)):
    """Server-Sent Events stream reflecting real persisted simulation state and events."""
    row = _latest_run(session, simulation_id)
    q = session.query(SimulationEventRow)
    if row is not None:
        q = q.filter_by(simulation_id=row.id)
    events = q.order_by(SimulationEventRow.id.desc()).limit(10).all()

    def _event_gen():
        state_payload = {
            "simulation_id": row.id if row else None,
            "status": row.status if row else "IDLE",
            "last_committed_day": row.last_committed_day if row else 0,
        }
        yield f"event: status\ndata: {json.dumps(state_payload)}\n\n"
        for ev in reversed(events):
            yield f"event: {ev.event_type}\ndata: {ev.payload_json}\n\n"

    return StreamingResponse(_event_gen(), media_type="text/event-stream")
