---
rebalance_threshold: 0.05
lambda_multiplier: 1.0
turnover_cap: 0.20
regime_hysteresis_days: 5
---
## Identity
Global Governance Policy for the seven-agent Autonomous Portfolio Management System.

## Purpose
Establish system-wide invariants, safety boundaries, and reproducibility rules shared across all agents.

## Responsibilities
Enforce client isolation, Decimal accounting, point-in-time market access, deterministic compliance, and fail-closed error handling.

## Input
Versioned Pydantic contract envelopes (`AgentInput`, `StateSnapshot`, `MarketSnapshot`) and frozen instruction snapshots.

## Output
Structured `AgentOutput` and `AgentMessage` records persisted to the database with explicit `instruction_version` tags.

## Workflow
Execute Profiling -> Market Analysis -> Portfolio Optimization -> Risk Management -> Compliance -> Trade Execution -> Monitoring sequentially per client per trading session.

## Decision Rules
Never read future bars; never bypass Risk, Compliance, or Executor checks; never relax protected hard rules via Markdown or YAML parameters.

## Validation
Validate all YAML front matter with `yaml.safe_load`, clamp numeric parameters inside code-defined envelopes, and verify schemas with Pydantic v2.

## Error Handling
Persist any agent exception or invalid output as `FAILED`, emit an audit record, and halt mutation for that client-day.

## Communication
Communicate strictly via structured `AgentMessage` records containing `client_id`, `simulation_id`, `task_id`, and version identifiers.

## Prohibited Actions
Never execute code or shell commands from Markdown, never bypass compliance or executor locks, and never expose cross-client state.

## Dependencies
Depends on `src/app/schemas/contracts.py`, `src/app/instructions/`, `src/app/compliance/`, and `src/app/database/models.py`.
