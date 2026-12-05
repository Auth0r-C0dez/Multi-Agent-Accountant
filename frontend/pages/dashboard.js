import { api } from "/js/api.js";
import {
  drawBarComparison,
  drawLineChart,
  drawRegimeStrip,
  drawSparkline,
} from "/js/charts.js";
import { navigate } from "/js/navigation.js";
import {
  decimate,
  deltaChip,
  emptyState,
  errorState,
  escapeHtml,
  fmtCompact,
  fmtMoney,
  fmtNum,
  fmtPct,
  hbarRow,
  icon,
  loading,
  mountCounters,
  ringSVG,
  statusBadge,
  toast,
} from "/js/ui.js";

function auditClass(type) {
  const t = String(type || "").toLowerCase();
  if (t.includes("execution") || t.includes("approval")) return "mint";
  if (t.includes("reject") || t.includes("breach") || t.includes("halt")) return "red";
  if (t.includes("fault") || t.includes("flag")) return "amber";
  return "";
}

export async function renderDashboard(root) {
  loading(root, "Loading portfolio overview…");
  try {
    const [summary, activity, perf, agentsRes, regime, snapshot] = await Promise.all([
      api.dashboardSummary(),
      api.dashboardActivity(),
      api.analyticsPerformance(),
      api.listAgents(),
      api.marketRegime().catch(() => ({ regime: "—", history: [] })),
      api.marketSnapshot().catch(() => ({ prices: {}, expected_returns: {} })),
    ]);

    const sys = perf.system_metrics || {};
    const equity = (perf.equity_curve || []).map((p) => p.wealth);
    const drawdown = (perf.drawdown_series || []).map((p) => p.drawdown * 100);
    const months = perf.monthly_returns || [];
    const retCls = summary.cumulative_return >= 0 ? "pos" : "neg";
    const isIdle = summary.simulation_status === "IDLE" && Number(summary.orders || 0) === 0;
    const approval = Number(summary.approval_rate || 0);
    const sharpe = Number(summary.average_sharpe || 0);
    const sharpeMeter = Math.max(0, Math.min(1, sharpe / 3));

    const movers = Object.entries(snapshot.expected_returns || {})
      .filter(([k]) => k !== "CASH")
      .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
      .slice(0, 6);
    const maxMove = Math.max(...movers.map(([, v]) => Math.abs(v)), 1e-6);

    const audits = (activity.audit_events || []).slice(0, 9);

    root.innerHTML = `
      <section class="hero rev">
        <div class="hero-grid">
          <div>
            <div class="eyebrow"><span class="pip"></span>Portfolio command center</div>
            <h1>${isIdle ? "Your portfolio is ready to run" : "Autonomous portfolio, live"}</h1>
            <p class="hero-sub">
              ${isIdle
                ? "Launch a demo to seed clients, execute <strong>20 market sessions</strong> and populate every chart, audit trail and compliance record."
                : `Run <strong>${escapeHtml(summary.simulation_id || "latest")}</strong> ${statusBadge(summary.simulation_status)}
                   &bull; <strong>${summary.clients_count}</strong> clients &bull; <strong>${summary.orders}</strong> orders evaluated`}
            </p>
            <div class="row" style="margin-top:16px">
              <span class="chip"><span class="swatch" style="background:var(--mint)"></span>${summary.executions} executed</span>
              <span class="chip"><span class="swatch" style="background:var(--red)"></span>${summary.rejections} blocked</span>
              <span class="chip"><span class="swatch" style="background:var(--amber)"></span>${summary.active_breaches} active breaches</span>
            </div>
          </div>
          <div class="hero-amount">
            <div class="label">Total assets under management</div>
            <div class="value" data-count="${Number(summary.aum || 0)}" data-fmt="money">${fmtMoney(summary.aum)}</div>
            <div class="row" style="justify-content:flex-end;margin-top:8px">
              ${deltaChip(Number(summary.cumulative_return || 0) * 100, { digits: 2 })}
              <span class="muted small">since inception</span>
            </div>
            <div class="hero-actions">
              <button class="btn" id="dash-quick-demo">${icon("bolt", 15)} Run quick demo</button>
              <button class="btn secondary" id="dash-go-sim">Simulation controls</button>
            </div>
          </div>
        </div>
      </section>

      <div class="grid grid-4 stagger">
        <div class="card kpi accent-cyan">
          <div class="kpi-head">
            <span class="kpi-label">Total AUM</span>
            <span class="kpi-ico">${icon("wallet")}</span>
          </div>
          <div class="kpi-value" data-count="${Number(summary.aum || 0)}" data-fmt="money">${fmtMoney(summary.aum)}</div>
          <div class="kpi-foot">
            <span class="kpi-sub">${summary.clients_count} portfolios</span>
            <span class="kpi-sub pos">${fmtCompact(summary.aum - Number(perf.final_aum || 0) + Number(summary.aum || 0))}</span>
          </div>
          <canvas class="kpi-spark" id="spark-aum"></canvas>
        </div>

        <div class="card kpi accent-mint">
          <div class="kpi-head">
            <span class="kpi-label">Cumulative return</span>
            <span class="kpi-ico">${icon("trend")}</span>
          </div>
          <div class="kpi-value ${retCls}" data-count="${Number(summary.cumulative_return || 0) * 100}" data-fmt="dec">${fmtPct(summary.cumulative_return)}</div>
          <div class="kpi-foot">
            <span class="kpi-sub">Annualized <strong>${fmtPct(sys.annualized_return)}</strong></span>
            <span class="kpi-sub">Vol ${fmtPct(sys.volatility)}</span>
          </div>
          <canvas class="kpi-spark" id="spark-ret"></canvas>
        </div>

        <div class="card kpi accent-violet">
          <div class="kpi-head">
            <span class="kpi-label">Sharpe ratio</span>
            <span class="kpi-ico">${icon("gauge")}</span>
          </div>
          <div class="kpi-value" data-count="${sharpe}" data-fmt="dec">${fmtNum(sharpe, 2)}</div>
          <div class="progress" style="margin-top:2px"><i style="width:${(sharpeMeter * 100).toFixed(1)}%"></i></div>
          <div class="kpi-foot">
            <span class="kpi-sub">Sortino <strong>${fmtNum(sys.sortino)}</strong></span>
            <span class="kpi-sub">Calmar <strong>${fmtNum(sys.calmar)}</strong></span>
          </div>
        </div>

        <div class="card kpi accent-amber">
          <div class="kpi-head">
            <span class="kpi-label">Compliance</span>
            <span class="kpi-ico">${icon("shield")}</span>
          </div>
          <div class="row" style="justify-content:space-between;align-items:center;gap:6px;margin-top:2px">
            <div>
              <div class="kpi-value">${summary.executions}<span class="unit">/ ${summary.orders}</span></div>
              <div class="kpi-sub" style="margin-top:4px">
                <span class="${summary.rejections ? "warn" : "pos"}">${summary.rejections} blocked</span>
                &bull; ${summary.active_breaches} active
              </div>
            </div>
            ${ringSVG(approval, { size: 72, stroke: 7, color: "#ffb020", color2: "#f472b6", value: `${Math.round(approval * 100)}%`, label: "approval" })}
          </div>
        </div>
      </div>

      <div class="grid grid-main">
        <div class="card rev">
          <div class="card-head">
            <div>
              <h3>Portfolio equity curve</h3>
              <div class="card-title-sub">Cumulative wealth across ${equity.length || 0} trading sessions</div>
            </div>
            <span class="badge ok"><span class="dot"></span>${fmtPct(summary.cumulative_return)}</span>
          </div>
          <canvas class="chart tall" id="dash-equity"></canvas>
        </div>

        <div class="card rev">
          <div class="card-head">
            <div>
              <h3>Market regime</h3>
              <div class="card-title-sub">Last ${(regime.history || []).length} sessions</div>
            </div>
            ${statusBadge(regime.regime || "—")}
          </div>
          <canvas class="chart mini" id="dash-regime"></canvas>
          <div class="kpi-label" style="margin:14px 0 4px">Expected move today</div>
          ${movers.length
            ? movers.map(([asset, v]) => hbarRow(
                asset,
                Math.abs(v) * 100,
                maxMove * 100,
                {
                  color: v >= 0 ? "var(--grad-mint)" : "var(--grad-danger)",
                  text: `${v >= 0 ? "+" : ""}${(v * 100).toFixed(2)}%`,
                  title: `${asset} expected return`,
                }
              )).join("")
            : emptyState("Run a simulation to populate market data.")}
        </div>
      </div>

      <div class="grid grid-2">
        <div class="card rev">
          <div class="card-head">
            <div>
              <h3>Monthly returns</h3>
              <div class="card-title-sub">Realised return by calendar month</div>
            </div>
          </div>
          <canvas class="chart" id="dash-monthly"></canvas>
        </div>
        <div class="card rev">
          <div class="card-head">
            <div>
              <h3>Drawdown profile</h3>
              <div class="card-title-sub">Peak-to-trough drawdown from running peak</div>
            </div>
            <span class="badge bad"><span class="dot"></span>max ${fmtPct(sys.max_drawdown)}</span>
          </div>
          <canvas class="chart" id="dash-dd"></canvas>
        </div>
      </div>

      <div class="grid grid-main">
        <div class="card rev">
          <div class="card-head">
            <h3>Agent pipeline</h3>
            <span class="badge info"><span class="dot"></span>${(agentsRes.agents || []).length} agents</span>
          </div>
          <div class="grid grid-auto" style="gap:10px;margin:0">
            ${(agentsRes.agents || []).map((a) => {
              const ok = a.last_status === "SUCCEEDED";
              const bad = a.last_status === "FAILED";
              return `<div class="agent-card">
                <div class="agent-top">
                  <span class="agent-name">${escapeHtml(a.agent_name)}</span>
                  <span class="status-dot ${bad ? "bad" : ok ? "ok" : "idle"}"></span>
                </div>
                <div class="row" style="justify-content:space-between">
                  <span class="agent-meta">v${a.version}</span>
                  ${a.read_only ? '<span class="badge warn">read-only</span>' : ""}
                </div>
                <div class="progress sm"><i style="width:${ok ? 100 : bad ? 12 : 55}%;background:${bad ? "var(--grad-danger)" : ok ? "var(--grad-mint)" : "var(--grad-cool)"}"></i></div>
              </div>`;
            }).join("")}
          </div>
        </div>

        <div class="card rev">
          <div class="card-head">
            <h3>Audit trail</h3>
            <span class="badge violet"><span class="dot"></span>hash-chained</span>
          </div>
          ${audits.length === 0
            ? emptyState("No audit events yet. Run the quick demo to generate a hash-chained trail.")
            : `<div class="timeline">
              ${audits.map((ev) => `
                <div class="tl-item">
                  <span class="tl-dot ${auditClass(ev.event_type)}"></span>
                  <div class="tl-body">
                    <div class="tl-main">
                      <span class="badge info">${escapeHtml(ev.event_type)}</span>
                      <span class="muted small ellipsis">${escapeHtml(String(ev.client_id || "").split(":").pop())}</span>
                    </div>
                    <div class="tl-meta">${escapeHtml((ev.payload && (ev.payload.event || ev.payload.order_id || ev.payload.execution_id)) || "record")} &bull; ${escapeHtml((ev.record_hash || "").slice(0, 14))}…</div>
                  </div>
                </div>`).join("")}
            </div>`}
        </div>
      </div>
    `;

    document.getElementById("dash-go-sim").addEventListener("click", () => navigate("simulation"));
    document.getElementById("dash-quick-demo").addEventListener("click", async () => {
      const btn = document.getElementById("dash-quick-demo");
      btn.disabled = true;
      btn.innerHTML = `${icon("activity", 15)} Running…`;
      try {
        const res = await api.simulationStart({ seed: 42, clients: 5, days: 20, scenario: "default", fault_rate: 0.05 });
        toast(`Demo finished: ${res.executed} executed, ${res.faults_blocked || 0} chaos faults blocked`, "ok");
        renderDashboard(root);
      } catch (err) {
        toast(err.message, "bad");
        btn.disabled = false;
        btn.innerHTML = `${icon("bolt", 15)} Run quick demo`;
      }
    });

    mountCounters(root);

    // Sparklines in the KPI cards
    if (equity.length > 1) {
      drawSparkline(document.getElementById("spark-aum"), decimate(equity, 120), { color: "#22d3ee" });
      drawSparkline(
        document.getElementById("spark-ret"),
        decimate(equity.map((v) => (v - 1) * 100), 120),
        { color: summary.cumulative_return >= 0 ? "#2df5c5" : "#ff4d6d" }
      );
    }

    drawLineChart(document.getElementById("dash-equity"), equity, {
      label: "",
      color: "#2df5c5",
      color2: "#22d3ee",
      area: true,
      decimals: 4,
      xFormat: (i) => `d${i + 1}`,
      yFormat: (v) => v.toFixed(4),
      tooltipFormat: (v, i) => `day ${i + 1} · ${Number(v).toFixed(4)}x`,
    });

    drawLineChart(document.getElementById("dash-dd"), drawdown, {
      color: "#ff4d6d",
      color2: "#a855f7",
      area: true,
      decimals: 2,
      baseline: 0,
      xFormat: (i) => `d${i + 1}`,
      yFormat: (v) => `${v.toFixed(2)}%`,
      tooltipFormat: (v, i) => `day ${i + 1} · -${Math.abs(Number(v)).toFixed(2)}%`,
    });

    drawRegimeStrip(document.getElementById("dash-regime"), regime.history || []);

    drawBarComparison(
      document.getElementById("dash-monthly"),
      months.map((m) => ({ label: `M${m.month}`, value: m.return * 100, color: m.return >= 0 ? "#2df5c5" : "#ff4d6d" })),
      { decimals: 2, suffix: "%", zeroCenter: true }
    );
  } catch (err) {
    root.innerHTML = errorState(err);
  }
}
