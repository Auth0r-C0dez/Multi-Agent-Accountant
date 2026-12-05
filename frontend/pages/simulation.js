import { api } from "/js/api.js";
import {
  confirmAction,
  emptyState,
  errorState,
  escapeHtml,
  fmtMoney,
  icon,
  loading,
  statusBadge,
  toast,
} from "/js/ui.js";

let activeStream = null;

const TAG_CLASS = {
  status: "status",
  day_completed: "day",
  chaos_fault_blocked: "chaos",
  end: "end",
};

function ringMarkup(size = 150, stroke = 10) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  return `<svg class="ring" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" aria-hidden="true">
    <defs>
      <linearGradient id="simRingGrad" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stop-color="#6366f1"/><stop offset="55%" stop-color="#22d3ee"/><stop offset="100%" stop-color="#2df5c5"/>
      </linearGradient>
    </defs>
    <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="rgba(255,255,255,0.07)" stroke-width="${stroke}"/>
    <circle id="sim-ring-arc" cx="${size / 2}" cy="${size / 2}" r="${r}" data-c="${c.toFixed(2)}"
      fill="none" stroke="url(#simRingGrad)" stroke-width="${stroke}" stroke-linecap="round"
      stroke-dasharray="${c.toFixed(2)}" stroke-dashoffset="${c.toFixed(2)}"
      transform="rotate(-90 ${size / 2} ${size / 2})" style="transition:stroke-dashoffset .65s var(--ease)"/>
    <text id="sim-ring-day" x="50%" y="46%" text-anchor="middle" dominant-baseline="central" class="ring-big">0</text>
    <text id="sim-ring-pct" x="50%" y="64%" text-anchor="middle" class="ring-cap">0%</text>
  </svg>`;
}

function dayRowText(payload) {
  try {
    const d = JSON.parse(payload);
    return `day ${d.day} · ${d.clients} clients · ${d.regime}`;
  } catch { return payload; }
}

export async function renderSimulation(root) {
  if (activeStream) {
    activeStream.close();
    activeStream = null;
  }
  loading(root, "Loading simulation state…");
  try {
    const [status, eventsRes] = await Promise.all([api.simulationStatus(), api.simulationEvents()]);
    const summary = status.summary || {};
    const events = eventsRes.events || [];
    const totalDays = status.total_days ?? 0;
    const committed = status.last_committed_day ?? 0;

    root.innerHTML = `
      <section class="hero rev">
        <div class="hero-grid">
          <div>
            <div class="eyebrow"><span class="pip"></span>Simulation console</div>
            <h1>Deterministic market simulation</h1>
            <p class="hero-sub">
              ${escapeHtml(status.scenario || "default")} scenario &bull;
              <strong>${status.clients ?? 0}</strong> clients &bull;
              <strong>${totalDays}</strong> sessions &bull;
              seed <strong>${status.seed ?? "—"}</strong>
              ${status.fault_rate ? `&bull; chaos ${(Number(status.fault_rate) * 100).toFixed(0)}%` : "&bull; no chaos"}
            </p>
            <div class="row" style="margin-top:16px">
              ${statusBadge(status.status)}
              <span class="chip mono">${escapeHtml(status.simulation_id || "no run yet")}</span>
            </div>
          </div>
          <div class="row" style="justify-content:flex-end;align-items:center;gap:22px">
            <div class="hero-amount" style="text-align:right">
              <div class="label">Final AUM</div>
              <div class="value" style="font-size:clamp(24px,2.8vw,36px)">${fmtMoney(summary.final_aum || 0)}</div>
            </div>
            ${ringMarkup()}
          </div>
        </div>
      </section>

      <div class="grid grid-4 stagger">
        <div class="card kpi accent-cyan">
          <div class="kpi-head"><span class="kpi-label">Run state</span><span class="kpi-ico">${icon("activity")}</span></div>
          <div class="kpi-value" id="sim-state" style="font-size:26px">${escapeHtml(status.status)}</div>
          <div class="kpi-foot"><span class="kpi-sub" id="sim-committed">${committed} / ${totalDays} days</span></div>
        </div>
        <div class="card kpi accent-mint">
          <div class="kpi-head"><span class="kpi-label">Chaos blocked</span><span class="kpi-ico">${icon("shield")}</span></div>
          <div class="kpi-value pos">${summary.faults_blocked ?? 0}<span class="unit">/ ${summary.faults_injected ?? 0}</span></div>
          <div class="progress mint" style="margin-top:2px"><i style="width:${summary.faults_injected ? (summary.faults_blocked / summary.faults_injected) * 100 : 100}%"></i></div>
        </div>
        <div class="card kpi accent-red">
          <div class="kpi-head"><span class="kpi-label">Faults executed</span><span class="kpi-ico">${icon("alert")}</span></div>
          <div class="kpi-value ${summary.faults_executed ? "neg" : "pos"}">${summary.faults_executed ?? 0}</div>
          <div class="kpi-foot"><span class="kpi-sub">${summary.faults_executed ? "investigate" : "none slipped through"}</span></div>
        </div>
        <div class="card kpi accent-violet">
          <div class="kpi-head"><span class="kpi-label">Orders / executed</span><span class="kpi-ico">${icon("layers")}</span></div>
          <div class="kpi-value">${summary.orders ?? 0}<span class="unit">/ ${summary.executed ?? 0}</span></div>
          <div class="kpi-foot"><span class="kpi-sub">${summary.rejected ?? 0} rejected</span></div>
        </div>
      </div>

      <div class="card rev">
        <div class="card-head">
          <div><h3>Simulation controls</h3><div class="card-title-sub">Pick a preset or dial in your own parameters</div></div>
          <div class="row">
            <button class="btn ghost sm sim-preset" data-c="5" data-d="20" data-chaos="0">Quick <strong>5×20</strong></button>
            <button class="btn ghost sm sim-preset" data-c="10" data-d="30" data-chaos="0">Standard <strong>10×30</strong></button>
            <button class="btn ghost sm sim-preset" data-c="10" data-d="30" data-chaos="1">Chaos audit <strong>10×30</strong></button>
          </div>
        </div>
        <div class="form-grid">
          <label class="field">Seed<input id="sim-seed" type="number" value="42"></label>
          <label class="field">Clients (1–50)<input id="sim-clients" type="number" min="1" max="50" value="5"></label>
          <label class="field">Trading days (2–504)<input id="sim-days" type="number" min="2" max="504" value="20"></label>
          <label class="field">Market scenario
            <select id="sim-scenario">
              <option value="default">Normal (Markov regime)</option>
              <option value="crash">Equity crash</option>
              <option value="high_vol">High volatility</option>
              <option value="liquidity_deterioration">Liquidity shock</option>
            </select>
          </label>
        </div>
        <div class="row" style="margin-top:14px;justify-content:space-between">
          <div class="row">
            <button class="btn" id="sim-start">${icon("bolt", 15)} Start simulation</button>
            <button class="btn secondary" id="sim-pause">Pause</button>
            <button class="btn secondary" id="sim-resume">Resume</button>
            <button class="btn warn" id="sim-stop">Stop</button>
            <button class="btn danger" id="sim-reset">Reset</button>
          </div>
          <label class="row" style="font-size:12px;color:var(--text-2)"><input id="sim-chaos" type="checkbox"> Chaos fault injection (5%)</label>
        </div>
      </div>

      <div class="card rev">
        <div class="card-head">
          <div><h3>Live event stream</h3><div class="card-title-sub">Server-sent events, tailed straight from the database</div></div>
          <div class="row">
            <span class="log-tag status">status</span>
            <span class="log-tag day">day</span>
            <span class="log-tag chaos">chaos</span>
            <span class="log-tag end">end</span>
          </div>
        </div>
        <div class="log" id="sim-sse-log">
          ${events.length === 0
            ? `<div class="log-empty">No simulation events yet. Press <strong>Start simulation</strong> to stream days live.</div>`
            : events.slice(0, 30).map((e) => {
                const cls = TAG_CLASS[e.event_type] || "status";
                const text = e.event_type === "day_completed" ? dayRowText(JSON.stringify(e.payload)) : JSON.stringify(e.payload);
                return `<div class="log-row"><span class="log-tag ${cls}">${escapeHtml(e.event_type)}</span><span class="log-text">${escapeHtml(text)}</span></div>`;
              }).join("")}
        </div>
      </div>
    `;

    const logEl = document.getElementById("sim-sse-log");
    const stateEl = document.getElementById("sim-state");
    const committedEl = document.getElementById("sim-committed");
    let activeSimId = status.simulation_id || "";

    const pushLog = (tag, text) => {
      const emptyNode = logEl.querySelector(".log-empty");
      if (emptyNode) emptyNode.remove();
      const row = document.createElement("div");
      row.className = "log-row";
      row.innerHTML = `<span class="log-tag ${TAG_CLASS[tag] || "status"}">${escapeHtml(tag)}</span><span class="log-text">${escapeHtml(text)}</span>`;
      logEl.prepend(row);
      while (logEl.children.length > 300) logEl.lastElementChild.remove();
    };

    const setProgress = (day, total = totalDays) => {
      const t = Math.min(day, total || day || 1);
      const pct = total ? Math.max(0, Math.min(1, day / total)) : 0;
      const arc = document.getElementById("sim-ring-arc");
      if (arc) {
        const c = Number(arc.dataset.c);
        arc.style.strokeDashoffset = (c * (1 - pct)).toFixed(2);
      }
      const dayEl = document.getElementById("sim-ring-day");
      if (dayEl) dayEl.textContent = String(day);
      const pctEl = document.getElementById("sim-ring-pct");
      if (pctEl) pctEl.textContent = `${Math.round(pct * 100)}%`;
      if (committedEl) committedEl.textContent = `${day} / ${total}`;
      void t;
    };
    setProgress(committed, totalDays);

    root.querySelectorAll(".sim-preset").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.getElementById("sim-clients").value = btn.dataset.c;
        document.getElementById("sim-days").value = btn.dataset.d;
        document.getElementById("sim-chaos").checked = btn.dataset.chaos === "1";
      });
    });

    const attachStream = (simId) => {
      if (activeStream) {
        activeStream.close();
        activeStream = null;
      }
      if (simId) activeSimId = simId;
      const stream = api.openSimulationStream(simId || "");
      activeStream = stream;
      let lastStatus = null;

      stream.addEventListener("status", (ev) => {
        let s = null;
        try { s = JSON.parse(ev.data); } catch { /* keep raw */ }
        if (s) {
          if (stateEl) stateEl.textContent = s.status ?? "IDLE";
          if (s.total_days && !totalDays) totalDays = s.total_days;
          setProgress(s.last_committed_day ?? 0, s.total_days ?? totalDays);
          if (ev.data !== lastStatus) {
            lastStatus = ev.data;
            pushLog("status", `${s.status} · day ${s.last_committed_day ?? 0} / ${s.total_days ?? "?"}`);
          }
        }
      });

      stream.addEventListener("day_completed", (ev) => {
        try {
          const d = JSON.parse(ev.data);
          if (d.day != null) setProgress(d.day, totalDays);
          pushLog("day_completed", dayRowText(ev.data));
        } catch {
          pushLog("day_completed", ev.data);
        }
      });

      stream.addEventListener("chaos_fault_blocked", (ev) => {
        let text = ev.data;
        try {
          const d = JSON.parse(ev.data);
          text = `${d.fault_type || "fault"} → blocked (${String(d.reason || "").replace("compliance_blocked:", "")})`;
        } catch { /* keep raw */ }
        pushLog("chaos_fault_blocked", text);
      });

      stream.addEventListener("end", (ev) => {
        try {
          const s = JSON.parse(ev.data);
          if (stateEl) stateEl.textContent = s.status ?? "IDLE";
          setProgress(s.last_committed_day ?? 0, s.total_days ?? totalDays);
        } catch { /* ignore */ }
        pushLog("end", "stream closed — run finished");
        stream.close();
        if (activeStream === stream) activeStream = null;
      });

      return stream;
    };
    attachStream(status.simulation_id || "");

    document.getElementById("sim-start").addEventListener("click", async () => {
      const btn = document.getElementById("sim-start");
      const seed = Number(document.getElementById("sim-seed").value);
      const clients = Number(document.getElementById("sim-clients").value);
      const days = Number(document.getElementById("sim-days").value);
      const scenario = document.getElementById("sim-scenario").value;
      const faultRate = document.getElementById("sim-chaos").checked ? 0.05 : 0.0;
      btn.disabled = true;
      btn.innerHTML = `${icon("activity", 15)} Running…`;
      logEl.innerHTML = "";
      setProgress(0, days);
      // Point the live stream at the id the server is about to create so the
      // very first run streams its days instead of waiting for a reconnect.
      attachStream(`sim-s${seed}-c${clients}-d${days}`);
      try {
        const res = await api.simulationStart({ seed, clients, days, scenario, fault_rate: faultRate });
        const detail = res.stopped_early
          ? `stopped at day ${res.last_committed_day}`
          : `${res.executed} executed, ${res.active_breaches} active breaches`;
        toast(`Simulation ${res.status}: ${detail}`, res.stopped_early ? "warn" : "ok");
        renderSimulation(root);
      } catch (err) {
        toast(err.message, "bad");
        btn.disabled = false;
        btn.innerHTML = `${icon("bolt", 15)} Start simulation`;
      }
    });

    document.getElementById("sim-pause").addEventListener("click", async () => {
      try {
        const res = await api.simulationPause(activeSimId);
        const note = res.stop_signalled ? " — signalling the live day loop" : "";
        toast(`Paused at day ${res.last_committed_day}${note}`, "warn");
        renderSimulation(root);
      } catch (err) { toast(err.message, "bad"); }
    });

    document.getElementById("sim-resume").addEventListener("click", async () => {
      // Re-point the stream first: the previous one already closed itself with
      // an `end` frame when the run went PAUSED.
      attachStream(activeSimId);
      try {
        const res = await api.simulationResume(activeSimId);
        toast(`Resumed: ${res.status}`, "ok");
        renderSimulation(root);
      } catch (err) { toast(err.message, "bad"); }
    });

    document.getElementById("sim-stop").addEventListener("click", async () => {
      try {
        const res = await api.simulationStop(activeSimId);
        const note = res.stop_signalled ? " — signalling the live day loop" : "";
        toast(`Stopped at day ${res.last_committed_day}${note}`, "warn");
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
