(function () {
  const { $, api, esc, icon } = EVM;
  const COLORS = ["#16845B", "#1B5FBF", "#C98A0B", "#7A3FB5", "#C2410C", "#0E7490", "#4A5A78", "#BE185D"];
  let editing = null, color = COLORS[1], locked = true, wardFilter = "", wards = [];
  function swatches() {
    $("#c-colors").innerHTML = COLORS.map((c) => `<button type="button" style="background:${c}" data-c="${c}" aria-pressed="${c === color}" aria-label="Colour ${c}"></button>`).join("");
  }
  async function load() {
    try {
      const [c, st, w] = await Promise.all([api.get("/api/candidates?all=1"), api.get("/api/election/status"), api.get("/api/wards")]);
      wards = w.wards;
      $("#ward-filters").innerHTML = [["", "All wards"]].concat(wards.map((x) => [String(x.id), x.name])).map(([k, t]) => `<button class="chip" data-w="${k}" aria-pressed="${k === wardFilter}">${esc(t)}</button>`).join("");
      $("#c-ward").innerHTML = wards.map((x) => `<option value="${x.id}">${esc(x.name)}</option>`).join("");
      c.candidates = c.candidates.filter((x) => !wardFilter || String(x.ward_id) === wardFilter);
      locked = st.election.status !== "setup";
      $("#lock-note").innerHTML = locked ? `<div class="alert warn" style="margin-bottom:16px">${icon("lock")}<div><strong>Ballot locked</strong><p>Candidates can only be changed before voting opens. Resetting the election (all 3 administrators) unlocks them again.</p></div></div>` : "";
      $("#add-cand").disabled = locked;
      $("#cand-list").innerHTML = c.candidates.length ? c.candidates.map((x) => `<div class="card cand-card"><span class="sym" style="background:${esc(x.color)}">${esc(x.symbol || EVM.initials(x.name))}</span><div><h3>${esc(x.name)}</h3><span class="muted">${esc(x.party) || "Independent"}</span> <span class="pill plain">${esc(x.ward_name)}</span>${x.is_active ? "" : " " + EVM.pill("Hidden", "off")}</div>
        <div class="acts"><button class="btn sm" data-e="${x.id}" ${locked ? "disabled" : ""}>${icon("edit")}</button><button class="btn sm danger" data-d="${x.id}" ${locked ? "disabled" : ""}>${icon("trash")}</button></div></div>`).join("")
        : `<div class="card empty" style="grid-column:1/-1">${icon("list")}<p>No candidates yet. Add the first one.</p></div>`;
      window._c = c.candidates;
    } catch (e) { EVM.guardError(e); }
  }
  function open(c) {
    editing = c || null; $("#ctitle").textContent = c ? "Edit candidate" : "Add candidate";
    $("#c-name").value = c ? c.name : ""; $("#c-party").value = c ? c.party : ""; $("#c-symbol").value = c ? c.symbol : "";
    color = c ? c.color : COLORS[1]; swatches();
    $("#c-ward").value = c ? c.ward_id : (wardFilter || (wards[0] && wards[0].id)); $("#c-ward").disabled = !!c; $("#c-ward-hint").textContent = c ? "A candidate's ward cannot be changed. Delete and add again if needed." : "A candidate belongs to exactly one ward."; $("#cform-err").textContent = ""; $("#cdlg").showModal(); $("#c-name").focus();
  }
  document.addEventListener("DOMContentLoaded", () => {
    load(); $("#add-cand").addEventListener("click", () => open());
    $("#ward-filters").addEventListener("click", (e) => { const b = e.target.closest("[data-w]"); if (b) { wardFilter = b.dataset.w; load(); } });
    $("#ccancel").addEventListener("click", () => $("#cdlg").close());
    $("#c-colors").addEventListener("click", (e) => { const b = e.target.closest("[data-c]"); if (b) { color = b.dataset.c; swatches(); } });
    $("#cand-list").addEventListener("click", async (e) => {
      const ed = e.target.closest("[data-e]"), dl = e.target.closest("[data-d]");
      if (ed) open(window._c.find((c) => c.id == ed.dataset.e));
      if (dl) { const c = window._c.find((x) => x.id == dl.dataset.d);
        if (await EVM.confirm({ title: "Delete " + c.name + "?", message: "This removes the candidate from the ballot.", okText: "Delete", danger: true }))
          try { EVM.afterWrite(await api.del("/api/candidates/" + c.id), "Candidate deleted"); load(); } catch (x) { EVM.fail(x); } }
    });
    $("#cform").addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = { ward_id: Number($("#c-ward").value), name: $("#c-name").value.trim(), party: $("#c-party").value.trim(), symbol: $("#c-symbol").value.trim(), color };
      if (body.name.length < 2) { $("#cform-err").textContent = "Enter the candidate's name."; return; }
      try { const r = editing ? await api.put("/api/candidates/" + editing.id, body) : await api.post("/api/candidates", body); $("#cdlg").close(); EVM.afterWrite(r, "Candidate saved"); load(); }
      catch (x) { $("#cform-err").textContent = x.message; }
    });
  });
})();
