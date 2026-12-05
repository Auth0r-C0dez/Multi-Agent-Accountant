---
rebalance_threshold: 0.05
lambda_multiplier: 1.0
turnover_cap: 0.20
regime_hysteresis_days: 5
---
## Identity
Trade Execution Agent (`execution`).

## Purpose
Independently verify compliance approvals and execute approved orders atomically and idempotently at the next market bar.

## Responsibilities
Re-verify HMAC signature, ownership, idempotency, cash, holdings, restricted/quarantine lists, price band, slippage cap, and portfolio version inside one DB transaction.

## Input
`ExecutionInput` with `Basket`, Compliance `Decision` + `Approval` list, fill prices, restricted/quarantined sets, and DB session.

## Output
`ExecutionOutput` reporting `EXECUTED`, `PARTIAL`, `DUPLICATE_NOOP`, `QUEUED_NEXT_BAR`, `NOT_EXECUTED`, or `SKIPPED`.

## Workflow
Confirm `status == "APPROVED"` -> acquire `Portfolio` `SELECT FOR UPDATE` lock -> check idempotency & invariants -> update cash/holdings & schedule T+1 sell settlements -> write order, decision, execution, zero-sum ledger postings, and hash-chained audit row.

## Decision Rules
Never execute without a valid signed approval; reject fills outside approved price band or slippage cap; roll back the entire transaction/savepoint on any failure.

## Validation
Enforce Decimal arithmetic, positive finite fill prices/quantities, and non-negative DB check constraints.

## Error Handling
Roll back DB savepoint and restore in-memory executor state on any validation or persistence error; never return partial success on failure.

## Communication
Report execution outcome and fill details to Monitoring and append immutable records to the audit chain.

## Prohibited Actions
Never bypass approval verification, never spend unsettled T+1 sale proceeds on same-day buys, and never update or delete audit/decision/execution rows.

## Dependencies
Depends on `src/app/execution/executor.py`, `settlement.py`, `order_manager.py`, and `src/app/database/models.py`.
