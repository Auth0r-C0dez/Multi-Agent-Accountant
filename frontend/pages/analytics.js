import { api } from "/js/api.js";
import { drawHeatmap, drawLineChart } from "/js/charts.js";
import { confirmAction, emptyState, errorState, escapeHtml, loading, toast } from "/js/ui.js";

export async function renderAnalytics(root) {
  loading(root, "Loading analytics, files, and settings…");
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
    const stratEntries = Object.keys(sys).length ? [["system", sys], ...Object.entries(baselines)] : Object.entries(baselines);
    const simCfg = settingsRes.simulation || {};
    const riskCfg = settingsRes.risk_limits || {};
    const execCfg = settingsRes.execution || {};

    root.innerHTML = `
      <div class="card">
        <div class="row" style="justify-content:space-between">
          <h3>Performance vs Baselines (Market Regime: <span class="primary">${escapeHtml(regime.regime)}</span>)</h3>
          <div class="row">
            <a class="btn secondary sm" href="${api.analyticsExportUrl("json")}" download="analytics.json">Export JSON</a>
            <a class="btn secondary sm" href="${api.analyticsExportUrl("csv")}" download="analytics.csv">Export CSV</a>
          </div>
        </div>
        ${stratEntries.length === 0 ? emptyState("Run a simulation to populate strategy vs baseline metrics.") : `
        <table>
          <thead><tr><th>Strategy</th><th>Sharpe</th><th>Sortino</th><th>Calmar</th><th>Max DD</th><th>Ann Return</th><th>PSR</th></tr></thead>
          <tbody>
            ${stratEntries.map(([name, m]) => `
              <tr>
                <td><strong>${escapeHtml(name)}</strong></td>
                <td>${Number(m.sharpe || 0).toFixed(3)}</td>
                <td>${Number(m.sortino || 0).toFixed(3)}</td>
                <td>${Number(m.calmar || 0).toFixed(3)}</td>
                <td class="neg">${(Number(m.max_drawdown || 0) * 100).toFixed(2)}%</td>
                <td>${(Number(m.annualized_return || 0) * 100).toFixed(2)}%</td>
                <td>${Number(m.probabilistic_sharpe_ratio || 0).toFixed(3)}</td>
              </tr>`).join("")}
          </tbody>
        </table>`}
      </div>

      <div class="grid grid-2">
        <div class="card"><h3>Drawdown Curve</h3><canvas id="ana-dd" class="chart"></canvas></div>
        <div class="card"><h3>Asset Correlation Heatmap</h3><canvas id="ana-corr" class="chart"></canvas></div>
      </div>

      <div class="grid grid-2">
        <div class="card">
          <h3>File Manager</h3>
          <div class="row" style="margin-bottom:8px">
            <select id="fm-cat">
              <option value="configs">configs</option>
              <option value="documents">documents</option>
              <option value="client_data">client_data</option>
              <option value="market_data">market_data</option>
              <option value="exports">exports</option>
            </select>
            <input id="fm-name" placeholder="filename.yaml" value="notes.txt" style="flex:1">
            <input id="fm-file-picker" type="file" style="max-width:185px">
            <button class="btn" id="fm-upload-btn">Upload</button>
          </div>
          <textarea id="fm-content" rows="3" placeholder="File text content…">sample_param: 1</textarea>
          <div id="fm-list" style="margin-top:10px">
            ${(filesRes.files || []).length === 0 ? emptyState("No managed files uploaded yet.") : `
            <table><thead><tr><th>File</th><th>Cat</th><th>Ver</th><th>Actions</th></tr></thead><tbody>
              ${filesRes.files.map((f) => `
                <tr>
                  <td><strong>${escapeHtml(f.filename)}</strong></td>
                  <td><span class="badge info">${escapeHtml(f.category)}</span></td>
                  <td>v${f.version}</td>
                  <td class="row">
                    <button class="btn secondary sm fm-prev" data-id="${escapeHtml(f.id)}">Open</button>
                    <a class="btn secondary sm" href="${api.downloadFileUrl(f.id)}">Download</a>
                    <button class="btn danger sm fm-del" data-id="${escapeHtml(f.id)}">Delete</button>
                  </td>
                </tr>`).join("")}
            </tbody></table>`}
          </div>
          <div id="fm-editor-box" style="display:none;margin-top:10px;border-top:1px solid var(--border);padding-top:10px">
            <div class="row" style="justify-content:space-between;margin-bottom:6px">
              <strong id="fm-edit-title">File Preview & Edit</strong>
              <div class="row">
                <button class="btn sm" id="fm-save-edit">Save Edit</button>
                <button class="btn secondary sm" id="fm-restore-prev">Restore v1</button>
              </div>
            </div>
            <textarea id="fm-edit-content" rows="4"></textarea>
          </div>
        </div>

        <div class="card">
          <h3>System Settings</h3>
          <div class="form-grid">
            <label class="field">Default Seed<input id="set-seed" type="number" value="${Number(simCfg.seed ?? 7)}"></label>
            <label class="field">Default Clients<input id="set-clients" type="number" value="${Number(simCfg.clients ?? 1)}"></label>
            <label class="field">Trading Days<input id="set-days" type="number" value="${Number(simCfg.trading_days ?? 20)}"></label>
            <label class="field">Max Single Position ($)<input id="set-pos" type="number" value="${Number(riskCfg.max_single_position ?? 5000)}"></label>
            <label class="field">Settlement Days (T+N)<input id="set-tplus" type="number" value="${Number(execCfg.settlement_days ?? 1)}"></label>
            <label class="field">Fee ($)<input id="set-fee" type="number" step="0.01" value="${Number(execCfg.fee ?? 0)}"></label>
          </div>
          <div class="row" style="margin-top:12px;justify-content:space-between">
            <label class="row" style="font-size:12px">
              <input id="set-req-app" type="checkbox" ${execCfg.require_approval !== false ? "checked" : ""}>
              Require Compliance Approval (Protected)
            </label>
            <button class="btn" id="settings-save-btn">Validate & Save Settings</button>
          </div>
          <div class="kpi-sub" style="margin-top:8px">Protected safety floors cannot be disabled (server enforces fail-closed validation).</div>
        </div>
      </div>
    `;

    drawLineChart(
      document.getElementById("ana-dd"),
      (perf.drawdown_series || []).map((d) => d.drawdown * 100),
      { label: "Drawdown %", color: "#f26c7c", area: true }
    );
    drawHeatmap(document.getElementById("ana-corr"), corr.asset_ids || [], corr.matrix || []);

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
