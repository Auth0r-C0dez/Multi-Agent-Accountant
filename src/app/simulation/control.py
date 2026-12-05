"""Cooperative pause/stop control for in-process simulation runs.

``POST /api/simulation/pause`` and ``/stop`` flip the run row's status column,
but the simulation loop executes synchronously inside the ``/start`` request
thread. A status column alone can never interrupt a loop that is already
running, so the API registers a :class:`threading.Event` here *before* the run
begins and the day loop polls it at every day boundary::

    api/routes/simulation.py  register_run(sim_id)  ->  should_stop=...
    simulator.py              for day in ...: if should_stop(): break

The registry is deliberately process-local: it only describes runs executing in
this process (``workers <= 1``). Shards launched through a
``ProcessPoolExecutor`` cannot observe the parent's events, so
``run_simulation_eval`` passes ``should_stop=None`` down that path.
"""

from __future__ import annotations

import threading

_lock = threading.Lock()
_handles: dict[str, threading.Event] = {}


def register_run(simulation_id: str) -> threading.Event:
    """Reserve the control event for ``simulation_id``, clearing any stale flag."""
    with _lock:
        event = _handles.get(simulation_id)
        if event is None:
            event = threading.Event()
            _handles[simulation_id] = event
        else:
            event.clear()
        return event


def release_run(simulation_id: str) -> None:
    """Drop the control event once the run has left this process."""
    with _lock:
        _handles.pop(simulation_id, None)


def request_stop(simulation_id: str) -> bool:
    """Ask the in-process run to stop at its next day boundary.

    Returns ``True`` when a run was actually listening here, ``False`` when
    nothing is executing for this id (already finished, or running in a worker
    process). Either way the caller still persists the operator's status change.
    """
    with _lock:
        event = _handles.get(simulation_id)
    if event is None:
        return False
    event.set()
    return True


def cancel_requested(simulation_id: str) -> bool:
    """True when a stop has been requested and not yet released."""
    with _lock:
        event = _handles.get(simulation_id)
    return bool(event is not None and event.is_set())
