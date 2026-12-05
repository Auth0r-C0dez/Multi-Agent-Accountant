import { api } from "/js/api.js";
import { confirmAction, errorState, escapeHtml, fmtMoney, loading, toast } from "/js/ui.js";

let activeStream = null;

export async function renderSimulation(root) {
  if (activeStream) {
    activeStream.close();
    activeStream = null;
  }
  loading(root, "Loading simulation state…");
  try {
    const [status, eventsRes] = await Promise.all([api.simulationStatus(), api.simulationEvents()]);
    const summary = status.summary || {};
    root.innerHTML = `
      <div class="card">
        <div class="row" style="justify-content:space-between;margin-bottom:10px">
          <h3>Simulation Controls</h3>
          <div class="row">
            <button class="btn secondary sm sim-preset" data-c="5" data-d="20" data-chaos="0">Preset: Quick (5x20)</button>
            <button class="btn secondary sm sim-preset" data-c="10" data-d="30" data-chaos="0">Standard (10x30)</button>
            <button class="btn secondary sm sim-preset" data-c="10" data-d="30" data-chaos="1">Chaos Audit (10x30)</button>
          </div>
        </div>
        <div class="form-grid">
          <label class="field">Seed<input id="sim-seed" type="number" value="42"></label>
          <label class="field">Clients (1–50)<input id="sim-clients" type="number" min="1" max="50" value="5"></label>
          <label class="field">Trading Days (2–504)<input id="sim-days" type="number" min="2" max="504" value="20"></label>
          <label class="field">Market Scenario
            <select id="sim-scenario">
              <option value="default">Normal (Markov Regime)</option>
              <option value="crash">Equity Crash</option>
              <option value="high_vol">High Volatility</option>
              <option value="liquidity_deterioration">Liquidity Shock</option>
            </select>
          </label>
        </div>
        <div class="row" style="margin-top:12px;justify-content:space-between">
          <div class="row">
            <button class="btn" id="sim-start">Start Simulation</button>
            <button class="btn secondary" id="sim-pause">Pause</button>
            <button class="btn secondary" id="sim-resume">Resume</button>
            <button class="btn warn" id="sim-stop">Stop</button>
            <button class="btn danger" id="sim-reset">Reset</button>
          </div>
          <label class="row" style="font-size:12px;color:var(--muted)"><input id="sim-chaos" type="checkbox"> Chaos Fault Injection (5%)</label>
        </div>
      </div>

      <div class="grid grid-4">
        <div class="card"><div class="kpi-label">State</div><div class="kpi-value primary" id="sim-state">${escapeHtml(status.status)}</div></div>
        <div class="card"><div class="kpi-label">Committed Day</div><div class="kpi-value">${status.last_committed_day ?? 0} / ${status.total_days ?? 0}</div></div>
        <div class="card"><div class="kpi-label">Chaos Injected / Blocked / Executed</div><div class="kpi-value">${summary.faults_injected ?? 0} / <span class="pos">${summary.faults_blocked ?? 0}</span> / <span class="${summary.faults_executed ? "neg" : "pos"}">${summary.faults_executed ?? 0}</span></div></div>
        <div class="card"><div class="kpi-label">Final AUM</div><div class="kpi-value">${fmtMoney(summary.final_aum || 0)}</div></div>
      </div>

      <div class="card">
        <h3>Live SSE Event Stream</h3>
        <pre class="code" id="sim-sse-log">${(eventsRes.events || []).length === 0 ? "No simulation events yet. Click Start Simulation above." : escapeHtml((eventsRes.events || []).slice(0, 25).map((e) => `Day ${e.day} | ${e.event_type} | ${JSON.stringify(e.payload)}`).join("\n"))}</pre>
      </div>
    `;

    root.querySelectorAll(".sim-preset").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.getElementById("sim-clients").value = btn.dataset.c;
        document.getElementById("sim-days").value = btn.dataset.d;
        document.getElementById("sim-chaos").checked = btn.dataset.chaos === "1";
      });
    });

    const logEl = document.getElementById("sim-sse-log");
    activeStream = api.openSimulationStream(status.simulation_id || "");
    activeStream.addEventListener("status", (ev) => {
      logEl.textContent = `[SSE status] ${ev.data}\n` + logEl.textContent;
    });
    activeStream.addEventListener("day_completed", (ev) => {
      logEl.textContent = `[SSE day_completed] ${ev.data}\n` + logEl.textContent;
    });

    document.getElementById("sim-start").addEventListener("click", async () => {
      const btn = document.getElementById("sim-start");
      btn.disabled = true;
      btn.textContent = "Running…";
      try {
        const res = await api.simulationStart({
          seed: Number(document.getElementById("sim-seed").value),
          clients: Number(document.getElementById("sim-clients").value),
          days: Number(document.getElementById("sim-days").value),
          scenario: document.getElementById("sim-scenario").value,
          fault_rate: document.getElementById("sim-chaos").checked ? 0.05 : 0.0,
        });
        toast(`Simulation ${res.status}: ${res.executed} executed, ${res.active_breaches} active breaches`, "ok");
        renderSimulation(root);
      } catch (err) {
        toast(err.message, "bad");
        btn.disabled = false;
        btn.textContent = "Start Simulation";
      }
    });

    document.getElementById("sim-pause").addEventListener("click", async () => {
      try {
        const res = await api.simulationPause(status.simulation_id || "");
        toast(`Paused at day ${res.last_committed_day}`, "warn");
        renderSimulation(root);
      } catch (err) { toast(err.message, "bad"); }
    });

    document.getElementById("sim-resume").addEventListener("click", async () => {
      try {
        const res = await api.simulationResume(status.simulation_id || "");
        toast(`Resumed: ${res.status}`, "ok");
        renderSimulation(root);
      } catch (err) { toast(err.message, "bad"); }
    });

    document.getElementById("sim-stop").addEventListener("click", async () => {
      try {
        const res = await api.simulationStop(status.simulation_id || "");
        toast(`Stopped at day ${res.last_committed_day}`, "warn");
        renderSimulation(root);
      } catch (err) { toast(err.message, "bad"); }
    });

    document.getElementById("sim-reset").addEventListener("click", async () => {
      if (!(await confirmAction("Reset Simulation", "Clear simulation run progress and SSE event logs?"))) return;
      try {
        await api.simulationReset();
        toast("Simulation state reset", "ok");
        renderSimulation(root);
      } catch (err) { toast(err.message, "bad"); }
    });
  } catch (err) {
    root.innerHTML = errorState(err);
  }
}
