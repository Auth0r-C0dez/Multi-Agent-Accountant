import { api } from "/js/api.js";
import {
  confirmAction,
  emptyState,
  errorState,
  escapeHtml,
  icon,
  loading,
  mountCounters,
  ringSVG,
  statusBadge,
  toast,
} from "/js/ui.js";

export async function renderAgents(root) {
  loading(root, "Loading agents and instruction editor…");
  try {
    const agentsRes = await api.listAgents();
    const agents = agentsRes.agents || [];

    const execLists = await Promise.all(
      agents.map((a) => api.listAgentExecutions(a.agent_name).catch(() => ({ executions: [] })))
    );
    const execByAgent = {};
    agents.forEach((a, i) => {
      const list = execLists[i]?.executions || [];
      const ok = list.filter((e) => e.status === "SUCCEEDED").length;
      execByAgent[a.agent_name] = {
        list,
        count: list.length,
        ok,
        rate: list.length ? ok / list.length : 1,
        lastDay: list.length ? Math.max(...list.map((e) => Number(e.day || 0))) : null,
      };
    });

    let activeAgent = agents.find((a) => a.agent_name === "portfolio_optimization")?.agent_name || agents[0]?.agent_name || "global";

    const totalExecs = Object.values(execByAgent).reduce((s, e) => s + e.count, 0);
    const succeeded = Object.values(execByAgent).reduce((s, e) => s + e.ok, 0);

    root.innerHTML = `
      <div class="grid grid-4 stagger">
        <div class="card kpi accent-cyan">
          <div class="kpi-head"><span class="kpi-label">Registered agents</span><span class="kpi-ico">${icon("cpu")}</span></div>
          <div class="kpi-value" data-count="${agents.length}" data-fmt="int">${agents.length}</div>
          <div class="kpi-foot"><span class="kpi-sub">${agents.filter((a) => a.read_only).length} protected</span></div>
        </div>
        <div class="card kpi accent-mint">
          <div class="kpi-head"><span class="kpi-label">Executions</span><span class="kpi-ico">${icon("activity")}</span></div>
          <div class="kpi-value" data-count="${totalExecs}" data-fmt="int">${totalExecs}</div>
          <div class="kpi-foot"><span class="kpi-sub">${succeeded} succeeded</span></div>
        </div>
        <div class="card kpi accent-violet">
          <div class="kpi-head"><span class="kpi-label">Success rate</span><span class="kpi-ico">${icon("check")}</span></div>
          <div class="kpi-value grad">${totalExecs ? ((succeeded / totalExecs) * 100).toFixed(1) : "100"}%</div>
          <div class="progress mint" style="margin-top:2px"><i style="width:${totalExecs ? (succeeded / totalExecs) * 100 : 100}%"></i></div>
        </div>
        <div class="card kpi accent-amber">
          <div class="kpi-head"><span class="kpi-label">Idle</span><span class="kpi-ico">${icon("clock")}</span></div>
          <div class="kpi-value" data-count="${agents.filter((a) => a.last_status === "IDLE").length}" data-fmt="int">${agents.filter((a) => a.last_status === "IDLE").length}</div>
          <div class="kpi-foot"><span class="kpi-sub">awaiting next run</span></div>
        </div>
      </div>

      <div class="card rev">
        <div class="card-head">
          <div><h3>Agent pipeline</h3><div class="card-title-sub">Every agent, its version and its execution health</div></div>
          <span class="badge info"><span class="dot"></span>${agents.length} live</span>
        </div>
        <div class="grid grid-auto" style="gap:12px;margin:0">
          ${agents.map((a) => {
            const e = execByAgent[a.agent_name];
            const ok = a.last_status === "SUCCEEDED";
            const bad = a.last_status === "FAILED";
            return `<div class="agent-card" data-agent-card="${escapeHtml(a.agent_name)}">
              <div class="agent-top">
                <span class="agent-name">${escapeHtml(a.agent_name)}</span>
                <span class="status-dot ${bad ? "bad" : ok ? "ok" : "idle"}"></span>
              </div>
              <div class="row" style="justify-content:space-between">
                <span class="agent-meta">v${a.version}</span>
                <span class="agent-meta">${e.count} runs</span>
              </div>
              <div class="progress sm ${bad ? "danger" : "mint"}"><i style="width:${(e.rate * 100).toFixed(0)}%"></i></div>
              <div class="row" style="justify-content:space-between;margin-top:2px">
                <span class="kpi-sub">${(e.rate * 100).toFixed(0)}% success</span>
                ${a.read_only ? '<span class="badge warn">read-only</span>' : `<button class="btn ghost sm pick-agent" data-name="${escapeHtml(a.agent_name)}">Select</button>`}
              </div>
            </div>`;
          }).join("")}
        </div>
      </div>

      <div class="grid grid-main">
        <div class="card rev" id="agent-exec-card">
          <div class="card-head">
            <div><h3>Recent executions</h3><div class="card-title-sub" id="agent-exec-sub">Select an agent</div></div>
          </div>
          <div id="agent-exec-list">${emptyState("Select an agent.")}</div>
        </div>
        <div class="card rev" id="inst-editor-card">${emptyState("Select an agent to edit its instructions.")}</div>
      </div>
    `;

    mountCounters(root);

    async function loadAgent(name) {
      activeAgent = name;
      root.querySelectorAll("[data-agent-card]").forEach((el) => {
        el.classList.toggle("on", el.dataset.agentCard === name);
      });
      const [inst, vers, execs] = await Promise.all([
        api.getInstructions(name),
        api.listInstructionVersions(name),
        api.listAgentExecutions(name),
      ]);
      const e = execByAgent[name] || { list: [], count: 0, ok: 0, rate: 1 };
      const execEl = document.getElementById("agent-exec-list");
      const sub = document.getElementById("agent-exec-sub");
      if (sub) sub.textContent = `${e.count} runs · ${(e.rate * 100).toFixed(0)}% success${e.lastDay != null ? ` · last day ${e.lastDay}` : ""}`;
      execEl.innerHTML = (execs.executions || []).length === 0
        ? emptyState("No executions persisted for this agent yet (run a simulation).")
        : `<div class="row" style="align-items:center;gap:16px;margin-bottom:10px">
            ${ringSVG(e.rate, { size: 88, stroke: 8, color: "#2df5c5", color2: "#22d3ee", value: `${(e.rate * 100).toFixed(0)}%`, label: "success" })}
            <div class="stat-strip" style="flex:1">
              <div class="stat"><div class="l">Runs</div><div class="v">${e.count}</div></div>
              <div class="stat"><div class="l">Succeeded</div><div class="v pos">${e.ok}</div></div>
              <div class="stat"><div class="l">Failed</div><div class="v ${e.count - e.ok ? "neg" : ""}">${e.count - e.ok}</div></div>
            </div>
          </div>
          <div class="table-wrap" style="max-height:240px">
            <table><thead><tr><th>Day</th><th>Client</th><th>Ver</th><th>Status</th></tr></thead><tbody>
              ${(execs.executions || []).slice(0, 12).map((x) => `
                <tr>
                  <td class="num">${x.day}</td>
                  <td class="small">${escapeHtml(String(x.client_id).split(":").pop())}</td>
                  <td class="mono tiny muted">${escapeHtml(x.instruction_version)}</td>
                  <td>${statusBadge(x.status)}</td>
                </tr>`).join("")}
            </tbody></table>
          </div>`;

      const ed = document.getElementById("inst-editor-card");
      ed.innerHTML = `
        <div class="card-head">
          <div>
            <h3>Instruction editor — ${escapeHtml(name)}</h3>
            <div class="card-title-sub">${inst.read_only
              ? "Protected compliance / execution rules cannot be edited dynamically."
              : "Edit frontmatter parameters, then save and reload."}</div>
          </div>
          <div class="row">
            <span class="badge violet">v${inst.version}</span>
            <span class="badge info mono">${escapeHtml(String(inst.content_hash).slice(0, 10))}…</span>
          </div>
        </div>
        <textarea id="inst-textarea" rows="14" ${inst.read_only ? "readonly" : ""}>${escapeHtml(inst.content)}</textarea>
        ${inst.clamped?.length ? `<div class="badge warn" style="margin-top:8px">Clamped: ${escapeHtml(JSON.stringify(inst.clamped))}</div>` : ""}
        <div class="row" style="margin-top:12px;justify-content:space-between">
          <div class="row">
            <button class="btn" id="inst-save" ${inst.read_only ? "disabled" : ""}>${icon("check", 14)} Save &amp; reload</button>
            <button class="btn warn" id="inst-restore-btn" ${inst.read_only ? "disabled" : ""}>Restore</button>
          </div>
          <div class="row">
            <select id="inst-diff-from" style="width:auto">${vers.versions.map((v) => `<option value="${v.version}">v${v.version}</option>`).join("")}</select>
            <select id="inst-diff-to" style="width:auto">${vers.versions.map((v) => `<option value="${v.version}" ${v.active ? "selected" : ""}>v${v.version}</option>`).join("")}</select>
            <button class="btn ghost sm" id="inst-diff-btn">Compare</button>
          </div>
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
