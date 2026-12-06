<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="frontend/assets/yubi-logo-light.svg">
  <img alt="Yubi" src="frontend/assets/yubi-logo.svg" height="56">
</picture>

# Autonomous Portfolio Manager

**Seven coordinated agents. Fifty client portfolios. Five hundred and four trading days.**
**Zero active compliance breaches.**

A safety-first, multi-agent portfolio-management system built for the
**Yubi Engineering Campus Challenge, Problem 5**.

<br>

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![Frontend](https://img.shields.io/badge/Frontend-Vanilla_JS-F7DF1E?logo=javascript&logoColor=black)
<br>
![Tests](https://img.shields.io/badge/tests-157_passed-2ea44f)
![Mutation](https://img.shields.io/badge/mutation_kill_rate-17%2F17-2ea44f)
![Active breaches](https://img.shields.io/badge/active_breaches-0-2ea44f)
![Eval runtime](https://img.shields.io/badge/50×504_eval-85.75s-blue)

[Quickstart](#-quickstart) ·
[Five-Minute Demo](#-five-minute-live-demo) ·
[Architecture](#-architecture) ·
[The Mathematics](#-the-mathematics) ·
[Safety Guarantees](#-safety-guarantees) ·
[Benchmarks](#-measured-benchmarks)

</div>

---

## Why this project is different

Most portfolio demos stop at an optimizer and a chart. This one is built around a harder question:
**how do you let software trade for real clients and still be able to prove it never broke a rule?**

| Principle | How it is enforced |
|---|---|
| **No look-ahead** | Agents only ever see a `PointInTimeView(t)` whose future data is physically unreachable. |
| **Nobody grades their own homework** | The risk agent never imports the optimizer. Compliance never trusts the risk agent blindly. |
| **Compliance is not AI** | Rules are pure, deterministic functions. Same inputs, same decision, every time, replayable on demand. |
| **Approvals cannot be forged or reused** | Every approval is an HMAC-SHA256 signature bound to the exact order, versions, price band and expiry. |
| **Defense in depth** | The executor re-verifies cash, holdings, signature and price band on its own, even if compliance had a bug. |
| **Nothing is hidden** | Every decision lands in a hash-chained, append-only audit log you can replay from the UI. |

---

## At a glance

<div align="center">

| 50 | 504 | 7 | 0 | 17 / 17 |
|:--:|:--:|:--:|:--:|:--:|
| client portfolios | trading sessions | independent agents | active compliance breaches | mutations caught by tests |

</div>

- **Full-stack:** FastAPI + PostgreSQL backend, dependency-free HTML/CSS/vanilla-JS frontend with hand-built canvas charts.
- **Quantitative depth:** regime-switching GARCH market simulator, DPP-compiled CVXPY optimizer, three VaR methods, CVaR, Euler component VaR, six stress scenarios, Kupiec and Christoffersen backtests.
- **Real engineering rigor:** double-entry ledger, T+1 settlement, row locking, idempotent execution, atomic basket fills, checkpointed pause and resume.
- **Live operations:** Server-Sent Events stream, human-only circuit breaker, versioned and clamped agent instructions.

---

## Architecture

```mermaid
flowchart TD
    PIT["PointInTimeView - prefix-only market data"] --> A1
    A1["Agent 1 - Client Profiling"] --> A2
    A2["Agent 2 - Market Analysis, computed once per day"] --> A3
    A3["Agent 3 - Portfolio Optimization, trigger-gated"] --> A4
    A4["Agent 4 - Independent Risk"] --> A5
    A5["Agent 5 - Pure Compliance, HMAC approvals"] --> A6
    A6["Agent 6 - Trade Execution, fills on the next bar"] --> A7
    A7["Agent 7 - Monitoring, read-only"]
    A7 -->|rebalance trigger| A3
```

<details>
<summary>Plain-text version of the diagram</summary>

```text
PointInTimeView(t)  (prefix-only market data)
        |
        v
[1 Client Profiling] -> [2 Market Analysis, once per day] -> [3 Optimization, trigger-gated]
                                                                      |
                                                                      v
[7 Monitoring, read-only] <- [6 Execution, next bar] <- [5 Compliance] <- [4 Independent Risk]
        |
        +--- rebalance trigger ---> back to [3 Optimization]
```

</details>

### The seven agents

| # | Agent | Job | Safety posture |
|---|---|---|---|
| 1 | **Client Profiling** | Turns age, horizon, income and loss limit into a risk score and investment policy. | Invalid or contradictory profiles are frozen: no new trades. |
| 2 | **Market Analysis** | Regime detection, shrunk covariance, expected returns, quarantine of bad prices. | Computed once per day and shared across clients. |
| 3 | **Portfolio Optimization** | Solves for target weights, then rounds to integer share orders. | Output is independently re-audited against every hard constraint. |
| 4 | **Risk Management** | Measures current and post-trade risk, can block a proposal. | No optimizer import. Isolation is structural, not conventional. |
| 5 | **Compliance** | 20 deterministic rules over the whole basket, then signs approvals. | Instructions are read-only. No override path exists. |
| 6 | **Trade Execution** | Atomic, idempotent fills with a double-entry ledger. | Re-verifies everything itself. Never trusts upstream. |
| 7 | **Monitoring** | Sharpe, drawdown, drift, alerts, circuit-breaker state. | Read-only. Recommends, never trades. |

### One trading day, step by step

1. **Settle** T+1 sale proceeds that are now due.
2. **Execute** orders approved yesterday. Decisions happen on day *t*, fills on day *t+1*, never on the signal bar.
3. **Classify breaches.** A market-driven limit breach is *passive*; only risk-reducing trades are allowed to cure it.
4. **Trigger → Optimize → Risk → Compliance.** The optimizer runs only when something changed (initial, drift, policy change, regime change, scheduled review, breach cure, monitoring recommendation).
5. **Chaos probe** (optional). Inject bad orders and assert that every single one is blocked.
6. **Monitor and commit.** One batched transaction per day per shard.

---

## The Mathematics

<details open>
<summary><b>Portfolio optimization</b> (mean-variance with robustness, costs and CVaR)</summary>

<br>

```math
\max_{w} \quad \mu^\top w - \lVert F_{\mathrm{robust}} w \rVert_2 - \lambda \lVert F_{\mathrm{risk}} w \rVert_2^2 - c^\top |\Delta| - \sum_i k_i |\Delta_i|^{3/2}
```

subject to

```math
\sum_i w_i = 1, \quad w \ge 0, \quad \Delta = w - w_0, \quad \lVert \Delta \rVert_1 \le \tau
```

```math
\ell_{\mathrm{class}} \le A w \le u_{\mathrm{class}}, \quad \eta + \frac{1}{(1-\alpha) m} \sum_{j=1}^{m} \max\bigl(L_j(w) - \eta, 0\bigr) \le \mathrm{CVaR}_{\max}
```

- $`\mu`$ comes from shrinkage and Black-Litterman style estimation, never raw sample means.
- $`F^\top F = \Sigma`$, built from an eigendecomposition, so $`\lVert F w \rVert_2^2 = w^\top \Sigma w`$.
- Risk aversion is $`\lambda = \lambda_{\mathrm{client}} \times f(\mathrm{regime}) \times g(\mathrm{horizon})`$.
- The $`|\Delta|^{3/2}`$ term models square-root-style market impact and creates a natural no-trade zone.
- The CVaR constraint is the Rockafellar-Uryasev linear formulation.
- The problem is DPP-compiled **once**, then re-solved with new parameter values. Cold solve **0.036s**, cached **0.00007s**.

**Fallback chain:** `MVO` → `Minimum Variance` → `Hierarchical Risk Parity` → `Hold Current` → `REVIEW_REQUIRED`. Every candidate must pass an independent numeric re-check of all hard constraints, regardless of what the solver reports.

</details>

<details>
<summary><b>Risk measurement</b></summary>

<br>

| Measure | Definition |
|---|---|
| Historical VaR | $`\max(0, -Q_{1-\alpha}(r))`$ |
| Parametric VaR | $`\max(0, z_\alpha \sigma - \mu)`$ with $`z_\alpha = \Phi^{-1}(\alpha)`$ |
| Filtered historical VaR | EWMA volatility filter $`\sigma_t^2 = 0.94 \sigma_{t-1}^2 + 0.06 r_{t-1}^2`$, standardize, rescale, take the quantile |
| **Reported VaR** | $`\max(\mathrm{parametric}, \mathrm{historical}, \mathrm{filtered})`$, the conservative envelope |
| Component VaR (Euler) | $`\mathrm{CompVaR}_i = z_\alpha w_i (\Sigma w)_i / \sigma_p - w_i \mu_i`$, which sums exactly to parametric VaR |
| Bond stress P&L | $`\Delta P / P \approx -D \Delta y + \tfrac{1}{2} C (\Delta y)^2`$ |

Six stress scenarios run on every portfolio: equity crash, correlation spike, volatility spike, rate shock, credit widening and liquidity shock. A reverse stress test reports how far a shock can scale before a limit is breached.

**Model validation, not just model use.** a VaR exception is a day where the loss exceeds the VaR forecast, $`x_t = 1`$ if $`r_t < -\mathrm{VaR}_t`$. Exceptions are tested with the Kupiec proportion-of-failures statistic:

```math
LR_{\mathrm{POF}} = -2 \Bigl[ x \ln p_0 + (n-x) \ln(1-p_0) - x \ln \hat{p} - (n-x) \ln(1-\hat{p}) \Bigr] \sim \chi^2_1
```

plus the Christoffersen independence test and the combined conditional coverage test $`LR_{cc} = LR_{\mathrm{POF}} + LR_{\mathrm{ind}}`$.

</details>

<details>
<summary><b>Synthetic market model</b></summary>

<br>

A seeded generator composes several real stylized facts so that the data is statistically meaningful and fully reproducible:

- Equity, rate and credit-spread **factors** with a realistic cross-asset covariance structure.
- **GARCH(1,1)** volatility clustering and Student-t style fat tails.
- **Merton-style jumps** that make the crash scenario genuinely bite.
- **Markov regime switching** (calm, stress and more), with correlations that rise in stress.
- **Bonds priced from yield changes** using duration and convexity, with money-market accrual.
- Per-asset **liquidity** (spread, average daily volume, impact) feeding liquidity floors and liquidity-adjusted VaR.
- A built-in **stylized-facts test** asserts fat tails, volatility clustering and leverage effects, so the generator cannot silently degrade.

Scenarios: `default`, `crash`, `high_vol`, `liquidity_deterioration`.

</details>

<details>
<summary><b>Cryptographic approvals and the audit chain</b></summary>

<br>

```math
h_{\mathrm{order}} = \mathrm{SHA256}\bigl(\mathrm{canonical}(\mathrm{order})\bigr)
```

```math
\sigma = \mathrm{HMAC}_K\bigl(h_{\mathrm{order}}, \mathrm{client}, v_{\mathrm{portfolio}}, v_{\mathrm{market}}, h_{\mathrm{ruleset}}, \mathrm{price\ band}, t_{\mathrm{expiry}}\bigr)
```

```math
h_n = \mathrm{SHA256}\bigl(h_{n-1} \Vert r_n\bigr), \quad h_0 = 0^{64}
```

Change anything about an order, let a version go stale, or let an approval expire, and verification fails automatically. Tamper with any audit row and every later hash breaks.

</details>

---

## Safety Guarantees

These are executable invariants, each backed by tests rather than claims. See [`docs/INVARIANTS.md`](docs/INVARIANTS.md) for the full table mapping each invariant to its enforcing code and proving test.

| Area | Guarantee |
|---|---|
| **Compliance** | No execution without a valid approval. Rejected orders never execute. Restricted assets are never traded. |
| **Approvals** | Bound to the exact order. A changed, stale or expired order needs a fresh approval. |
| **Financial** | Cash and holdings are never negative (also enforced by DB check constraints). Ledger entries always sum to zero. |
| **Execution** | Idempotent: a retry is a no-op. All-or-nothing database transactions with full rollback. |
| **Multi-client** | Client A's cash and holdings are never touched by Client B's workflow. |
| **Concurrency** | Row locks, versioned portfolios and a unique `(client_id, idempotency_key)` constraint. 20 racing workers produce exactly one execution. |
| **Breaches** | *Active* breaches (caused by a trade) are held at **zero**. *Passive* breaches (caused by the market) may only be reduced, with a tracked cure deadline. |
| **Audit** | Hash-chained, append-only, with replay. Any decision can be re-run and must match exactly. |
| **Governance** | Protected floors and ceilings stop anyone, including operators, from weakening compliance. Only a human can clear a circuit breaker. |
| **Instructions** | Editable markdown is clamped inside a code-defined safe envelope. It can never override an invariant, and the compliance agent's file is read-only. |

---

## Measured Benchmarks

> Hardware: Intel 16-core CPU, 15.63 GB RAM. Docker Desktop with 16 CPUs and 7.58 GB. Python 3.12.4.
> All figures below are measured outputs, not estimates.

| Workload | Result |
|---|---|
| **50 clients × 504 days** (`seed=42`) | **85.751 s** against a 180 s budget |
| Orders / executed / rejected | 2,295 / 1,681 / 578 |
| Active breaches | **0** |
| Passive breaches | 2,990 (average cure 3.00 days) |
| Final AUM | USD 61,941,490.49 |
| **10-seed evaluation** (`50 × 504`) | 691.779 s, 10,295 executed, 2,549 rejected, **0 active breaches**, mean Sharpe 0.2653, mean final AUM USD 62,373,306.11 |
| Optimizer (DPP) | 0.036 s cold, 0.00007 s cached |
| **Chaos injection** (`rate=0.05`) | 62 injected, **62 blocked, 0 executed** |
| **Mutation check** | 17 of 17 deliberately broken rules or checks caught (100%) |
| Test suite | 157 passed, 1 skipped |

---

## Five-Minute Live Demo

A guided click path that shows the whole safety story. Full script also in [`docs/DEMO.md`](docs/DEMO.md).

**1. Launch the platform**
- Run `docker compose up --build` (or `uvicorn app.main:app --host 0.0.0.0 --port 8000`) and open <http://localhost:8000/>.
- Confirm the top-bar pill reads **`API ok`**.

**2. Start a simulation and watch live events (Simulation Center)**
- Click **Simulation Center** in the left sidebar.
- Set `Clients = 10`, `Days = 30`, switch on **Chaos Mode (5% faults)**, and click **Start**.
- Watch the **Live SSE Event Stream** fill with `status` and `day_completed` events. Confirm that **Chaos Injected / Blocked / Executed** shows `0` executed faults.

**3. Inspect and replay a decision (Trades & Compliance)**
- Click **Trades & Compliance**.
- Filter decisions by `REJECTED` (or pick any decision) and click **Inspect**.
- Review `passed_rules`, `failed_rules`, `versions` and `order_hashes`, then click **Replay Decision** and confirm **`REPLAY: MATCH`**.
- Confirm **Active Breaches (Target 0)** remains `0`.

**4. Inspect client suitability and risk (Clients & Detail)**
- Click **Clients & Detail**, pick a client, and review `Effective Risk Score`, `Conservative VaR (95%)`, `CVaR (95%)` and the target allocation chart.

**5. Edit an instruction and watch behavior change (Agents & Instructions)**
- Click **Agents & Instructions**, select `portfolio_optimization`, change `rebalance_threshold: 0.05` to `0.02`, and click **Save & Reload**.
- Try `0.99` to see the **clamping warning**. Try editing `compliance` to see the read-only **`403`** guard.
- Use **Diff** and **Restore From** to verify versioned rollback, then open **Analytics, Files & Settings** to compare strategies against baselines and export CSV or JSON.

---

## Quickstart

### Option A: Docker (production-shaped, PostgreSQL 16)

```bash
docker compose up --build
```

| URL | What |
|---|---|
| <http://localhost:8000/> | Web application |
| <http://localhost:8000/docs> | Interactive Swagger / OpenAPI |
| <http://localhost:8000/api/health> | Liveness check |

### Option B: Local (SQLite, no external services)

```bash
python -m venv .venv
.venv\Scripts\activate              # Windows
# source .venv/bin/activate         # macOS / Linux
pip install -r requirements.lock

set PYTHONPATH=src                  # PowerShell: $env:PYTHONPATH='src'
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

> SQLite mode is for convenience. Row-level `FOR UPDATE` locking and the restricted `yubi_app` database role exist only on PostgreSQL 16.

### Commands

| Command | Purpose |
|---|---|
| `make run` / `docker compose up --build` | Start the full platform |
| `make eval` | One-command evaluation: **50 clients × 504 days, seed 42** |
| `python scripts/run_simulation.py --seeds 10 --clients 50` | Multi-seed out-of-sample evaluation |
| `python scripts/chaos.py --rate 0.05` | Fault injection: every injected bad order must be blocked |
| `python scripts/out_of_sample.py` | Out-of-sample stress scenarios |
| `python scripts/replay_decision.py --all` | Replay every recorded compliance decision |
| `python scripts/mutation_check.py` | Disable each safety rule in turn and prove a test fails |
| `make test` | Full test suite |
| `make lint` | Compile check across `src`, `scripts` and `tests` |

---

## The Frontend

A dependency-free ES6-module single-page app. No framework, no build step, no npm.

| Page | What you see |
|---|---|
| **Overview** | KPI cards, equity curve, monthly returns, agent pipeline status, audit trail, one-click quick demo |
| **Clients & Portfolios** | Searchable directory. Per client: risk score, VaR, CVaR, drawdown, target allocation, holdings, decisions |
| **Simulation Center** | Presets, controls, chaos toggle, live SSE log, start, pause, resume, stop and reset |
| **Trades & Compliance** | Decision inspector with passed and failed rule pills, **Replay Decision**, orders, executions, human circuit-breaker clear |
| **Agents & Rules** | Instruction editor with clamping warnings, version diff and restore. Compliance marked read-only |
| **Analytics & Settings** | Performance vs baselines, drawdown, correlation heatmap, file manager, settings, CSV and JSON export |

The **Aurora Terminal** design system uses a dark theme with cyan, indigo and violet accents, a floating 3D sidebar dock with animated icons, and twelve hand-built canvas chart types (line, grouped bars, heatmap, donut, gauge, radar, waterfall and more). All charts are pixel-ratio aware, redraw on resize and show hover tooltips.

**Live updates** use Server-Sent Events with `Last-Event-ID` resume, so reconnects never duplicate or skip events. Streams close cleanly with an explicit `end` frame.

---

## API Overview

Interactive docs live at `/docs`. Main groups:

| Group | Highlights |
|---|---|
| **Simulation** | `POST /api/simulation/start · pause · resume · stop · reset`, `GET /status`, `GET /stream` (SSE) |
| **Compliance** | `GET /decisions`, `POST /decisions/{id}/replay`, `GET /rulesets`, `POST /circuit-breaker/clear` (human-only) |
| **Agents** | `GET /api/agents`, `PUT /{name}/instructions`, `/versions`, `/diff`, `/restore` |
| **Trades** | `/orders`, `/executions`, `/settlements` |
| **Analytics** | `/performance`, `/baselines`, `/export?format=json\|csv` |
| **Clients and Portfolios** | `/clients`, `/{id}/policy`, `/{id}/risk`, `/portfolios`, `/holdings`, `/transactions` |
| **Market** | `/snapshot`, `/regime`, `/correlation`, `/quarantined` |
| **Files and Settings** | Full file manager with versioning, plus validated settings overrides |

Every response carries an `x-request-id`. Unexpected errors return a generic `500` without leaking internals.

---

## Verification Strategy

```bash
make test        # 157 passed, 1 skipped
```

| Suite | What it proves |
|---|---|
| `tests/unit` | Market generator, money and ledger, optimizer trigger, compliance engine, risk engine, executor transactions, file manager, instructions |
| `tests/invariants` | Audit-chain integrity, client isolation, executor safety, point-in-time invariant |
| `tests/property` | Hypothesis state machine for execution, optimizer properties |
| `tests/metamorphic` | **Look-ahead proof:** scramble every price after day *t* and decisions on day *t* are byte-identical |
| `tests/adversarial` | Tampered orders, forged approvals, malicious instruction files, executor boundary attacks |
| `tests/concurrency` | 20 racing workers: exactly one winner, consistent final state |
| `tests/integration` | Full vertical slice, API contract, SSE tail, defense drills, live pause and stop |
| `tests/performance` | 50 × 504 under budget, chaos injection |

**Mutation testing** goes one step further than coverage: each compliance rule and executor check is disabled in turn, and at least one test must fail. Result: **17 of 17 killed**.

---

## Repository Layout

```text
yubi-portfolio-manager/
├── README.md · SUBMISSION.md · AI_LOG.md · Dockerfile · docker-compose.yml · Makefile
├── src/app/
│   ├── main.py                 FastAPI app, middleware, static frontend mount
│   ├── agents/                 Seven agents + orchestrator + message protocol
│   ├── domain/                 Decimal money, double-entry ledger, immutable snapshots
│   ├── market/                 Generator, GARCH, jumps, bonds, PointInTimeView, quality
│   ├── estimation/             EWMA and Ledoit-Wolf covariance, return shrinkage, regimes
│   ├── optimization/           DPP CVXPY optimizer, fallback chain, rounding
│   ├── risk/                   VaR, CVaR, component VaR, stress, backtests (no optimizer import)
│   ├── compliance/             Pure rules, HMAC approvals, governance, breach handling
│   ├── execution/              Executor, order manager, T+1 settlement
│   ├── simulation/             Simulator, triggers, fault injection, run control
│   ├── instructions/           YAML front matter parsing, envelope clamping, versioning
│   ├── files/                  Secure file manager
│   ├── database/               Models, repositories, audit chain
│   └── api/routes/             REST + SSE endpoints
├── frontend/                   index.html, css/, js/, pages/, assets/
├── agent_instructions/         global/ + one instructions.md per agent
├── configs/                    simulation, portfolio, risk limits, assets, execution
├── migrations/ · scripts/ · tests/ · docs/
```

---

## Configuration

| File | Contents |
|---|---|
| `configs/asset_universe.yaml` | Assets, classes, sectors, fees, impact, product risk bands |
| `configs/portfolio.yaml` | Client policy defaults and class limits |
| `configs/risk_limits.yaml` | Position and confidence limits |
| `configs/execution.yaml` | Fees, slippage, settlement days |
| `configs/simulation.yaml` | Seed, client count, trading days |

| Environment variable | Default | Note |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./yubi.db` | Use PostgreSQL 16 in production |
| `HMAC_SECRET` | development placeholder | **Must be replaced in production** |
| `CORS_ORIGINS` | `http://localhost:8000,http://127.0.0.1:8000` | Comma-separated |
| `STATIC_DIR` | `frontend` | SPA mount path |

---

## Documentation

| Document | Purpose |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Data flow and agent interactions |
| [`docs/HOW_IT_WORKS.md`](docs/HOW_IT_WORKS.md) | Deep dive into every subsystem |
| [`docs/CONTRACTS.md`](docs/CONTRACTS.md) | Schemas for every agent input and output |
| [`docs/INVARIANTS.md`](docs/INVARIANTS.md) | Each invariant, its enforcing code and proving test |
| [`docs/MARKET_MODEL.md`](docs/MARKET_MODEL.md) | Market simulator assumptions |
| [`docs/DEFENSE.md`](docs/DEFENSE.md) | Likely review questions and how the design answers them |
| [`docs/DEMO.md`](docs/DEMO.md) | Five-minute demo script |
| [`SUBMISSION.md`](SUBMISSION.md) | Challenge write-up |
| [`AI_LOG.md`](AI_LOG.md) | Real AI-assistance audit log with bugs found and fixed |

---

## Known Limitations

Honest boundaries of this prototype:

- **Two pipeline implementations.** `Orchestrator.run_day` is the validated, generic version. The simulator loop is the fast inlined version used by real runs. Semantics agree today. A rule change must be made in both.
- **`POST /start` runs synchronously** inside the request. There is no job queue yet. The SSE stream keeps the UI informed meanwhile.
- **Cooperative pause and stop work in a single process.** Sharded multi-process runs always run to their requested end day.
- **Settings overrides live in process memory** and reset on restart.
- **The frontend has no URL routing.** A reload returns to the overview.
- **SQLite mode is single-writer.** Row locks and role restrictions need PostgreSQL 16.
- **Market data is synthetic.** It is a factor, GARCH and jump simulation, not a live feed. That is what makes 504-day runs deterministic and testable.
- **Some helper modules are unused** in production paths: `optimization/{fallback,rounding,constraints}.py` and parts of `risk/`.

### What breaks at 10× scale, and the plan

| Bottleneck | Remediation |
|---|---|
| Optimizer solves | Keep DPP compilation, widen the solution cache, solve only on triggers |
| Database write volume | Batch per day per shard, partition audit and event tables |
| Covariance estimation | Already shared once per day, move to incremental updates |
| Synchronous runs | Background worker queue with persisted checkpoints (already resumable) |

---

## Acknowledgments

Built for the **Yubi Engineering Campus Challenge**. AI development tools were used during construction, and every flawed suggestion that was caught is recorded in [`AI_LOG.md`](AI_LOG.md).

*The Yubi name and logo are trademarks of Yubi and are used here only to brand this internal portfolio-manager case study.*

---

<div align="center">

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="frontend/assets/yubi-logo-light.svg">
  <img alt="Yubi" src="frontend/assets/yubi-logo.svg" height="44">
</picture>

<br><br>

### Autonomous by design. Accountable by construction.

<sub>Built to be defended, not just demonstrated.</sub>

<br>

</div>
