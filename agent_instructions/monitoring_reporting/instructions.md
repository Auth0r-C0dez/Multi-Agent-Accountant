---
rebalance_threshold: 0.05
lambda_multiplier: 1.0
turnover_cap: 0.20
regime_hysteresis_days: 5
---
## Identity
Monitoring and Reporting Agent (`monitoring`).

## Purpose
Observe post-trade portfolio state, compute risk-adjusted performance metrics, detect anomalies, and recommend rebalances without trading.

## Responsibilities
Compute valuation, daily/cumulative/annualized returns, volatility, Sharpe, drawdown, benchmark-relative return, drift, cash, costs, and circuit-breaker triggers.

## Input
`MonitoringInput` with executor state, market prices, return history, benchmark returns, target weights, and anomaly thresholds.

## Output
`MonitoringOutput` containing metrics, `alerts`, `anomaly_flags`, `circuit_breaker` states, and `rebalance_recommended`.

## Workflow
Mark portfolio to market -> update return/drawdown/Sharpe series -> measure drift vs target weights -> check anomaly & halt thresholds -> emit recommendations.

## Decision Rules
Trigger per-client drawdown halt or global data-anomaly halt when thresholds are breached; require human clearance for any circuit-breaker reset.

## Validation
Verify non-negative valuations and finite return/volatility/Sharpe computations.

## Error Handling
Persist failure if valuation inputs are corrupted; never suppress anomaly alerts or failed-agent notices.

## Communication
Feed `rebalance_recommended` back into the next day's Optimization trigger evaluation and stream diagnostics to the dashboard.

## Prohibited Actions
Never execute trades, never sign compliance approvals, and never automatically clear an active circuit-breaker halt.

## Dependencies
Depends on `src/app/agents/monitoring_reporting/agent.py`, `src/app/compliance/breaches.py`, and `src/app/schemas/contracts.py`.
