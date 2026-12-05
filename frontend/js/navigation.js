import { renderDashboard } from "/pages/dashboard.js";
import { renderClients } from "/pages/clients.js";
import { renderSimulation } from "/pages/simulation.js";
import { renderTrades } from "/pages/trades.js";
import { renderAgents } from "/pages/agents.js";
import { renderAnalytics } from "/pages/analytics.js";

const PAGES = {
  dashboard: { title: "Overview", render: renderDashboard },
  clients: { title: "Clients & Portfolios", render: renderClients },
  simulation: { title: "Simulation", render: renderSimulation },
  trades: { title: "Trades & Compliance", render: renderTrades },
  agents: { title: "Agents & Rules", render: renderAgents },
  analytics: { title: "Analytics & Settings", render: renderAnalytics },
};

let activePage = "dashboard";

export async function navigate(pageKey) {
  const page = PAGES[pageKey] || PAGES.dashboard;
  activePage = pageKey in PAGES ? pageKey : "dashboard";
  document.getElementById("page-title").textContent = page.title;
  const crumb = document.getElementById("crumb-page");
  if (crumb) crumb.textContent = page.title;
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.page === activePage);
  });
  const root = document.getElementById("view-root");
  window.scrollTo({ top: 0, behavior: "smooth" });
  await page.render(root);
}

export function currentPage() {
  return activePage;
}
