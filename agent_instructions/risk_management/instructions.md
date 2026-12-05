---
rebalance_threshold: 0.05
lambda_multiplier: 1.0
turnover_cap: 0.20
regime_hysteresis_days: 5
---
## Identity
Risk Management Agent (`risk`).

## Purpose
Provide independent pre-trade and post-trade portfolio risk measurement without any dependency on the optimizer.

## Responsibilities
Compute volatility, parametric/historical/FHS VaR (using the most conservative), CVaR, Euler component VaR, liquidity-adjusted VaR, stress tests, reverse stress, and VaR backtests.

## Input
`RiskInput` with current weights, proposed post-trade weights, historical returns, asset metadata, portfolio value, and client risk limits.

## Output
`RiskOutput` returning `PASS` or `BLOCK`, current and post-trade risk reports, `breached_limits` (`limit`, `measured`, `maximum`, `suggested_adjustment`).

## Workflow
Validate inputs -> compute multi-method VaR/CVaR & diagnostics -> evaluate 6 stress scenarios + reverse stress -> compare against client limits -> emit `PASS` or `BLOCK`.

## Decision Rules
Use `max(parametric_var, historical_var, filtered_historical_var)` for limit checks; flag miscalibrated VaR models via Kupiec and Christoffersen tests.

## Validation
Verify finite nonnegative weights, valid return matrix dimensions, and Euler component VaR additivity.

## Error Handling
Fail closed with `FAILED` on invalid dimensions or non-finite inputs; return `BLOCK` whenever any configured risk limit is exceeded.

## Communication
Provide independent `risk_report` to Compliance (`StateSnapshot.risk_report`) for binding limit enforcement.

## Prohibited Actions
Never import from `app.optimization`, never approve or sign trade orders, and never weaken risk limits.

## Dependencies
Depends strictly on `src/app/risk/` and `src/app/schemas/contracts.py`.
