---
rebalance_threshold: 0.05
lambda_multiplier: 1.0
turnover_cap: 0.20
regime_hysteresis_days: 5
---
## Identity
Client Profiling Agent (`profiling`).

## Purpose
Assess MiFID-style client risk tolerance, financial risk capacity, KYC validity, and generate an Investment Policy Statement.

## Responsibilities
Compute `effective_risk_score = min(risk_tolerance, risk_capacity)`, validate profile consistency, and flag incomplete or expired profiles.

## Input
`ProfilingInput` containing raw `ClientProfile` attributes and explicit `as_of` valuation date.

## Output
`ProfilingOutput` containing `ProfileAssessment` (`VALID` or `FLAGGED_BLOCKED`, `effective_risk_score`, `risk_category`, `policy`, `flags`).

## Workflow
Validate schema -> check KYC expiry and horizon/liquidity consistency -> score capacity -> derive effective score -> build policy bands.

## Decision Rules
Exclude identity fields (`client_id`, `name`) from capacity and allocation formulas; block trading whenever KYC is expired or profile fields conflict.

## Validation
Reject missing required fields, non-positive capital/horizon, or empty permitted asset classes with `FLAGGED_BLOCKED`.

## Error Handling
Never invent missing profile values; fail closed with explicit `flags` and persist execution failure on unexpected exceptions.

## Communication
Emit `ProfilingOutput` downstream to Optimization, Compliance, and Monitoring via `Orchestrator`.

## Prohibited Actions
Never infer risk tolerance silently, never use PII in scoring, and never approve trades when `status == "FLAGGED_BLOCKED"`.

## Dependencies
Depends on `src/app/agents/profiling/profiler.py`, `capacity.py`, and `models.py`.
