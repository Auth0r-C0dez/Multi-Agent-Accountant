import { api } from "/js/api.js";
import {
  drawGauge,
  drawGroupedBars,
  drawHeatmap,
  drawLineChart,
} from "/js/charts.js";
import {
  confirmAction,
  emptyState,
  errorState,
  escapeHtml,
  fmtNum,
  fmtPct,
  hbarRow,
  icon,
  loading,
  mountCounters,
  statusBadge,
  toast,
} from "/js/ui.js";

const SERIES_COLOR = {
  system: "#22d3ee",
  equal_weight_1_over_n: "#2df5c5",
  static_60_40: "#a855f7",
  buy_and_hold: "#ffb020",
  risk_parity: "#f472b6",
};

export async function renderAnalytics(root) {
  loading(root, "Loading analytics, files and settings…");
  try {
    const [perf, base, corr, regime, filesRes, settingsRes] = await Promise.all([
      api.analyticsPerformance(),
      api.analyticsBaselines(),
      api.marketCorrelation(),
      api.marketRegime(),
      api.listFiles(),
      api.getSettings(),
    ]);

    const sys = perf.system_metrics || {};
    const baselines = base.baselines || {};
    const entries = Object.keys(baselines).length
      ? [["system", sys], ...Object.entries(baselines)]
      : Object.keys(sys).length ? [["system", sys]] : [];

    const simCfg = settingsRes.simulation || {};
    const riskCfg = settingsRes.risk_limits || {};
    const execCfg = settingsRes.execution || {};

    const series = entries.map(([name, m]) => ({
      name,
      color: SERIES_COLOR[name] || "#6366f1",
      values: [Number(m.sharpe || 0), Number(m.sortino || 0), Number(m.calmar || 0)],
    }));

    root.innerHTML = `
      <div class="grid grid-4 stagger">
        <div class="card kpi accent-cyan">
          <div class="kpi-head"><span class="kpi-label">Sharpe ratio</span><span class="kpi-ico">${icon("gauge")}</span></div>
          <canvas class="chart mini" id="ana-sharpe" style="height:112px"></canvas>
        </div>
        <div class="card kpi accent-mint">
          <div class="kpi-head"><span class="kpi-label">Sortino ratio</span><span class="kpi-ico">${icon("trend")}</span></div>
          <canvas class="chart mini" id="ana-sortino" style="height:112px"></canvas>
        </div>
        <div class="card kpi accent-violet">
          <div class="kpi-head"><span class="kpi-label">Calmar ratio</span><span class="kpi-ico">${icon("activity")}</span></div>
          <canvas class="chart mini" id="ana-calmar" style="height:112px"></canvas>
        </div>
        <div class="card kpi accent-red">
          <div class="kpi-head"><span class="kpi-label">Max drawdown</span><span class="kpi-ico">${icon("alert")}</span></div>
          <canvas class="chart mini" id="ana-dd-gauge" style="height:112px"></canvas>
        </div>
      </div>

      <div class="card rev">
        <div class="card-head">
          <div>
            <h3>Strategy vs baselines</h3>
            <div class="card-title-sub">Sharpe · Sortino · Calmar across benchmark strategies</div>
          </div>
          <div class="row">
            <span class="badge ${regime.regime === "bull" ? "ok" : regime.regime === "bear" ? "bad" : "warn"}"><span class="dot"></span>${escapeHtml(regime.regime || "—")} regime</span>
            <a class="btn secondary sm" href="${api.analyticsExportUrl("json")}" download="analytics.json">JSON</a>
            <a class="btn secondary sm" href="${api.analyticsExportUrl("csv")}" download="analytics.csv">CSV</a>
          </div>
        </div>
        ${entries.length === 0
          ? emptyState("Run a simulation to populate strategy and baseline metrics.")
          : `<canvas class="chart tall" id="ana-compare"></canvas>
            <div class="row" style="gap:14px;margin-top:10px">
              ${series.map((s) => `<span class="chip"><span class="swatch" style="background:${s.color}"></span>${escapeHtml(s.name)}</span>`).join("")}
            </div>
            <details style="margin-top:10px">
              <summary>Show full metric table</summary>
              <div class="table-wrap" style="margin-top:8px">
                <table>
                  <thead><tr><th>Strategy</th><th>Sharpe</th><th>Sortino</th><th>Calmar</th><th>Max DD</th><th>Ann. return</th><th>PSR</th></tr></thead>
                  <tbody>
                    ${entries.map(([name, m]) => `
                      <tr>
                        <td><strong>${escapeHtml(name)}</strong></td>
                        <td class="num">${fmtNum(m.sharpe, 3)}</td>
                        <td class="num">${fmtNum(m.sortino, 3)}</td>
                        <td class="num">${fmtNum(m.calmar, 3)}</td>
                        <td class="num neg">${fmtPct(m.max_drawdown)}</td>
                        <td class="num">${fmtPct(m.annualized_return)}</td>
                        <td class="num">${fmtNum(m.probabilistic_sharpe_ratio, 3)}</td>
                      </tr>`).join("")}
                  </tbody>
                </table>
              </div>
            </details>`}
      </div>

      <div class="grid grid-2">
        <div class="card rev">
          <div class="card-head">
            <div><h3>Drawdown curve</h3><div class="card-title-sub">Peak-to-trough over the run</div></div>
            <span class="badge bad"><span class="dot"></span>${fmtPct(sys.max_drawdown)}</span>
          </div>
          <canvas class="chart" id="ana-dd"></canvas>
        </div>
        <div class="card rev">
          <div class="card-head">
            <div><h3>Asset correlation</h3><div class="card-title-sub">Pairwise correlation heatmap</div></div>
            <span class="kpi-sub">${(corr.asset_ids || []).length} assets</span>
          </div>
          <canvas class="chart" id="ana-corr"></canvas>
        </div>
      </div>

      <div class="grid grid-4" style="margin-bottom:16px">
        <div class="card kpi accent-cyan">
          <div class="kpi-head"><span class="kpi-label">Volatility</span><span class="kpi-ico">${icon("activity")}</span></div>
          <div class="kpi-value">${fmtPct(sys.volatility)}</div>
          <div class="progress" style="margin-top:2px"><i style="width:${Math.min(100, Number(sys.volatility || 0) / 0.3 * 100).toFixed(1)}%"></i></div>
        </div>
        <div class="card kpi accent-violet">
          <div class="kpi-head"><span class="kpi-label">Turnover</span><span class="kpi-ico">${icon("layers")}</span></div>
          <div class="kpi-value">${fmtNum(sys.turnover, 2)}<span class="unit">x</span></div>
          <div class="kpi-sub">cost drag ${fmtPct(sys.cost_drag)}</div>
        </div>
        <div class="card kpi accent-mint">
          <div class="kpi-head"><span class="kpi-label">Band adherence</span><span class="kpi-ico">${icon("check")}</span></div>
          <div class="kpi-value">${fmtPct(sys.policy_band_adherence)}</div>
          <div class="progress mint" style="margin-top:2px"><i style="width:${Math.min(100, Number(sys.policy_band_adherence || 0) * 100).toFixed(1)}%"></i></div>
        </div>
        <div class="card kpi accent-amber">
          <div class="kpi-head"><span class="kpi-label">Probabilistic Sharpe</span><span class="kpi-ico">${icon("gauge")}</span></div>
          <div class="kpi-value">${fmtNum(sys.probabilistic_sharpe_ratio, 3)}</div>
          <div class="kpi-sub">95% CI ${fmtNum(sys.sharpe_ci_95?.[0], 2)} … ${fmtNum(sys.sharpe_ci_95?.[1], 2)}</div>
        </div>
      </div>

      <div class="grid grid-2">
        <div class="card rev">
          <div class="card-head"><div><h3>File manager</h3><div class="card-title-sub">Versioned, hashed artefacts</div></div></div>
          <div class="row" style="margin-bottom:10px">
            <select id="fm-cat" style="width:130px">
              <option value="configs">configs</option>
              <option value="documents">documents</option>
              <option value="client_data">client_data</option>
              <option value="market_data">market_data</option>
              <option value="exports">exports</option>
            </select>
            <input id="fm-name" placeholder="filename.yaml" value="notes.txt" style="flex:1;min-width:120px">
            <input id="fm-file-picker" type="file" style="max-width:170px">
            <button class="btn sm" id="fm-upload-btn">Upload</button>
          </div>
          <textarea id="fm-content" rows="3" placeholder="File text content…">sample_param: 1</textarea>
          <div id="fm-list" style="margin-top:12px">
            ${(filesRes.files || []).length === 0 ? emptyState("No managed files uploaded yet.") : `
            <div class="table-wrap" style="max-height:220px">
              <table><thead><tr><th>File</th><th>Category</th><th>Ver</th><th></th></tr></thead><tbody>
                ${filesRes.files.map((f) => `
                  <tr>
                    <td><strong>${escapeHtml(f.filename)}</strong></td>
                    <td><span class="badge info">${escapeHtml(f.category)}</span></td>
                    <td class="num">v${f.version}</td>
                    <td class="row" style="gap:5px;flex-wrap:nowrap">
                      <button class="btn ghost sm fm-prev" data-id="${escapeHtml(f.id)}">Open</button>
                      <a class="btn ghost sm" href="${api.downloadFileUrl(f.id)}">Get</a>
                      <button class="btn danger sm fm-del" data-id="${escapeHtml(f.id)}">Del</button>
                    </td>
                  </tr>`).join("")}
              </tbody></table>
            </div>`}
          </div>
          <div id="fm-editor-box" style="display:none;margin-top:12px;border-top:1px solid var(--line);padding-top:12px">
            <div class="row" style="justify-content:space-between;margin-bottom:8px">
              <strong id="fm-edit-title">File preview &amp; edit</strong>
              <div class="row">
                <button class="btn sm" id="fm-save-edit">Save edit</button>
                <button class="btn ghost sm" id="fm-restore-prev">Restore v1</button>
              </div>
            </div>
            <textarea id="fm-edit-content" rows="5"></textarea>
          </div>
        </div>

        <div class="card rev">
          <div class="card-head"><div><h3>System settings</h3><div class="card-title-sub">Validated &amp; clamped server-side</div></div></div>
          <div class="form-grid">
            <label class="field">Default seed<input id="set-seed" type="number" value="${Number(simCfg.seed ?? 7)}"></label>
            <label class="field">Default clients<input id="set-clients" type="number" value="${Number(simCfg.clients ?? 1)}"></label>
            <label class="field">Trading days<input id="set-days" type="number" value="${Number(simCfg.trading_days ?? 20)}"></label>
            <label class="field">Max single position ($)<input id="set-pos" type="number" value="${Number(riskCfg.max_single_position ?? 5000)}"></label>
            <label class="field">Settlement T+N<input id="set-tplus" type="number" value="${Number(execCfg.settlement_days ?? 1)}"></label>
            <label class="field">Fee ($)<input id="set-fee" type="number" step="0.01" value="${Number(execCfg.fee ?? 0)}"></label>
          </div>
          <div class="row" style="margin-top:14px;justify-content:space-between">
            <label class="row" style="font-size:12px;color:var(--text-2)">
              <input id="set-req-app" type="checkbox" ${execCfg.require_approval !== false ? "checked" : ""}>
              Require compliance approval
            </label>
            <button class="btn" id="settings-save-btn">${icon("check", 14)} Validate &amp; save</button>
          </div>
          <div class="state-box" style="margin-top:14px;text-align:left">
            <div class="kpi-label">Protected safety floors</div>
            <div class="kpi-sub" style="margin-top:6px">Protected limits cannot be disabled — the server enforces fail-closed validation on every write.</div>
          </div>
        </div>
      </div>
    `;

    mountCounters(root);

    drawGauge(document.getElementById("ana-sharpe"), Number(sys.sharpe || 0), {
      min: 0, max: 3, decimals: 2, color: "#22d3ee", color2: "#6366f1", label: "sharpe",
    });
    drawGauge(document.getElementById("ana-sortino"), Number(sys.sortino || 0), {
      min: 0, max: 5, decimals: 2, color: "#2df5c5", color2: "#22d3ee", label: "sortino",
    });
    drawGauge(document.getElementById("ana-calmar"), Number(sys.calmar || 0), {
      min: 0, max: 15, decimals: 2, color: "#a855f7", color2: "#6366f1", label: "calmar",
    });
    drawGauge(document.getElementById("ana-dd-gauge"), Number(sys.max_drawdown || 0) * 100, {
      min: 0, max: 20, unit: "%", decimals: 2, color: "#ff4d6d", color2: "#a855f7", label: "drawdown",
    });

    if (entries.length) {
      drawGroupedBars(document.getElementById("ana-compare"), ["Sharpe", "Sortino", "Calmar"], series, { decimals: 2 });
    }

    drawLineChart(
      document.getElementById("ana-dd"),
      (perf.drawdown_series || []).map((d) => d.drawdown * 100),
      {
        color: "#ff4d6d", color2: "#a855f7", area: true, decimals: 2, baseline: 0,
        xFormat: (i) => `d${i + 1}`, yFormat: (v) => `${v.toFixed(2)}%`,
        tooltipFormat: (v, i) => `day ${i + 1} · -${Math.abs(Number(v)).toFixed(2)}%`,
      }
    );

    drawHeatmap(document.getElementById("ana-corr"), corr.asset_ids || [], corr.matrix || [], { label: "" });

    document.getElementById("fm-file-picker").addEventListener("change", async (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      document.getElementById("fm-name").value = f.name;
      document.getElementById("fm-content").value = await f.text();
    });

    document.getElementById("fm-upload-btn").addEventListener("click", async () => {
      try {
        await api.uploadFile(
          document.getElementById("fm-cat").value,
          document.getElementById("fm-name").value.trim(),
          document.getElementById("fm-content").value
        );
        toast("File uploaded", "ok");
        renderAnalytics(root);
      } catch (err) {
        toast(err.message, "bad");
      }
    });

    let activeFileId = null;
    root.querySelectorAll(".fm-prev").forEach((btn) => {
      btn.addEventListener("click", async () => {
        activeFileId = btn.dataset.id;
        const [res, vers] = await Promise.all([api.previewFile(activeFileId), api.listFileVersions(activeFileId)]);
        document.getElementById("fm-editor-box").style.display = "block";
        document.getElementById("fm-edit-title").textContent = `${res.filename || "File"} (${(vers.versions || []).length} versions)`;
        document.getElementById("fm-edit-content").value = res.content || "";
      });
    });

    document.getElementById("fm-save-edit").addEventListener("click", async () => {
      if (!activeFileId) return;
      try {
        await api.editFile(activeFileId, document.getElementById("fm-edit-content").value);
        toast("File updated (new version saved)", "ok");
        renderAnalytics(root);
      } catch (err) { toast(err.message, "bad"); }
    });

    document.getElementById("fm-restore-prev").addEventListener("click", async () => {
      if (!activeFileId) return;
      try {
        await api.restoreFileVersion(activeFileId, 1);
        toast("Restored file to v1", "ok");
        renderAnalytics(root);
      } catch (err) { toast(err.message, "bad"); }
    });

    root.querySelectorAll(".fm-del").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!(await confirmAction("Delete File", "Delete this managed file?"))) return;
        await api.deleteFile(btn.dataset.id);
        toast("File deleted", "warn");
        renderAnalytics(root);
      });
    });

    document.getElementById("settings-save-btn").addEventListener("click", async () => {
      try {
        await api.updateSettings({
          simulation: {
            seed: Number(document.getElementById("set-seed").value),
            clients: Number(document.getElementById("set-clients").value),
            trading_days: Number(document.getElementById("set-days").value),
          },
          risk_limits: {
            max_single_position: Number(document.getElementById("set-pos").value),
          },
          execution: {
            settlement_days: Number(document.getElementById("set-tplus").value),
            fee: Number(document.getElementById("set-fee").value),
            require_approval: document.getElementById("set-req-app").checked,
          },
        });
        toast("Settings validated cleanly", "ok");
      } catch (err) {
        toast(err.message, "bad");
      }
    });
  } catch (err) {
    root.innerHTML = errorState(err);
  }
}
