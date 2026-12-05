import { api } from "/js/api.js";
import { currentPage, navigate } from "/js/navigation.js";

async function checkHealth() {
  const pill = document.getElementById("health-pill");
  try {
    const res = await api.health();
    pill.innerHTML = `<span class="badge ok"><span class="dot"></span>API ${res.status || "online"}</span>`;
  } catch (err) {
    pill.innerHTML = `<span class="badge bad"><span class="dot"></span>Offline</span>`;
  }
}

function startClock() {
  const el = document.getElementById("clock");
  if (!el) return;
  const tick = () => {
    const now = new Date();
    el.textContent = now.toLocaleTimeString("en-US", { hour12: false });
  };
  tick();
  setInterval(tick, 1000);
}

document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    // Re-trigger the 3D icon burst on every click, even if already active.
    btn.classList.remove("burst");
    void btn.offsetWidth;
    btn.classList.add("burst");
    setTimeout(() => btn.classList.remove("burst"), 650);
    navigate(btn.dataset.page);
  });
});

document.getElementById("refresh-btn").addEventListener("click", () => {
  checkHealth();
  navigate(currentPage());
});

startClock();
checkHealth();
navigate("dashboard");
