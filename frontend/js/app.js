import { api } from "/js/api.js";
import { currentPage, navigate } from "/js/navigation.js";

async function checkHealth() {
  const pill = document.getElementById("health-pill");
  try {
    const res = await api.health();
    pill.innerHTML = `<span class="badge ok">API ${res.status}</span>`;
  } catch (err) {
    pill.innerHTML = `<span class="badge bad">Offline (${err.message})</span>`;
  }
}

document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => navigate(btn.dataset.page));
});

document.getElementById("refresh-btn").addEventListener("click", () => {
  checkHealth();
  navigate(currentPage());
});

checkHealth();
navigate("dashboard");
