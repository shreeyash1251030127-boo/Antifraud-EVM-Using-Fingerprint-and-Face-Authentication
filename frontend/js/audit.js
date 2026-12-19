(function () {
  const { $, api, esc, icon, pill } = EVM;
  const PAGE = 50; let offset = 0, timer;
  async function load() {
    try {
      const q = new URLSearchParams({ limit: PAGE, offset });
      if ($("#au-q").value.trim()) q.set("q", $("#au-q").value.trim());
      if ($("#au-action").value) q.set("action", $("#au-action").value);
      if ($("#au-req").value.trim()) q.set("request_id", $("#au-req").value.trim().replace(/\D/g, "") || "0");
      const d = await api.get("/api/audit?" + q);
      const sel = $("#au-action"), cur = sel.value;
      if (sel.options.length === 1) sel.innerHTML += d.actions.map((a) => `<option>${esc(a)}</option>`).join("");
      sel.value = cur;
      $("#au-body").innerHTML = d.entries.length ? d.entries.map((a) => `<tr><td class="code">${a.id}</td><td>${EVM.when(a.at)}</td><td>${esc(a.actor)}</td><td><b>${esc(a.action)}</b></td><td>${esc(a.detail)}</td>
        <td>${a.approval_status ? EVM.statusPill(a.approval_status) : ""}</td><td>${a.approver_names.map(esc).join(", ")}</td><td>${esc(a.reason || "")}</td><td>${a.request_id ? "#" + a.request_id : ""}</td></tr>`).join("")
        : `<tr><td colspan="9"><div class="empty">${icon("clock")}<p>No entries match.</p></div></td></tr>`;
      $("#au-count").textContent = d.total ? `${offset + 1}-${Math.min(offset + PAGE, d.total)} of ${d.total}` : "0 entries";
      $("#au-prev").disabled = offset === 0; $("#au-next").disabled = offset + PAGE >= d.total;
    } catch (e) { EVM.guardError(e); }
  }
  document.addEventListener("DOMContentLoaded", () => {
    load();
    const reset = () => { clearTimeout(timer); timer = setTimeout(() => { offset = 0; load(); }, 250); };
    ["#au-q", "#au-req"].forEach((s) => $(s).addEventListener("input", reset)); $("#au-action").addEventListener("change", reset);
    $("#au-prev").addEventListener("click", () => { offset = Math.max(0, offset - PAGE); load(); });
    $("#au-next").addEventListener("click", () => { offset += PAGE; load(); });
    $("#au-verify").addEventListener("click", async () => {
      try { const r = await api.get("/api/audit/verify");
        $("#au-verify-out").innerHTML = r.ok ? `<div class="alert ok" style="margin-bottom:12px">${icon("check")}<p>Integrity check passed: ${r.checked} chained entries are intact.</p></div>` : `<div class="alert bad" style="margin-bottom:12px">${icon("alert")}<p>The log was altered: entry #${r.first_bad_id} does not match its hash.</p></div>`;
      } catch (e) { EVM.fail(e); }
    });
  });
})();
