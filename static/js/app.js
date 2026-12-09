/* Shared helpers: fetch wrapper, toasts, API health pill. */

async function api(path, options) {
  const config = Object.assign({ headers: { "Content-Type": "application/json" } }, options || {});
  const response = await fetch(path, config);
  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (err) {
      data = { detail: text };
    }
  }
  if (!response.ok) {
    let message = "Request failed (" + response.status + ")";
    if (data && data.detail) {
      message = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    }
    throw new Error(message);
  }
  return data;
}

function toast(message, kind) {
  const stack = document.getElementById("toast-stack");
  if (!stack) return;
  const node = document.createElement("div");
  node.className = "toast" + (kind === "error" ? " is-error" : "");
  node.textContent = message;
  stack.appendChild(node);
  window.setTimeout(() => node.remove(), 4200);
}

(function healthPill() {
  const pill = document.getElementById("health-pill");
  if (!pill) return;
  fetch("/health")
    .then((response) => {
      if (!response.ok) throw new Error("bad status");
      pill.classList.add("is-online");
      pill.innerHTML = '<span class="dot"></span>API online';
    })
    .catch(() => {
      pill.classList.add("is-offline");
      pill.innerHTML = '<span class="dot"></span>API offline';
    });
})();
