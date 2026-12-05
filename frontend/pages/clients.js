import { api } from "/js/api.js";
import {
  drawAllocationBands,
  drawDonut,
  drawGauge,
  drawHistogram,
  drawRadar,
  drawSparkline,
} from "/js/charts.js";
import {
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
} from "/js/ui.js";

const CLASS_LABEL = {
  equity: "Equity",
  fixed_income: "Fixed income",
  money_market: "Money market",
  cash: "Cash",
  government_bond: "Gov. bonds",
  corporate_bond: "Corp. bonds",
};
const CLASS_COLOR = {
  equity: "#22d3ee",
  fixed_income: "#6366f1",
  money_market: "#2df5c5",
  cash: "#a3e635",
  government_bond: "#6366f1",
  corporate_bond: "#a855f7",
};

function initials(name) {
  return String(name || "?")
    .split(/\s+/)
    .map((w) => w[0] || "")
    .join("")
    .slice(0, 2)
    .toUpperCase();
}

function riskScoreColor(score) {
  if (score == null) return "var(--muted)";
  if (score <= 2) return "var(--mint)";
  if (score <= 4) return "var(--cyan)";
  if (score <= 6) return "var(--amber)";
  return "var(--red)";
}

export async function renderClients(root) {
  loading(root, "Loading clients and portfolios…");
  let selectedId = null;

  async function loadDetail(clientId) {
    selectedId = clientId;
    root.querySelectorAll("tr[data-cid]").forEach((tr) => {
      tr.classList.toggle("selected-row", tr.dataset.cid === clientId);
    });
    const panel = document.getElementById("client-detail");
    loading(panel, `Loading ${clientId}…`);
    try {
      const [detail, risk, decisionsRes] = await Promise.all([
        api.getClient(clientId),
        api.getClientRisk(clientId).catch(() => ({ risk_report: {} })),
        api.listDecisions(clientId).catch(() => ({ decisions: [] })),
      ]);
      const profile = detail.profile || {};
      const assessment = detail.assessment || {};
      const policy = assessment.policy || {};
      const rr = risk.risk_report || {};
      const metrics = (detail.recent_metrics || []).slice().reverse();
      const latest = metrics[metrics.length - 1];
      const valuation = latest ? Number(latest.valuation) : Number(profile.capital || 0);
      const cash = detail.portfolio ? Number(detail.portfolio.cash) : 0;

      const exposure = rr.exposure_by_class && Object.keys(rr.exposure_by_class).length
        ? Object.entries(rr.exposure_by_class).map(([k, v]) => ({
            label: CLASS_LABEL[k] || k, value: Number(v), color: CLASS_COLOR[k] || "#4cc9ff",
          }))
        : Object.entries(policy.target_allocation || {}).map(([k, v]) => ({
            label: CLASS_LABEL[k] || k, value: Number(v), color: CLASS_COLOR[k] || "#4cc9ff",
          }));

      const bands = Object.entries(policy.target_allocation || {}).map(([k, v]) => ({
        label: CLASS_LABEL[k] || k,
        target: Number(v),
        min: Number(policy.asset_class_min?.[k] ?? Math.max(0, v - 0.05)),
        max: Number(policy.asset_class_max?.[k] ?? v + 0.05),
      }));

      const radarLabels = ["VaR", "CVaR", "Drawdown", "Asset conc.", "Sector", "Correlation"];
      const radarValues = [
        Number(rr.var || 0) / 0.05,
        Number(rr.cvar || 0) / 0.06,
        Number(rr.max_drawdown || 0) / 0.20,
        Number(rr.max_asset_concentration || 0),
        Number(rr.max_sector_concentration || 0),
        Number(rr.correlation_risk || 0),
      ];

      const stress = Object.entries(rr.stress_tests || {})
        .map(([k, v]) => ({ label: k.replaceAll("_", " "), loss: Number(v.loss || 0) }))
        .sort((a, b) => b.loss - a.loss);
      const maxLoss = Math.max(...stress.map((s) => s.loss), 1);

      const decisions = decisionsRes.decisions || [];

      panel.innerHTML = `
        <div class="row" style="justify-content:space-between;align-items:flex-start;gap:16px;margin-bottom:16px">
          <div class="row" style="gap:14px;flex-wrap:nowrap;align-items:center">
            <div class="brand-mark" style="background:linear-gradient(135deg,#6366f1,#a855f7)">${escapeHtml(initials(profile.name))}</div>
            <div>
              <div class="big">${escapeHtml(profile.name || clientId)}</div>
              <div class="kpi-label" style="text-transform:none;letter-spacing:0;font-size:11.5px">
                ${escapeHtml(clientId)} &bull; ${escapeHtml(profile.objective || "—")} &bull; age ${profile.age ?? "—"}
              </div>
            </div>
          </div>
          <div class="row">
            <span class="badge info">Band <strong style="color:${riskScoreColor(assessment.effective_risk_score)}">${assessment.effective_risk_score ?? "—"}</strong></span>
            ${statusBadge(assessment.status || "UNKNOWN")}
          </div>
        </div>

        <div class="grid grid-4" style="margin-bottom:0">
          <div class="card flat tight">
            <div class="kpi-label">Latest valuation</div>
            <div class="kpi-value" style="font-size:22px" data-count="${valuation}" data-fmt="money">${fmtMoney(valuation)}</div>
            <div class="kpi-sub">Cash ${fmtMoney(cash)}</div>
            <canvas class="kpi-spark" id="cli-spark"></canvas>
          </div>
          <div class="card flat tight">
            <div class="kpi-label">Conservative VaR 95%</div>
            <div class="kpi-value" style="font-size:22px">${fmtPct(rr.var)}</div>
            <canvas class="chart mini" id="cli-var" style="height:86px"></canvas>
          </div>
          <div class="card flat tight">
            <div class="kpi-label">Max drawdown</div>
            <div class="kpi-value" style="font-size:22px">${fmtPct(rr.max_drawdown)}</div>
            <div class="progress danger" style="margin-top:10px"><i style="width:${Math.min(100, Number(rr.max_drawdown || 0) / 0.2 * 100).toFixed(1)}%"></i></div>
            <div class="kpi-sub" style="margin-top:8px">Liquidity-adj. VaR ${fmtPct(rr.liquidity_adjusted_var)}</div>
          </div>
          <div class="card flat tight">
            <div class="kpi-label">Risk posture</div>
            <div class="row" style="justify-content:space-between;align-items:center;margin-top:2px">
              <div>
                <div class="kpi-value" style="font-size:22px">${fmtNum(rr.volatility * 100, 2)}<span class="unit">% vol</span></div>
                <div class="kpi-sub">Status <strong class="${rr.status === "PASS" ? "pos" : "neg"}">${escapeHtml(rr.status || "—")}</strong></div>
              </div>
              ${ringSVG(Math.min(1, Number(rr.max_asset_concentration || 0)), { size: 66, stroke: 6, color: "#ffb020", color2: "#ff4d6d", value: `${Math.round(Number(rr.max_asset_concentration || 0) * 100)}%`, label: "concentration" })}
            </div>
          </div>
        </div>

        <div class="grid grid-main" style="margin-top:16px">
          <div class="card flat tight">
            <div class="card-head">
              <div><h3>Exposure mix</h3><div class="card-title-sub">Live weights by asset class</div></div>
              <span class="badge info">${fmtCompact(valuation)}</span>
            </div>
            ${exposure.length ? `
              <div class="donut-wrap">
                <canvas class="donut-canvas" id="cli-donut"></canvas>
                <div class="legend">
                  ${exposure.map((d) => `
                    <div class="legend-item">
                      <span class="swatch" style="background:${d.color}"></span>
                      <span class="lg-name">${escapeHtml(d.label)}</span>
                      <span class="lg-val">${(d.value * 100).toFixed(1)}%</span>
                    </div>`).join("")}
                </div>
              </div>` : emptyState("No exposure computed yet.")}
          </div>

          <div class="card flat tight">
            <div class="card-head">
              <div><h3>Policy bands</h3><div class="card-title-sub">Min / target / max allocation</div></div>
            </div>
            ${bands.length ? '<canvas class="chart" id="cli-bands" style="height:190px"></canvas>' : emptyState("No policy bands recorded.")}
          </div>
        </div>

        <div class="grid grid-2" style="margin-top:16px">
          <div class="card flat tight">
            <div class="card-head"><h3>Risk radar</h3><span class="kpi-sub">normalised</span></div>
            <canvas class="chart square" id="cli-radar" style="height:250px"></canvas>
          </div>
          <div class="card flat tight">
            <div class="card-head">
              <div><h3>Stress scenarios</h3><div class="card-title-sub">Estimated loss per scenario</div></div>
              <span class="badge ${rr.status === "PASS" ? "ok" : "bad"}">${escapeHtml(rr.status || "—")}</span>
            </div>
            ${stress.length
              ? stress.map((s) => hbarRow(s.label, s.loss, maxLoss, {
                  color: "var(--grad-danger)",
                  text: fmtCompact(s.loss),
                  title: `${s.label}: loss ${fmtMoney(s.loss)}`,
                })).join("")
              : emptyState("No stress results yet.")}
          </div>
        </div>

        <div class="grid grid-2" style="margin-top:16px;margin-bottom:0">
          <div class="card flat tight">
            <div class="card-head"><h3>Return distribution</h3><span class="kpi-sub">${(rr.portfolio_returns || []).length} observations</span></div>
            <canvas class="chart" id="cli-hist" style="height:200px"></canvas>
          </div>
          <div class="card flat tight">
            <div class="card-head"><h3>Top concentrations</h3></div>
            ${Object.keys(rr.asset_concentration || {}).length
              ? Object.entries(rr.asset_concentration)
                  .sort((a, b) => b[1] - a[1])
                  .slice(0, 6)
                  .map(([asset, w]) => hbarRow(asset, w, 1, {
                    color: "var(--grad-cool)",
                    text: `${(w * 100).toFixed(1)}%`,
                  })).join("")
              : emptyState("No holdings recorded.")}
            <div class="kpi-label" style="margin:14px 0 4px">Holdings</div>
            ${(detail.holdings || []).length
              ? `<div class="table-wrap" style="max-height:170px"><table><thead><tr><th>Asset</th><th style="text-align:right">Shares</th></tr></thead><tbody>
                  ${detail.holdings.map((h) => `<tr><td><strong>${escapeHtml(h.asset_id)}</strong></td><td class="num mono" style="text-align:right">${Number(h.quantity).toLocaleString("en-US", { maximumFractionDigits: 4 })}</td></tr>`).join("")}
                </tbody></table></div>`
              : emptyState("No holdings yet.")}
          </div>
        </div>

        <div class="card flat tight" style="margin-top:16px">
          <div class="card-head"><h3>Recent compliance decisions</h3><span class="badge info">${decisions.length}</span></div>
          ${decisions.length === 0 ? emptyState("No compliance decisions yet.") : `
            <div class="table-wrap" style="max-height:240px">
              <table><thead><tr><th>Order</th><th>Status</th><th>Ruleset</th></tr></thead><tbody>
                ${decisions.slice(0, 12).map((d) => `
                  <tr>
                    <td class="mono small">${escapeHtml(String(d.order_id || d.id).slice(-24))}</td>
                    <td>${statusBadge(d.status)}</td>
                    <td class="muted tiny">${escapeHtml(String(d.ruleset_version || d.ruleset?.version || "v1").slice(0, 18))}</td>
                  </tr>`).join("")}
              </tbody></table>
            </div>`}
        </div>
      `;

      mountCounters(panel);

      if (metrics.length > 1) {
        drawSparkline(document.getElementById("cli-spark"), metrics.map((m) => Number(m.valuation)), { color: "#22d3ee" });
      }
      drawGauge(document.getElementById("cli-var"), Number(rr.var || 0) * 100, {
        min: 0, max: 10, unit: "%", decimals: 2, color: "#ffb020", color2: "#ff4d6d", sub: "95% confidence",
      });
      if (exposure.length) {
        drawDonut(document.getElementById("cli-donut"), exposure, {
          centerValue: fmtCompact(valuation),
          centerLabel: "valuation",
        });
      }
      if (bands.length) drawAllocationBands(document.getElementById("cli-bands"), bands);
      if (rr.var != null) drawRadar(document.getElementById("cli-radar"), radarLabels, radarValues, { color: "#22d3ee", color2: "#6366f1" });
      if ((rr.portfolio_returns || []).length) drawHistogram(document.getElementById("cli-hist"), rr.portfolio_returns, { label: "" });
    } catch (err) {
      panel.innerHTML = errorState(err);
    }
  }

  async function loadList(query = "", statusFilter = "") {
    const res = await api.listClients(query);
    let rows = res.clients || [];
    if (statusFilter) rows = rows.filter((c) => c.status === statusFilter);
    const tbody = document.getElementById("clients-tbody");
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="5">${emptyState("No matching clients.")}</td></tr>`;
      return;
    }
    const maxCapital = Math.max(...rows.map((c) => Number(c.capital || 0)), 1);
    tbody.innerHTML = rows.map((c) => `
      <tr data-cid="${escapeHtml(c.client_id)}">
        <td>
          <button class="btn ghost sm client-pick" data-id="${escapeHtml(c.client_id)}">
            <span class="status-dot ${c.status === "VALID" ? "ok" : "bad"}"></span>${escapeHtml(c.client_id)}
          </button>
        </td>
        <td>
          <div style="font-weight:650">${escapeHtml(c.name)}</div>
          <div class="kpi-sub">${escapeHtml(c.objective)}${c.in_database ? ' &bull; <span class="pos">simulated</span>' : ""}</div>
        </td>
        <td style="min-width:150px">
          <div class="row" style="gap:8px;flex-wrap:nowrap">
            <span class="progress sm" style="flex:1;min-width:60px"><i style="width:${(Number(c.capital || 0) / maxCapital * 100).toFixed(1)}%"></i></span>
            <span class="num mono tiny muted">${fmtCompact(c.capital)}</span>
          </div>
        </td>
        <td><span class="badge ${c.status === "VALID" ? "ok" : "bad"}">${escapeHtml(c.status)}</span></td>
        <td class="num" style="color:${riskScoreColor(c.effective_risk_score)};font-weight:700">${c.effective_risk_score ?? "—"}</td>
      </tr>`).join("");
    tbody.querySelectorAll(".client-pick").forEach((btn) => {
      btn.addEventListener("click", () => loadDetail(btn.dataset.id));
    });
    const firstSimulated = rows.find((r) => r.in_database) || rows[0];
    if ((!selectedId || !rows.some((r) => r.client_id === selectedId)) && firstSimulated) {
      await loadDetail(firstSimulated.client_id);
    }
  }

  try {
    root.innerHTML = `
      <div class="card rev">
        <div class="card-head">
          <div>
            <h3>Client directory</h3>
            <div class="card-title-sub">Search, filter and inspect portfolios</div>
          </div>
          <div class="row">
            <input id="client-search" placeholder="Search id or name…" style="width:200px">
            <select id="client-status-filter" style="width:150px">
              <option value="">All profiles</option>
              <option value="VALID">VALID only</option>
              <option value="FLAGGED_BLOCKED">Flagged / blocked</option>
            </select>
            <button class="btn" id="client-search-btn">${icon("users", 15)} Search</button>
          </div>
        </div>
        <div class="table-wrap" style="max-height:300px;margin-top:4px">
          <table>
            <thead><tr><th>ID</th><th>Name / objective</th><th>Capital</th><th>Profile</th><th>Band</th></tr></thead>
            <tbody id="clients-tbody"></tbody>
          </table>
        </div>
      </div>
      <div class="card rev" id="client-detail">${emptyState("Select a client to inspect policy, VaR, holdings and compliance.")}</div>
    `;
    const runSearch = () => loadList(
      document.getElementById("client-search").value.trim(),
      document.getElementById("client-status-filter").value
    );
    document.getElementById("client-search-btn").addEventListener("click", runSearch);
    document.getElementById("client-status-filter").addEventListener("change", runSearch);
    document.getElementById("client-search").addEventListener("keydown", (e) => {
      if (e.key === "Enter") runSearch();
    });
    await loadList();
  } catch (err) {
    root.innerHTML = errorState(err);
  }
}
