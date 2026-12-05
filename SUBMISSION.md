# Submission — Autonomous Portfolio Management System (Problem 5)

**Team / Prototype**: Yubi Portfolio Manager  
**Stack**: Python 3.12.4, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, PostgreSQL 16.6, NumPy/SciPy/Pandas/CVXPY/scikit-learn, Vanilla JS/Canvas/SSE  

## 1. Problem & Objectives
Autonomous wealth platforms must adapt portfolios across shifting market regimes while guaranteeing zero active compliance breaches, strict client suitability, cash safety, and tamper-evident auditability across 50 heterogeneous client portfolios over a two-year (504-session) horizon.

## 2. System Architecture
We built a modular Python monolith (`src/app/`) orchestrated around typed Pydantic contracts (`src/app/schemas/contracts.py`) and persisted in PostgreSQL 16.6 with Alembic migrations. Seven distinct stages execute in deterministic dependency order: (1) MiFID-style Client Profiling, (2) Shared Daily Market Analysis (`PointInTimeView` prefix isolation), (3) DPP-parameterized CVXPY Optimization with fallback chain (`MVO -> Minimum Variance -> HRP -> Hold Current`), (4) Independent Risk Management (isolated from `app.optimization`), (5) Pure-Function Compliance (`evaluate`), (6) Atomic Transactional Executor, and (7) Read-Only Monitoring & Reporting. The six-page dark-navy HTML/CSS/ES6+ frontend consumes REST and SSE endpoints with zero hardcoded financial metrics.

## 3. Quantitative Depth
- **Market Model**: 30-asset universe (`configs/asset_universe.yaml`) driven by Markov regime switching, Student-t factor innovations, simulated GARCH(1,1) volatility clustering, Merton jumps, stress correlation increases, duration/convexity bond pricing, and stress liquidity deterioration.
- **Estimation & Optimization**: Ledoit-Wolf / EWMA covariance, James-Stein + Black-Litterman expected returns, hysteretic regime detection (5-day dwell), MAD-based price quarantine, and a compiled DPP optimizer with estimation-error robustness, linear + power-cone impact costs, CVaR limit, turnover cap, and integer-share rounding.
- **Independent Risk**: Computes volatility, parametric/historical/filtered-historical VaR (enforcing the most conservative), CVaR, Euler component VaR, liquidity-adjusted VaR, 6 stress tests, reverse stress to the limit boundary, and Kupiec/Christoffersen VaR backtests.

## 4. Safety & Invariants
- **Pure Compliance & Signed Approvals**: `compliance/ruleset.py` evaluates sequential post-trade basket rules (suitability, eligibility, restrictions, exposures, concentration, liquidity floor, settled-cash worst-case cost, stale/quarantined data, KYC, authorization, circuit breakers) with no I/O or clock reads, issuing HMAC-SHA256 approvals bound to canonical order hash, versions, price band, and expiry.
- **Defense in Depth & Concurrency**: `Executor` independently re-verifies every approval and invariant inside one transaction with `SELECT ... FOR UPDATE`, version increments, zero-sum `Decimal` double-entry ledger postings, T+1 `SettlementRow` accounting, and hash-chained `AuditRecordRow` entries. PostgreSQL role `yubi_app` has `UPDATE` and `DELETE` revoked on `audit_records`, `decisions`, `executions`, `agent_executions`, `orders`, and `ruleset_audit`.
- **Active vs Passive Breaches & Instructions**: Active breaches are blocked (`0` observed); passive breaches permit only risk-reducing sells with a 3-day cure deadline. Instruction files use `yaml.safe_load`, code-clamped envelopes, read-only compliance hard rules, versioned backups, and frozen per-simulation snapshots.

## 5. Verification & Fault Tolerance
- **Suites**: Unit, integration (5 clients × 60 days + live-defense drills + API contract), invariants, adversarial (`DisabledComplianceHarness`, tampering, mid-basket DB rollback), concurrency (20 parallel racing workers -> 1 winner), Hypothesis stateful machine, metamorphic look-ahead, and performance suites.
- **Mutation Check (`scripts/mutation_check.py`)**: `17/17` compliance and executor mutations killed (`100.0%` kill rate).
- **Replay (`scripts/replay_decision.py --all`)**: `MATCH 3 decisions` deterministically across ruleset upgrades, flagging tampered records as `MISMATCH`.

## 6. Evaluation & Measured Results
Measured on `Intel64 Family 6 Model 154 Stepping 3, GenuineIntel` (16 cores, 15.63 GB RAM) and Docker Desktop (`cpus=16`, `mem=7.58 GB`):
- **Single-seed 50 × 504 (`seed=42`)**: `85.751s` (< `180s` budget), `orders=2295`, `executed=1681`, `rejected=578`, `active_breaches=0`, `passive_breaches=2990` (avg cure `3.00` days), `final_aum=$61,941,490.49`.
- **10-seed 50 × 504**: `691.779s`, `executed=10295`, `rejected=2549`, `active_breaches=0`, `mean_final_aum=$62,373,306.11`, `mean_sharpe=0.2653`.
- **Chaos (`rate=0.05`)**: `injected=62`, `blocked=62`, `executed=0` in `9.508s`.
- **Out-of-sample (10 unseen seeds + `crash`, `volatility_spike`, `liquidity_deterioration`)**: `active_breaches=0`, `executions_without_approval=0`, `negative_cash_events=0`.
- **Clean-room Docker Compose (PostgreSQL 16.6)**: `140 passed` (plus `7 passed` in `tests/performance` locally).

## 7. Known Limitations
Multi-process sharding requires PostgreSQL or file-backed DB rather than SQLite `:memory:`; production secrets must replace `.env.example` placeholders; market paths are synthetic simulations. At 10× scale, single-writer SQLite and repeated CVXPY solves require PostgreSQL sharding and worker-local solver caching.

## 8. AI Tools & Failure Log
AI coding assistance (Gemini / Antigravity) was used under strict verification gates. Real flaws caught and documented in `AI_LOG.md` include:
1. **Negated Christoffersen LR**: `var_backtest` in `src/app/risk/engine.py` computed `-2*(L1 - L0)`, causing `max(0.0, ...)` to always return `0.0` and miss clustered exceptions; diagnosed via transition-matrix math inspection and fixed to `2.0 * (ll_unrestricted - ll_restricted)` with a clustered-exception unit test.
2. **Per-share vs total slippage mismatch**: `Executor` checked per-share `fill_price <= limit_price + slippage_cap` while compliance reserved total `slippage_cap`, risking negative cash on tight balances; fixed to prorated total slippage `qty * (fill_price - limit_price) <= slippage_cap * (qty / order.quantity)`.
3. **Pydantic `Infinity` round-trip failure**: Replay validation failed on `StateSnapshot.max_position_value = Decimal("Infinity")`; fixed with `allow_inf_nan=True`.
