# Architecture

## Data flow
The API/orchestrator reads a frozen point-in-time market snapshot and client state, invokes profiling, market analysis, optimization, risk, compliance, execution, and monitoring agents in sequence, and persists each structured execution. Compliance is a deterministic pure function. Its decision and signed approval are inputs to an executor that independently checks ownership, eligibility, restrictions, cash, quantity, idempotency, and portfolio version. Ledger postings and hash-chained audit records are committed in the same transaction.

## Per-day workflow
For each client-day: profile when client data changes; produce/share the market snapshot; evaluate optimization triggers; propose a long-only target and order; perform independent risk assessment; evaluate compliance; execute only a valid signed approval; value holdings and report drift/return. Execution is at the next bar in the full simulator. This starter's seeded scenario models daily bars explicitly.

## Trigger logic
Optimize on initial setup, policy change, regime change, scheduled review, or drift exceeding the configured band. Otherwise hold and monitor. Trigger outputs are persisted so replay can reproduce why optimization ran.

## Shard model
Partition clients deterministically by `client_id` across worker processes. A worker owns its clients; no cross-client locks are needed. Within a client, serialize mutation with a portfolio row lock and optimistic version. Market data can be shared by immutable version. This prototype runs a single worker.

## Boundaries
Money and ledger use Decimal. Estimation/optimization may use floats. Agents communicate through versioned Pydantic messages. The frontend is static HTML/CSS/ES modules. No agent may bypass the safety path.
