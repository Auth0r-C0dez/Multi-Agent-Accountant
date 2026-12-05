# Technical Defense Notes

- **How do you prevent a compliance bug or disabled compliance layer from trading a restricted asset or overspending?**
  Compliance (`src/app/compliance/ruleset.py`) is a pure function over a frozen `StateSnapshot`, returning HMAC-SHA256 signed `Approval` objects. The `Executor` (`src/app/execution/executor.py`) independently re-verifies the HMAC signature, expiry, `order_hash`, client ownership, restricted list, quarantine list, portfolio version, market version, price band, total prorated slippage cap, settled cash, and holdings under a `SELECT ... FOR UPDATE` portfolio row lock. Even a stubbed/compromised compliance layer is blocked by `Executor` (proven in `tests/adversarial/test_executor_adversarial.py`).

- **Can a retry or concurrent worker duplicate a trade?**
  No. `Executor` enforces `UNIQUE(client_id, idempotency_key)` in PostgreSQL (`orders` table), acquires the `Portfolio` `FOR UPDATE` row lock before checking duplicates, and verifies optimistic `portfolio.version`. In a 20-worker race (`tests/concurrency/test_executor_race.py`), exactly 1 worker executes and 19 return `DUPLICATE_NOOP` or version rejection.

- **What happens if a concentration limit, restricted asset, risk profile, or KYC expires mid-run?**
  Covered by `tests/integration/test_live_defense_drills.py`:
  1. Lowering a concentration limit advances `RulesetRegistry` (`ruleset_hash` changes), invalidating prior open approvals (`ruleset mismatch`) and rejecting revalidated orders.
  2. Adding a restricted asset mid-run blocks open approvals at `Executor` (`restricted asset`) and rejects new compliance evaluations (`restricted_asset`).
  3. Lowering a client's risk tolerance/capacity lowers `effective_risk_score`, causing compliance `suitability` to reject higher-band products.
  4. Expiring KYC sets `FLAGGED_BLOCKED` in profiling and blocks compliance via `kyc_validity`.

- **How do active vs passive breaches work?**
  Active breaches (caused by a trade) are blocked at `ComplianceAgent` (`active_breaches == 0` across all 50x504, 10-seed, and out-of-sample stress runs). Market-driven passive breaches register a `cure_deadline` (default 3 trading days) and permit only strictly risk-reducing `SELL` orders on the breached assets (`tests/unit/compliance/test_compliance_engine.py`, `tests/invariants/test_compliance.py`).

- **What does replay prove?**
  `scripts/replay_decision.py --all` and `POST /api/compliance/decisions/{id}/replay` rebuild the frozen `Order`, `StateSnapshot`, `decision_time`, and recorded `ruleset` from the hash-chained audit record and rerun pure `evaluate()`, verifying `MATCH` (even after later ruleset upgrades) or `MISMATCH` on tampering (`tests/invariants/test_compliance.py`).

- **Why use `Decimal` and double-entry ledger postings?**
  Cash, quantities, fees, slippage, settlements, and ledger postings use `Decimal` and SQL `Numeric` with non-negative DB `CheckConstraint`s. Every execution writes balanced `LedgerPosting` rows summing to `0`, and `T+1` sell proceeds enter `unsettled_proceeds` (`SettlementRow`) until `settle_due()` releases them into settled `cash`.

- **How is audit integrity enforced?**
  `AuditRecordRow` and `RulesetAuditRow` are hash-chained (`SHA-256(previous_hash + canonical_payload)`). SQLAlchemy `before_update`/`before_delete` hooks block ORM mutation, and Alembic migrations (`0001_initial.py`, `0002_execution_records.py`) revoke `UPDATE` and `DELETE` on `audit_records`, `decisions`, `executions`, `agent_executions`, `orders`, and `ruleset_audit` from the `yubi_app` database role (verified against live PostgreSQL 16.6 in `tests/unit/execution/test_executor_transactions.py`).

- **What breaks at 10x scale (500 clients x 5,040 sessions) and how do we remediate it?**
  `cProfile` on 50×504 showed two main bottlenecks: (1) CVXPY/CLARABEL conic solves (~63% of solve-heavy runs, including matrix stuffing per solve) and (2) per-day SQLite single-writer lock contention. At 10x scale: (a) SQLite single-writer locks will serialize multi-worker shards — remediate by running PostgreSQL 16 with client-sharded worker processes (`sharding.py`, zero cross-client locks); (b) repeated CVXPY canonicalization — remediate by keeping `ParameterizedOptimizer` warm per worker shard, tuning trigger cooldowns/drift bands, and caching identical constraint/market-version solutions in Redis/shared worker cache; (c) `ClientMetricRow` / `AgentExecution` volume (~17M rows) — remediate with partitioned PostgreSQL tables and async bulk `COPY`.
