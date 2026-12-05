/* ============================================================
   charts.js — hand-rolled canvas graphics for the Aurora theme.
   No dependencies. Everything is DPR-aware, transparent (so the
   glass cards show through) and redrawn on resize.
   ============================================================ */

export const PALETTE = {
  indigo: "#6366f1",
  cyan: "#22d3ee",
  violet: "#a855f7",
  mint: "#2df5c5",
  pink: "#f472b6",
  amber: "#ffb020",
  red: "#ff4d6d",
  blue: "#4cc9ff",
  lime: "#a3e635",
  grid: "rgba(140,160,220,0.11)",
  axis: "rgba(160,178,225,0.55)",
  text: "#b6c2e2",
  faint: "rgba(182,194,226,0.45)",
};

const FONT = '11px "Inter", system-ui, -apple-system, "Segoe UI", sans-serif';
const FONT_SM = '10px "Inter", system-ui, -apple-system, "Segoe UI", sans-serif';
const FONT_BOLD = '700 11px "Inter", system-ui, -apple-system, "Segoe UI", sans-serif';

export const REGIME_COLORS = {
  bull: PALETTE.mint,
  bear: PALETTE.red,
  high_vol: PALETTE.amber,
  normal: PALETTE.indigo,
  calm: PALETTE.cyan,
  correction: PALETTE.violet,
};

/* ---------------- infrastructure ---------------- */
const registry = new Set();
let tipEl = null;
let resizeTimer = null;

function tooltip() {
  if (!tipEl) {
    tipEl = document.createElement("div");
    tipEl.className = "chart-tip";
    document.body.appendChild(tipEl);
  }
  return tipEl;
}
function showTip(clientX, clientY, html) {
  const el = tooltip();
  el.innerHTML = html;
  el.style.left = `${clientX}px`;
  el.style.top = `${clientY}px`;
  el.classList.add("show");
}
function hideTip() {
  if (tipEl) tipEl.classList.remove("show");
}

if (typeof window !== "undefined") {
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      registry.forEach((entry) => {
        if (!entry.canvas.isConnected) return;
        try { entry.redraw(entry.hover); } catch { /* canvas gone */ }
      });
    }, 140);
  });
}

function setup(canvas) {
  const dpr = Math.min(window.devicePixelRatio || 1, 2.5);
  const w = Math.max(120, canvas.clientWidth || 320);
  const h = Math.max(80, canvas.clientHeight || 220);
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  ctx.textBaseline = "alphabetic";
  return { ctx, w, h };
}

function mount(canvas, draw) {
  if (!canvas) return null;
  for (const e of registry) if (!e.canvas.isConnected) registry.delete(e);
  const entry = { canvas, draw, hover: null };
  entry.redraw = (hover) => {
    entry.hover = hover;
    draw(hover);
  };
  registry.add(entry);
  canvas._chartEntry = entry;
  const run = (attempt = 0) => {
    if (!canvas.isConnected) return;
    if (canvas.clientWidth < 40 && attempt < 6) {
      requestAnimationFrame(() => run(attempt + 1));
      return;
    }
    entry.redraw(null);
  };
  run();
  return entry;
}

function empty(canvas, msg) {
  const entry = mount(canvas, () => {
    const { ctx, w, h } = setup(canvas);
    ctx.fillStyle = PALETTE.faint;
    ctx.font = FONT;
    ctx.textAlign = "center";
    ctx.fillText(msg, w / 2, h / 2 + 4);
    ctx.textAlign = "left";
  });
  return entry;
}

function roundRect(ctx, x, y, w, h, r) {
  const rr = Math.max(0, Math.min(r, w / 2, h / 2));
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.arcTo(x + w, y, x + w, y + h, rr);
  ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr);
  ctx.arcTo(x, y, x + w, y, rr);
  ctx.closePath();
}

function niceMax(v) {
  if (!isFinite(v) || v <= 0) return 1;
  const pow = Math.pow(10, Math.floor(Math.log10(v)));
  const n = v / pow;
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
  return step * pow;
}

function lerp(a, b, t) { return a + (b - a) * t; }

function hexToRgb(hex) {
  const h = hex.replace("#", "");
  const n = parseInt(h.length === 3 ? h.split("").map((c) => c + c).join("") : h, 16);
  return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
}
function rgba(hex, a) {
  const { r, g, b } = hexToRgb(hex);
  return `rgba(${r},${g},${b},${a})`;
}

function smoothPath(ctx, pts, tension = 0.16) {
  ctx.beginPath();
  if (!pts.length) return;
  ctx.moveTo(pts[0].x, pts[0].y);
  if (pts.length === 1) return;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[i - 1] || pts[i];
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const p3 = pts[i + 2] || p2;
    const c1x = p1.x + (p2.x - p0.x) * tension;
    const c1y = p1.y + (p2.y - p0.y) * tension;
    const c2x = p2.x - (p3.x - p1.x) * tension;
    const c2y = p2.y - (p3.y - p1.y) * tension;
    ctx.bezierCurveTo(c1x, c1y, c2x, c2y, p2.x, p2.y);
  }
}

/* ---------------- line / area chart ---------------- */
export function drawLineChart(canvas, points, opts = {}) {
  const {
    label = "",
    color = PALETTE.cyan,
    color2 = PALETTE.indigo,
    area = true,
    fillOpacity = 0.30,
    decimals = 3,
    showAxis = true,
    baseline = null,
    xFormat = null,
    yFormat = null,
    tooltipFormat = null,
    min: forceMin = null,
    max: forceMax = null,
    glow = true,
  } = opts;
  const data = (points || []).map((p) => (typeof p === "number" ? p : Number(p?.value ?? 0)));
  if (data.length < 2) {
    return empty(canvas, label ? `${label} — not enough data yet` : "Run a simulation to populate this series");
  }

  const entry = mount(canvas, (hover) => {
    const { ctx, w, h } = setup(canvas);
    const padL = showAxis ? 44 : 8;
    const padR = 14;
    const padT = label ? 26 : 14;
    const padB = showAxis ? 22 : 8;
    const plotW = Math.max(10, w - padL - padR);
    const plotH = Math.max(10, h - padT - padB);

    let min = forceMin ?? Math.min(...data);
    let max = forceMax ?? Math.max(...data);
    if (baseline != null) { min = Math.min(min, baseline); max = Math.max(max, baseline); }
    const pad = (max - min) * 0.12 || Math.abs(max || 1) * 0.12 || 0.1;
    min -= pad; max += pad;
    const span = max - min || 1;

    const xAt = (i) => padL + (i / (data.length - 1)) * plotW;
    const yAt = (v) => padT + plotH - ((v - min) / span) * plotH;

    // grid + y labels
    if (showAxis) {
      const rows = 4;
      ctx.font = FONT_SM;
      ctx.textAlign = "right";
      for (let r = 0; r <= rows; r++) {
        const v = min + (span * r) / rows;
        const y = yAt(v);
        ctx.strokeStyle = PALETTE.grid;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(padL, y);
        ctx.lineTo(w - padR, y);
        ctx.stroke();
        ctx.fillStyle = PALETTE.faint;
        ctx.fillText(yFormat ? yFormat(v) : v.toFixed(decimals), padL - 8, y + 3.5);
      }
      ctx.textAlign = "left";
      // x labels: start / mid / end
      ctx.fillStyle = PALETTE.faint;
      const marks = [0, Math.floor((data.length - 1) / 2), data.length - 1];
      marks.forEach((idx) => {
        const tx = xAt(idx);
        ctx.textAlign = idx === 0 ? "left" : idx === data.length - 1 ? "right" : "center";
        ctx.fillText(xFormat ? xFormat(idx) : String(idx + 1), tx, h - 5);
      });
      ctx.textAlign = "left";
    }

    if (baseline != null) {
      const by = yAt(baseline);
      ctx.save();
      ctx.setLineDash([5, 5]);
      ctx.strokeStyle = rgba(PALETTE.text, 0.3);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(padL, by);
      ctx.lineTo(w - padR, by);
      ctx.stroke();
      ctx.restore();
    }

    const pts = data.map((v, i) => ({ x: xAt(i), y: yAt(v) }));

    // area fill
    if (area) {
      smoothPath(ctx, pts);
      ctx.lineTo(pts[pts.length - 1].x, padT + plotH);
      ctx.lineTo(pts[0].x, padT + plotH);
      ctx.closePath();
      const g = ctx.createLinearGradient(0, padT, 0, padT + plotH);
      g.addColorStop(0, rgba(color, fillOpacity));
      g.addColorStop(0.55, rgba(color, fillOpacity * 0.42));
      g.addColorStop(1, rgba(color, 0));
      ctx.fillStyle = g;
      ctx.fill();
    }

    // stroke with gradient
    const sg = ctx.createLinearGradient(padL, 0, w - padR, 0);
    sg.addColorStop(0, color2);
    sg.addColorStop(1, color);
    smoothPath(ctx, pts);
    ctx.strokeStyle = sg;
    ctx.lineWidth = 2.2;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    if (glow) {
      ctx.save();
      ctx.shadowColor = rgba(color, 0.55);
      ctx.shadowBlur = 12;
      ctx.stroke();
      ctx.restore();
    } else {
      ctx.stroke();
    }

    // last point
    const last = pts[pts.length - 1];
    ctx.beginPath();
    ctx.arc(last.x, last.y, 4, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.shadowColor = rgba(color, 0.9);
    ctx.shadowBlur = 14;
    ctx.fill();
    ctx.shadowBlur = 0;
    ctx.beginPath();
    ctx.arc(last.x, last.y, 2, 0, Math.PI * 2);
    ctx.fillStyle = "#04060e";
    ctx.fill();

    if (label) {
      ctx.font = FONT;
      ctx.fillStyle = PALETTE.text;
      ctx.fillText(label, padL, 14);
      ctx.font = FONT_SM;
      ctx.fillStyle = PALETTE.faint;
      ctx.textAlign = "right";
      ctx.fillText(`last ${Number(data[data.length - 1]).toFixed(decimals)}`, w - padR, 14);
      ctx.textAlign = "left";
    }

    // hover
    if (hover != null && hover >= 0 && hover < data.length) {
      const hx = xAt(hover);
      ctx.save();
      ctx.setLineDash([3, 4]);
      ctx.strokeStyle = rgba(PALETTE.text, 0.35);
      ctx.beginPath();
      ctx.moveTo(hx, padT);
      ctx.lineTo(hx, padT + plotH);
      ctx.stroke();
      ctx.restore();
      ctx.beginPath();
      ctx.arc(hx, yAt(data[hover]), 4.5, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.shadowColor = color;
      ctx.shadowBlur = 16;
      ctx.fill();
      ctx.shadowBlur = 0;
    }
  });

  attachLineHover(canvas, data.length, (idx, e) => {
    entry.redraw(idx);
    if (idx == null) return hideTip();
    const v = data[idx];
    const shown = tooltipFormat ? tooltipFormat(v, idx) : Number(v).toFixed(decimals);
    showTip(e.clientX, e.clientY, `<div class="tt-k">${label || "point"} ${idx + 1}</div><div class="tt-v">${shown}</div>`);
  });
  return entry;
}

function attachLineHover(canvas, count, onHover) {
  if (canvas._hoverCleanup) canvas._hoverCleanup();
  const move = (e) => {
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const rel = Math.max(0, Math.min(1, (x - 44) / Math.max(1, rect.width - 58)));
    onHover(Math.round(rel * (count - 1)), e);
  };
  const leave = () => onHover(null);
  canvas.addEventListener("mousemove", move);
  canvas.addEventListener("mouseleave", leave);
  canvas._hoverCleanup = () => {
    canvas.removeEventListener("mousemove", move);
    canvas.removeEventListener("mouseleave", leave);
    hideTip();
  };
}

/* ---------------- bars ---------------- */
export function drawBarComparison(canvas, items, opts = {}) {
  const { decimals = 2, color = PALETTE.cyan, color2 = PALETTE.indigo, zeroCenter = true, suffix = "", label = "" } = opts;
  if (!items || !items.length) return empty(canvas, "No comparison data");

  const entry = mount(canvas, (hover) => {
    const { ctx, w, h } = setup(canvas);
    const padL = 34, padR = 14, padT = label ? 28 : 16, padB = 30;
    const plotW = Math.max(10, w - padL - padR);
    const plotH = Math.max(10, h - padT - padB);
    const maxAbs = Math.max(...items.map((d) => Math.abs(Number(d.value) || 0)), 0.0001);
    const hasNeg = items.some((d) => Number(d.value) < 0);
    const midY = zeroCenter && hasNeg ? padT + plotH / 2 : padT + plotH;
    const scale = (zeroCenter && hasNeg ? plotH / 2 : plotH) / maxAbs;

    // zero line
    ctx.strokeStyle = PALETTE.grid;
    ctx.beginPath();
    ctx.moveTo(padL, midY);
    ctx.lineTo(w - padR, midY);
    ctx.stroke();

    const slot = plotW / items.length;
    const barW = Math.max(8, Math.min(46, slot - 12));

    items.forEach((d, idx) => {
      const v = Number(d.value) || 0;
      const x = padL + idx * slot + (slot - barW) / 2;
      const bh = Math.max(2, Math.abs(v) * scale);
      const y = v >= 0 ? midY - bh : midY;
      const c = d.color || (v >= 0 ? color : PALETTE.red);
      const g = ctx.createLinearGradient(0, y, 0, y + bh);
      g.addColorStop(0, rgba(c, 0.95));
      g.addColorStop(1, rgba(c, 0.35));
      roundRect(ctx, x, y, barW, bh, Math.min(7, barW / 2));
      ctx.fillStyle = g;
      ctx.fill();
      if (hover === idx) {
        ctx.strokeStyle = "#fff";
        ctx.lineWidth = 1;
        ctx.globalAlpha = 0.7;
        ctx.stroke();
        ctx.globalAlpha = 1;
      }
      // value
      ctx.font = FONT_BOLD;
      ctx.fillStyle = v >= 0 ? rgba(c, 1) : PALETTE.red;
      ctx.textAlign = "center";
      const vy = v >= 0 ? y - 5 : y + bh + 12;
      if (bh > 14) ctx.fillText(`${v.toFixed(decimals)}${suffix}`, x + barW / 2, vy);
      // label
      ctx.font = FONT_SM;
      ctx.fillStyle = PALETTE.faint;
      ctx.fillText(String(d.label ?? "").slice(0, 9), x + barW / 2, h - 10);
    });
    ctx.textAlign = "left";

    if (label) {
      ctx.font = FONT;
      ctx.fillStyle = PALETTE.text;
      ctx.fillText(label, padL, 14);
    }
  });

  attachBarHover(canvas, items.length, (idx, e) => {
    entry.redraw(idx);
    if (idx == null) return hideTip();
    const d = items[idx];
    showTip(e.clientX, e.clientY, `<div class="tt-k">${d.label}</div><div class="tt-v">${Number(d.value).toFixed(decimals)}${suffix}</div>`);
  });
  return entry;
}

function attachBarHover(canvas, count, onHover) {
  if (canvas._hoverCleanup) canvas._hoverCleanup();
  const move = (e) => {
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const rel = (x - 34) / Math.max(1, rect.width - 48);
    const idx = Math.max(0, Math.min(count - 1, Math.floor(rel * count)));
    onHover(x >= 34 && x <= rect.width - 14 ? idx : null, e);
  };
  const leave = () => onHover(null);
  canvas.addEventListener("mousemove", move);
  canvas.addEventListener("mouseleave", leave);
  canvas._hoverCleanup = () => {
    canvas.removeEventListener("mousemove", move);
    canvas.removeEventListener("mouseleave", leave);
    hideTip();
  };
}

/* grouped bars: groups = labels, series = [{name,color,values[]}] */
export function drawGroupedBars(canvas, groups, series, opts = {}) {
  const { decimals = 2, suffix = "", label = "" } = opts;
  if (!groups?.length || !series?.length) return empty(canvas, "No comparison data");

  mount(canvas, () => {
    const { ctx, w, h } = setup(canvas);
    const padL = 34, padR = 14, padT = label ? 28 : 18, padB = 46;
    const plotW = Math.max(10, w - padL - padR);
    const plotH = Math.max(10, h - padT - padB);
    const all = series.flatMap((s) => s.values.map(Number));
    const maxAbs = Math.max(...all.map(Math.abs), 0.0001);
    const hasNeg = all.some((v) => v < 0);
    const midY = hasNeg ? padT + plotH / 2 : padT + plotH;
    const scale = (hasNeg ? plotH / 2 : plotH) / maxAbs;

    ctx.strokeStyle = PALETTE.grid;
    ctx.beginPath();
    ctx.moveTo(padL, midY);
    ctx.lineTo(w - padR, midY);
    ctx.stroke();

    const slot = plotW / groups.length;
    const groupW = Math.min(slot - 14, series.length * 20);
    const barW = Math.max(4, groupW / series.length - 3);

    groups.forEach((g, gi) => {
      const gx = padL + gi * slot + (slot - groupW) / 2;
      series.forEach((s, si) => {
        const v = Number(s.values[gi]) || 0;
        const bh = Math.max(2, Math.abs(v) * scale);
        const x = gx + si * (barW + 3);
        const y = v >= 0 ? midY - bh : midY;
        const grad = ctx.createLinearGradient(0, y, 0, y + bh);
        grad.addColorStop(0, rgba(s.color, 0.95));
        grad.addColorStop(1, rgba(s.color, 0.30));
        roundRect(ctx, x, y, barW, bh, Math.min(5, barW / 2));
        ctx.fillStyle = grad;
        ctx.fill();
      });
      ctx.font = FONT_SM;
      ctx.fillStyle = PALETTE.faint;
      ctx.textAlign = "center";
      ctx.fillText(String(g).slice(0, 12), gx + groupW / 2, h - 28);
    });
    // legend row (drawn once)
    series.forEach((s, si) => {
      const lx = padL + si * (plotW / series.length);
      ctx.fillStyle = s.color;
      roundRect(ctx, lx, h - 16, 7, 7, 2);
      ctx.fill();
      ctx.fillStyle = PALETTE.faint;
      ctx.textAlign = "left";
      ctx.fillText(String(s.name).slice(0, 16), lx + 11, h - 9);
    });
    ctx.textAlign = "left";

    if (label) {
      ctx.font = FONT;
      ctx.fillStyle = PALETTE.text;
      ctx.fillText(label, padL, 14);
    }

    // value labels for the first (strategy) series
    series.forEach((s, si) => {
      if (si > 1) return;
      groups.forEach((g, gi) => {
        const v = Number(s.values[gi]) || 0;
        const bh = Math.abs(v) * scale;
        const x = padL + gi * slot + (slot - groupW) / 2 + si * (barW + 3);
        const y = v >= 0 ? midY - bh : midY + bh;
        ctx.font = FONT_SM;
        ctx.fillStyle = rgba(s.color, 0.95);
        ctx.textAlign = "center";
        ctx.fillText(v.toFixed(decimals) + suffix, x + barW / 2, v >= 0 ? y - 4 : y + 10);
      });
    });
    ctx.textAlign = "left";
  });
}

/* ---------------- heatmap ---------------- */
export function drawHeatmap(canvas, labels, matrix, opts = {}) {
  const { label = "" } = opts;
  if (!matrix || !matrix.length) return empty(canvas, "No matrix data");
  const n = matrix.length;

  const entry = mount(canvas, (hover) => {
    const { ctx, w, h } = setup(canvas);
    const padL = 46;
    const padT = label ? 34 : 20;
    const padB = 20;
    const size = Math.min(w - padL - 16, h - padT - padB);
    const cw = size / n;
    const ch = size / n;

    for (let r = 0; r < n; r++) {
      for (let c = 0; c < n; c++) {
        const v = Math.max(-1, Math.min(1, Number(matrix[r][c]) || 0));
        let color;
        if (v >= 0) color = `rgba(34,211,238,${0.08 + 0.82 * v})`;
        else color = `rgba(255,77,109,${0.08 + 0.82 * Math.abs(v)})`;
        const x = padL + c * cw;
        const y = padT + r * ch;
        roundRect(ctx, x + 1, y + 1, cw - 2.5, ch - 2.5, 3);
        ctx.fillStyle = color;
        ctx.fill();
        if (hover && hover.r === r && hover.c === c) {
          ctx.strokeStyle = "#fff";
          ctx.lineWidth = 1.4;
          ctx.stroke();
        }
      }
      ctx.font = FONT_SM;
      ctx.fillStyle = PALETTE.faint;
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      ctx.fillText((labels[r] || "").slice(0, 5), padL - 6, padT + r * ch + ch / 2);
    }
    ctx.textBaseline = "alphabetic";
    ctx.textAlign = "left";

    if (label) {
      ctx.font = FONT;
      ctx.fillStyle = PALETTE.text;
      ctx.fillText(label, padL, 16);
    }
    // vertical legend
    const lx = padL + size + 8;
    const lg = ctx.createLinearGradient(0, padT, 0, padT + size);
    lg.addColorStop(0, "rgba(34,211,238,0.95)");
    lg.addColorStop(0.5, "rgba(120,140,200,0.12)");
    lg.addColorStop(1, "rgba(255,77,109,0.95)");
    roundRect(ctx, lx, padT, 5, size, 3);
    ctx.fillStyle = lg;
    ctx.fill();
    ctx.font = FONT_SM;
    ctx.fillStyle = PALETTE.faint;
    ctx.fillText("+1", lx + 9, padT + 9);
    ctx.fillText("0", lx + 9, padT + size / 2 + 3);
    ctx.fillText("-1", lx + 9, padT + size - 2);
  });

  if (canvas._hoverCleanup) canvas._hoverCleanup();
  const move = (e) => {
    const rect = canvas.getBoundingClientRect();
    const padL = 46;
    const padT = label ? 34 : 20;
    const size = Math.min(rect.width - padL - 16, rect.height - padT - 20);
    const cw = size / n;
    const x = e.clientX - rect.left - padL;
    const y = e.clientY - rect.top - padT;
    if (x < 0 || y < 0 || x > size || y > size) { entry.redraw(null); return hideTip(); }
    const c = Math.floor(x / cw);
    const r = Math.floor(y / cw);
    entry.redraw({ r, c });
    showTip(e.clientX, e.clientY, `<div class="tt-k">${labels[r]} · ${labels[c]}</div><div class="tt-v">${Number(matrix[r][c]).toFixed(3)}</div>`);
  };
  const leave = () => { entry.redraw(null); hideTip(); };
  canvas.addEventListener("mousemove", move);
  canvas.addEventListener("mouseleave", leave);
  canvas._hoverCleanup = () => {
    canvas.removeEventListener("mousemove", move);
    canvas.removeEventListener("mouseleave", leave);
    hideTip();
  };
  return entry;
}

/* ---------------- donut ---------------- */
export function drawDonut(canvas, items, opts = {}) {
  const { centerLabel = "", centerValue = "", ringWidth = 0.34, label = "" } = opts;
  if (!items || !items.length) return empty(canvas, "No allocation data");
  const total = items.reduce((s, d) => s + Math.max(0, Number(d.value) || 0), 0);

  mount(canvas, () => {
    const { ctx, w, h } = setup(canvas);
    const cx = w / 2;
    const cy = h / 2;
    const R = Math.min(w, h) / 2 - 12;
    const r = R * (1 - ringWidth);
    let a0 = -Math.PI / 2;

    items.forEach((d, i) => {
      const frac = total > 0 ? Math.max(0, Number(d.value) || 0) / total : 0;
      const a1 = a0 + frac * Math.PI * 2;
      const color = d.color || [PALETTE.indigo, PALETTE.cyan, PALETTE.violet, PALETTE.mint, PALETTE.amber, PALETTE.pink][i % 6];
      ctx.beginPath();
      ctx.arc(cx, cy, (R + r) / 2, a0 + 0.012, a1 - 0.012);
      ctx.lineWidth = R - r;
      ctx.strokeStyle = color;
      ctx.lineCap = "butt";
      ctx.shadowColor = rgba(color, 0.5);
      ctx.shadowBlur = 10;
      ctx.stroke();
      ctx.shadowBlur = 0;
      a0 = a1;
    });

    // inner glow disc
    const g = ctx.createRadialGradient(cx, cy, r * 0.2, cx, cy, r);
    g.addColorStop(0, "rgba(99,102,241,0.10)");
    g.addColorStop(1, "rgba(4,6,14,0)");
    ctx.beginPath();
    ctx.arc(cx, cy, r - 2, 0, Math.PI * 2);
    ctx.fillStyle = g;
    ctx.fill();

    ctx.textAlign = "center";
    ctx.font = '800 20px "Inter", system-ui, sans-serif';
    ctx.fillStyle = PALETTE.text;
    ctx.fillText(centerValue, cx, cy + 2);
    ctx.font = FONT_SM;
    ctx.fillStyle = PALETTE.faint;
    ctx.fillText(centerLabel.toUpperCase(), cx, cy + 18);
    ctx.textAlign = "left";

    if (label) {
      ctx.font = FONT;
      ctx.fillStyle = PALETTE.text;
      ctx.fillText(label, 10, 14);
    }
  });
}

/* ---------------- gauge ---------------- */
export function drawGauge(canvas, value, opts = {}) {
  const {
    min = 0, max = 1, label = "", unit = "", decimals = 0,
    color = PALETTE.cyan, color2 = PALETTE.indigo, sub = "",
  } = opts;
  const frac = Math.max(0, Math.min(1, (Number(value) - min) / (max - min || 1)));

  mount(canvas, () => {
    const { ctx, w, h } = setup(canvas);
    const cx = w / 2;
    const cy = h * 0.62;
    const R = Math.min(w / 2, h * 0.56) - 10;
    const start = Math.PI * 0.75;
    const end = Math.PI * 2.25;

    // track
    ctx.beginPath();
    ctx.arc(cx, cy, R, start, end);
    ctx.lineWidth = Math.max(7, R * 0.17);
    ctx.lineCap = "round";
    ctx.strokeStyle = "rgba(255,255,255,0.07)";
    ctx.stroke();

    // value arc
    const g = ctx.createLinearGradient(cx - R, cy + R, cx + R, cy - R);
    g.addColorStop(0, color2);
    g.addColorStop(1, color);
    ctx.beginPath();
    ctx.arc(cx, cy, R, start, start + (end - start) * Math.max(0.001, frac));
    ctx.strokeStyle = g;
    ctx.shadowColor = rgba(color, 0.55);
    ctx.shadowBlur = 14;
    ctx.stroke();
    ctx.shadowBlur = 0;

    // ticks
    for (let i = 0; i <= 10; i++) {
      const a = start + ((end - start) * i) / 10;
      const r1 = R - Math.max(7, R * 0.17);
      const r2 = r1 - (i % 5 === 0 ? 7 : 4);
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1);
      ctx.lineTo(cx + Math.cos(a) * r2, cy + Math.sin(a) * r2);
      ctx.strokeStyle = "rgba(182,194,226,0.22)";
      ctx.lineWidth = 1;
      ctx.stroke();
    }

    ctx.textAlign = "center";
    ctx.font = '800 24px "Inter", system-ui, sans-serif';
    ctx.fillStyle = PALETTE.text;
    const shown = Number(value);
    ctx.fillText(`${shown.toFixed(decimals)}${unit}`, cx, cy + 8);
    ctx.font = FONT_SM;
    ctx.fillStyle = PALETTE.faint;
    if (sub) ctx.fillText(sub, cx, cy + 24);
    if (label) ctx.fillText(label.toUpperCase(), cx, cy + (sub ? 38 : 26));
    ctx.textAlign = "left";
  });
}

/* ---------------- sparkline ---------------- */
export function drawSparkline(canvas, points, opts = {}) {
  const { color = PALETTE.cyan, area = true, height = 40 } = opts;
  const data = (points || []).map(Number).filter((v) => isFinite(v));
  if (data.length < 2) return;
  mount(canvas, () => {
    const { ctx, w, h } = setup(canvas);
    const min = Math.min(...data);
    const max = Math.max(...data);
    const span = max - min || 1;
    const pad = 3;
    const pts = data.map((v, i) => ({
      x: pad + (i / (data.length - 1)) * (w - pad * 2),
      y: pad + (1 - (v - min) / span) * (h - pad * 2),
    }));

    if (area) {
      smoothPath(ctx, pts);
      ctx.lineTo(pts[pts.length - 1].x, h);
      ctx.lineTo(pts[0].x, h);
      ctx.closePath();
      const g = ctx.createLinearGradient(0, 0, 0, h);
      g.addColorStop(0, rgba(color, 0.35));
      g.addColorStop(1, rgba(color, 0));
      ctx.fillStyle = g;
      ctx.fill();
    }
    smoothPath(ctx, pts);
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.8;
    ctx.lineJoin = "round";
    ctx.shadowColor = rgba(color, 0.5);
    ctx.shadowBlur = 8;
    ctx.stroke();
    ctx.shadowBlur = 0;

    const last = pts[pts.length - 1];
    ctx.beginPath();
    ctx.arc(last.x, last.y, 2.6, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.fill();
  });
}

/* ---------------- histogram ---------------- */
export function drawHistogram(canvas, values, opts = {}) {
  const { bins = 18, label = "", color = PALETTE.cyan, decimals = 2, unit = "%" } = opts;
  const data = (values || []).map(Number).filter((v) => isFinite(v));
  if (data.length < 4) return empty(canvas, "Not enough return observations yet");

  mount(canvas, () => {
    const { ctx, w, h } = setup(canvas);
    const padL = 12, padR = 12, padT = label ? 30 : 16, padB = 24;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;
    const min = Math.min(...data);
    const max = Math.max(...data);
    const span = max - min || 1;
    const counts = new Array(bins).fill(0);
    data.forEach((v) => {
      const idx = Math.min(bins - 1, Math.floor(((v - min) / span) * bins));
      counts[idx] += 1;
    });
    const maxCount = Math.max(...counts, 1);
    const bw = plotW / bins;
    const mean = data.reduce((a, b) => a + b, 0) / data.length;

    counts.forEach((c, i) => {
      const bh = (c / maxCount) * plotH;
      const x = padL + i * bw;
      const y = padT + plotH - bh;
      const t = i / (bins - 1);
      const col = t < 0.5 ? PALETTE.red : color;
      const g = ctx.createLinearGradient(0, y, 0, y + bh);
      g.addColorStop(0, rgba(col, 0.9));
      g.addColorStop(1, rgba(col, 0.22));
      roundRect(ctx, x + 1, y, Math.max(2, bw - 2.5), bh, 2.5);
      ctx.fillStyle = g;
      ctx.fill();
    });

    // zero line
    const zeroX = padL + ((0 - min) / span) * plotW;
    if (zeroX >= padL && zeroX <= padL + plotW) {
      ctx.save();
      ctx.setLineDash([3, 4]);
      ctx.strokeStyle = "rgba(255,255,255,0.28)";
      ctx.beginPath();
      ctx.moveTo(zeroX, padT);
      ctx.lineTo(zeroX, padT + plotH);
      ctx.stroke();
      ctx.restore();
    }

    ctx.font = FONT_SM;
    ctx.fillStyle = PALETTE.faint;
    ctx.fillText(`${(min * 100).toFixed(1)}${unit}`, padL, h - 6);
    ctx.textAlign = "right";
    ctx.fillText(`${(max * 100).toFixed(1)}${unit}`, padL + plotW, h - 6);
    ctx.textAlign = "center";
    ctx.fillText(`μ ${(mean * 100).toFixed(2)}${unit}`, padL + plotW / 2, h - 6);
    ctx.textAlign = "left";

    if (label) {
      ctx.font = FONT;
      ctx.fillStyle = PALETTE.text;
      ctx.fillText(label, padL, 15);
    }
  });
}

/* ---------------- radar ---------------- */
export function drawRadar(canvas, labels, values, opts = {}) {
  const { color = PALETTE.cyan, color2 = PALETTE.indigo, max = 1, label = "" } = opts;
  if (!labels?.length) return empty(canvas, "No risk profile");
  const n = labels.length;

  mount(canvas, () => {
    const { ctx, w, h } = setup(canvas);
    const cx = w / 2;
    const cy = h / 2 + 6;
    const R = Math.min(w, h) / 2 - (label ? 34 : 24);
    const angle = (i) => -Math.PI / 2 + (i / n) * Math.PI * 2;

    // rings
    for (let ring = 1; ring <= 4; ring++) {
      const rr = (R * ring) / 4;
      ctx.beginPath();
      for (let i = 0; i <= n; i++) {
        const a = angle(i % n);
        const x = cx + Math.cos(a) * rr;
        const y = cy + Math.sin(a) * rr;
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.strokeStyle = "rgba(140,160,220,0.12)";
      ctx.lineWidth = 1;
      ctx.stroke();
    }
    // spokes
    for (let i = 0; i < n; i++) {
      const a = angle(i);
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R);
      ctx.strokeStyle = "rgba(140,160,220,0.10)";
      ctx.stroke();
    }

    // polygon
    const pts = values.map((v, i) => {
      const frac = Math.max(0.02, Math.min(1, (Number(v) || 0) / max));
      const a = angle(i);
      return { x: cx + Math.cos(a) * R * frac, y: cy + Math.sin(a) * R * frac };
    });
    ctx.beginPath();
    pts.forEach((p, i) => (i === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
    ctx.closePath();
    const g = ctx.createLinearGradient(cx - R, cy - R, cx + R, cy + R);
    g.addColorStop(0, rgba(color2, 0.32));
    g.addColorStop(1, rgba(color, 0.32));
    ctx.fillStyle = g;
    ctx.fill();
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.shadowColor = rgba(color, 0.6);
    ctx.shadowBlur = 10;
    ctx.stroke();
    ctx.shadowBlur = 0;

    pts.forEach((p) => {
      ctx.beginPath();
      ctx.arc(p.x, p.y, 2.6, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
    });

    // labels
    ctx.font = FONT_SM;
    ctx.fillStyle = PALETTE.faint;
    labels.forEach((lb, i) => {
      const a = angle(i);
      const x = cx + Math.cos(a) * (R + 12);
      const y = cy + Math.sin(a) * (R + 12);
      ctx.textAlign = Math.abs(Math.cos(a)) < 0.3 ? "center" : Math.cos(a) > 0 ? "left" : "right";
      ctx.fillText(String(lb).slice(0, 14), x, y + 3);
    });
    ctx.textAlign = "left";
    if (label) {
      ctx.font = FONT;
      ctx.fillStyle = PALETTE.text;
      ctx.fillText(label, 10, 15);
    }
  });
}

/* ---------------- regime strip ---------------- */
export function drawRegimeStrip(canvas, regimes, opts = {}) {
  const { label = "" } = opts;
  if (!regimes || !regimes.length) return empty(canvas, "No regime history");

  mount(canvas, () => {
    const { ctx, w, h } = setup(canvas);
    const padT = label ? 24 : 10;
    const padX = 4;
    const rows = 2;
    const gap = 4;
    const cellW = (w - padX * 2 - gap * (regimes.length - 1)) / regimes.length;
    const barH = Math.min(20, (h - padT - 10) * 0.5);

    regimes.forEach((rg, i) => {
      const color = REGIME_COLORS[rg] || PALETTE.indigo;
      const x = padX + i * (cellW + gap);
      const g = ctx.createLinearGradient(0, padT, 0, padT + barH);
      g.addColorStop(0, rgba(color, 0.95));
      g.addColorStop(1, rgba(color, 0.35));
      roundRect(ctx, x, padT, Math.max(2, cellW), barH, 4);
      ctx.fillStyle = g;
      ctx.fill();
      if (cellW > 26) {
        ctx.font = FONT_SM;
        ctx.fillStyle = "rgba(4,6,14,0.85)";
        ctx.textAlign = "center";
        ctx.fillText(String(rg).slice(0, 6), x + cellW / 2, padT + barH * 0.68);
        ctx.textAlign = "left";
      }
    });

    if (label) {
      ctx.font = FONT;
      ctx.fillStyle = PALETTE.text;
      ctx.fillText(label, padX, 15);
    }
  });
}

/* ---------------- allocation bands ---------------- */
export function drawAllocationBands(canvas, items, opts = {}) {
  const { label = "" } = opts;
  if (!items || !items.length) return empty(canvas, "No policy bands");

  mount(canvas, () => {
    const { ctx, w, h } = setup(canvas);
    const padL = 12, padR = 12, padT = label ? 30 : 14, padB = 10;
    const rowH = Math.min(34, (h - padT - padB) / items.length);
    const trackW = w - padL - padR - 120;

    items.forEach((it, i) => {
      const y = padT + i * rowH;
      const cy = y + rowH / 2;
      const min = Math.max(0, Number(it.min ?? 0));
      const max = Math.max(min, Number(it.max ?? 1));
      const target = Math.max(min, Math.min(max, Number(it.target ?? (min + max) / 2)));
      const x0 = padL + 96;
      const scale = (v) => x0 + Math.max(0, Math.min(1, v)) * trackW;

      // label
      ctx.font = FONT;
      ctx.fillStyle = PALETTE.text;
      ctx.fillText(String(it.label).slice(0, 13), padL, cy + 4);

      // track
      roundRect(ctx, x0, cy - 4, trackW, 8, 4);
      ctx.fillStyle = "rgba(255,255,255,0.05)";
      ctx.fill();

      // band
      const bx = scale(min);
      const bw = Math.max(3, scale(max) - bx);
      const g = ctx.createLinearGradient(bx, 0, bx + bw, 0);
      g.addColorStop(0, rgba(PALETTE.indigo, 0.55));
      g.addColorStop(1, rgba(PALETTE.cyan, 0.55));
      roundRect(ctx, bx, cy - 4, bw, 8, 4);
      ctx.fillStyle = g;
      ctx.fill();

      // target marker
      ctx.beginPath();
      ctx.arc(scale(target), cy, 5, 0, Math.PI * 2);
      ctx.fillStyle = PALETTE.mint;
      ctx.shadowColor = PALETTE.mint;
      ctx.shadowBlur = 10;
      ctx.fill();
      ctx.shadowBlur = 0;
      ctx.beginPath();
      ctx.arc(scale(target), cy, 2, 0, Math.PI * 2);
      ctx.fillStyle = "#04060e";
      ctx.fill();

      // value
      ctx.font = FONT_SM;
      ctx.fillStyle = PALETTE.faint;
      ctx.textAlign = "right";
      ctx.fillText(`${(target * 100).toFixed(0)}%`, w - padR, cy + 4);
      ctx.textAlign = "left";
    });

    if (label) {
      ctx.font = FONT;
      ctx.fillStyle = PALETTE.text;
      ctx.fillText(label, padL, 15);
    }
  });
}

/* ---------------- waterfall (P&L attribution) ---------------- */
export function drawWaterfall(canvas, items, opts = {}) {
  const { label = "", decimals = 0, unit = "" } = opts;
  if (!items?.length) return empty(canvas, "No attribution data");

  mount(canvas, () => {
    const { ctx, w, h } = setup(canvas);
    const padL = 34, padR = 14, padT = label ? 30 : 16, padB = 34;
    const plotW = Math.max(10, w - padL - padR);
    const plotH = Math.max(10, h - padT - padB);
    const total = items.reduce((s, d) => s + Number(d.value || 0), 0);
    const maxAbs = Math.max(...items.map((d) => Math.abs(Number(d.value) || 0)), Math.abs(total), 0.0001);
    const midY = padT + plotH / 2;
    const scale = (plotH / 2) / maxAbs;
    const slot = plotW / (items.length + 1);
    const barW = Math.max(8, Math.min(46, slot - 12));

    ctx.strokeStyle = PALETTE.grid;
    ctx.beginPath();
    ctx.moveTo(padL, midY);
    ctx.lineTo(w - padR, midY);
    ctx.stroke();

    items.forEach((d, i) => {
      const v = Number(d.value) || 0;
      const bh = Math.max(2, Math.abs(v) * scale);
      const x = padL + i * slot + (slot - barW) / 2;
      const y = v >= 0 ? midY - bh : midY;
      const c = v >= 0 ? PALETTE.mint : PALETTE.red;
      const g = ctx.createLinearGradient(0, y, 0, y + bh);
      g.addColorStop(0, rgba(c, 0.95));
      g.addColorStop(1, rgba(c, 0.3));
      roundRect(ctx, x, y, barW, bh, 5);
      ctx.fillStyle = g;
      ctx.fill();
      ctx.font = FONT_SM;
      ctx.fillStyle = PALETTE.faint;
      ctx.textAlign = "center";
      ctx.fillText(String(d.label).slice(0, 10), x + barW / 2, h - 10);
      ctx.fillStyle = rgba(c, 1);
      ctx.fillText(`${v > 0 ? "+" : ""}${v.toFixed(decimals)}${unit}`, x + barW / 2, v >= 0 ? y - 4 : y + bh + 11);
    });

    // total bar
    const x = padL + items.length * slot + (slot - barW) / 2;
    const bh = Math.max(2, Math.abs(total) * scale);
    const y = total >= 0 ? midY - bh : midY;
    const c = total >= 0 ? PALETTE.cyan : PALETTE.red;
    const g = ctx.createLinearGradient(0, y, 0, y + bh);
    g.addColorStop(0, rgba(c, 0.95));
    g.addColorStop(1, rgba(c, 0.3));
    roundRect(ctx, x, y, barW, bh, 5);
    ctx.fillStyle = g;
    ctx.fill();
    ctx.font = FONT_BOLD;
    ctx.fillStyle = PALETTE.text;
    ctx.textAlign = "center";
    ctx.fillText("total", x + barW / 2, h - 10);
    ctx.fillStyle = c;
    ctx.fillText(`${total > 0 ? "+" : ""}${total.toFixed(decimals)}${unit}`, x + barW / 2, total >= 0 ? y - 4 : y + bh + 11);
    ctx.textAlign = "left";

    if (label) {
      ctx.font = FONT;
      ctx.fillStyle = PALETTE.text;
      ctx.fillText(label, padL, 16);
    }
  });
}

export { rgba as _rgba };
