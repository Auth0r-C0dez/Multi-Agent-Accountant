import { api } from "/js/api.js";
import { drawDonut } from "/js/charts.js";
import {
  confirmAction,
  emptyState,
  errorState,
  escapeHtml,
  fmtMoney,
  hbarRow,
  icon,
  loading,
  mountCounters,
  ringSVG,
  statusBadge,
  toast,
} from "/js/ui.js";

const STATUS_COLOR = {
  EXECUTED: "#2df5c5",
  APPROVED: "#22d3ee",
  PENDING: "#ffb020",
  REJECTED: "#ff4d6d",
};

function renderDecisionSummary(dec) {
  const payload = dec.decision || {};
  const inner = payload.decision || payload;
  const passed = inner.passed_rules || payload.passed_rules || [];
  const failed = inner.failed_rules || payload.failed_rules || [];
  const rulesetVer = inner.versions?.ruleset || payload.ruleset?.version || payload.ruleset_version || "v1";
  const orders = payload.orders || (payload.order ? [payload.order] : []);
  const faultReason = payload.reason;
  const total = passed.length + failed.length;
  const ratio = total ? passed.length / total : 1;

  return `
    <div class="row" style="justify-content:space-between;align-items:flex-start;margin-bottom:10px">
      <div>
        <div class="big" style="font-size:15px">${escapeHtml(dec.id.slice(-28))}</div>
        <div class="kpi-label" style="text-transform:none;letter-spacing:0;font-size:11px">
          ${escapeHtml(String(dec.client_id).split(":").pop())} &bull; ruleset <code class="mono">${escapeHtml(String(rulesetVer).slice(0, 16))}</code>
        </div>
      </div>
      <div class="row">
        ${statusBadge(dec.status)}
        <button class="btn sm" id="replay-btn">${icon("clock", 12)} Replay</button>
      </div>
    </div>

    <div class="row" style="align-items:center;gap:18px;margin:6px 0 14px">
      ${ringSVG(ratio, { size: 84, stroke: 8, color: "#2df5c5", color2: "#22d3ee", value: `${passed.length}/${total || 0}`, label: "rules passed" })}
      <div style="flex:1;min-width:180px">
        <div class="kpi-label">Rule outcome</div>
        <div class="progress mint" style="margin-top:8px"><i style="width:${(ratio * 100).toFixed(1)}%"></i></div>
        <div class="row" style="margin-top:8px;gap:6px">
          <span class="chip"><span class="swatch" style="background:var(--mint)"></span>${passed.length} passed</span>
          <span class="chip"><span class="swatch" style="background:var(--red)"></span>${failed.length} failed</span>
        </div>
      </div>
    </div>

    <div id="replay-badge" style="margin:6px 0"></div>
    ${faultReason ? `<div class="badge bad" style="margin-bottom:10px"><span class="dot"></span>Fault blocked: ${escapeHtml(faultReason)}</div>` : ""}

    ${orders.length ? `
      <div class="table-wrap">
        <table><thead><tr><th>Asset</th><th>Side</th><th style="text-align:right">Qty</th><th style="text-align:right">Limit px</th></tr></thead><tbody>
          ${orders.map((o) => `<tr>
            <td><strong>${escapeHtml(o.asset_id)}</strong></td>
            <td><span class="badge ${o.side === "BUY" ? "ok" : "bad"}">${escapeHtml(o.side)}</span></td>
            <td class="num mono" style="text-align:right">${escapeHtml(o.quantity)}</td>
            <td class="num mono" style="text-align:right">$${escapeHtml(o.limit_price)}</td>
          </tr>`).join("")}
        </tbody></table>
      </div>` : ""}

    <div style="margin-top:12px">
      <div class="kpi-label">Failed rules (${failed.length})</div>
      <div class="pill-list">${failed.length ? failed.map((r) => `<span class="badge bad">${escapeHtml(r)}</span>`).join("") : '<span class="badge ok"><span class="dot"></span>zero rule failures</span>'}</div>
    </div>
    <div style="margin-top:10px">
      <div class="kpi-label">Passed rules (${passed.length})</div>
      <div class="pill-list">${passed.length ? passed.map((r) => `<span class="badge ok">${escapeHtml(r)}</span>`).join("") : '<span class="kpi-sub">None recorded</span>'}</div>
    </div>
    <details>
      <summary>Show raw signed decision JSON</summary>
      <pre class="code">${escapeHtml(JSON.stringify(payload, null, 2))}</pre>
    </details>
  `;
}

export async function renderTrades(root) {
  loading(root, "Loading trades and compliance decisions…");

  async function loadAll(clientFilter = "", statusFilter = "") {
    const [ordersRes, decisionsRes, breachesRes, execsRes] = await Promise.all([
      api.listOrders(clientFilter, statusFilter),
      api.listDecisions(clientFilter, statusFilter),
      api.listBreaches(),
      api.listExecutions(clientFilter),
    ]);
    const orders = ordersRes.orders || [];
    const decisions = decisionsRes.decisions || [];
    const executions = execsRes.executions || [];

    const counts = orders.reduce((acc, o) => {
      const s = String(o.status || "PENDING").toUpperCase();
      acc[s] = (acc[s] || 0) + 1;
      return acc;
    }, {});
    const orderMix = Object.entries(counts)
      .sort((a, b) => b[1] - a[1])
      .map(([label, value]) => ({ label, value, color: STATUS_COLOR[label] || "#6366f1" }));
    const totalOrders = orders.length || 1;

    root.innerHTML = `
      <div class="grid grid-4 stagger">
        <div class="card kpi accent-mint">
          <div class="kpi-head"><span class="kpi-label">Active breaches</span><span class="kpi-ico">${icon("shield")}</span></div>
          <div class="kpi-value ${breachesRes.active_breaches ? "neg" : "pos"}" data-count="${breachesRes.active_breaches}" data-fmt="int">${breachesRes.active_breaches}</div>
          <div class="kpi-foot"><span class="kpi-sub">Target <strong>0</strong></span><span class="badge ${breachesRes.active_breaches ? "bad" : "ok"}">${breachesRes.active_breaches ? "action" : "healthy"}</span></div>
        </div>
        <div class="card kpi accent-amber">
          <div class="kpi-head"><span class="kpi-label">Rejected decisions</span><span class="kpi-ico">${icon("alert")}</span></div>
          <div class="kpi-value warn" data-count="${breachesRes.rejected_decisions}" data-fmt="int">${breachesRes.rejected_decisions}</div>
          <div class="progress warm" style="margin-top:2px"><i style="width:${Math.min(100, decisions.length ? breachesRes.rejected_decisions / Math.max(1, decisions.length) * 100 : 0).toFixed(1)}%"></i></div>
          <div class="kpi-foot"><span class="kpi-sub">of ${decisions.length} decisions</span></div>
        </div>
        <div class="card kpi accent-violet">
          <div class="kpi-head"><span class="kpi-label">Circuit halts</span><span class="kpi-ico">${icon("bolt")}</span></div>
          <div class="kpi-value" data-count="${breachesRes.circuit_breaker_halts}" data-fmt="int">${breachesRes.circuit_breaker_halts}</div>
          <div class="kpi-foot"><span class="kpi-sub">automated</span></div>
        </div>
        <div class="card kpi accent-cyan">
          <div class="kpi-head"><span class="kpi-label">Human clears</span><span class="kpi-ico">${icon("check")}</span></div>
          <div class="kpi-value" data-count="${breachesRes.circuit_breaker_clears}" data-fmt="int">${breachesRes.circuit_breaker_clears}</div>
          <div class="kpi-foot"><span class="kpi-sub">operator approved</span></div>
        </div>
      </div>

      <div class="grid grid-main">
        <div class="card rev">
          <div class="card-head">
            <div><h3>Compliance decisions</h3><div class="card-title-sub">Select a row to inspect and replay deterministically</div></div>
            <span class="badge info">${decisions.length}</span>
          </div>
          ${decisions.length === 0
            ? emptyState("No compliance decisions recorded yet. Run a simulation first.")
            : `<div class="table-wrap" style="max-height:340px">
              <table><thead><tr><th>Decision</th><th>Client</th><th>Status</th><th></th></tr></thead><tbody>
                ${decisions.map((d) => `
                  <tr>
                    <td class="mono small">${escapeHtml(d.id.slice(-22))}</td>
                    <td class="small">${escapeHtml(String(d.client_id).split(":").pop())}</td>
                    <td>${statusBadge(d.status)}</td>
                    <td><button class="btn ghost sm dec-inspect" data-id="${escapeHtml(d.id)}">Inspect</button></td>
                  </tr>`).join("")}
              </tbody></table></div>`}
        </div>

        <div class="card rev">
          <div class="card-head">
            <div><h3>Order mix</h3><div class="card-title-sub">Status distribution</div></div>
          </div>
          ${orderMix.length ? `
            <div class="donut-wrap">
              <canvas class="donut-canvas" id="order-donut"></canvas>
              <div class="legend">
                ${orderMix.map((d) => `
                  <div class="legend-item">
                    <span class="swatch" style="background:${d.color}"></span>
                    <span class="lg-name">${escapeHtml(d.label)}</span>
                    <span class="lg-val">${d.value}</span>
                  </div>`).join("")}
              </div>
            </div>
            <div style="margin-top:14px">
              ${orderMix.map((d) => hbarRow(d.label, d.value, totalOrders, {
                color: `linear-gradient(90deg, ${d.color}, ${d.color}66)`,
                text: `${d.value}`,
              })).join("")}
            </div>` : emptyState("No orders recorded.")}
          <div class="kpi-label" style="margin:14px 0 4px">Recent fills</div>
          <div class="kpi-value" style="font-size:20px">${executions.length}<span class="unit">executions</span></div>
        </div>
      </div>

      <div class="card rev" id="decision-inspector">
        <h3 style="margin-bottom:6px">Decision inspector</h3>
        ${emptyState("Click Inspect on any decision to view rule checks, ruleset version and deterministic replay.")}
      </div>

      <div class="grid grid-2">
        <div class="card rev">
          <div class="card-head">
            <div><h3>Orders &amp; executions</h3><div class="card-title-sub">${orders.length} orders &bull; ${executions.length} fills</div></div>
            <div class="row">
              <input id="tc-client" placeholder="Client ID" value="${escapeHtml(clientFilter)}" style="width:150px">
              <select id="tc-status" style="width:130px">
                <option value="">All statuses</option>
                <option value="APPROVED" ${statusFilter === "APPROVED" ? "selected" : ""}>APPROVED</option>
                <option value="REJECTED" ${statusFilter === "REJECTED" ? "selected" : ""}>REJECTED</option>
                <option value="EXECUTED" ${statusFilter === "EXECUTED" ? "selected" : ""}>EXECUTED</option>
              </select>
              <button class="btn sm" id="tc-filter-btn">Filter</button>
            </div>
          </div>
          ${orders.length === 0 ? emptyState("No orders recorded.") : `
            <div class="table-wrap" style="max-height:280px">
              <table><thead><tr><th>Order</th><th>Client</th><th>Status</th><th>Hash</th></tr></thead><tbody>
                ${orders.slice(0, 60).map((o) => `
                  <tr>
                    <td class="mono small">${escapeHtml(o.id.slice(-20))}</td>
                    <td class="small">${escapeHtml(String(o.client_id).split(":").pop())}</td>
                    <td>${statusBadge(o.status)}</td>
                    <td class="mono tiny muted">${escapeHtml((o.order_hash || "").slice(0, 10))}…</td>
                  </tr>`).join("")}
              </tbody></table>
            </div>`}
        </div>

        <div class="card rev">
          <div class="card-head"><div><h3>Human circuit breaker clear</h3><div class="card-title-sub">Requires a human operator and audit reason</div></div></div>
          <div class="form-grid">
            <label class="field">Client ID<input id="cb-client" placeholder="client-001" value="client-001"></label>
            <label class="field">Operator ID<input id="cb-operator" placeholder="ops-lead" value="ops-lead"></label>
            <label class="field">Audit reason<input id="cb-reason" placeholder="verified_recovery" value="verified_recovery"></label>
          </div>
          <div style="margin-top:14px">
            <button class="btn warn" id="cb-clear-btn">${icon("shield", 15)} Clear halt (human only)</button>
          </div>
          <div class="state-box" style="margin-top:14px;text-align:left">
            <div class="kpi-label">How it works</div>
            <div class="kpi-sub" style="margin-top:6px">
              A tripped breaker blocks every order for that client. Clearing it writes an
              immutably-audited record with the operator id and reason, then resumes trading.
            </div>
          </div>
        </div>
      </div>
    `;

    mountCounters(root);

    if (orderMix.length) {
      drawDonut(document.getElementById("order-donut"), orderMix, {
        centerValue: String(orders.length),
        centerLabel: "orders",
      });
    }

    document.getElementById("tc-filter-btn").addEventListener("click", () => {
      loadAll(document.getElementById("tc-client").value.trim(), document.getElementById("tc-status").value);
    });

    async function inspectDecision(decId) {
      const inspector = document.getElementById("decision-inspector");
      loading(inspector, "Loading decision details…");
      try {
        const dec = await api.getDecision(decId);
        inspector.innerHTML = renderDecisionSummary(dec);
        document.getElementById("replay-btn").addEventListener("click", async () => {
          try {
            const rep = await api.replayDecision(dec.id);
            const ok = rep.replay_status === "MATCH";
            document.getElementById("replay-badge").innerHTML = `<span class="badge ${ok ? "ok" : "bad"}"><span class="dot"></span>Replay: ${escapeHtml(rep.replay_status)}</span>`;
            toast(`Replay result: ${rep.replay_status}`, ok ? "ok" : "bad");
          } catch (err) {
            toast(err.message, "bad");
          }
        });
      } catch (err) {
        inspector.innerHTML = errorState(err);
      }
    }

    root.querySelectorAll(".dec-inspect").forEach((btn) => {
      btn.addEventListener("click", () => inspectDecision(btn.dataset.id));
    });
    if (decisions.length) inspectDecision(decisions[0].id);

    document.getElementById("cb-clear-btn").addEventListener("click", async () => {
      const cid = document.getElementById("cb-client").value.trim();
      const op = document.getElementById("cb-operator").value.trim();
      const reason = document.getElementById("cb-reason").value.trim();
      if (!cid || !op || !reason) return toast("Client, operator and reason required", "warn");
      if (!(await confirmAction("Clear Circuit Breaker", `Confirm human clear for ${cid} by ${op}?`))) return;
      try {
        await api.clearCircuitBreaker(cid, op, reason);
        toast(`Circuit breaker cleared for ${cid}`, "ok");
        loadAll(clientFilter, statusFilter);
      } catch (err) {
        toast(err.message, "bad");
      }
    });
  }

  try {
    await loadAll();
  } catch (err) {
    root.innerHTML = errorState(err);
  }
}
