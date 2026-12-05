/* ============================================================
   ui.js — shared helpers: toasts, formatting, icons, rings,
   count-up animation, mini bar rows and legends.
   ============================================================ */

export function toast(message, kind = "info") {
  const stack = document.getElementById("toast-stack");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

export function loading(container, text = "Loading…") {
  container.innerHTML = `
    <div class="grid grid-4" style="margin-bottom:16px">
      ${Array.from({ length: 4 }, () => '<div class="card kpi"><div class="skeleton" style="height:10px;width:45%"></div><div class="skeleton" style="height:28px;width:70%;margin-top:auto"></div><div class="skeleton" style="height:8px;width:55%;margin-top:auto"></div></div>').join("")}
    </div>
    <div class="card"><div class="skeleton" style="height:230px"></div></div>
    <div class="state-box" style="margin-top:16px">${escapeHtml(text)}</div>`;
}

export function emptyState(text = "No records yet.") {
  return `<div class="state-box">${escapeHtml(text)}</div>`;
}

export function errorState(err) {
  return `<div class="state-box neg">Error: ${escapeHtml(err.message || String(err))}</div>`;
}

export function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

export function confirmAction(title, message) {
  return new Promise((resolve) => {
    const dialog = document.getElementById("confirm-dialog");
    document.getElementById("confirm-title").textContent = title;
    document.getElementById("confirm-body").textContent = message;
    const okBtn = document.getElementById("confirm-ok");
    const cancelBtn = document.getElementById("confirm-cancel");
    const cleanup = (val) => {
      okBtn.onclick = null;
      cancelBtn.onclick = null;
      dialog.close();
      resolve(val);
    };
    okBtn.onclick = () => cleanup(true);
    cancelBtn.onclick = () => cleanup(false);
    dialog.showModal();
  });
}

/* ---------------- formatting ---------------- */
export function fmtMoney(val) {
  const n = Number(val || 0);
  return `$${n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function fmtCompact(val) {
  const n = Number(val || 0);
  const abs = Math.abs(n);
  if (abs >= 1e9) return `$${(n / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `$${(n / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `$${(n / 1e3).toFixed(1)}K`;
  return `$${n.toFixed(2)}`;
}

export function fmtPct(val, digits = 2) {
  return `${(Number(val || 0) * 100).toFixed(digits)}%`;
}

export function fmtNum(val, digits = 2) {
  return Number(val || 0).toFixed(digits);
}

/* ---------------- icons ---------------- */
const ICONS = {
  wallet: '<path d="M3 7h15a3 3 0 0 1 3 3v7a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3z"/><path d="M3 7V6a2 2 0 0 1 2-2h11"/><circle cx="16.5" cy="13.5" r="1.2"/>',
  trend: '<path d="M3 17l6-6 4 4 8-8"/><path d="M17 7h5v5"/>',
  shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
  activity: '<path d="M3 12h4l3-9 4 18 3-9h4"/>',
  gauge: '<path d="M12 14l4-4"/><path d="M3.5 18a9 9 0 1 1 17 0"/><circle cx="12" cy="14" r="1.4"/>',
  layers: '<path d="M12 2 2 7l10 5 10-5z"/><path d="M2 12l10 5 10-5"/><path d="M2 17l10 5 10-5"/>',
  alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/>',
  cpu: '<rect x="4" y="4" width="16" height="16" rx="3"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
  chart: '<path d="M3 3v18h18"/><path d="M7 15l4-5 3 3 5-7"/>',
  coins: '<circle cx="8" cy="8" r="5"/><path d="M18.1 10.9A5 5 0 1 1 10.9 18"/><path d="M8 6v4M6 8h4"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  bolt: '<path d="M13 2 3 14h7l-1 8 10-12h-7z"/>',
};

export function icon(name, size = 16) {
  const body = ICONS[name] || ICONS.activity;
  return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;
}

/* ---------------- delta chip ---------------- */
export function deltaChip(value, { suffix = "%", digits = 2, invert = false, prefix = "" } = {}) {
  const v = Number(value || 0);
  const good = invert ? v < 0 : v > 0;
  const flat = Math.abs(v) < 1e-9;
  const cls = flat ? "flat" : good ? "up" : "down";
  const arrow = flat
    ? ""
    : `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">${v > 0 ? '<path d="M7 17 17 7"/><path d="M9 7h8v8"/>' : '<path d="M7 7l10 10"/><path d="M17 9v8H9"/>'}</svg>`;
  return `<span class="delta ${cls}">${arrow}${prefix}${v > 0 ? "+" : ""}${v.toFixed(digits)}${suffix}</span>`;
}

/* ---------------- inline SVG ring ---------------- */
let ringSeq = 0;
export function ringSVG(percent, { size = 112, stroke = 9, color = "#22d3ee", color2 = "#6366f1", label = "", value = "" } = {}) {
  const p = Math.max(0, Math.min(1, Number(percent) || 0));
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const off = c * (1 - p);
  const id = `rg${++ringSeq}`;
  // Scale the centred text with the ring so a 3-4 character value such as
  // "100%" always stays inside the inner circle instead of spilling over it.
  const inner = Math.max(10, size - stroke * 2);
  const valueStr = String(value ?? "");
  const roughWidth = Math.max(1, valueStr.length) * 0.62;
  const valueFont = Math.max(8, Math.min(size * 0.24, (inner * 0.9) / roughWidth));
  const labelFont = Math.max(5.5, Math.min(size * 0.085, inner * 0.09));
  return `<svg class="ring" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" role="img" aria-label="${escapeHtml(label)}">
    <defs>
      <linearGradient id="${id}" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stop-color="${color2}"/><stop offset="100%" stop-color="${color}"/>
      </linearGradient>
    </defs>
    <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="rgba(255,255,255,0.07)" stroke-width="${stroke}"/>
    <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="url(#${id})" stroke-width="${stroke}"
      stroke-linecap="round" stroke-dasharray="${c.toFixed(2)}" stroke-dashoffset="${off.toFixed(2)}"
      transform="rotate(-90 ${size / 2} ${size / 2})"/>
    <text x="50%" y="${label ? "43%" : "50%"}" text-anchor="middle" dominant-baseline="central"
      style="font-size:${valueFont.toFixed(1)}px;font-weight:800;fill:var(--text);letter-spacing:-0.03em">${escapeHtml(valueStr)}</text>
    ${label ? `<text x="50%" y="66%" text-anchor="middle" style="font-size:${labelFont.toFixed(1)}px;font-weight:700;fill:var(--muted);letter-spacing:0.12em;text-transform:uppercase">${escapeHtml(label)}</text>` : ""}
  </svg>`;
}

/* ---------------- mini bar rows (HTML, not canvas) ---------------- */
export function hbarRow(label, value, max, { color = "var(--grad-cool)", text = null, title = "" } = {}) {
  const pct = max > 0 ? Math.max(0, Math.min(100, (Math.abs(value) / max) * 100)) : 0;
  return `<div class="hbar" title="${escapeHtml(title)}">
    <span class="hbar-label">${escapeHtml(label)}</span>
    <span class="hbar-track"><span class="hbar-fill" style="width:${pct.toFixed(1)}%;background:${color}"></span></span>
    <span class="hbar-val">${escapeHtml(text ?? String(value))}</span>
  </div>`;
}

export function legendRows(items) {
  return `<div class="legend">${items.map((d) => `
    <div class="legend-item">
      <span class="swatch" style="background:${d.color}"></span>
      <span class="lg-name">${escapeHtml(d.label)}</span>
      <span class="lg-val">${escapeHtml(d.text ?? "")}</span>
    </div>`).join("")}</div>`;
}

/* ---------------- count-up ---------------- */
const FMT = {
  money: (v) => "$" + Math.round(v).toLocaleString("en-US"),
  money2: (v) => fmtMoney(v),
  int: (v) => Math.round(v).toLocaleString("en-US"),
  dec: (v) => v.toFixed(2),
  dec3: (v) => v.toFixed(3),
  pct: (v) => `${(v * 100).toFixed(2)}%`,
  pct0: (v) => `${(v * 100).toFixed(0)}%`,
  raw: (v) => String(v),
};

export function countUp(el, to, formatter = FMT.int, duration = 750) {
  if (!el || !isFinite(to)) return;
  const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
  if (reduce) { el.textContent = formatter(to); return; }
  const start = performance.now();
  const from = 0;
  const tick = (now) => {
    const t = Math.min(1, (now - start) / duration);
    const e = 1 - Math.pow(1 - t, 3);
    el.textContent = formatter(from + (to - from) * e);
    if (t < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

export function mountCounters(root) {
  root.querySelectorAll("[data-count]").forEach((el) => {
    const to = Number(el.dataset.count);
    if (!isFinite(to)) return;
    const fmt = FMT[el.dataset.fmt || "int"] || FMT.int;
    countUp(el, to, fmt, Number(el.dataset.duration || 750));
  });
}

/* ---------------- misc ---------------- */
export function statusBadge(status) {
  const s = String(status || "").toUpperCase();
  const kind = ["COMPLETED", "VALID", "SUCCEEDED", "APPROVED", "EXECUTED", "PASS"].includes(s)
    ? "ok"
    : ["FAILED", "REJECTED", "FLAGGED_BLOCKED", "INVALID", "HALTED"].includes(s)
      ? "bad"
      : ["PAUSED", "STOPPED", "WARN"].includes(s)
        ? "warn"
        : "info";
  return `<span class="badge ${kind}"><span class="dot"></span>${escapeHtml(s || "UNKNOWN")}</span>`;
}

export function decimate(arr, max = 240) {
  if (!arr || arr.length <= max) return arr || [];
  const step = arr.length / max;
  return Array.from({ length: max }, (_, i) => arr[Math.floor(i * step)]);
}
