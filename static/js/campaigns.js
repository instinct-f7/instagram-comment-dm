/* Campaigns list: toggle and delete without a page reload. */

(function () {
  const table = document.getElementById("campaign-table");
  if (!table) return;

  function applyRow(row, active) {
    const badge = row.querySelector('[data-role="badge"]');
    if (badge) {
      badge.className = "badge " + (active ? "is-active" : "is-inactive");
      badge.innerHTML = '<span class="dot"></span>' + (active ? "Active" : "Paused");
    }
    const toggle = row.querySelector('[data-role="toggle"]');
    if (toggle) toggle.checked = active;
  }

  table.addEventListener("change", async (event) => {
    const input = event.target.closest('input[data-role="toggle"]');
    if (!input) return;
    const row = input.closest("tr");
    const id = row.dataset.campaignId;
    row.classList.add("is-busy");
    try {
      const campaign = await api("/api/campaigns/" + id + "/toggle", { method: "POST" });
      applyRow(row, campaign.is_active);
      toast(campaign.is_active ? "Campaign activated" : "Campaign paused");
    } catch (err) {
      input.checked = !input.checked;
      toast(err.message, "error");
    } finally {
      row.classList.remove("is-busy");
    }
  });

  table.addEventListener("click", async (event) => {
    const button = event.target.closest('button[data-role="delete"]');
    if (!button) return;
    const row = button.closest("tr");
    const id = row.dataset.campaignId;
    const confirmed = window.confirm(
      "Delete this campaign? Already handled comments stay in the log, but nothing will fire for this post again."
    );
    if (!confirmed) return;
    row.classList.add("is-busy");
    try {
      await api("/api/campaigns/" + id, { method: "DELETE" });
      row.remove();
      toast("Campaign deleted");
      if (!table.querySelector("tbody tr")) window.location.reload();
    } catch (err) {
      row.classList.remove("is-busy");
      toast(err.message, "error");
    }
  });
})();
