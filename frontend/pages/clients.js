import { api } from "/js/api.js";
import { drawBarComparison } from "/js/charts.js";
import { emptyState, errorState, escapeHtml, fmtMoney, fmtPct, loading } from "/js/ui.js";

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
        api.getClientRisk(clientId),
        api.listDecisions(clientId),
      ]);
      const policy = detail.assessment?.policy;
      const rr = risk.risk_report || {};
      const latestMetric = (detail.recent_metrics || [])[0];
      const cashStr = detail.portfolio ? fmtMoney(detail.portfolio.cash) : fmtMoney(detail.profile?.capital || 0);

      panel.innerHTML = `
        <div class="row" style="justify-content:space-between;margin-bottom:12px">
          <div>
            <strong style="font-size:16px">${escapeHtml(detail.profile?.name || clientId)}</strong>
            <span class="kpi-label" style="margin-left:8px">${escapeHtml(clientId)} &bull; ${escapeHtml(detail.profile?.objective || "")}</span>
          </div>
          <span class="badge ${detail.assessment?.status === "VALID" ? "ok" : "bad"}">${escapeHtml(detail.assessment?.status || "UNKNOWN")} (Band ${detail.assessment?.effective_risk_score ?? "-"})</span>
        </div>
        <div class="grid grid-4">
          <div><div class="kpi-label">Latest Valuation / Cash</div><div class="kpi-value" style="font-size:18px">${latestMetric ? fmtMoney(latestMetric.valuation) : cashStr}</div><div class="kpi-sub">Cash: ${cashStr}</div></div>
          <div><div class="kpi-label">Conservative VaR (95%)</div><div class="kpi-value" style="font-size:18px">${fmtPct(rr.var)}</div></div>
          <div><div class="kpi-label">CVaR (95%)</div><div class="kpi-value" style="font-size:18px">${fmtPct(rr.cvar)}</div></div>
          <div><div class="kpi-label">Max Drawdown</div><div class="kpi-value" style="font-size:18px">${fmtPct(rr.max_drawdown)}</div></div>
        </div>
        <h3 style="margin-top:14px">Target Policy Allocation</h3>
        <canvas id="client-alloc-chart" class="chart"></canvas>
        <div class="grid grid-2" style="margin-top:12px">
          <div>
            <h3>Current Holdings</h3>
            ${(detail.holdings || []).length === 0 ? emptyState("No holdings yet (run a simulation covering this client).") : `<table><thead><tr><th>Asset</th><th>Shares</th></tr></thead><tbody>
              ${detail.holdings.map((h) => `<tr><td><strong>${escapeHtml(h.asset_id)}</strong></td><td>${escapeHtml(h.quantity)}</td></tr>`).join("")}
            </tbody></table>`}
          </div>
          <div>
            <h3>Recent Compliance Decisions</h3>
            ${(decisionsRes.decisions || []).length === 0 ? emptyState("No compliance decisions yet.") : `<table><thead><tr><th>Order</th><th>Status</th></tr></thead><tbody>
              ${decisionsRes.decisions.slice(0, 8).map((d) => `<tr><td style="font-family:var(--mono)">${escapeHtml(d.order_id.slice(-22))}</td><td><span class="badge ${d.status === "APPROVED" ? "ok" : "bad"}">${escapeHtml(d.status)}</span></td></tr>`).join("")}
            </tbody></table>`}
          </div>
        </div>
      `;
      if (policy?.target_allocation) {
        const bars = Object.entries(policy.target_allocation).map(([k, v]) => ({
          label: k,
          value: Number(v) * 100,
          color: "#4c8dff",
        }));
        drawBarComparison(document.getElementById("client-alloc-chart"), bars);
      }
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
    tbody.innerHTML = rows.map((c) => `
      <tr data-cid="${escapeHtml(c.client_id)}">
        <td><button class="btn secondary sm client-pick" data-id="${escapeHtml(c.client_id)}">${escapeHtml(c.client_id)}</button></td>
        <td><strong>${escapeHtml(c.name)}</strong> ${c.in_database ? '<span class="badge info">SIMULATED</span>' : ""}</td>
        <td>${escapeHtml(c.objective)}</td>
        <td>${fmtMoney(c.capital)}</td>
        <td><span class="badge ${c.status === "VALID" ? "ok" : "bad"}">${escapeHtml(c.status)} (band ${c.effective_risk_score ?? "-"})</span></td>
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
      <div class="card">
        <div class="row" style="justify-content:space-between">
          <h3>Client Directory</h3>
          <div class="row">
            <input id="client-search" placeholder="Search id or name…">
            <select id="client-status-filter">
              <option value="">All Profiles</option>
              <option value="VALID">VALID Only</option>
              <option value="FLAGGED_BLOCKED">Flagged / Blocked</option>
            </select>
            <button class="btn" id="client-search-btn">Search</button>
          </div>
        </div>
        <div style="max-height:240px;overflow:auto;margin-top:10px">
          <table>
            <thead><tr><th>ID</th><th>Name</th><th>Objective</th><th>Capital / Value</th><th>Profile</th></tr></thead>
            <tbody id="clients-tbody"></tbody>
          </table>
        </div>
      </div>
      <div class="card" id="client-detail">${emptyState("Select a client to inspect policy, VaR, holdings, and compliance.")}</div>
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
