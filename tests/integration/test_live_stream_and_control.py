"""Tests for cooperative run control and the live SSE tail.

These cover the behaviour added on top of the original one-shot stream:

* ``app.simulation.control`` — the registry that lets ``/pause`` and ``/stop``
  interrupt a run that is already executing inside the ``/start`` request,
* ``should_stop`` — the day-boundary cancellation hook threaded through
  ``run_simulation_eval``,
* ``GET /api/simulation/stream`` — a real database tail that keeps emitting
  events while a run is ``RUNNING`` instead of closing after a fixed replay.
"""

import json
import threading
import time
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.api.routes.simulation import _stream_snapshot
from app.database.models import Base, ClientMetricRow, SimulationEventRow, SimulationRunRow
from app.dependencies import get_session
from app.main import app
from app.simulation.control import cancel_requested, register_run, release_run, request_stop
from app.simulation.simulator import run_simulation_eval


# --------------------------------------------------------------------------- #
# control registry
# --------------------------------------------------------------------------- #
def test_control_registry_signals_then_releases():
    event = register_run("sim-registry")
    try:
        assert event.is_set() is False
        assert cancel_requested("sim-registry") is False

        # Nothing is listening for an unknown id -> False, never an exception.
        assert request_stop("sim-unknown") is False
        assert cancel_requested("sim-unknown") is False

        assert request_stop("sim-registry") is True
        assert event.is_set() is True
        assert cancel_requested("sim-registry") is True
    finally:
        release_run("sim-registry")

    assert request_stop("sim-registry") is False
    assert cancel_requested("sim-registry") is False


def test_register_run_clears_a_stale_flag():
    register_run("sim-stale")
    request_stop("sim-stale")
    try:
        # A run id that is reused (same seed/clients/days) must start fresh.
        event = register_run("sim-stale")
        assert event.is_set() is False
        assert cancel_requested("sim-stale") is False
    finally:
        release_run("sim-stale")


# --------------------------------------------------------------------------- #
# should_stop inside the day loop
# --------------------------------------------------------------------------- #
def test_should_stop_before_the_first_day_yields_an_empty_paused_run(tmp_path):
    db_url = f"sqlite:///{tmp_path / 'stop_early.db'}"

    summary = run_simulation_eval(
        seed=5,
        clients=3,
        days=12,
        db_url=db_url,
        export_results=False,
        should_stop=lambda: True,
    )

    assert summary["stopped_early"] is True
    assert summary["last_committed_day"] == 0
    assert summary["status"] == "PAUSED"
    # A zero-length run must still produce well-formed metrics rather than
    # blowing up on an empty return series.
    assert summary["system_metrics"]["sharpe"] == 0.0
    assert summary["orders"] == 0


def test_should_stop_truncates_the_run_at_a_day_boundary(tmp_path):
    db_url = f"sqlite:///{tmp_path / 'stop_mid.db'}"
    polls = {"n": 0}

    def stop_after_three_days() -> bool:
        polls["n"] += 1
        return polls["n"] > 3

    summary = run_simulation_eval(
        seed=5,
        clients=3,
        days=12,
        db_url=db_url,
        export_results=False,
        should_stop=stop_after_three_days,
    )

    # The hook is polled once per day, before that day is processed.
    assert summary["stopped_early"] is True
    assert summary["last_committed_day"] == 3
    assert summary["status"] == "PAUSED"
    assert summary["days"] == 12


def test_without_should_stop_the_run_completes(tmp_path):
    db_url = f"sqlite:///{tmp_path / 'full.db'}"

    summary = run_simulation_eval(seed=5, clients=3, days=4, db_url=db_url, export_results=False)

    assert summary["stopped_early"] is False
    assert summary["last_committed_day"] == 4
    assert summary["status"] == "COMPLETED"


def test_a_fresh_start_clears_the_previous_run_output_for_the_same_id(tmp_path):
    """Run ids derive from seed/clients/days, so re-running one is common.

    Without cleanup the second run inherits the first run's day events and
    client metrics, which makes /status and the SSE stream report a committed
    day that was never reached and makes analytics double-count the series.
    """
    db_url = f"sqlite:///{tmp_path / 'rerun.db'}"
    kwargs = dict(
        seed=7,
        clients=3,
        days=5,
        db_url=db_url,
        export_results=False,
        simulation_id="same-id",
    )

    first = run_simulation_eval(**kwargs)
    assert first["last_committed_day"] == 5

    second = run_simulation_eval(**kwargs)
    assert second["last_committed_day"] == 5
    assert second["status"] == "COMPLETED"

    engine = create_engine(db_url, future=True)
    with Session(engine) as session:
        events = session.query(SimulationEventRow).filter_by(simulation_id="same-id").count()
        metrics = session.query(ClientMetricRow).filter_by(simulation_id="same-id").count()
        run = session.query(SimulationRunRow).filter_by(id="same-id").one()

    assert events == 5, "a re-run must not duplicate day events"
    assert metrics == 3 * 5, "a re-run must not duplicate client metrics"
    assert run.last_committed_day == 5


def test_resume_keeps_the_events_it_is_resuming_from(tmp_path):
    """The opposite case: resume must NOT delete what it continues from."""
    db_url = f"sqlite:///{tmp_path / 'resume_keep.db'}"
    common = dict(seed=7, clients=3, db_url=db_url, export_results=False)

    stopped = run_simulation_eval(
        **common, days=8, stop_after_day=4, simulation_id="keep-id"
    )
    assert stopped["status"] == "PAUSED"
    assert stopped["last_committed_day"] == 4

    resumed = run_simulation_eval(
        **common, days=8, resume_from_simulation_id="keep-id"
    )
    assert resumed["status"] == "COMPLETED"
    assert resumed["last_committed_day"] == 8

    engine = create_engine(db_url, future=True)
    with Session(engine) as session:
        events = (
            session.query(SimulationEventRow)
            .filter_by(simulation_id="keep-id")
            .order_by(SimulationEventRow.day.asc())
            .all()
        )
        metrics = session.query(ClientMetricRow).filter_by(simulation_id="keep-id").count()

    assert [e.day for e in events] == list(range(1, 9)), "resume continues, never restarts"
    assert metrics == 3 * 8


# --------------------------------------------------------------------------- #
# incremental stream window
# --------------------------------------------------------------------------- #
def test_incremental_stream_window_is_gap_free(tmp_path):
    """Ascending id + LIMIT must resume exactly where the last window ended."""
    db_path = tmp_path / "window.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionFactory = sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)

    with SessionFactory() as session:
        # A foreign event first, so this run's ids start above 0: the very first
        # window (after_id == 0) is deliberately the "recent tail" DESCending
        # window, and only after_id > 0 selects incremental catch-up mode.
        session.add(
            SimulationEventRow(
                simulation_id="other-run",
                day=1,
                event_type="day_completed",
                payload_json=json.dumps({"day": 1}),
                created_at=now,
            )
        )
        session.add(
            SimulationRunRow(
                id="window-run",
                seed=1,
                scenario="default",
                client_count=2,
                total_days=30,
                created_at=now,
                updated_at=now,
            )
        )
        for day in range(1, 31):
            session.add(
                SimulationEventRow(
                    simulation_id="window-run",
                    day=day,
                    event_type="day_completed",
                    payload_json=json.dumps({"day": day}),
                    created_at=now,
                )
            )
        session.commit()

    with SessionFactory() as session:
        first_id = (
            session.query(SimulationEventRow)
            .filter_by(simulation_id="window-run")
            .order_by(SimulationEventRow.id.asc())
            .first()
            .id
        )
        # The default (after_id == 0) window is a bounded recent-tail view.
        _run, recent, _sid, _day = _stream_snapshot(session, "window-run", limit=10)
    assert [ev["day"] for ev in recent] == list(range(21, 31)), "recent window is ascending and bounded"

    seen: list[int] = []
    cursor = first_id - 1  # > 0 -> incremental catch-up mode
    for _ in range(10):  # walk the whole run in deliberately small windows
        with SessionFactory() as session:
            _run, events, _sid, day = _stream_snapshot(
                session, "window-run", after_id=cursor, limit=7
            )
        if not events:
            break
        for ev in events:
            assert ev["id"] > cursor, "window must never repeat an already-sent id"
            seen.append(ev["day"])
            cursor = ev["id"]

    assert seen == list(range(1, 31)), "ascending windows must cover every event exactly once"

    with SessionFactory() as session:
        _run, _events, _sid, day = _stream_snapshot(session, "window-run")
    assert day == 30, "committed day comes from the day events, not the stale run row"


# --------------------------------------------------------------------------- #
# live SSE tail
# --------------------------------------------------------------------------- #
def _client_for(tmp_path):
    db_path = tmp_path / "sse.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionFactory = sessionmaker(engine, expire_on_commit=False)

    def override_session():
        with SessionFactory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    return TestClient(app), SessionFactory


def test_sse_stream_tails_events_until_the_run_finishes(tmp_path):
    """A RUNNING run keeps the stream open and delivers events as they land."""
    client, SessionFactory = _client_for(tmp_path)
    now = datetime.now(timezone.utc)
    run_id = "sse-live-run"
    expected_days = 4

    with SessionFactory() as session:
        session.add(
            SimulationRunRow(
                id=run_id,
                seed=42,
                scenario="default",
                client_count=3,
                total_days=10,
                status="RUNNING",
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()

    def pump():
        # Let the request take its initial snapshot while the run is live and
        # empty, so every event below can only arrive via the tail.
        time.sleep(0.6)
        for day in range(1, expected_days + 1):
            with SessionFactory() as session:
                session.add(
                    SimulationEventRow(
                        simulation_id=run_id,
                        day=day,
                        event_type="day_completed",
                        payload_json=json.dumps({"day": day, "clients": 3, "regime": "calm"}),
                        created_at=datetime.now(timezone.utc),
                    )
                )
                session.commit()
            time.sleep(0.2)
        with SessionFactory() as session:
            row = session.query(SimulationRunRow).filter_by(id=run_id).one()
            row.status = "COMPLETED"
            row.last_committed_day = expected_days
            session.commit()

    thread = threading.Thread(target=pump, daemon=True)
    thread.start()
    try:
        res = client.get("/api/simulation/stream", params={"simulation_id": run_id})
    finally:
        thread.join(timeout=10)
        app.dependency_overrides.pop(get_session, None)

    assert res.status_code == 200
    assert "text/event-stream" in res.headers["content-type"]
    body = res.text

    # Handshake: retry hint + a status frame that already knows the run.
    assert "retry: 2000" in body
    assert "event: status" in body
    assert run_id in body

    # The tail, not a pre-baked replay, must deliver the events.
    assert body.count("event: day_completed") >= expected_days
    assert "id: " in body, "events must carry SSE ids so reconnects can resume"

    # The stream closes itself once the run leaves RUNNING, reporting the
    # final day rather than the 0 the run row held at connect time.
    assert body.rindex("event: status") < body.rindex('"status": "COMPLETED"')
    assert f'"last_committed_day": {expected_days}' in body

    # ...and says so explicitly, so the client closes instead of reconnecting
    # every `retry` ms and re-logging the same status frame.
    assert "event: end" in body
    assert body.rindex("event: end") > body.rindex("event: status")


def test_sse_stream_closes_immediately_for_a_finished_run(tmp_path):
    """A terminal snapshot must not open an infinite tail."""
    client, SessionFactory = _client_for(tmp_path)
    now = datetime.now(timezone.utc)
    run_id = "sse-done-run"

    with SessionFactory() as session:
        session.add(
            SimulationRunRow(
                id=run_id,
                seed=1,
                scenario="default",
                client_count=2,
                total_days=5,
                last_committed_day=5,
                status="COMPLETED",
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            SimulationEventRow(
                simulation_id=run_id,
                day=5,
                event_type="day_completed",
                payload_json=json.dumps({"day": 5}),
                created_at=now,
            )
        )
        session.commit()

    started = time.monotonic()
    try:
        res = client.get("/api/simulation/stream", params={"simulation_id": run_id})
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert res.status_code == 200
    assert "event: day_completed" in res.text
    # A terminal snapshot must announce itself so the client stops reconnecting.
    assert "event: end" in res.text
    assert time.monotonic() - started < 5, "a finished run must not be tailed"


def test_stop_endpoint_reports_whether_a_live_run_was_signalled(tmp_path):
    client, SessionFactory = _client_for(tmp_path)
    now = datetime.now(timezone.utc)
    with SessionFactory() as session:
        session.add(
            SimulationRunRow(
                id="stopped-run",
                seed=1,
                scenario="default",
                client_count=2,
                total_days=5,
                last_committed_day=2,
                status="COMPLETED",
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()

    try:
        res = client.post("/api/simulation/stop", json={"simulation_id": "stopped-run"})
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert res.status_code == 200
    payload = res.json()
    assert payload["simulation_id"] == "stopped-run"
    assert payload["status"] == "STOPPED"
    assert payload["last_committed_day"] == 2
    # No run is executing in this process, so nothing could be signalled.
    assert payload["stop_signalled"] is False
