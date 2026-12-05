from datetime import datetime, timezone
import json
import time
from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, func
from sqlalchemy.orm import Session
from app.database.models import SimulationEventRow, SimulationRunRow
from app.dependencies import get_instruction_manager, get_session
from app.instructions.versioning import InstructionManager
from app.simulation.control import register_run, release_run, request_stop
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


def _live_day(session: Session, row: SimulationRunRow | None) -> int:
    """Committed day as it stands *now*.

    ``SimulationRunRow.last_committed_day`` is only flushed when the run exits,
    so during an in-flight run it lags by the whole run. Day events are committed
    one row per day, which makes them the live source of progress.
    """
    if row is None:
        return 0
    latest = (
        session.query(func.max(SimulationEventRow.day))
        .filter(SimulationEventRow.simulation_id == row.id)
        .scalar()
    )
    return max(row.last_committed_day, int(latest or 0))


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
        "last_committed_day": _live_day(session, row),
        "fault_rate": row.fault_rate,
        "summary": json.loads(row.summary_json or "{}"),
    }


def _resolved_db_url(session: Session) -> str:
    return session.get_bind().url.render_as_string(hide_password=False)


def _predicted_sim_id(body: SimulationStartRequest) -> str:
    """Mirror ``run_simulation_eval``'s id derivation so callers can address a
    run (and attach an SSE stream to it) before it exists."""
    return body.simulation_id or f"sim-s{body.seed}-c{body.clients}-d{body.days}"


@router.post("/start")
def simulation_start(
    body: SimulationStartRequest,
    mgr: InstructionManager = Depends(get_instruction_manager),
    session: Session = Depends(get_session),
):
    frozen = mgr.snapshot()
    db_url = _resolved_db_url(session)
    sim_id = _predicted_sim_id(body)
    session.close()
    # Register the cancellation event before the day loop starts so that a
    # concurrent /pause or /stop can actually interrupt this run.
    control = register_run(sim_id)
    try:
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
            should_stop=control.is_set,
        )
    finally:
        release_run(sim_id)


@router.post("/pause")
def simulation_pause(body: SimulationControlRequest = SimulationControlRequest(), session: Session = Depends(get_session)):
    row = _latest_run(session, body.simulation_id)
    if row is None:
        raise HTTPException(status_code=404, detail="no simulation run found")
    row.status = "PAUSED"
    row.updated_at = datetime.now(timezone.utc)
    session.commit()
    # Persist first, then signal: the day loop reads the row status back when it
    # writes its final summary, and a stale RUNNING would overwrite PAUSED.
    signalled = request_stop(row.id)
    return {
        "simulation_id": row.id,
        "status": row.status,
        "last_committed_day": _live_day(session, row),
        "stop_signalled": signalled,
    }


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
    control = register_run(run_id)
    try:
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
            should_stop=control.is_set,
        )
    finally:
        release_run(run_id)


@router.post("/stop")
def simulation_stop(body: SimulationControlRequest = SimulationControlRequest(), session: Session = Depends(get_session)):
    row = _latest_run(session, body.simulation_id)
    if row is None:
        raise HTTPException(status_code=404, detail="no simulation run found")
    row.status = "STOPPED"
    row.updated_at = datetime.now(timezone.utc)
    session.commit()
    signalled = request_stop(row.id)
    return {
        "simulation_id": row.id,
        "status": row.status,
        "last_committed_day": _live_day(session, row),
        "stop_signalled": signalled,
    }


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


STREAM_TAIL_BUDGET_S = 600.0
STREAM_APPEAR_BUDGET_S = 60.0
STREAM_POLL_INTERVAL_S = 0.5
_LIVE_STATUS = "RUNNING"


def _sse(event_type: str, data) -> str:
    """Serialise one SSE frame (``data`` may already be a JSON string)."""
    payload = data if isinstance(data, str) else json.dumps(data)
    return f"event: {event_type}\ndata: {payload}\n\n"


def _status_payload(run: dict | None, day: int) -> dict:
    return {
        "simulation_id": run["id"] if run else None,
        "status": run["status"] if run else "IDLE",
        "last_committed_day": day,
        "total_days": run["total_days"] if run else 0,
    }


def _detached_event(row: SimulationEventRow) -> dict:
    return {"id": row.id, "event_type": row.event_type, "payload": row.payload_json, "day": row.day or 0}


def _event_frame(ev: dict) -> str:
    return f"id: {ev['id']}\n" + _sse(ev["event_type"], ev["payload"])


def _stream_snapshot(session: Session, simulation_id: str | None, *, after_id: int = 0, limit: int = 10):
    """Read a detached, plain-data snapshot of a run, its events and the live day.

    Everything is copied out of the ORM rows because the stream generator
    outlives the request session — expired/detached attribute access would
    otherwise blow up mid-stream.

    ``after_id > 0`` switches the event window to an incremental catch-up
    (ascending id + LIMIT). Ascending is essential: a DESCending window would
    silently skip rows that fall outside it while a client is reconnecting.

    ``SimulationRunRow.last_committed_day`` is only flushed when the run exits,
    so the committed day is taken from ``MAX(day)`` over the run's day events,
    which are written one row per day.
    """
    row = _latest_run(session, simulation_id)
    run = None if row is None else {"id": row.id, "status": row.status, "total_days": row.total_days}
    sid = simulation_id or (run["id"] if run else None)

    q = session.query(SimulationEventRow)
    if sid:
        q = q.filter_by(simulation_id=sid)
    if after_id > 0:
        rows = (
            q.filter(SimulationEventRow.id > after_id)
            .order_by(SimulationEventRow.id.asc())
            .limit(limit)
            .all()
        )
        events = [_detached_event(r) for r in rows]
    else:
        rows = q.order_by(SimulationEventRow.id.desc()).limit(limit).all()
        events = [_detached_event(r) for r in reversed(rows)]

    day = row.last_committed_day if row is not None else 0
    if sid:
        latest = (
            session.query(func.max(SimulationEventRow.day))
            .filter(SimulationEventRow.simulation_id == sid)
            .scalar()
        )
        day = max(day, int(latest or 0))
    return run, events, sid, day


@router.get("/stream")
def simulation_stream(
    simulation_id: str | None = None,
    last_event_id: str | None = Header(None, alias="Last-Event-ID"),
    session: Session = Depends(get_session),
):
    """Live Server-Sent Events channel for simulation progress.

    Emits, in order:

    1. a ``retry`` hint plus a ``status`` frame describing the current run,
    2. persisted events, each carrying an SSE ``id:``. When the client supplies
       ``Last-Event-ID`` the window becomes an incremental catch-up from that
       id, so reconnects neither duplicate nor skip rows,
    3. while the target run is ``RUNNING``, a database tail: every newly
       committed event plus a refreshed ``status`` frame, polled at
       ``STREAM_POLL_INTERVAL_S``,
    4. a final ``end`` frame carrying the closing ``status`` payload.

    Every exit path ends with ``end``. A client that honours it closes its
    ``EventSource`` instead of reconnecting every ``retry`` milliseconds and
    re-emitting an identical ``status`` frame; a client that ignores it still
    gets correct data, just with the old reconnect behaviour.
    """
    db_url = _resolved_db_url(session)
    resume_after = int(last_event_id) if last_event_id and last_event_id.isdigit() else 0
    run, replay, sid, initial_day = _stream_snapshot(
        session, simulation_id, after_id=resume_after, limit=500 if resume_after else 10
    )
    requested_id = simulation_id or sid
    last_seen = resume_after
    for ev in replay:
        last_seen = max(last_seen, ev["id"])
    day = initial_day

    def _event_gen():
        nonlocal run, last_seen, day
        yield "retry: 2000\n"
        yield _sse("status", _status_payload(run, day))
        for ev in replay:
            yield _event_frame(ev)

        # Either there is nothing to follow (no run, none requested) or the run
        # is already in a terminal state. In both cases we skip the tail and
        # fall through to the single `end` frame below, so the client can close
        # its EventSource instead of reconnecting every `retry` milliseconds and
        # re-logging an identical status frame each time.
        should_tail = not (run is None and requested_id is None) and not (
            run is not None and run["status"] != _LIVE_STATUS
        )
        if should_tail:
            connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
            engine = create_engine(db_url, future=True, connect_args=connect_args)
            started = time.monotonic()
            # The run id may be predicted by the client (see _predicted_sim_id)
            # and therefore not exist yet — give it a moment to appear before
            # giving up.
            appear_deadline = started + (STREAM_APPEAR_BUDGET_S if run is None else 0.0)
            try:
                while time.monotonic() - started < STREAM_TAIL_BUDGET_S:
                    if run is None and time.monotonic() >= appear_deadline:
                        break
                    time.sleep(STREAM_POLL_INTERVAL_S)
                    with Session(engine) as poll_session:
                        cur, fresh, _sid, cur_day = _stream_snapshot(
                            poll_session, requested_id, after_id=last_seen, limit=500
                        )
                    day = max(day, cur_day)
                    for ev in fresh:
                        last_seen = max(last_seen, ev["id"])
                        day = max(day, ev["day"])
                        yield _event_frame(ev)
                    run = cur
                    yield _sse("status", _status_payload(run, day))
                    if run is None:
                        if requested_id is None:
                            break
                        continue
                    if run["status"] != _LIVE_STATUS:
                        break
            finally:
                engine.dispose()

        # Terminal frame: signals the client to close the connection for good.
        yield _sse("end", _status_payload(run, day))

    return StreamingResponse(_event_gen(), media_type="text/event-stream")
