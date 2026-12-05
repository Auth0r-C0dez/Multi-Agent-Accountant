import { api } from "/js/api.js";
import { confirmAction, emptyState, errorState, escapeHtml, loading, toast } from "/js/ui.js";

function renderDecisionSummary(dec) {
  const payload = dec.decision || {};
  const inner = payload.decision || payload;
  const passed = inner.passed_rules || payload.passed_rules || [];
  const failed = inner.failed_rules || payload.failed_rules || [];
  const rulesetVer = inner.versions?.ruleset || payload.ruleset?.version || payload.ruleset_version || "v1";
  const orders = payload.orders || (payload.order ? [payload.order] : []);
  const faultReason = payload.reason;

  return `
    <div class="row" style="justify-content:space-between;margin-bottom:8px">
      <div>
        <strong style="font-size:14px">${escapeHtml(dec.id.slice(-28))}</strong>
        <div class="kpi-label">Client: ${escapeHtml(dec.client_id.split(":").pop())} &bull; Ruleset: <code>${escapeHtml(String(rulesetVer).slice(0, 16))}</code></div>
      </div>
      <button class="btn" id="replay-btn">Replay Decision</button>
    </div>
    <div id="replay-badge" style="margin:6px 0"></div>
    ${faultReason ? `<div class="badge bad" style="margin-bottom:8px">Fault Blocked: ${escapeHtml(faultReason)}</div>` : ""}
    ${orders.length ? `
      <table><thead><tr><th>Asset</th><th>Side</th><th>Qty</th><th>Limit Px</th></tr></thead><tbody>
        ${orders.map((o) => `<tr><td><strong>${escapeHtml(o.asset_id)}</strong></td><td>${escapeHtml(o.side)}</td><td>${escapeHtml(o.quantity)}</td><td>$${escapeHtml(o.limit_price)}</td></tr>`).join("")}
      </tbody></table>` : ""}
    <div style="margin-top:10px">
      <div class="kpi-label">Passed Rules (${passed.length})</div>
      <div class="pill-list">${passed.length ? passed.map((r) => `<span class="badge ok">${escapeHtml(r)}</span>`).join("") : '<span class="kpi-label">None recorded</span>'}</div>
    </div>
    <div style="margin-top:10px">
      <div class="kpi-label">Failed Rules (${failed.length})</div>
      <div class="pill-list">${failed.length ? failed.map((r) => `<span class="badge bad">${escapeHtml(r)}</span>`).join("") : '<span class="kpi-label">Zero rule failures</span>'}</div>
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
    root.innerHTML = `
      <div class="grid grid-4">
        <div class="card"><div class="kpi-label">Active Breaches (Target 0)</div><div class="kpi-value ${breachesRes.active_breaches ? "neg" : "pos"}">${breachesRes.active_breaches}</div></div>
        <div class="card"><div class="kpi-label">Rejected Decisions</div><div class="kpi-value warn">${breachesRes.rejected_decisions}</div></div>
        <div class="card"><div class="kpi-label">Circuit Breaker Halts</div><div class="kpi-value">${breachesRes.circuit_breaker_halts}</div></div>
        <div class="card"><div class="kpi-label">Human Clears</div><div class="kpi-value">${breachesRes.circuit_breaker_clears}</div></div>
      </div>

      <div class="card">
        <div class="row" style="justify-content:space-between">
          <h3>Orders & Compliance Filter</h3>
          <div class="row">
            <input id="tc-client" placeholder="Client ID (e.g. client-001)" value="${escapeHtml(clientFilter)}">
            <select id="tc-status">
              <option value="">All Statuses</option>
              <option value="APPROVED" ${statusFilter === "APPROVED" ? "selected" : ""}>APPROVED</option>
              <option value="REJECTED" ${statusFilter === "REJECTED" ? "selected" : ""}>REJECTED</option>
              <option value="EXECUTED" ${statusFilter === "EXECUTED" ? "selected" : ""}>EXECUTED</option>
            </select>
            <button class="btn" id="tc-filter-btn">Filter</button>
          </div>
        </div>
      </div>

      <div class="grid grid-2">
        <div class="card">
          <h3>Compliance Decisions (Select to Inspect & Replay)</h3>
          ${(decisionsRes.decisions || []).length === 0 ? emptyState("No compliance decisions recorded yet. Run a simulation first.") : `
          <div style="max-height:290px;overflow:auto">
            <table><thead><tr><th>Decision</th><th>Client</th><th>Status</th><th>Action</th></tr></thead><tbody>
              ${decisionsRes.decisions.map((d) => `
                <tr>
                  <td style="font-family:var(--mono)">${escapeHtml(d.id.slice(-24))}</td>
                  <td>${escapeHtml(d.client_id.split(":").pop())}</td>
                  <td><span class="badge ${d.status === "APPROVED" ? "ok" : "bad"}">${escapeHtml(d.status)}</span></td>
                  <td><button class="btn secondary sm dec-inspect" data-id="${escapeHtml(d.id)}">Inspect</button></td>
                </tr>`).join("")}
            </tbody></table>
          </div>`}
        </div>
        <div class="card" id="decision-inspector">
          <h3>Decision Inspector</h3>
          ${emptyState("Click Inspect on any decision to view rule checks, ruleset version, and deterministic replay.")}
        </div>
      </div>

      <div class="grid grid-2">
        <div class="card">
          <h3>Orders & Executions</h3>
          ${(ordersRes.orders || []).length === 0 ? emptyState("No orders recorded.") : `
          <div style="max-height:220px;overflow:auto">
            <table><thead><tr><th>Order</th><th>Client</th><th>Status</th><th>Hash</th></tr></thead><tbody>
              ${ordersRes.orders.slice(0, 50).map((o) => `
                <tr>
                  <td style="font-family:var(--mono)">${escapeHtml(o.id.slice(-22))}</td>
                  <td>${escapeHtml(o.client_id.split(":").pop())}</td>
                  <td><span class="badge ${o.status === "EXECUTED" ? "ok" : (o.status === "REJECTED" ? "bad" : "warn")}">${escapeHtml(o.status)}</span></td>
                  <td style="font-family:var(--mono)">${escapeHtml((o.order_hash || "").slice(0, 12))}…</td>
                </tr>`).join("")}
            </tbody></table>
          </div>`}
          <div class="kpi-sub" style="margin-top:8px">Recent fills persisted: ${(execsRes.executions || []).length}</div>
        </div>
        <div class="card">
          <h3>Human Circuit Breaker Clear</h3>
          <div class="form-grid">
            <label class="field">Client ID<input id="cb-client" placeholder="client-001" value="client-001"></label>
            <label class="field">Operator ID<input id="cb-operator" placeholder="ops-lead" value="ops-lead"></label>
            <label class="field">Audit Reason<input id="cb-reason" placeholder="verified_recovery" value="verified_recovery"></label>
          </div>
          <div style="margin-top:10px">
            <button class="btn warn" id="cb-clear-btn">Clear Halt (Human Only)</button>
          </div>
        </div>
      </div>
    `;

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
            document.getElementById("replay-badge").innerHTML = `<span class="badge ${ok ? "ok" : "bad"}">REPLAY: ${escapeHtml(rep.replay_status)}</span>`;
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
    if ((decisionsRes.decisions || []).length) {
      inspectDecision(decisionsRes.decisions[0].id);
    }

    document.getElementById("cb-clear-btn").addEventListener("click", async () => {
      const cid = document.getElementById("cb-client").value.trim();
      const op = document.getElementById("cb-operator").value.trim();
      const reason = document.getElementById("cb-reason").value.trim();
      if (!cid || !op || !reason) return toast("Client, operator, and reason required", "warn");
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
