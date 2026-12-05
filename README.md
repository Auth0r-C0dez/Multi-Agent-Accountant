# Yubi Autonomous Portfolio Manager

Safety-first autonomous portfolio-management prototype built as a modular Python monolith for the Yubi Engineering Campus Challenge (Problem 5): seven coordinated agents managing 50 distinct client portfolios over 504 trading sessions with zero active compliance breaches and zero unsuitable trades.

## Architecture

```
PointInTimeView(t) -> [1. Profiling] -> [2. Market Analysis (shared daily)]
                            |                       |
                            v                       v
                      [3. Optimization (DPP CVXPY + Fallback, trigger-gated)]
                                                    |
                                                    v
                      [4. Independent Risk (3-VaR, CVaR, Stress, Backtest)]
                                                    |
                                                    v
                      [5. Pure Compliance (Sequential Basket, HMAC-SHA256)]
                                                    |
                                                    v (next bar, T+1)
                      [6. Executor (Row Lock, Ledger, Hash-Chained Audit)]
                                                    |
                                                    v
                      [7. Monitoring & Circuit Breakers (Read-Only)] ---> (Rebalance Trigger)
```

## Technology Stack
- **Backend**: Python 3.12.4, FastAPI 0.115.6, Pydantic 2.10.4, SQLAlchemy 2.0.36, Alembic 1.14.0, PostgreSQL 16.6 (`psycopg[binary]` 3.2.3)
- **Quant & Verification**: NumPy 2.2.0, Pandas 2.2.3, SciPy 1.14.1, CVXPY 1.6.0 (Clarabel/OSQP/SCS), scikit-learn 1.6.0 (Ledoit-Wolf), PyYAML 6.0.2, Pytest 8.3.4, Hypothesis 6.122.3
- **Frontend**: HTML5, CSS3, vanilla ES6+ modules, Canvas charts, Server-Sent Events (`/api/simulation/stream`)

## Repository Layout
- `src/app/`: FastAPI app (`main.py`), schemas (`schemas/contracts.py`), domain (`domain/`), market (`market/`), estimation (`estimation/`), optimization (`optimization/`), risk (`risk/`), compliance (`compliance/`), execution (`execution/`), simulation (`simulation/`), instructions (`instructions/`), files (`files/`), database (`database/`), agents (`agents/`), API routes (`api/routes/`)
- `frontend/`: `index.html`, `css/`, `js/` (`api.js`, `charts.js`, `navigation.js`, `ui.js`, `app.js`), `pages/` (6 functional pages)
- `agent_instructions/`: `global/` + 7 per-agent `instructions.md` files with YAML front matter
- `configs/`, `migrations/`, `scripts/`, `tests/`, `docs/`

## Quickstart & Commands
- **One-command run (Docker Compose + PostgreSQL 16.6)**:
  `docker compose up --build` (API at `/api/health`, Swagger UI at `/docs`, frontend at `/`).
- **One-command evaluation (50 clients x 504 days, seed 42)**:
  `make eval` (or `python scripts/run_simulation.py`)
  - Multi-seed: `python scripts/run_simulation.py --seeds 10 --clients 50`
  - Chaos fault injection: `python scripts/chaos.py --rate 0.05`
  - Out-of-sample stress: `python scripts/out_of_sample.py`
  - Decision replay: `python scripts/replay_decision.py --all`
  - Mutation check: `python scripts/mutation_check.py`
- **Test suites**:
  `make test` (or `python -m pytest tests -q`)

## Measured Benchmarks & Environment
- **Hardware / Docker**: `Intel64 Family 6 Model 154 Stepping 3, GenuineIntel` (16 cores, 15.63 GB RAM); Docker Desktop (`cpus=16`, `mem=7.58 GB`); Python 3.12.4.
- **50 clients × 504 days (`seed=42`)**: `85.751s` (< `180s` budget), `orders=2295`, `executed=1681`, `rejected=578`, `active_breaches=0`, `passive_breaches=2990` (avg cure `3.00` days), `final_aum=$61,941,490.49`.
- **10-seed evaluation (`50 × 504`)**: `691.779s`, `executed=10295`, `rejected=2549`, `active_breaches=0`, `mean_final_aum=$62,373,306.11`, `mean_sharpe=0.2653`.
- **Optimizer DPP microbenchmark**: `0.036343s` cold, `0.000070s` cached (`status=OPTIMAL`, `cache_hit=True`).
- **Chaos (`rate=0.05`)**: `injected=62`, `blocked=62`, `executed=0` in `9.508s`.
- **Mutation check**: `17/17` killed (`100.0%` kill rate).
- **Clean-room Docker Compose suite**: `140 passed` against PostgreSQL 16.6 (plus `7 passed` in `tests/performance` locally).

## Known Limitations
- Default local `.env.example` / SQLite mode uses placeholder secrets and single-file SQLite locking; production deployment must set `HMAC_SECRET`, `POSTGRES_PASSWORD`, and `DATABASE_URL` pointing to PostgreSQL 16 so row-level `FOR UPDATE` locks and `yubi_app` role restrictions are active.
- Multi-process sharding requires PostgreSQL or a file-backed DB (SQLite `:memory:` is single-process).
- Market returns are synthetic factor/GARCH/jump simulations rather than live market feeds.
