(function () {
  const { $, api, esc, icon, pill } = EVM;
  let filter = "all", editing = null, timer, wards = [];
  const FILTERS = [["all", "All"], ["eligible", "Eligible"], ["not_voted", "Not voted"], ["voted", "Voted"], ["face_pending", "Face pending"], ["fp_pending", "Fingerprint pending"], ["inactive", "Inactive"]];
  function chips() {
    $("#filters").innerHTML = FILTERS.map(([k, t]) => `<button class="chip" data-f="${k}" aria-pressed="${k === filter}">${t}</button>`).join("");
  }
  async function load() {
    try {
      const d = await api.get("/api/voters?filter=" + filter + "&search=" + encodeURIComponent($("#q").value.trim()));
      $("#vbody").innerHTML = d.voters.length ? d.voters.map((v) => `<tr>
        <td class="code">${esc(v.voter_code)}</td><td><b>${esc(v.full_name)}</b></td><td>${v.ward_id ? esc(v.ward) : pill("No ward", "bad")}</td>
        <td>${v.face_enrolled ? pill("Enrolled", "ok") : pill("Pending", "warn")}</td>
        <td>${v.fingerprint_enrolled ? pill("ID " + v.fingerprint_template_id, "ok") : pill("Pending", "warn")}</td>
        <td>${v.is_eligible ? "Yes" : "No"}</td><td>${v.has_voted ? pill("Voted" + (v.voted_station ? " at " + v.voted_station : ""), "ok") : pill("Not yet", "off")}</td>
        <td>${v.is_active ? pill("Active", "ok") : pill("Inactive", "off")}</td>
        <td class="num"><div class="row" style="justify-content:flex-end;flex-wrap:nowrap"><a class="btn sm" href="biometric-registration.html?voter=${v.id}">${icon("fingerprint")} Enrol</a>
        <button class="btn sm" data-edit="${v.id}">${icon("edit")}</button>${v.is_active ? `<button class="btn sm danger" data-off="${v.id}" title="Deactivate">${icon("x")}</button>` : ""}</div></td></tr>`).join("")
        : `<tr><td colspan="9"><div class="empty">${icon("users")}<p>No voters match. Use “Add voter” to register one.</p></div></td></tr>`;
      $("#vcount").textContent = d.voters.length + " voter" + (d.voters.length === 1 ? "" : "s") + " shown";
      window._voters = d.voters;
    } catch (e) { EVM.guardError(e); }
  }
  function openForm(v) {
    editing = v || null; $("#vtitle").textContent = v ? "Edit voter" : "Add voter";
    $("#f-name").value = v ? v.full_name : ""; $("#f-ward").innerHTML = (v && !v.ward_id ? '<option value="">Choose a ward</option>' : "") + wards.map((w) => `<option value="${w.id}">${esc(w.name)}</option>`).join(""); if (v && v.ward_id) $("#f-ward").value = v.ward_id; $("#f-code").value = "";
    $("#code-field").hidden = !!v; $("#active-row").hidden = !v;
    $("#f-elig").checked = v ? v.is_eligible : true; $("#f-active").checked = v ? v.is_active : true;
    $("#vform-err").textContent = ""; $("#vdlg").showModal(); $("#f-name").focus();
  }
  document.addEventListener("DOMContentLoaded", () => {
    chips(); load(); api.get("/api/wards").then((d) => (wards = d.wards)).catch(() => {});
    $("#filters").addEventListener("click", (e) => { const b = e.target.closest("[data-f]"); if (b) { filter = b.dataset.f; chips(); load(); } });
    $("#q").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(load, 250); });
    $("#add-voter").addEventListener("click", () => openForm());
    $("#vcancel").addEventListener("click", () => $("#vdlg").close());
    $("#vbody").addEventListener("click", async (e) => {
      const ed = e.target.closest("[data-edit]"), off = e.target.closest("[data-off]");
      if (ed) openForm(window._voters.find((v) => v.id == ed.dataset.edit));
      if (off) {
        const v = window._voters.find((x) => x.id == off.dataset.off);
        if (await EVM.confirm({ title: "Deactivate " + v.full_name + "?", message: "They will no longer be able to vote. You can re-activate the record by editing it.", okText: "Deactivate", danger: true }))
          try { EVM.afterWrite(await api.del("/api/voters/" + v.id), "Voter deactivated"); load(); } catch (x) { EVM.fail(x); }
      }
    });
    $("#vform").addEventListener("submit", async (e) => {
      e.preventDefault(); const err = $("#vform-err"); err.textContent = "";
      const name = $("#f-name").value.trim();
      if (name.length < 2) { err.textContent = "Enter the voter's full name."; return; }
      const body = { full_name: name, ward_id: Number($("#f-ward").value) || null, is_eligible: $("#f-elig").checked };
      try {
        if (editing) { body.is_active = $("#f-active").checked; EVM.afterWrite(await api.put("/api/voters/" + editing.id, body), "Saved"); }
        else { body.voter_code = $("#f-code").value.trim(); EVM.afterWrite(await api.post("/api/voters", body), "Added"); }
        $("#vdlg").close(); load();
      } catch (x) { err.textContent = x.message; }
    });
  });
})();
