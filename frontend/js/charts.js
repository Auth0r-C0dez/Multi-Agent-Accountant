function prepCanvas(canvas) {
  const w = canvas.clientWidth || 480;
  const h = canvas.clientHeight || 220;
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = "#081120";
  ctx.fillRect(0, 0, w, h);
  return { ctx, w, h };
}

export function drawLineChart(canvas, points, { label = "", color = "#4285f4", area = false } = {}) {
  const { ctx, w, h } = prepCanvas(canvas);
  if (!points || points.length < 2) {
    ctx.fillStyle = "#93a7c7";
    ctx.fillText("Run a simulation to populate series", 16, h / 2);
    return;
  }
  const pad = 28;
  const minY = Math.min(...points);
  const maxY = Math.max(...points);
  const span = Math.max(maxY - minY, 1e-6);
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  ctx.beginPath();
  points.forEach((v, i) => {
    const x = pad + (i / (points.length - 1)) * (w - pad * 2);
    const y = h - pad - ((v - minY) / span) * (h - pad * 2);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
  if (area) {
    ctx.lineTo(w - pad, h - pad);
    ctx.lineTo(pad, h - pad);
    ctx.closePath();
    ctx.fillStyle = "rgba(239, 102, 116, 0.18)";
    ctx.fill();
  }
  ctx.fillStyle = "#93a7c7";
  ctx.font = "11px system-ui";
  ctx.fillText(`${label} (${minY.toFixed(3)} .. ${maxY.toFixed(3)})`, pad, 16);
}

export function drawBarComparison(canvas, items) {
  const { ctx, w, h } = prepCanvas(canvas);
  if (!items || !items.length) {
    ctx.fillStyle = "#93a7c7";
    ctx.fillText("No comparison data", 16, h / 2);
    return;
  }
  const pad = 34;
  const maxAbs = Math.max(...items.map((d) => Math.abs(d.value)), 0.01);
  const barW = Math.max(18, (w - pad * 2) / items.length - 12);
  const midY = h / 2;
  ctx.strokeStyle = "#24385c";
  ctx.beginPath();
  ctx.moveTo(pad, midY);
  ctx.lineTo(w - pad, midY);
  ctx.stroke();
  items.forEach((d, idx) => {
    const x = pad + idx * ((w - pad * 2) / items.length) + 6;
    const barH = (Math.abs(d.value) / maxAbs) * (h / 2 - 28);
    const y = d.value >= 0 ? midY - barH : midY;
    ctx.fillStyle = d.value >= 0 ? (d.color || "#45c486") : "#ef6674";
    ctx.fillRect(x, y, barW, Math.max(2, barH));
    ctx.fillStyle = "#e8eef8";
    ctx.font = "10px system-ui";
    ctx.fillText(d.label.slice(0, 10), x, h - 8);
    ctx.fillText(d.value.toFixed(2), x, d.value >= 0 ? y - 4 : y + barH + 10);
  });
}

export function drawHeatmap(canvas, labels, matrix) {
  const { ctx, w, h } = prepCanvas(canvas);
  if (!matrix || !matrix.length) {
    ctx.fillStyle = "#93a7c7";
    ctx.fillText("No matrix data", 16, h / 2);
    return;
  }
  const n = matrix.length;
  const pad = 42;
  const cw = (w - pad * 1.3) / n;
  const ch = (h - pad * 1.2) / n;
  for (let r = 0; r < n; r++) {
    for (let c = 0; c < n; c++) {
      const val = Number(matrix[r][c] || 0);
      const intensity = Math.min(1, Math.abs(val));
      ctx.fillStyle = val >= 0
        ? `rgba(66, 133, 244, ${0.15 + 0.8 * intensity})`
        : `rgba(239, 102, 116, ${0.15 + 0.8 * intensity})`;
      ctx.fillRect(pad + c * cw, 20 + r * ch, Math.max(2, cw - 2), Math.max(2, ch - 2));
    }
    ctx.fillStyle = "#93a7c7";
    ctx.font = "10px system-ui";
    ctx.fillText((labels[r] || "").slice(0, 6), 4, 30 + r * ch);
  }
}
