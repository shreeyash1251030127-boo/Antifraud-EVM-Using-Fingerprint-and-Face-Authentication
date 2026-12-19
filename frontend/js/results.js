(function () {
  const { $, api, esc, icon, pill } = EVM;
  async function load() {
    try {
      const r = await api.get("/api/results");
      $("#res-sub").textContent = r.election.name;
      $("#res-pill").innerHTML = pill(r.election.status === "closed" ? "Final result" : r.election.status === "open" ? "Live (voting open)" : "Not started", r.election.status === "closed" ? "ok" : "warn");
      if (!r.allowed) { $("#res-card").innerHTML = `<div class="empty">${icon("lock")}<p>${esc(r.message)}</p></div>`; return; }
      const decided = r.wards.filter((w) => w.winners.length);
      const win = decided.length ? `<div class="alert ok" style="margin-bottom:18px">${icon("check")}<div><strong>Winners by ward</strong><p>${decided.map((w) => esc(w.name) + ": " + w.winners.map(esc).join(", ") + (w.winners.length > 1 ? " (tie)" : "")).join(" &middot; ")}</p><p>${r.total_ballots} ballot${r.total_ballots === 1 ? "" : "s"} counted in total. Every vote is counted for the voter's own registered ward.</p></div></div>` : `<p class="muted"><b>${r.total_ballots}</b> ballot${r.total_ballots === 1 ? "" : "s"} recorded so far.</p>`;
      $("#res-card").innerHTML = win + (r.total_ballots ? EVM.barsHtml(r) : `<div class="empty">${icon("chart")}<p>No ballots recorded.</p></div>`);
      EVM.animateBars($("#res-card"));
    } catch (e) { $("#res-card").innerHTML = `<div class="empty">${icon("alert")}<p>${esc(e.message)}</p></div>`; }
  }
  load(); setInterval(load, 8000);
})();
