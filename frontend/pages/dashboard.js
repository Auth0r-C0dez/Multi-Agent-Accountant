import { api } from "/js/api.js";
import { drawBarComparison, drawLineChart } from "/js/charts.js";
import { navigate } from "/js/navigation.js";
import { emptyState, errorState, escapeHtml, fmtMoney, fmtPct, loading, toast } from "/js/ui.js";

export async function renderDashboard(root) {
  loading(root, "Loading portfolio overview…");
  try {
    const [summary, activity, perf, agentsRes] = await Promise.all([
      api.dashboardSummary(),
      api.dashboardActivity(),
      api.analyticsPerformance(),
      api.listAgents(),
    ]);
    const retCls = summary.cumulative_return >= 0 ? "pos" : "neg";
    const isIdle = summary.simulation_status === "IDLE" && Number(summary.orders || 0) === 0;

    root.innerHTML = `
      <div class="card hero">
        <div class="row" style="justify-content:space-between">
          <div>
            <h3 style="margin-bottom:4px">${isIdle ? "Ready to Run Portfolio Simulation" : `Active Run: ${escapeHtml(summary.simulation_id || "Latest")}`}</h3>
            <div class="kpi-label">${isIdle
              ? "Click Quick Demo to seed 5 clients, simulate 20 market sessions, and populate all charts and audit trails."
              : `Status: <strong>${escapeHtml(summary.simulation_status)}</strong> &bull; ${summary.clients_count} client records &bull; ${summary.orders} orders evaluated`}</div>
          </div>
          <div class="row">
            <button class="btn" id="dash-quick-demo">Run Quick Demo (5 Clients, 20 Days)</button>
            <button class="btn secondary" id="dash-go-sim">Simulation Controls</button>
          </div>
        </div>
      </div>

      <div class="grid grid-3">
        <div class="card">
          <div class="kpi-label">Total AUM</div>
          <div class="kpi-value">${fmtMoney(summary.aum)}</div>
          <div class="kpi-sub">Tracked across active portfolios</div>
        </div>
        <div class="card">
          <div class="kpi-label">Cumulative Return / Sharpe</div>
          <div class="kpi-value ${retCls}">${fmtPct(summary.cumulative_return)} <span style="font-size:15px;color:var(--muted)">(${Number(summary.average_sharpe || 0).toFixed(2)})</span></div>
          <div class="kpi-sub">Portfolio weighted average</div>
        </div>
        <div class="card">
          <div class="kpi-label">Trades & Compliance</div>
          <div class="kpi-value"><span class="pos">${summary.executions}</span> executed / <span class="${summary.rejections ? "warn" : ""}">${summary.rejections}</span> blocked</div>
          <div class="kpi-sub">Active breaches: <strong class="${summary.active_breaches ? "neg" : "pos"}">${summary.active_breaches}</strong> &bull; Passive: ${summary.passive_breaches} &bull; Approval ${fmtPct(summary.approval_rate)}</div>
        </div>
      </div>

      <div class="grid grid-2">
        <div class="card"><h3>Portfolio Equity Curve</h3><canvas id="dash-equity" class="chart"></canvas></div>
        <div class="card"><h3>Monthly Returns</h3><canvas id="dash-monthly" class="chart"></canvas></div>
      </div>

      <div class="grid grid-2">
        <div class="card">
          <h3>Agent Pipeline Status</h3>
          <table>
            <thead><tr><th>Agent</th><th>Version</th><th>Status</th></tr></thead>
            <tbody>
              ${(agentsRes.agents || []).map((a) => `
                <tr>
                  <td><strong>${escapeHtml(a.agent_name)}</strong></td>
                  <td>v${a.version}</td>
                  <td><span class="badge ${a.last_status === "FAILED" ? "bad" : (a.last_status === "IDLE" ? "info" : "ok")}">${escapeHtml(a.last_status)}</span></td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
        <div class="card">
          <h3>Recent Audit & Execution Trail</h3>
          ${(activity.audit_events || []).length === 0
            ? emptyState("No audit events yet. Click 'Run Quick Demo' above to generate live records.")
            : `<table><thead><tr><th>Client</th><th>Event</th><th>Hash</th></tr></thead><tbody>
              ${activity.audit_events.slice(0, 8).map((ev) => `
                <tr>
                  <td>${escapeHtml(ev.client_id.split(":").pop())}</td>
                  <td><span class="badge info">${escapeHtml(ev.event_type)}</span></td>
                  <td style="font-family:var(--mono)">${escapeHtml((ev.record_hash || "").slice(0, 12))}…</td>
                </tr>`).join("")}
              </tbody></table>`}
        </div>
      </div>
    `;

    document.getElementById("dash-go-sim").addEventListener("click", () => navigate("simulation"));
    document.getElementById("dash-quick-demo").addEventListener("click", async () => {
      const btn = document.getElementById("dash-quick-demo");
      btn.disabled = true;
      btn.textContent = "Running simulation…";
      try {
        const res = await api.simulationStart({ seed: 42, clients: 5, days: 20, scenario: "default", fault_rate: 0.05 });
        toast(`Demo finished: ${res.executed} executed, ${res.faults_blocked || 0} chaos faults blocked`, "ok");
        renderDashboard(root);
      } catch (err) {
        toast(err.message, "bad");
        btn.disabled = false;
        btn.textContent = "Run Quick Demo (5 Clients, 20 Days)";
      }
    });

    const eqPoints = (perf.equity_curve || []).map((p) => p.wealth);
    drawLineChart(document.getElementById("dash-equity"), eqPoints, { label: "Cumulative Wealth", color: "#3dd68c" });
    const monthBars = (perf.monthly_returns || []).map((m) => ({ label: `M${m.month}`, value: m.return * 100 }));
    drawBarComparison(document.getElementById("dash-monthly"), monthBars);
  } catch (err) {
    root.innerHTML = errorState(err);
  }
}
