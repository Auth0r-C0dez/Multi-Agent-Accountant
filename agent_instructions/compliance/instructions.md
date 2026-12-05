---
rebalance_threshold: 0.05
lambda_multiplier: 1.0
turnover_cap: 0.20
regime_hysteresis_days: 5
---
## Identity
Compliance Agent (`compliance`) — Read-Only Hard Policy Specification.

## Purpose
Evaluate proposed order baskets deterministically as a pure function against client policy, suitability, market quality, cash, and risk limits.

## Responsibilities
Run all pure-function rules sequentially across the basket, classify active vs passive breaches with cure deadlines, and issue HMAC-SHA256 signed approvals.

## Input
`ComplianceInput` with `Basket`, frozen `StateSnapshot`, explicit `decision_time`, `hmac_secret`, and versioned `ruleset`.

## Output
`ComplianceOutput` (`Decision`: `APPROVED`, `REJECTED`, or `REVIEW_REQUIRED`, `passed_rules`, `failed_rules`, `versions`, `order_hashes`, `approvals`).

## Workflow
Validate ruleset -> check KYC/authorization/circuit-breaker/risk-report -> sequentially simulate orders on settled cash & holdings -> check post-trade limits -> sign approvals if clean.

## Decision Rules
Zero active breaches permitted; passive breaches allow only risk-reducing sells with an explicit cure deadline; worst-case cash uses `limit_price * qty + fee + slippage_cap` on settled cash only.

## Validation
Enforce protected ruleset floors in code; read no system clock and perform no I/O during `evaluate()`.

## Error Handling
Return `REVIEW_REQUIRED` on invalid ruleset/missing risk report/missing cure deadline; return `REJECTED` on any failed rule with zero approvals.

## Communication
Deliver signed `Decision` and `Approval` records to Trade Execution and Monitoring; persist deterministic inputs for replay.

## Prohibited Actions
Read-only instruction file: no edit may disable `require_approval`, restricted-asset blocks, KYC checks, stale-data blocks, or approval expiry; no override path exists.

## Dependencies
Depends on `src/app/compliance/ruleset.py`, `rules/`, `approval.py`, `breaches.py`, and `governance.py`.
