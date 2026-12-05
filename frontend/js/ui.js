export function toast(message, kind = "info") {
  const stack = document.getElementById("toast-stack");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 4000);
}

export function loading(container, text = "Loading…") {
  container.innerHTML = `<div class="state-box">${escapeHtml(text)}</div>`;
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

export function fmtMoney(val) {
  const n = Number(val || 0);
  return `$${n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function fmtPct(val) {
  return `${(Number(val || 0) * 100).toFixed(2)}%`;
}
