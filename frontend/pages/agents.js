import { api } from "/js/api.js";
import { confirmAction, emptyState, errorState, escapeHtml, loading, toast } from "/js/ui.js";

export async function renderAgents(root) {
  loading(root, "Loading agents and instruction editor…");
  try {
    const agentsRes = await api.listAgents();
    const agents = agentsRes.agents || [];
    let activeAgent = agents.find((a) => a.agent_name === "portfolio_optimization")?.agent_name || agents[0]?.agent_name || "global";

    root.innerHTML = `
      <div class="grid grid-2">
        <div class="card">
          <h3>Registered Agents</h3>
          <table><thead><tr><th>Agent</th><th>Version</th><th>Status</th><th>Action</th></tr></thead><tbody>
            ${agents.map((a) => `
              <tr data-agent-row="${escapeHtml(a.agent_name)}">
                <td><strong>${escapeHtml(a.agent_name)}</strong> ${a.read_only ? '<span class="badge warn">READ-ONLY</span>' : ""}</td>
                <td>v${a.version}</td>
                <td><span class="badge ${a.last_status === "FAILED" ? "bad" : (a.last_status === "IDLE" ? "info" : "ok")}">${escapeHtml(a.last_status)}</span></td>
                <td><button class="btn secondary sm pick-agent" data-name="${escapeHtml(a.agent_name)}">Select</button></td>
              </tr>`).join("")}
          </tbody></table>
        </div>
        <div class="card" id="agent-exec-card">
          <h3>Recent Agent Executions</h3>
          <div id="agent-exec-list">${emptyState("Select an agent.")}</div>
        </div>
      </div>
      <div class="card" id="inst-editor-card"></div>
    `;

    async function loadAgent(name) {
      activeAgent = name;
      root.querySelectorAll("tr[data-agent-row]").forEach((tr) => {
        tr.classList.toggle("selected-row", tr.dataset.agentRow === name);
      });
      const [inst, vers, execs] = await Promise.all([
        api.getInstructions(name),
        api.listInstructionVersions(name),
        api.listAgentExecutions(name),
      ]);
      const execEl = document.getElementById("agent-exec-list");
      execEl.innerHTML = (execs.executions || []).length === 0
        ? emptyState("No executions persisted for this agent yet (run a simulation).")
        : `<table><thead><tr><th>Day</th><th>Client</th><th>Ver</th><th>Status</th></tr></thead><tbody>
            ${execs.executions.slice(0, 10).map((e) => `
              <tr><td>${e.day}</td><td>${escapeHtml(e.client_id.split(":").pop())}</td><td>v${escapeHtml(e.instruction_version)}</td><td><span class="badge ${e.status === "FAILED" ? "bad" : "ok"}">${escapeHtml(e.status)}</span></td></tr>`).join("")}
          </tbody></table>`;

      const ed = document.getElementById("inst-editor-card");
      ed.innerHTML = `
        <div class="row" style="justify-content:space-between;margin-bottom:8px">
          <div>
            <h3>Instruction Editor — ${escapeHtml(name)} (v${inst.version})</h3>
            <div class="kpi-label">${inst.read_only ? "Protected compliance/execution rules cannot be edited dynamically." : "Edit frontmatter parameters or guidance, then save & reload."}</div>
          </div>
          <span class="badge info">Hash ${escapeHtml(inst.content_hash.slice(0, 12))}…</span>
        </div>
        <textarea id="inst-textarea" rows="12" ${inst.read_only ? "readonly" : ""}>${escapeHtml(inst.content)}</textarea>
        <div class="row" style="margin-top:10px;justify-content:space-between">
          <div class="row">
            <button class="btn" id="inst-save" ${inst.read_only ? "disabled" : ""}>Save & Reload</button>
            <select id="inst-diff-from">${vers.versions.map((v) => `<option value="${v.version}">v${v.version}</option>`).join("")}</select>
            <select id="inst-diff-to">${vers.versions.map((v) => `<option value="${v.version}" ${v.active ? "selected" : ""}>v${v.version}</option>`).join("")}</select>
            <button class="btn secondary" id="inst-diff-btn">Compare Diff</button>
            <button class="btn warn" id="inst-restore-btn" ${inst.read_only ? "disabled" : ""}>Restore Selected</button>
          </div>
          ${inst.clamped?.length ? `<span class="badge warn">Clamped: ${escapeHtml(JSON.stringify(inst.clamped))}</span>` : ""}
        </div>
        <pre class="code" id="inst-diff-out" style="margin-top:10px;display:none"></pre>
      `;

      document.getElementById("inst-save").addEventListener("click", async () => {
        try {
          const saved = await api.saveInstructions(name, document.getElementById("inst-textarea").value);
          if (saved.clamped?.length) {
            toast(`Saved v${saved.version}; out-of-envelope values clamped to safe limits`, "warn");
          } else {
            toast(`Saved ${name} v${saved.version}`, "ok");
          }
          loadAgent(name);
        } catch (err) {
          toast(err.message, "bad");
        }
      });

      document.getElementById("inst-diff-btn").addEventListener("click", async () => {
        const fromV = Number(document.getElementById("inst-diff-from").value);
        const toV = Number(document.getElementById("inst-diff-to").value);
        const res = await api.diffInstructions(name, fromV, toV);
        const pre = document.getElementById("inst-diff-out");
        pre.style.display = "block";
        pre.textContent = res.diff || "(no differences between selected versions)";
      });

      document.getElementById("inst-restore-btn").addEventListener("click", async () => {
        const targetV = Number(document.getElementById("inst-diff-from").value);
        if (!(await confirmAction("Restore Instruction", `Restore ${name} to v${targetV}?`))) return;
        try {
          const res = await api.restoreInstructions(name, targetV);
          toast(`Restored ${name} as v${res.version}`, "ok");
          loadAgent(name);
        } catch (err) {
          toast(err.message, "bad");
        }
      });
    }

    root.querySelectorAll(".pick-agent").forEach((btn) => {
      btn.addEventListener("click", () => loadAgent(btn.dataset.name));
    });
    await loadAgent(activeAgent);
  } catch (err) {
    root.innerHTML = errorState(err);
  }
}
