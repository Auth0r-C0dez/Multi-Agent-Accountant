# Five-Minute Live Demo Click Path

1. **Launch the platform**
   - Run `docker compose up --build` (or `uvicorn app.main:app --host 0.0.0.0 --port 8000`) and open `http://localhost:8000/`.
   - Confirm the top bar pill reads `API ok`.

2. **Start a simulation & watch live SSE events (Simulation Center)**
   - Click **Simulation Center** in the left sidebar.
   - Choose `Clients = 10`, `Days = 30`, toggle **Chaos Mode (5% faults)**, and click **Start**.
   - Watch the **Live SSE Event Stream** panel populate `status` and `day_completed` events and verify `Chaos Injected / Blocked / Executed` shows `0` executed faults.

3. **Inspect & replay a decision (Trades & Compliance)**
   - Click **Trades & Compliance**.
   - Filter decisions by `REJECTED` (or pick any decision in the table) and click **Inspect**.
   - Review `passed_rules`, `failed_rules`, `versions`, and `order_hashes`, then click **Replay Decision** to verify `REPLAY: MATCH`.
   - Confirm **Active Breaches (Target 0)** remains `0`.

4. **Inspect client suitability & risk (Clients & Detail)**
   - Click **Clients & Detail**, pick a client, and review `Effective Risk Score`, `Conservative VaR (95%)`, `CVaR (95%)`, and target allocation chart.

5. **Edit an instruction parameter & observe behavior (Agents & Instructions)**
   - Click **Agents & Instructions**, select `portfolio_optimization`, change `rebalance_threshold: 0.05` to `0.02`, and click **Save & Reload** (or try `0.99` to see the clamping warning, and try editing `compliance` to see the read-only `403` guard).
   - Use **Diff** and **Restore From** to verify versioned rollback, then return to **Analytics, Files & Settings** to compare strategies vs baselines and export CSV/JSON.
