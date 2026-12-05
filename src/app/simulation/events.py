from dataclasses import dataclass

@dataclass(frozen=True)
class SimulationEvent:
    day: int
    event_type: str
    payload: dict
