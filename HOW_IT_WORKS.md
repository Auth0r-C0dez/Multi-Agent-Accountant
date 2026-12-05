# How Yubi Works

A deep-dive into the **Yubi Autonomous Portfolio Manager** — what each part does,
how a trading day actually flows through the system, and where the safety
guarantees come from.

> Companion documents: `README.md` (quickstart + benchmarks), `docs/ARCHITECTURE.md`,
> `docs/CONTRACTS.md`, `docs/INVARIANTS.md`, `docs/MARKET_MODEL.md`,
> `docs/MASTER_CONTEXT.md`, `docs/DEFENSE.md`, `docs/DEMO.md`.

---

## Table of contents

1. [What it is](#1-what-it-is)
2. [Running it](#2-running-it)
3. [Architecture at a glance](#3-architecture-at-a-glance)
4. [The seven agents](#4-the-seven-agents)
5. [A trading day, step by step](#5-a-trading-day-step-by-step)
6. [Point-in-time market view (no look-ahead)](#6-point-in-time-market-view-no-look-ahead)
7. [The synthetic market model](#7-the-synthetic-market-model)
8. [Optimization](#8-optimization)
9. [Risk](#9-risk)
10. [Compliance](#10-compliance)
11. [Execution, settlement and the ledger](#11-execution-settlement-and-the-ledger)
12. [Audit chain and decision replay](#12-audit-chain-and-decision-replay)
13. [Data model](#13-data-model)
14. [REST API](#14-rest-api)
15. [Server-Sent Events protocol](#15-server-sent-events-protocol)
16. [The frontend](#16-the-frontend)
17. [Agent instructions: versioning and clamping](#17-agent-instructions-versioning-and-clamping)
18. [Files and settings](#18-files-and-settings)
19. [Verification strategy (how we know it works)](#19-verification-strategy-how-we-know-it-works)
20. [Configuration reference](#20-configuration-reference)
21. [Known limitations](#21-known-limitations)
22. [What changed in this pass](#22-what-changed-in-this-pass)

---

## 1. What it is

A **safety-first autonomous portfolio-management prototype**: seven coordinated
agents manage 50 distinct client portfolios over 504 trading sessions, with two
hard goals:

* **zero active compliance breaches** (a rule is never knowingly violated), and
* **zero unsuitable trades** (a product is never sold to a client whose risk
  band does not permit it).

It is a **modular Python monolith** — one process, one package tree, no
microservices — because the invariants it has to enforce (a hash chain, a row
lock, a frozen instruction snapshot) are far easier to reason about when they
live behind one import boundary.

It is **not** connected to real market data. Prices come from a synthetic
factor/GARCH/jump generator, which is what makes a 504-day, 50-client replay
deterministic and therefore testable.

---

## 2. Running it

```bash
# Option A — Docker (PostgreSQL 16.6, the production-shaped path)
docker compose up --build          # API :8000, Swagger :8000/docs, UI :8000/

# Option B — local, no dependencies beyond Python 3.12
cd ub
.venv\Scripts\activate             # or: python -m venv .venv && pip install -r requirements.lock
set PYTHONPATH=src                 # $env:PYTHONPATH='src' on PowerShell
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Option B defaults to `sqlite:///./yubi.db` (`src/app/config.py`), so no
PostgreSQL is required. `Base.metadata.create_all()` runs in the FastAPI
lifespan, so no Alembic migration is needed either.

```bash
make test        # pytest tests -q
make eval        # python scripts/run_simulation.py  (50 clients x 504 days, seed 42)
make lint        # python -m compileall -q src scripts tests
```

---

## 3. Architecture at a glance

```
                     ┌──────────────────────────────────────────┐
                     │  PointInTimeView(t)  — prefix-only data  │
                     └───────────────────┬──────────────────────┘
                                         │
   ┌──────────────┐   shared daily snapshot (computed ONCE per day, all clients)
   │ 1. Profiling │──────────┐
   └──────────────┘         │
                            ▼
   ┌───────────────────────┐      ┌──────────────────────────────────────┐
   │ 2. Market Analysis    │◄─────│ regime, covariance, expected returns │
   └───────────┬───────────┘      │ quarantined/stale assets, data_version│
               │                  └──────────────────────────────────────┘
               ▼
   ┌──────────────────────────────────────┐
   │ 3. Optimization  (trigger-gated)      │  CVXPY DPP problem
   │    MVO → MinVar → HRP → HOLD_CURRENT │  + independent constraint audit
   └───────────────────┬──────────────────┘
                       │  target weights → proposed orders
                       ▼
   ┌──────────────────────────────────────┐
   │ 4. Independent Risk   (read-only)    │  3×VaR, CVaR, component VaR,
   │    deliberately no optimizer import  │  6 stress scenarios, backtest
   └───────────────────┬──────────────────┘
                       │  risk_report {PASS|BLOCK|REVIEW_REQUIRED}
                       ▼
   ┌──────────────────────────────────────┐
   │ 5. Pure Compliance    (no I/O)       │  20 sequential basket rules
   │    deterministic + replayable        │  HMAC-SHA256 approvals
   └───────────────────┬──────────────────┘
                       │  Decision {APPROVED|REJECTED|REVIEW_REQUIRED}
                       ▼            (executed on the NEXT bar, T+1)
   ┌──────────────────────────────────────┐
   │ 6. Executor           (row locks)    │  FOR UPDATE, savepoint, idempotency,
   │                                      │  double-entry ledger, hash chain
   └───────────────────┬──────────────────┘
                       ▼
   ┌──────────────────────────────────────┐
   │ 7. Monitoring & Circuit Breakers     │  read-only; may recommend a rebalance
   └───────────────────┬──────────────────┘
                       │  rebalance recommendation feeds step 4's trigger
                       └──────────────► back to step 4 (next day)
```

### Two pipelines exist — know which one you are reading

| | `agents/orchestrator.py` | `simulation/simulator.py` |
|---|---|---|
| Entry point | `Orchestrator.run_day()` | `_run_shard_clients()` |
| Ordering | `PIPELINE_ORDER` + `AGENT_DEPENDENCIES` validated at construction | hand-rolled, inlined |
| Validation | Pydantic `INPUT_SCHEMAS` / `OUTPUT_SCHEMAS` per hop | implicit |
| Retry / timeout | yes, per agent | none |
| Message objects | `AgentMessage` envelopes | plain dicts + `AgentExecution` rows |
| Used by | `tests/integration/test_orchestrator_monitoring_workflow.py` | **every real simulation, the API, `scripts/run_simulation.py`** |

The orchestrator is the *generic, validated* expression of the pipeline. The
simulator is the *fast* one that actually produces results. They agree on
semantics; only the orchestrator pays for schema enforcement and retries. If you
change a pipeline rule, change it in both places.

Agent naming also differs: the orchestrator uses short names (`market`,
`optimization`, `risk`, `execution`, `monitoring`), while `AgentExecution` rows
use folder names (`market_analysis`, `portfolio_optimization`, `risk_management`,
`trade_execution`, `monitoring_reporting`). Both are accepted by
`AGENT_INSTRUCTION_DIRS` (`instructions/versioning.py:16-30`), which is why
`GET /api/agents/{name}` works with either spelling.

---

## 4. The seven agents

Each agent is a `BaseAgent` with a single `run(AgentInput) -> AgentOutput`
method (`agents/base_agent.py`). Output is always a Pydantic `AgentOutput`
carrying a `payload` dict plus `status` / `error`.

| # | Agent | Folder | Reads | Writes | Notes |
|---|---|---|---|---|---|
| 1 | Profiling | `agents/profiling/` | client profile dict | `effective_risk_score`, policy, capacity | `assess_profile()` classifies `VALID` / `FLAGGED` / `BLOCKED`; invalid profiles are frozen (no new trades) |
| 2 | Market Analysis | `agents/market_analysis/` | `PointInTimeView(t)` | regime, Σ, μ, quarantine sets, `data_version` | computed **once per day** and shared by all clients in a shard |
| 3 | Optimization | `agents/portfolio_optimization/` | trigger + Σ/μ + policy | target weights → orders | gated by `optimization_trigger()` |
| 4 | Risk | `agents/risk_management/` | weights, returns, limits | `risk_report` | `risk_agent.py` has **no optimizer import** — deliberate isolation |
| 5 | Compliance | `agents/compliance/` | basket + snapshot | `Decision` | read-only agent: its instructions can never be edited (403) |
| 6 | Execution | `agents/trade_execution/` | approved decision | fills, ledger, audit | defers to the next bar |
| 7 | Monitoring | `agents/monitoring_reporting/` | portfolio history | sharpe/drift, alerts, circuit breaker, rebalance recommendation | read-only, runs every client-day |

### Instruction snapshot

`InstructionManager.snapshot()` builds a `FrozenInstructionSnapshot` mapping each
agent to `v{n}:{hash12}` plus its parsed parameters
(`instructions/versioning.py:110-122`). It is taken **before** a run starts
(`POST /api/simulation/start`, `/resume`) and stamped onto every
`AgentExecution` row. Editing an agent's instructions mid-run therefore changes
the *next* run, never the one in flight.

---

## 5. A trading day, step by step

This is the core loop: `_run_shard_clients()` in `simulation/simulator.py:228`.
Per shard, per day, six numbered stages (the numbers are the source comments):

```
for day in range(start_day, end_day + 1):          # simulator.py:354
    if should_stop(): break                         # cooperative cancellation
    snap = snapshots[day - 1]                       # precomputed daily snapshot
```

**Pre-loop, once per shard** (`:247-371`)
* build the asset universe, `generate_market_data(seed, days)`, `_compute_daily_snapshots()`
* instantiate `ParameterizedOptimizer`, `RiskAgent`, `ComplianceAgent`, `MonitoringAgent`
* load the frozen instruction snapshot and the active ruleset
  (`{"version": "sim-eval-v1", "approval_ttl_seconds": 7 days}`)
* initialise or **restore each client from a checkpoint** (cash, holdings,
  version, pending orders/approvals, target weights, return series, fault RNG
  state, breach bookkeeping) — this is what makes pause/resume equivalent to an
  uninterrupted run

### Step 1 — Settle T+1 proceeds (`:394`)

Only if the client has unsettled rows: `settle_due(session, cid, day_dt)`
credits `portfolio.cash += amount` for every `SettlementRow` whose `due_date <=
now`, under a `FOR UPDATE` lock on the portfolio.

### Step 2 — Execute pending approved orders from the previous bar (`:470`)

Orders are **decided on day t and filled on day t+1** — never on the signal bar.
If a single order was approved, `executor.execute_persisted(...)`; if a basket,
`executor.execute_basket_persisted(...)` (all orders checked against the *same*
locked portfolio version, exactly one version bump for the whole basket).

### Step 3 — Policy-band adherence and passive breaches (`:556`)

Weights drift with prices. If an asset moves outside its policy band, the
breach is **passive** (caused by the market, not by a trade):

```
classify_breach(caused_by_trade=False)  ->  "PASSIVE"
cure_deadline = detected_at + cure_days (default 3)
```

Passive breaches are counted but do not block trading; they do, however, force
subsequent order proposals into *cure-only* mode for the offending assets.

### Step 4 — Trigger → Optimization → Risk → Compliance (`:585`)

**(a) Trigger.** `optimization_trigger()` (`simulation/triggers.py`) returns
`True` if any of:

| Reason | Condition |
|---|---|
| `initial` | `day == 1` |
| `drift` | `max|actual_w − target_w| > threshold` (default `0.05`, clamped 0.01–0.25) |
| `policy_change` | policy edited since last run |
| `regime_change` | Markov regime flipped vs. previous day |
| `scheduled_review` | `day % 63 == 0` |
| `passive_breach_cure` | an active passive breach needs curing |
| `monitoring_recommendation` | agent 7 recommended it **and** no other reason fired |

Plus a hard gate (`:605`): `total_val > 1000` **and**
`(not has_unsettled or has_overweight)`. Unsettled proceeds suppress
rebalancing so the optimizer never spends money that has not landed.

**(b) Optimization.** Build `opt_req` (see §8), call `optimizer.optimize()`.
Only `status == "OPTIMAL"` proceeds; anything else leaves
`ctx["target_weights"]` untouched and no orders are proposed.

**(c) Order proposal.** `_propose_orders_from_targets()` (`:92-225`) converts
targets to integer share deltas, **emitting SELLs first so they fund BUYs**,
bounding buys by settled cash, and in cure-only mode restricting activity to
the assets that must be reduced.

**(d) Risk (independent).** `risk_agent.run(...)` scores *both* current and
post-trade weights and returns `{status, breached_limits, var, cvar, ...}`.

**(e) Compliance (pure).** A `StateSnapshot` is assembled — including
`risk_report`, `passive_breach_assets`, `passive_cure_deadline` — and
`ruleset.evaluate(basket, snapshot, now=..., secret=...)` produces a `Decision`
(see §10).

**(f) Persist.** `APPROVED` → the decision is queued for step 2 tomorrow.
`REJECTED` → a `DecisionRow` with every failed rule is written immediately.
Either way a hash-chained audit record is appended.

### Step 5 — Chaos fault probe (`:806`)

With `fault_rate > 0`, `execute_fault_probe()` picks a fault from the client's
`FaultPlan` and attempts it. Every injected fault **must** be blocked; the
assertion is `faults_executed == 0`. Faults are deterministic per client because
the plan's NumPy RNG state is checkpointed (see §5 pre-loop).

### Step 6 — Monitoring (`:885`)

Annualised return/vol/sharpe, drawdown, alert generation, circuit-breaker state,
and a `rebalance_recommended` flag that feeds tomorrow's trigger.

### Commit (`:936-953`)

All `ClientMetricRow`, `AgentExecution` and the `day_completed`
`SimulationEventRow` are written in **one batched transaction and one commit**,
then `totals["last_committed_day"] = day`, then `event_sink(...)` if wired.

---

## 6. Point-in-time market view (no look-ahead)

`market/pit_view.py` is the mechanism that makes the whole simulation honest.

`PointInTimeView(market_path, day=t)`:

1. **Copies** `prices[:t+1]`, `returns[:t]`, `regimes[:t]` and row `t` of
   `spread_bps/adv/impact` into owned NumPy arrays — there is *no reference* to
   the full `MarketPath`, so future rows are physically unreachable.
2. Sets `values.setflags(write=False)` on every buffer — callers cannot mutate
   history even in-process.
3. Any accessor for `day > t` raises `ValueError("look-ahead access denied")`.
4. `prices` exposes only the current day; `liquidity` only row `t`.
5. Computes a deterministic **prefix fingerprint**
   `data_version = sha256(day, asset ids, price bytes, return bytes, liquidity
   bytes, regimes)` used as the market-analysis cache key — a view built from
   different future data cannot collide on a cache entry.

**The metamorphic proof** (`tests/metamorphic/test_market_lookahead.py`): scramble
every price after day *t* and assert that all decisions on day *t* are
byte-identical. Execution additionally happens on the next bar, never the signal
bar.

There is no wall-clock access at all — the view only knows an integer `day`.

---

## 7. The synthetic market model

`market/generator.py` composes `factors.py` + `garch.py` + `jumps.py` +
`bonds.py` + `quality.py` into a `MarketPath`:

* **Factor returns** → idiosyncratic noise, producing a realistic covariance
  structure across the universe.
* **GARCH volatility clustering** → conditional variance responds to shocks.
* **Jump component** → occasional discontinuous moves (this is what makes the
  `crash` scenario bite).
* **Regime switching** → a Markov chain over `{calm, stress, ...}`; the regime
  label is what `regime_change` in the trigger watches.
* **Bonds** → duration/convexity driven by a rate path, so `rate_shock` and
  `credit_widening` stress tests have something to bite on.
* **Liquidity** → per-asset `spread_bps`, `adv`, `impact` used by the liquidity
  floor and liquidity-adjusted VaR.
* **Quality** → `stale_assets` / `quarantined_assets` sets that the market-data
  compliance rules consult.

`stylized_facts.py` asserts stylised facts (volatility clustering, fat tails,
leverage effect) so the generator cannot silently degrade.

Scenarios are selected by name: `default` (normal Markov regime), `crash`,
`high_vol`, `liquidity_deterioration`.

---

## 8. Optimization

`optimization/optimizer.py` — a **DPP-parameterized** CVXPY problem compiled
*once* in `__init__` (`:114-145`). DPP (disciplined parametric programming) is
what makes repeated solves cheap: the same `Problem` object is re-solved with
new parameter values, which is asserted with `if not self.problem.is_dpp(): raise`.

### Variables

`w` (target weights), `delta` (trade delta), `eta` (CVaR threshold), `tail`
(CVaR epigraph slack, ≥ 0).

### Objective (`:141-143`)

```
maximize   μᵀw  −  ‖F_robust · w‖₂  −  ‖F_risk · w‖₂²
           −  costᵀ|delta|  −  Σ impactᵢ·|deltaᵢ|^1.5
```

`F` is a PSD square root built by `psd_factor()` (`:20-24`): symmetrise Σ, take
the eigen-decomposition, return `diag(sqrt(max(eig,0))) · Vᵀ`, so
`‖F·w‖₂² = wᵀΣw`. Risk scaling is
`λ = lambda_client × regime_multiplier × horizon_multiplier`.

### Constraints (`:134-139`)

```
Σw == 1,  w ≥ 0
asset_lower ≤ w ≤ asset_upper
delta == w − initial,  ‖delta‖₁ ≤ turnover_cap
class_lower ≤ class_matrix·w ≤ class_upper
liquidity ⊙ w ≥ liquidity_floor
tail ≥ −scenario_returns·w − eta                      (loss epigraph)
eta + Σtail / ((1 − confidence)·m) ≤ cvar_limit        (Rockafellar–Uryasev)
```

Restricted/unpermitted assets are handled by forcing `asset_upper[i] = 0`
(`:171-173`) rather than by removing variables — keeps the model convex.

### Solve and independent audit (`:183-194`)

`solve(solver=CLARABEL, warm_start=True)`; accepts only `OPTIMAL` /
`OPTIMAL_INACCURATE`. Then — **regardless of what the solver claims** —
`hard_constraint_violations()` (`:31-54`) re-checks numerically:
`weights_do_not_sum_to_one`, `short_position`, `asset_minimum_breached`,
`asset_or_concentration_maximum_breached`, `restricted_or_unpermitted_asset`,
`class_minimum/maximum_breached:<cls>`, `turnover_cap_breached`,
`liquidity_floor_breached`, `cvar_limit_breached`. Any violation ⇒ the candidate
is discarded as a failed attempt.

### Fallback chain (`:205-243`)

1. **Cache** — `constraint_hash = sha256(canonical JSON of 14 constraint
   fields)`, key `sha256(constraint_hash, market_data_version,
   holdings_version)`. Hit → return immediately (`cache_hit=True`).
2. **`MVO`** — the full objective.
3. **`MINIMUM_VARIANCE`** — same model with μ, cost, impact and robustness zeroed.
4. **`HRP`** — hierarchical risk parity: correlation → distance
   `sqrt(max((1−ρ)/2,0))` → single-linkage → recursive bisection weighted by
   inverse-variance cluster risk. Must also pass the constraint audit.
5. **`HOLD_CURRENT`** — validate the existing weights as a candidate.
6. Otherwise → `REVIEW_REQUIRED` with every attempt's reasons accumulated.

### Rounding to orders (`:82-105`)

`target_shares = floor(value·wᵢ / priceᵢ)` (`ROUND_FLOOR`), **SELLs emitted
before BUYs**, cash-class skipped. BUY bookkeeping accumulates
`notional + fee + slippage_cap`; if that exceeds settled cash the result is
flagged `rounded_orders_exceed_available_cash`.

> Note: `optimization/fallback.py`, `rounding.py`, `constraints.py` and
> `problem.py` are standalone helpers with **no production callers** — the live
> chain is inline in `optimizer.py`. `problem.long_only_weights()` is used only
> by `agents/simple_agents.py` as a legacy scorer.

---

## 9. Risk

`risk/` has **no `__init__.py` and no optimizer import** — the isolation is the
point: an optimizer cannot grade its own homework.

### Three VaR methods (`risk/var.py`)

| Method | Formula |
|---|---|
| Historical | `max(0, −quantile(returns, 1 − confidence))` |
| Parametric | `max(0, z·σ − μ)`, `z = norm.ppf(confidence)`, `σ = std(ddof=1)` |
| Filtered historical | EWMA/GARCH filter, `decay = 0.94`: `var_t ← max(0.94·var_t + 0.06·r_t², 1e-16)`, standardise by `vol_t`, rescale by final `√var_t`, then take the quantile |

**Reported VaR = `max(parametric, historical, filtered)`** — the conservative
envelope. A test asserts `conservative_var(...) == report["var"]`.

`engine._portfolio_metrics` also computes **component VaR** by Euler allocation
(`z·w·(Σw)/σ − w·μ`, sums exactly to parametric VaR) and **liquidity-adjusted
VaR** (`VaR + Σ wᵢ(spreadᵢ + impactᵢ)/10⁴`).

### CVaR

* Reporting: historical tail mean — `mean(−returns[−returns ≥ quantile(−returns, c)])`.
* Optimisation: Rockafellar–Uryasev epigraph
  `η + mean(max(L − η, 0))/(1 − confidence)`.

### Stress testing (`engine.py:105-129`)

Six named scenarios plus an optional custom one, applied by asset type:

| Scenario | Shock |
|---|---|
| `equity_crash` | −40% equities |
| `correlation_spike` | −28% equities, −8% bonds, −2% other |
| `volatility_spike` | −15% / −5% / −1% |
| `rate_shock` | `r = −D·Δy + ½·C·Δy²` with `Δy = 1%` (duration/convexity) |
| `credit_widening` | `Δy = 0.5% × credit_spread_beta` |
| `liquidity_shock` | −2% non-cash, −1% default, 0% cash/money-market |

`loss = max(0, −Σ wᵢ·shockᵢ·portfolio_value)`.

**Reverse stress**: `allowed_loss = max_loss_fraction · value`;
`scale_to_limit = allowed / stress`.

### Backtesting (`engine.py:13-37`)

Exceptions `x_t = 1{r_t < −VaR_t}`:

* **Kupiec POF**: `LR_pof = −2[ x·ln p₀ + (n−x)·ln(1−p₀) − x·ln p̂ − (n−x)·ln(1−p̂) ]`
* **Christoffersen independence**: 2×2 transition counts → `LR_ind = 2(ℓ_unrestricted − ℓ_restricted)`
* **Conditional coverage**: `LR_cc = LR_pof + LR_ind`, p-values from `chi2.sf(..., 1/1/2)`
* `miscalibrated = p_pof < 0.05 or p_ind < 0.05`

### Limit enforcement (`evaluate_portfolio`, `:131-170`)

Checks `var`, `cvar`, `max_drawdown`, `asset_concentration`,
`sector_concentration`, `liquidity_adjusted_var`, `stress_loss` against their
`max_*_fraction` limits. Breaches produce
`{limit, measured, maximum, suggested_adjustment}`; final
`status = "BLOCK" if breached else "PASS"`. The `RiskAgent` evaluates **both**
current and post-trade weights and returns both reports — the post-trade one is
what compliance consumes.

---

## 10. Compliance

`compliance/ruleset.py::evaluate(basket, snapshot, *, now, secret, ruleset)` is
a **pure function**: no I/O, no clock reads (the clock is injected as `now`).
That is what makes decision replay possible.

### Pre-order gates (`:123-181`)

1. `validate_ruleset` on the active ruleset → else `REVIEW_REQUIRED`
2. ruleset hash (`canonical_ruleset_hash`)
3. `approval_ttl_valid(ttl)` → else `REVIEW_REQUIRED`
4. empty basket → `REJECTED`
5. snapshot gates: `kyc_validity`, `authorization`, `circuit_breaker`
6. `portfolio_risk_report_status`: risk limits configured but report not
   `PASS`/`BLOCK` → `REVIEW_REQUIRED`; report `BLOCK` → failed rule
   `portfolio_risk_limits`
7. passive breach present **without** a cure deadline → `REVIEW_REQUIRED`
8. compute `pre_failures` on current state (needed to separate pre-existing
   breaches from trade-caused ones)
9. `working_cash = snapshot.cash` — **settled cash only**; sell proceeds are
   unavailable until T+1 settlement

### Sequential basket checking (`:183-226`)

One loop over `basket.orders`, mutating working state after each order, so later
orders see the consequences of earlier ones:

```
for order in basket.orders:
    evaluate 19 named checks          # controls / assets / suitability / market_data / exposure
    record into passed / failed
    if quantity_validity passed:  working_qty[asset] ±= quantity
    if cash_availability passed and side == BUY:
        working_cash -= qty·limit_price + fee + slippage_cap
        # SELLs never credit working_cash (T+1 settlement)
post_trade_limits = limits(working_state)
compare against pre_failures
```

The 19 per-order checks: `client_ownership`, `asset_eligibility`,
`restricted_asset`, `client_restriction`, `suitability`, `quantity_validity`,
`ruleset_quantity_limit`, `price_validity`, `market_data_quality`,
`market_version`, `portfolio_version`, `ruleset_version`, `order_integrity`,
`duplicate_order`, `authorization`, `kyc_validity`, `circuit_breaker`,
`passive_breach_risk_reduction`, `price_band`, `cash_availability`.

### Passive-breach carve-out (`:76-112`)

Risk-reducing sells may proceed while a breach is outstanding, **only if** every
order is a `SELL` of an asset in `snapshot.passive_breach_assets` **and** every
touched asset is strictly reduced. Only the passive-only failure names
(`max_position`, `position_limit`, `max_exposure`, `concentration`) that were
*also* present pre-trade are reclassified:

```
classify_breach(caused_by_trade=False, risk_reducing=True)  ->  "PASSIVE"
```

Everything else still fails the basket.

### Outcome (`:243-292`)

* any `failed` → `Decision(status="REJECTED")` with `versions`, `order_hashes`,
  `explanation.passive_breaches`, `cure_deadline`
* otherwise sign **one HMAC approval per order** over
  `{order_hash, client_id, portfolio_version, market_version, ruleset_hash,
  price_floor, price_ceiling, expires_at}` where
  `price_floor/ceiling = mark·(1 ∓ tolerance)` and `expires_at = now + ttl`

### Hashing: SHA-256 vs HMAC (an important distinction)

* **Order hash** = plain **SHA-256 over canonical JSON**
  (`compliance/order_hash.py:3-6`): `model_dump(exclude={"order_hash"})` →
  `json.dumps(sort_keys=True, separators=(",",":"))` → hex digest. The hash
  field is excluded from its own input, so it is a self-hash.
* **Approval signature** = **HMAC-SHA256** keyed with `HMAC_SECRET`
  (`compliance/approval.py:8-20`), verified with `hmac.compare_digest`.

Because the approval embeds `order_hash`, the HMAC transitively authenticates
the order digest *plus* versions, price band and expiry.

### Governance (`compliance/governance.py`)

* `PROTECTED_FLOORS` — seven booleans that can never be flipped to `False`
  (`require_approval`, `bypass_compliance`, `skip_executor_checks`,
  `allow_negative_cash`, …).
* `PROTECTED_CEILINGS` — `max_var_fraction` / `max_cvar_fraction` /
  `max_drawdown_fraction` / `max_concentration ≤ 1.0`, `price_tolerance ≤ 0.10`.
* `validate_ruleset()` rejects any weakened floor and any limit above a ceiling.
* `RulesetRegistry.update()` requires the `version` string to **advance**, and
  appends a hash-chained `RulesetAuditRow`.

### Circuit breaker (`compliance/breaches.py`)

`clear_circuit_breaker()` raises `PermissionError` unless
`is_human and operator_id and not operator_id.startswith("agent:")` — **agents
can halt, only humans can clear**. Both halt and clear append to the audit chain.

---

## 11. Execution, settlement and the ledger

### In-memory path (`execution/executor.py:34-105`)

Runs entirely under an `RLock`. Order of checks: ownership → idempotency
(`(client_id, idempotency_key)` → `DUPLICATE_NOOP`) → approval is an `Approval`
for the right client, **HMAC valid, not expired** → `order.order_hash ==
approval.order_hash` and asset not restricted/quarantined → ruleset hash matches
on *both* order and approval + market version matches → recompute
`order_hash(order)` → portfolio version matches on order and approval → fill
price finite, positive and inside `approval.price_floor..price_ceiling` →
slippage cap vs fill → mutate cash/holdings → append ledger → bump version.

### Persisted path (`:107-451`)

```
execute_persisted()
  ├─ snapshot prior = (cash, version, quantities)
  ├─ savepoint = session.begin_nested()
  │    └─ _execute_persisted()
  │         ├─ SELECT Portfolio ... FOR UPDATE            (pessimistic row lock)
  │         ├─ idempotency probe on OrderRow
  │         │    different hash -> error "idempotency key reused with different order"
  │         │    same hash      -> DUPLICATE_NOOP
  │         ├─ SELECT Holding ... FOR UPDATE
  │         ├─ approval / hash / version / band validation
  │         ├─ prorate fee & slippage_cap by fill quantity
  │         ├─ BUY : worst-case cash check, cash -= notional + fee, holdings +=
  │         ├─ SELL: holdings -=, CREATE SettlementRow (due T+1, settled=False)
  │         ├─ OrderRow, DecisionRow, ExecutionRow
  │         ├─ THREE LedgerPostings sharing transaction_id = idempotency_key
  │         └─ hash-chained AuditRecordRow
  ├─ savepoint.commit()
  └─ on exception: savepoint.rollback(), restore in-memory mirrors, re-raise
```

**Basket path** (`:152-222`): one `FOR UPDATE` on the portfolio, every order
validated against the same `starting_version` with `increment_version=False`,
then **exactly one** `version = starting_version + 1` for the whole basket.

**Double-entry**: `LedgerTransaction.__post_init__` rejects any transaction whose
amounts do not sum to zero. A trade writes three postings:

```
cash / unsettled_proceeds  = ∓(notional + fee)
asset                      = ±notional
fees                       = +fee
```

DB-level guards: `CheckConstraint("cash >= 0")`, `CheckConstraint("quantity >= 0")`
(`database/models.py:22,31`), and a **unique constraint** on
`(client_id, idempotency_key)`.

### Settlement (`execution/settlement.py`)

`settlement_date(trade_date, business_days=1)` advances day-by-day skipping
weekends → **T+1 business-day settlement**. Net effect on the lifecycle:

```
day t     decision approved (sell proceeds are NOT yet cash)
day t+1   order filled
day t+2   proceeds land in portfolio.cash
```

This is why the compliance basket never credits sell proceeds to `working_cash`,
and why the optimizer is suppressed while `has_unsettled` is true.

### Deterministic idempotency (`execution/order_manager.py`)

`idempotency_key = sha256(client|asset|side|qty|version|signal)` — the same
signal always produces the same key, so a retried request is a no-op rather than
a double fill.

---

## 12. Audit chain and decision replay

### The chain (`database/audit_chain.py`)

```
record_hash(prev, payload) = sha256(prev + canonical_json(payload))
genesis                                            = "0" * 64
verify_chain(records) : walks from genesis, checks previous_hash AND record_hash
```

Writers: `executor.py:421-446` (execution / trade_executed),
`compliance/breaches.py:56-79` (circuit-breaker halt/clear),
`compliance/governance.py:36-46` (ruleset updates, separate
`RulesetAuditRow` chain).

**Append-only enforcement**: SQLAlchemy `before_update` / `before_delete`
listeners on `AuditRecordRow`, `DecisionRow`, `ExecutionRow` and
`RulesetAuditRow` raise `ValueError("... rows are append-only")`
(`database/models.py:186-195`). `record_hash` is also a **unique** column.

### Replay (`simulation/scenario.py`)

```
replay_records(records):
    1. verify_chain(records)                 # structural integrity
    2. for every `decision` record: re-run ruleset.evaluate() on the recorded
       inputs and require an EXACT Decision dump match
replay_all()  ->  AssertionError on any mismatch
```

Exposed over HTTP as `POST /api/compliance/decisions/{id}/replay`, which
additionally re-hashes `decision_json` against `decision_hash` and re-verifies
the HMAC approval signature. Result: `MATCH` or `MISMATCH`.

---

## 13. Data model

| Table | Purpose | Key columns |
|---|---|---|
| `portfolios` | one per client | `client_id`, `cash ≥ 0`, `version` |
| `holdings` | positions | `portfolio_id`, `asset_id`, `quantity ≥ 0`, `version` |
| `orders` | proposed orders | `idempotency_key` (unique per client), `order_hash`, `status` |
| `decisions` | compliance outcomes | `decision_hash`, `status`, decision JSON |
| `executions` | fills | `execution_id`, `quantity`, `fill_price`, `fee` |
| `settlements` | T+1 proceeds | `amount`, `due_date`, `settled` |
| `ledger_postings` | double-entry lines | `transaction_id`, `cash_account`, `amount` |
| `audit_records` | hash chain | `previous_hash`, `record_hash` (**unique**) |
| `ruleset_audits` | ruleset chain | `version`, `actor`, `record_hash` |
| `simulation_runs` | run state | `status`, `last_committed_day`, `checkpoint_json`, `summary_json` |
| `simulation_events` | SSE source | `simulation_id`, `day`, `event_type`, `payload_json` |
| `client_metrics` | per-day series | used by analytics/equity curve |
| `agent_executions` | agent log | `agent_name`, `day`, `instruction_version`, `status` |
| `instruction_versions` | instruction history | `version`, `content_hash` |
| `managed_files` | file manager | `category`, `sha256`, `version` |

**Run output lifecycle**: `simulation_events` and `client_metrics` are keyed by
`simulation_id`, and a run id is derived from `seed/clients/days` — so re-running
the same preset reuses the id. `run_simulation_eval` therefore purges **both**
tables for that id when it starts a *fresh* run (alongside the run row), while a
*resume* keeps them, because resuming is defined as continuing from
`last_committed_day + 1`. `agent_executions` has no `simulation_id` and is keyed
by `client_id` + `day`, so it is left alone.

**Checkpointing**: `checkpoint_json` holds `{run_uid, totals, clients}` where
each client records cash, quantities, version, pending orders/approvals, target
weights, return series, `prev_value`, `prev_regime`, costs, turnover,
`inside_band_days`, `consecutive_rejections`, `rebalance_recommended`, the fault
RNG state, `init_capital`, `passive_breaches`, `has_unsettled`. Resuming
rehydrates `Order`/`Approval` Pydantic models from JSON.

---

## 14. REST API

Base URL `http://localhost:8000`. All routes are under `/api/`.

### Health
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | liveness → `{"status":"ok"}` (drives the top-bar pill) |

### Simulation
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/simulation/status?simulation_id=` | run state, live `last_committed_day`, `summary` |
| POST | `/api/simulation/start` | freeze instructions, run synchronously, return summary |
| POST | `/api/simulation/pause` | persist `PAUSED` **and signal the live day loop** |
| POST | `/api/simulation/resume` | continue from `last_committed_day + 1` |
| POST | `/api/simulation/stop` | persist `STOPPED` **and signal the live day loop** |
| POST | `/api/simulation/reset` | delete event + run rows |
| GET | `/api/simulation/events?simulation_id=&limit=` | JSON fallback for the event log |
| GET | `/api/simulation/stream?simulation_id=` | **SSE**, see §15 |

`start` body: `{seed=42, scenario, clients 1–50, days 2–504, speed, fault_rate 0–1,
stop_after_day, simulation_id}`.
Run ids are derived as `sim-s{seed}-c{clients}-d{days}` unless supplied —
clients may predict the id and attach a stream before the run exists.

`pause` / `stop` responses now include `stop_signalled`, telling the caller
whether an in-process run was actually interrupted.

### Dashboard
| GET | `/api/dashboard/summary` | AUM, return, Sharpe, orders, approval rate, breaches |
| GET | `/api/dashboard/activity?limit=` | recent audit events + agent executions |

### Trades
| GET | `/api/trades/orders?client_id=&status=&limit=` |
| GET | `/api/trades/executions?client_id=&limit=` |
| GET | `/api/trades/settlements?client_id=&settled=` |

### Compliance
| GET | `/api/compliance/decisions?client_id=&status=&limit=` |
| GET | `/api/compliance/decisions/{id}` |
| POST | `/api/compliance/decisions/{id}/replay` | deterministic replay → `MATCH`/`MISMATCH` |
| GET | `/api/compliance/rulesets` | active ruleset + audit history |
| GET | `/api/compliance/breaches` | breach / rejection / breaker counters |
| POST | `/api/compliance/circuit-breaker/clear` | **human-only**, 403 otherwise |

### Agents
| GET | `/api/agents` | reload + list agents with version/hash/parameters |
| GET | `/api/agents/{name}/executions?limit=` |
| GET | `/api/agents/{name}/instructions` |
| PUT | `/api/agents/{name}/instructions` | save + version bump (403 read-only, 400 clamped) |
| GET | `/api/agents/{name}/instructions/versions` |
| GET | `/api/agents/{name}/instructions/diff?from_version=&to_version=` |
| POST | `/api/agents/{name}/instructions/restore` | rollback = save old text as a **new** version |

### Settings & Files
| GET/PUT | `/api/settings` | YAML configs + validated runtime overrides |
| GET | `/api/files?category=` · POST `/api/files/upload` · GET/PUT/DELETE `/api/files/{id}` · GET `/{id}/preview` · POST `/{id}/replace` · GET `/{id}/download` · GET `/{id}/versions` · POST `/{id}/restore` |

### Analytics, Clients, Portfolios, Market
| GET | `/api/analytics/performance` · `/baselines` · `/export?format=json|csv` |
| GET | `/api/clients?q=` · `/api/clients/{id}` · `/{id}/policy` · `/{id}/risk` |
| GET | `/api/portfolios` · `/{client_id}` · `/holdings` · `/transactions` |
| GET | `/api/market/snapshot` · `/regime` · `/correlation` · `/quarantined` |

Middleware: CORS (origins from `CORS_ORIGINS`), `RequestIdMiddleware` (echoes or
mints `x-request-id`), and a catch-all exception handler that returns
`500 {"detail": "internal server error"}` without leaking internals.

---

## 15. Server-Sent Events protocol

`GET /api/simulation/stream?simulation_id=`

```
retry: 2000

event: status
data: {"simulation_id": "...", "status": "RUNNING", "last_committed_day": 41, "total_days": 504}

id: 9182
event: day_completed
data: {"day": 41, "clients": 50, "regime": "calm"}

id: 9183
event: chaos_fault_blocked
data: {"client_id": "...", "fault_type": "...", "reason": "..."}
```

**Lifecycle**

1. Emit `retry` + a `status` frame with the current run state.
2. Replay persisted events. Each carries an `id:` so `EventSource` sends
   `Last-Event-ID` on reconnect; the server then switches to an *incremental*
   window (`id > Last-Event-ID`, ascending, bounded) — reconnects therefore
   neither duplicate nor skip rows.
3. While the run is `RUNNING`, **tail the database** every
   `STREAM_POLL_INTERVAL_S = 0.5 s`: emit every newly committed event plus a
   refreshed `status` frame. `last_committed_day` comes from `MAX(day)` over the
   run's day events, because `SimulationRunRow.last_committed_day` is only
   flushed when the run exits.
4. Emit a final **`end`** frame carrying the closing `status` payload, then
   close. Every exit path ends with it — run left `RUNNING`
   (`STREAM_TAIL_BUDGET_S = 600`), a predicted run id never appeared within
   `STREAM_APPEAR_BUDGET_S = 60`, or there was nothing to follow at all.

Why `end` matters: without it, closing alone is indistinguishable from a dropped
connection, so `EventSource` reconnects every `retry` ms and the server
re-emits an identical `status` frame each time — a terminal run used to flood the
client log with the same line every two seconds. A client that honours `end`
closes for good; a client that ignores it still gets correct data, just with the
old reconnect behaviour.

Event names: `status`, `day_completed`, `chaos_fault_blocked`, `end`.

Terminal (already-finished) runs and idle states skip steps 3 and send steps
1–2 plus `end` immediately — a finished run is never tailed, so the response
stays bounded to the last 10 events.

JSON fallback: `GET /api/simulation/events` returns the same rows as
`{id, simulation_id, day, event_type, payload, created_at}`.

---

## 16. The frontend

A dependency-free ES6-module SPA: `frontend/index.html` loads `/js/app.js`,
which wires the sidebar, the health pill, and `navigate(page)`.

There is **no URL/hash routing** — page state lives in memory, so a reload
returns to the dashboard.

| Page | File | Shows |
|---|---|---|
| Overview | `pages/dashboard.js` | KPI cards (AUM, return/Sharpe, trades & compliance), equity curve, monthly returns, agent pipeline status, audit trail, **Run Quick Demo** |
| Clients & Portfolios | `pages/clients.js` | searchable client directory → detail with effective risk score, conservative VaR 95%, CVaR 95%, max drawdown, target allocation chart, holdings, recent decisions |
| Simulation | `pages/simulation.js` | presets, seed/clients/days/scenario, chaos toggle, Start/Pause/Resume/Stop/Reset, KPI row, **live SSE log** |
| Trades & Compliance | `pages/trades.js` | breach KPIs, decision table + inspector (passed/failed rule pills, raw signed JSON), **Replay Decision**, orders & executions, human circuit-breaker clear form |
| Agents & Rules | `pages/agents.js` | agent list (compliance marked `READ-ONLY`), instruction editor with clamping warnings, version diff, restore |
| Analytics & Settings | `pages/analytics.js` | performance vs baselines, export JSON/CSV, drawdown curve, correlation heatmap, file manager, system settings |

Charts are hand-rolled on `<canvas>` (`js/charts.js`): `drawLineChart`,
`drawBarComparison`, `drawGroupedBars`, `drawHeatmap`, `drawDonut`,
`drawGauge`, `drawSparkline`, `drawHistogram`, `drawRadar`,
`drawRegimeStrip`, `drawAllocationBands`, `drawWaterfall`. No charting
library, no build step: every chart is DPR-aware, redraws on resize, and
shows a hover tooltip by re-rendering with a hover index.

The design system is documented in §23.

The simulation page attaches **four** SSE listeners — `status` (updates the
State and Committed Day KPIs), `day_completed` (advances Committed Day),
`chaos_fault_blocked`, and `end` (closes the `EventSource` so it stops
reconnecting) — and re-targets the stream to the predicted run id the moment
**Start** is clicked, so the very first run streams live instead of waiting for
a reconnect. **Resume** re-attaches first, because the previous stream already
closed itself when the run went `PAUSED`.

`status` frames are logged only when their payload changes: the KPI is updated
on every frame, but a poll that lands on an unchanged day must not add a line to
the log.

---

## 17. Agent instructions: versioning and clamping

Instructions are markdown files with YAML front matter under
`agent_instructions/<folder>/instructions.md`.

**Format requirements**

* YAML front matter delimited by `---`
* 12 mandatory `## ` sections: `identity`, `purpose`, `responsibilities`,
  `input`, `output`, `workflow`, `decision rules`, `validation`,
  `error handling`, `communication`, `prohibited actions`, `dependencies`
* a SHA-256 content hash over the raw text

**Clamping** (`instructions/envelope.py`)

| Parameter | Envelope |
|---|---|
| `rebalance_threshold` | 0.01 – 0.25 |
| `lambda_multiplier` | 0.25 – 4.0 |
| `turnover_cap` | 0.01 – 0.50 |
| `regime_hysteresis_days` | 1 – 30 (int) |

Out-of-range values are **silently bounded** and reported back as
`ClampedAdjustment{field, requested, clamped, minimum, maximum}` — the UI shows
a `Clamped: [...]` badge. Unknown keys, non-numeric values and any
`FORBIDDEN_OVERRIDE_KEYS` (`require_approval`, `bypass_compliance`,
`skip_executor_checks`, `allow_negative_cash`, …) are hard `ValueError`s.

**Versioning** (`instructions/versioning.py`)

* version number = number of backup files + 1
* backups at `storage/instruction_backups/<folder>/v{n}_{hash12}.md`
* `save()` is atomic (temp file + `os.replace`) under an `RLock`, writes an
  `InstructionVersionRow` **and** a hash-chained `instruction_updated` audit
  record, then refreshes the in-memory cache → **hot reload, no restart**
* `READ_ONLY_AGENTS = {"compliance"}` → `PermissionError` → HTTP 403
* `restore(version)` re-saves the old text, i.e. **restore always creates a new
  version**; history is never rewritten
* `diff()` produces a `difflib.unified_diff` with `agent@v{a}` / `agent@v{b}`
  headers

---

## 18. Files and settings

**Files** (`files/manager.py`)

* categories `configs, instructions, client_data, market_data, exports, documents`
* extensions `.csv .json .yaml .yml .txt .md .xlsx .parquet`; max 5 MiB
* filename regex `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$` plus a path-traversal
  guard (`resolved.is_relative_to(category_dir)`)
* content validation: YAML/JSON parse **and** recursive policy-override check
  (rejects forbidden keys, weakened protected floors, exceeded ceilings), CSV
  row count, UTF-8, XLSX `PK\x03\x04` magic, Parquet `PAR1` framing
* versioning: `replace()` backs up first; `restore()` = replace with backup
  bytes → **version keeps climbing**; `delete()` is a soft delete with backup
* atomic writes (`temp file + os.replace`), sha256 per version

**Settings** (`api/routes/settings.py`)

* `GET` merges `configs/*.yaml` with in-process `_RUNTIME_OVERRIDES`
* `PUT` runs `_check_safe_settings()` which rejects weakening
  `PROTECTED_FLOORS`, any `FORBIDDEN_OVERRIDE_KEY`, or exceeding
  `PROTECTED_CEILINGS` → 400

---

## 19. Verification strategy (how we know it works)

```bash
make test      # 157 passed, 1 skipped
```

| Suite | What it proves |
|---|---|
| `tests/unit/` | market generator, money/ledger, optimization trigger, orchestrator, PIT, compliance engine, estimation, executor transactions, file manager, instructions, profiling, risk engine |
| `tests/invariants/` | audit chain integrity, client isolation, compliance, executor safety, **PIT invariant** |
| `tests/property/` | execution state machine, optimizer properties (Hypothesis) |
| `tests/metamorphic/` | **look-ahead**: scramble post-*t* prices → identical day-*t* decisions |
| `tests/adversarial/` | instruction attacks, executor adversarial cases, execution-agent boundary |
| `tests/concurrency/` | executor race conditions |
| `tests/integration/` | vertical slice, API contract (incl. SSE + replay), optimizer→risk, orchestrator workflow, defense drills, **live SSE tail + cooperative control** |
| `tests/performance/` | 50 clients × 504 days under budget, chaos injection |

Headline numbers from `README.md`: 50×504 @ seed 42 → `85.751s` (< 180s budget),
`orders=2295`, `executed=1681`, `rejected=578`, `active_breaches=0`,
`passive_breaches=2990` (avg cure 3.00 days), `final_aum=$61,941,490.49`;
mutation check `17/17` killed.

---

## 20. Configuration reference

| File | Contents |
|---|---|
| `configs/asset_universe.yaml` | tradable assets, classes, sectors, fee/impact, product risk bands, eligibility |
| `configs/portfolio.yaml` | client policy defaults: concentration cap, class min/max |
| `configs/risk_limits.yaml` | `max_single_position`, `confidence` |
| `configs/execution.yaml` | fee bps, slippage bps, settlement days, `require_approval` |
| `configs/simulation.yaml` | seed, clients, trading days |

Environment (`src/app/config.py`):

| Var | Default | Notes |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./yubi.db` | production must point at PostgreSQL 16 for `FOR UPDATE` row locks and role restrictions |
| `HMAC_SECRET` | development placeholder | **must** be replaced in production |
| `STATIC_DIR` | `frontend` | SPA mount |
| `CORS_ORIGINS` | `http://localhost:8000,http://127.0.0.1:8000` | comma-separated |

---

## 21. Known limitations

1. **Two divergent pipelines** (§3) — `Orchestrator.run_day` vs the inlined
   simulator loop. Semantics agree today; a change made in only one will drift.
2. **`POST /start` is synchronous** — the whole run executes inside the HTTP
   request thread. Long `days` values block the caller. The SSE stream keeps the
   UI informed meanwhile, but there is no job queue.
3. **Cooperative cancellation is single-process** — `should_stop` is a Python
   closure and cannot cross a `ProcessPoolExecutor` boundary, so sharded runs
   (`workers > 1`) always run to their requested end day.
4. **Settings overrides are process-memory only** — `_RUNTIME_OVERRIDES` is lost
   on restart; the YAML on disk is never rewritten.
5. **No URL routing in the SPA** — page state resets on reload.
6. **SQLite mode is single-writer** — row-level `FOR UPDATE` locking and the
   `yubi_app` role restrictions only exist on PostgreSQL 16.
7. **Synthetic market data** — factor/GARCH/jump simulation, not live feeds.
8. **Unused helper modules** — `optimization/{fallback,rounding,constraints}.py`,
   `risk/{stress,reverse_stress,liquidity,component_var}.py` are standalone
   helpers with no production callers (the live logic is inline in
   `optimizer.py` and `risk/engine.py`). `risk/backtest.py` is imported by tests.
9. **Market agent logging is uneven** — `market_analysis` logs once per shard
   while `monitoring_reporting` logs every client-day, so `AgentExecution`
   counts are not comparable across agents.

---

## 22. What changed in this pass

| # | Change | Files | Why |
|---|---|---|---|
| 1 | **Live SSE tail** — `/api/simulation/stream` now polls the database every 0.5 s and keeps emitting `day_completed` / `chaos_fault_blocked` / `status` frames while a run is `RUNNING`, instead of replaying 10 rows and closing | `api/routes/simulation.py` | The old stream closed after ~11 frames; `EventSource` reconnected every 3 s, producing duplicate log lines and no real live view |
| 2 | **`Last-Event-ID` resume** — events carry SSE `id:` lines, and a reconnect switches to an ascending incremental window (`id > Last-Event-ID`) | `api/routes/simulation.py` | An ascending window with `LIMIT` resumes exactly where it stopped; a descending one silently skips rows during a reconnect gap (a 504-day run emits ~5.9 events/s) |
| 3 | **Cooperative pause/stop** — `should_stop` threaded from a new control registry into the day loop, so `/pause` and `/stop` actually interrupt an in-flight run | `simulation/control.py` (new), `simulation/simulator.py`, `api/routes/simulation.py` | Both endpoints previously only flipped a status column the running loop never re-read |
| 4 | **`stopped_early` propagation + status fidelity** — early exits are reported, and an operator-imposed `STOPPED` survives the computed `PAUSED` | `simulation/simulator.py` | A stop before the end of the run previously reported `COMPLETED` |
| 5 | **Live committed-day reporting** — `/status` and every `status` frame use `MAX(day)` over the run's day events rather than the run row, which is only flushed on exit | `api/routes/simulation.py` | The Committed Day KPI sat at `0 / 504` for the entire run |
| 6 | **`RequestIdMiddleware` actually registered** | `main.py`, `middleware/request_id.py` | It was implemented but never added to the app — dead code |
| 7 | **Frontend live KPIs + stream retargeting** — `status`/`day_completed`/`chaos_fault_blocked` listeners, and the stream is re-pointed to the predicted run id the moment Start is clicked | `frontend/pages/simulation.js` | The first-ever run had no stream attached, and `chaos_fault_blocked` was never displayed |
| 8 | **9 new tests** covering the registry, `should_stop` (before day 1 and mid-run), gap-free incremental windows, the live tail, fast-close for terminal runs, and `stop_signalled` | `tests/integration/test_live_stream_and_control.py` (new) | None of the above had coverage |
| 9 | **Fresh start now purges the previous run's output for the same id** — deletes stale `simulation_events` and `client_metrics` alongside the run row; resume keeps them | `simulation/simulator.py`, `tests/integration/test_live_stream_and_control.py` | Run ids derive from `seed/clients/days`, so re-running is common. The old code deleted only the run row, so a re-run inherited the previous run's day events — `/status` reported `live_day=504/504` when the run had reached day 2 — and analytics, which queries metrics by `simulation_id`, averaged across every prior attempt |
| 10 | **Streams end with an explicit `end` frame** — every exit path of `/stream` emits it, and the UI closes the `EventSource` on receipt; `status` frames are logged only when their payload changes, and Resume re-attaches the stream | `api/routes/simulation.py`, `frontend/pages/simulation.js`, tests | Closing alone is indistinguishable from a dropped connection, so `EventSource` reconnected every `retry: 2000` ms and re-emitted an identical `status` frame each time — a terminal run appended the same log line every 2 s, forever |

**Test result after this pass: 157 passed, 1 skipped** (baseline was
146 passed, 1 skipped — no regressions).

### Data hygiene note

The shipped `yubi.db` predates fix 9 and held duplicated output for two run ids
(`chaos-s42-c20-d60` at 2×, `sim-s42-c5-d20` at 3×). Both have since been
re-run under the fixed code, which purged the stale rows on the fresh start; the
log now holds exactly one `day_completed` per committed day for every run id.
Any *other* polluted id self-heals the next time it is started, or can be
cleared outright with `POST /api/simulation/reset`.

---

## 23. Frontend visual system (Aurora Terminal)

The SPA is styled as a single dark "Aurora Terminal" theme. There is still no
build step and no npm dependency: plain CSS plus ES modules.

**Design tokens** — `frontend/css/variables.css` holds the palette (deep-space
surfaces, cyan `#22d3ee`, indigo `#6366f1`, violet `#a855f7`, mint `#2df5c5`,
amber, rose), the brand/cool/mint/warm/danger/violet gradients, glows, radii and
motion easings. `frontend/css/app.css` is the only stylesheet and layers the
aurora background, glass cards, topbar, tables, forms and the sidebar on top of
those tokens.

**Density** — the UI is deliberately compact so a ~980 px window shows a full
dashboard without zooming out: 13 px base font, 220 px sidebar column, 12–14 px
card padding, KPI cards ≥ 96 px tall, chart canvases 180–236 px, 6–8 px table
cell padding. Responsive steps:

| Breakpoint | Behaviour |
|---|---|
| ≤ 1240 px | two-column main grid collapses to one column |
| ≤ 1080 px | four-up KPI rows become two-up |
| ≤ 860 px | sidebar dock becomes a horizontal top strip and the main area goes full width |

**Charts** — `frontend/js/charts.js` implements every visual with the Canvas 2D
API (`drawLineChart`, `drawBarComparison`, `drawGroupedBars`, `drawHeatmap`,
`drawDonut`, `drawGauge`, `drawSparkline`, `drawHistogram`, `drawRadar`,
`drawRegimeStrip`, `drawAllocationBands`, `drawWaterfall`). All of them are
device-pixel-ratio aware, registered for redraw on resize, and support a hover
tooltip by re-rendering with a hover index (`canvas._chartEntry`) plus one shared
`.chart-tip` element. The SVG ring helper in `ui.js` and the canvas gauges both
**scale their centre text to the ring radius**, so values such as `100%` or
`0.59%` and their captions always fit inside the circle instead of overflowing.

**3D sidebar dock** — the left rail is a floating rounded panel (20 px radius,
layered inset/outer shadows, top-left indigo and bottom-right cyan radial
washes) rather than a flat column. Each nav option has a beveled 26 px icon tile;
hovering tilts the tile in perspective and runs a per-page icon animation
(`ico-tiles`, `ico-bounce`, `ico-pulse`, `ico-wiggle`, `ico-spin`, `ico-rise`),
and clicking re-triggers the tile animation plus a cyan ripple by toggling a
`burst` class for 650 ms (`frontend/js/app.js`). The brand mark tilts on hover.

**Real Yubi brand** — the brand area uses Yubi's official logo lockup rather than
a generic mark:

| Asset | Use |
|---|---|
| `frontend/assets/yubi-logo.svg` | official dark lockup (navy wordmark + grey/yellow/red nodes) for light surfaces |
| `frontend/assets/yubi-logo-light.svg` | reversed lockup: wordmark and mark recoloured `#F4F7FF`, brand node colours preserved — used on the dark dock |
| `frontend/assets/yubi-mark.svg` | square mark, wired as the favicon / apple-touch-icon |

The Yubi name and logo are Yubi's trademarks and are used here only to brand
this internal portfolio-manager case study.

**Static asset caching** — `src/app/main.py` registers
`static_assets_no_store`, an HTTP middleware that sets
`Cache-Control: no-store, must-revalidate` on every response that is not under
`/api`. Without it, browsers heuristically cached ES modules, and a reload could
mix a new page module with an old `ui.js`, producing blank pages or missing
exports. API responses keep their own cache policy.

The OpenAPI contract test (`tests/integration/test_api_contract.py`) still parses
`frontend/js/api.js`, so the visual pass added no endpoints. All six pages were
exercised in a real browser at ~980 px with zero console errors.
