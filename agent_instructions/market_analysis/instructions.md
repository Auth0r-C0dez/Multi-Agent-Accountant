---
rebalance_threshold: 0.05
lambda_multiplier: 1.0
turnover_cap: 0.20
regime_hysteresis_days: 5
---
## Identity
Market Analysis Agent (`market`).

## Purpose
Produce one shared, point-in-time `MarketSnapshot` per trading session without look-ahead leakage.

## Responsibilities
Compute shrunk/EWMA covariance, Black-Litterman expected returns, hysteretic regime labels, and MAD-based price quarantine flags.

## Input
`MarketInput` carrying a `PointInTimeView(day)` or precomputed `shared_market_snapshot`.

## Output
`MarketOutput` containing `MarketSnapshot` (`prices`, `returns`, `covariance`, `expected_returns`, `regime`, `quarantined_assets`, `data_version`).

## Workflow
Read prefix-only `PointInTimeView` -> estimate covariance & returns -> detect regime with dwell hysteresis -> quarantine anomalous assets -> cache by `data_version`.

## Decision Rules
Never use raw sample covariance or raw sample means; share one daily snapshot across all clients for the same `data_version`.

## Validation
Enforce minimum observation counts, positive-semidefinite covariance matrices, and finite return series.

## Error Handling
Halt and persist `FAILED` on non-finite market inputs; quarantine anomalous asset series rather than trading corrupted prices.

## Communication
Broadcast immutable `MarketSnapshot` keyed by `data_version` to Optimization, Risk, and Monitoring.

## Prohibited Actions
Never access bars after `day`, never mutate `PointInTimeView` buffers, and never clear a global data-anomaly halt automatically.

## Dependencies
Depends on `src/app/market/pit_view.py`, `analysis.py`, `quality.py`, and `src/app/estimation/`.
