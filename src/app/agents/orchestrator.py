from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import perf_counter
from typing import Any, Callable
from app.agents.message_protocol import make_message
from app.schemas.contracts import (
    AgentInput,
    AgentMessage,
    AgentOutput,
    ComplianceInput,
    ComplianceOutput,
    ExecutionInput,
    ExecutionOutput,
    MarketInput,
    MarketOutput,
    MonitoringInput,
    MonitoringOutput,
    OptimizationInput,
    OptimizationOutput,
    ProfilingInput,
    ProfilingOutput,
    RiskInput,
    RiskOutput,
)

PIPELINE_ORDER: tuple[str, ...] = (
    "profiling",
    "market",
    "optimization",
    "risk",
    "compliance",
    "execution",
    "monitoring",
)

AGENT_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    "profiling": (),
    "market": (),
    "optimization": ("profiling", "market"),
    "risk": ("market", "optimization"),
    "compliance": ("profiling", "market", "optimization", "risk"),
    "execution": ("compliance",),
    "monitoring": ("execution",),
}

IDEMPOTENT_AGENTS: frozenset[str] = frozenset(
    {"profiling", "market", "optimization", "risk", "compliance", "monitoring"}
)

INPUT_SCHEMAS: dict[str, type[AgentInput]] = {
    "profiling": ProfilingInput,
    "market": MarketInput,
    "optimization": OptimizationInput,
    "risk": RiskInput,
    "compliance": ComplianceInput,
    "execution": ExecutionInput,
    "monitoring": MonitoringInput,
}

OUTPUT_SCHEMAS: dict[str, type[AgentOutput]] = {
    "profiling": ProfilingOutput,
    "market": MarketOutput,
    "optimization": OptimizationOutput,
    "risk": RiskOutput,
    "compliance": ComplianceOutput,
    "execution": ExecutionOutput,
    "monitoring": MonitoringOutput,
}


@dataclass(frozen=True)
class AgentRegistry:
    agents: tuple[Any, ...]

    def __post_init__(self) -> None:
        names = [agent.name for agent in self.agents]
        if len(names) != len(set(names)):
            raise ValueError("duplicate agent names in registry")
        seen: set[str] = set()
        standard_present = set(names) & set(PIPELINE_ORDER)
        for name in names:
            if name in AGENT_DEPENDENCIES:
                missing_deps = [
                    dep for dep in AGENT_DEPENDENCIES[name]
                    if dep in standard_present and dep not in seen
                ]
                if missing_deps:
                    raise ValueError(f"agent '{name}' depends on {missing_deps} running earlier")
            seen.add(name)


@dataclass
class FrozenInstructionSnapshot:
    versions: dict[str, str] = field(default_factory=dict)
    parameters: dict[str, dict[str, Any]] = field(default_factory=dict)

    def version_for(self, agent_name: str, default: str = "1") -> str:
        return self.versions.get(agent_name, default)


class Orchestrator:
    def __init__(
        self,
        agents,
        persist_execution: Callable[..., Any],
        *,
        timeouts: dict[str, float] | None = None,
        max_retries: int = 1,
        instruction_snapshot: FrozenInstructionSnapshot | None = None,
        audit_callback: Callable[[str, str, int, dict[str, Any]], None] | None = None,
    ):
        self.registry = AgentRegistry(tuple(agents))
        self.agents = list(self.registry.agents)
        self.persist_execution = persist_execution
        self.timeouts = dict(timeouts or {})
        self.max_retries = max(0, int(max_retries))
        self.instruction_snapshot = instruction_snapshot or FrozenInstructionSnapshot()
        self.audit_callback = audit_callback
        self.messages: list[AgentMessage] = []

    def _validate_input(self, agent_name: str, kwargs: dict[str, Any]) -> AgentInput:
        schema = INPUT_SCHEMAS.get(agent_name, AgentInput)
        return schema(**kwargs)

    def _validate_output(self, agent_name: str, out: Any) -> AgentOutput:
        schema = OUTPUT_SCHEMAS.get(agent_name, AgentOutput)
        if isinstance(out, schema):
            return out
        if isinstance(out, AgentOutput):
            return schema.model_validate(out.model_dump())
        if isinstance(out, dict):
            return schema.model_validate(out)
        raise TypeError(f"agent '{agent_name}' returned invalid output type {type(out).__name__}")

    def run_day(self, client_id: str, simulation_id: str, day: int, snapshot_version: str, payload: dict[str, Any]):
        if not client_id:
            raise ValueError("client_id is required for isolated orchestration")
        if payload.get("client_id") is not None and payload.get("client_id") != client_id:
            raise ValueError("cross-client payload mismatch")
        outputs: dict[str, dict[str, Any]] = {}
        # Shallow isolated client context so agents cannot mutate caller's shared dict across clients.
        client_payload = dict(payload)
        client_payload.setdefault("client_id", client_id)

        for agent in self.agents:
            instruction_version = self.instruction_snapshot.version_for(
                agent.name, getattr(agent, "instruction_version", "1")
            )
            agent_params = self.instruction_snapshot.parameters.get(agent.name)
            merged_payload = {**client_payload, **outputs}
            if agent_params is not None:
                merged_payload.setdefault("instruction_parameters", dict(agent_params))
            inp = self._validate_input(
                agent.name,
                dict(
                    client_id=client_id,
                    simulation_id=simulation_id,
                    day=day,
                    snapshot_version=snapshot_version,
                    payload=merged_payload,
                ),
            )
            attempts_allowed = 1 + (self.max_retries if agent.name in IDEMPOTENT_AGENTS else 0)
            timeout_limit = self.timeouts.get(agent.name)
            last_exc: Exception | None = None
            for attempt in range(attempts_allowed):
                started = perf_counter()
                try:
                    raw_out = agent.run(inp)
                    elapsed = perf_counter() - started
                    if timeout_limit is not None and elapsed > timeout_limit:
                        raise TimeoutError(
                            f"{agent.name} exceeded timeout ({elapsed:.4f}s > {timeout_limit:.4f}s)"
                        )
                    out = self._validate_output(agent.name, raw_out)
                    if out.status != "SUCCEEDED":
                        raise RuntimeError(out.error or f"{agent.name} failed")
                    outputs[agent.name] = out.payload
                    self.persist_execution(
                        agent.name,
                        client_id,
                        day,
                        instruction_version,
                        "SUCCEEDED",
                        inp.model_dump(),
                        out.model_dump(),
                        datetime.now(timezone.utc),
                    )
                    self.messages.append(
                        make_message(
                            simulation_id=simulation_id,
                            client_id=client_id,
                            agent_name=agent.name,
                            task_id=f"{simulation_id}:{client_id}:{day}:{agent.name}",
                            input_version=str(snapshot_version),
                            output_version=str(instruction_version),
                            status="SUCCEEDED",
                            payload=out.payload,
                        )
                    )
                    if self.audit_callback is not None:
                        self.audit_callback(
                            client_id,
                            f"agent_{agent.name}_succeeded",
                            day,
                            {"agent": agent.name, "instruction_version": instruction_version, "attempt": attempt + 1},
                        )
                    last_exc = None
                    break
                except Exception as exc:
                    last_exc = exc
                    if attempt + 1 < attempts_allowed:
                        continue
            if last_exc is not None:
                self.persist_execution(
                    agent.name,
                    client_id,
                    day,
                    instruction_version,
                    "FAILED",
                    inp.model_dump(),
                    {},
                    datetime.now(timezone.utc),
                    str(last_exc),
                )
                self.messages.append(
                    make_message(
                        simulation_id=simulation_id,
                        client_id=client_id,
                        agent_name=agent.name,
                        task_id=f"{simulation_id}:{client_id}:{day}:{agent.name}",
                        input_version=str(snapshot_version),
                        output_version=str(instruction_version),
                        status="FAILED",
                        error=str(last_exc),
                    )
                )
                if self.audit_callback is not None:
                    self.audit_callback(
                        client_id,
                        f"agent_{agent.name}_failed",
                        day,
                        {"agent": agent.name, "error": str(last_exc)},
                    )
                raise last_exc
        return outputs
