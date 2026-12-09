/* Settings page */

(function () {
  const form = document.getElementById("settings-form");
  const tokenInput = document.getElementById("access_token");
  const pageIdInput = document.getElementById("page_id");
  const igInput = document.getElementById("instagram_business_account_id");
  const revealBtn = document.getElementById("reveal-token");
  const saveNote = document.getElementById("save-note");

  function setStatus(id, text, muted) {
    const node = document.getElementById(id);
    if (!node) return;
    node.textContent = text;
    node.classList.toggle("value-muted", muted !== false);
  }

  async function loadStatus() {
    try {
      const data = await api("/api/config");

      if (data.has_access_token) {
        tokenInput.placeholder = "Saved: " + data.access_token_preview + " (leave blank to keep it)";
      } else {
        tokenInput.placeholder = "Paste the long-lived token";
      }
      if (!pageIdInput.value) pageIdInput.value = data.page_id || "";
      if (!igInput.value) igInput.value = data.instagram_business_account_id || "";

      setStatus("status-token", data.has_access_token ? data.access_token_preview : "not set", !data.has_access_token);
      setStatus("status-page", data.page_id || "not set", !data.page_id);
      setStatus("status-ig", data.instagram_business_account_id || "not set", !data.instagram_business_account_id);

      const sourceLabels = {
        database: "Saved in the app database",
        environment: ".env file",
      };
      setStatus(
        "status-source",
        sourceLabels[data.access_token_source] || "no token yet",
        !data.access_token_source
      );
    } catch (err) {
      toast("Could not load settings: " + err.message, "error");
    }
  }

  if (revealBtn) {
    revealBtn.addEventListener("click", () => {
      const showing = tokenInput.type === "text";
      tokenInput.type = showing ? "password" : "text";
      revealBtn.textContent = showing ? "Show" : "Hide";
    });
  }

  if (form) {
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const button = form.querySelector('button[type="submit"]');
      button.disabled = true;
      saveNote.textContent = "Saving…";
      try {
        await api("/api/config", {
          method: "POST",
          body: JSON.stringify({
            access_token: tokenInput.value.trim(),
            page_id: pageIdInput.value.trim(),
            instagram_business_account_id: igInput.value.trim(),
          }),
        });
        tokenInput.value = "";
        tokenInput.type = "password";
        if (revealBtn) revealBtn.textContent = "Show";
        saveNote.textContent = "Saved just now";
        toast("Settings saved");
        await loadStatus();
      } catch (err) {
        saveNote.textContent = "";
        toast(err.message, "error");
      } finally {
        button.disabled = false;
      }
    });
  }

  loadStatus();
})();
