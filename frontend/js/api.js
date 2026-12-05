async function request(path, options = {}) {
  const res = await fetch(path, options);
  const contentType = res.headers.get("content-type") || "";
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    if (contentType.includes("application/json")) {
      const errJson = await res.json().catch(() => ({}));
      detail = errJson.detail || JSON.stringify(errJson) || detail;
    } else {
      detail = (await res.text().catch(() => detail)) || detail;
    }
    throw new Error(detail);
  }
  if (contentType.includes("application/json")) return res.json();
  return res.text();
}

export const api = {
  health: () => request("/api/health"),
  dashboardSummary: () => request("/api/dashboard/summary"),
  dashboardActivity: () => request("/api/dashboard/activity"),

  listClients: (q = "") => request(`/api/clients${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  getClient: (id) => request(`/api/clients/${encodeURIComponent(id)}`),
  getClientPolicy: (id) => request(`/api/clients/${encodeURIComponent(id)}/policy`),
  getClientRisk: (id) => request(`/api/clients/${encodeURIComponent(id)}/risk`),

  listPortfolios: () => request("/api/portfolios"),
  getPortfolio: (id) => request(`/api/portfolios/${encodeURIComponent(id)}`),
  getPortfolioHoldings: (id) => request(`/api/portfolios/${encodeURIComponent(id)}/holdings`),
  getPortfolioTransactions: (id) => request(`/api/portfolios/${encodeURIComponent(id)}/transactions`),

  listAgents: () => request("/api/agents"),
  listAgentExecutions: (name) => request(`/api/agents/${encodeURIComponent(name)}/executions`),
  getInstructions: (name) => request(`/api/agents/${encodeURIComponent(name)}/instructions`),
  saveInstructions: (name, content, actor = "ui-operator") =>
    request(`/api/agents/${encodeURIComponent(name)}/instructions`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content, actor }),
    }),
  listInstructionVersions: (name) => request(`/api/agents/${encodeURIComponent(name)}/instructions/versions`),
  diffInstructions: (name, fromVer, toVer) =>
    request(`/api/agents/${encodeURIComponent(name)}/instructions/diff?from_version=${fromVer}&to_version=${toVer}`),
  restoreInstructions: (name, version, actor = "ui-operator") =>
    request(`/api/agents/${encodeURIComponent(name)}/instructions/restore`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version, actor }),
    }),

  simulationStatus: (simId = "") => request(`/api/simulation/status${simId ? `?simulation_id=${encodeURIComponent(simId)}` : ""}`),
  simulationStart: (payload) =>
    request("/api/simulation/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  simulationPause: (simId = "") =>
    request("/api/simulation/pause", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ simulation_id: simId || null }),
    }),
  simulationResume: (simId = "") =>
    request("/api/simulation/resume", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ simulation_id: simId || null }),
    }),
  simulationStop: (simId = "") =>
    request("/api/simulation/stop", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ simulation_id: simId || null }),
    }),
  simulationReset: (simId = "") =>
    request("/api/simulation/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ simulation_id: simId || null }),
    }),
  simulationEvents: (simId = "") => request(`/api/simulation/events${simId ? `?simulation_id=${encodeURIComponent(simId)}` : ""}`),
  openSimulationStream: (simId = "") =>
    new EventSource(`/api/simulation/stream${simId ? `?simulation_id=${encodeURIComponent(simId)}` : ""}`),

  marketSnapshot: () => request("/api/market/snapshot"),
  marketRegime: () => request("/api/market/regime"),
  marketCorrelation: () => request("/api/market/correlation"),
  marketQuarantined: () => request("/api/market/quarantined"),

  listOrders: (clientId = "", status = "") => {
    const params = new URLSearchParams();
    if (clientId) params.set("client_id", clientId);
    if (status) params.set("status", status);
    const qs = params.toString();
    return request(`/api/trades/orders${qs ? `?${qs}` : ""}`);
  },
  listExecutions: (clientId = "") => request(`/api/trades/executions${clientId ? `?client_id=${encodeURIComponent(clientId)}` : ""}`),
  listSettlements: (clientId = "") => request(`/api/trades/settlements${clientId ? `?client_id=${encodeURIComponent(clientId)}` : ""}`),

  listDecisions: (clientId = "", status = "") => {
    const params = new URLSearchParams();
    if (clientId) params.set("client_id", clientId);
    if (status) params.set("status", status);
    const qs = params.toString();
    return request(`/api/compliance/decisions${qs ? `?${qs}` : ""}`);
  },
  getDecision: (id) => request(`/api/compliance/decisions/${encodeURIComponent(id)}`),
  replayDecision: (id) => request(`/api/compliance/decisions/${encodeURIComponent(id)}/replay`, { method: "POST" }),
  listRulesets: () => request("/api/compliance/rulesets"),
  listBreaches: () => request("/api/compliance/breaches"),
  clearCircuitBreaker: (clientId, operatorId, reason) =>
    request("/api/compliance/circuit-breaker/clear", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ client_id: clientId, operator_id: operatorId, is_human: true, reason }),
    }),

  analyticsPerformance: () => request("/api/analytics/performance"),
  analyticsBaselines: () => request("/api/analytics/baselines"),
  analyticsExportUrl: (fmt) => `/api/analytics/export?format=${encodeURIComponent(fmt)}`,

  listFiles: (category = "") => request(`/api/files${category ? `?category=${encodeURIComponent(category)}` : ""}`),
  uploadFile: (category, filename, content) =>
    request("/api/files/upload", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ category, filename, content }),
    }),
  previewFile: (id) => request(`/api/files/${encodeURIComponent(id)}/preview`),
  editFile: (id, content) =>
    request(`/api/files/${encodeURIComponent(id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
    }),
  replaceFile: (id, category, filename, content) =>
    request(`/api/files/${encodeURIComponent(id)}/replace`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ category, filename, content }),
    }),
  downloadFileUrl: (id) => `/api/files/${encodeURIComponent(id)}/download`,
  deleteFile: (id) => request(`/api/files/${encodeURIComponent(id)}`, { method: "DELETE" }),
  listFileVersions: (id) => request(`/api/files/${encodeURIComponent(id)}/versions`),
  restoreFileVersion: (id, version) =>
    request(`/api/files/${encodeURIComponent(id)}/restore`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version }),
    }),

  getSettings: () => request("/api/settings"),
  updateSettings: (payload) =>
    request("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
};
