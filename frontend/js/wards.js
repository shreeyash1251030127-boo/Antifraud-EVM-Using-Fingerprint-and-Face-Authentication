(function () {
  const { $, api, esc, pill } = EVM;
  async function load() {
    try {
      const d = await api.get("/api/wards");
      $("#wd-body").innerHTML = d.wards.map((w) => `<tr><td><b>${esc(w.name)}</b></td><td class="num">${w.voters}</td><td class="num">${w.voted}</td><td class="num">${w.candidates}</td><td class="num">${w.ballots}</td></tr>`).join("");
      $("#st-body").innerHTML = d.stations.map((s) => `<tr><td class="code">${esc(s.station_code)}</td><td>${esc(s.name)}</td><td>${esc(s.ward_name)}</td><td class="num">${s.votes_cast}</td><td class="num">${s.inter_ward_votes}</td><td>${s.is_active ? pill("Authorised", "ok") : pill("Disabled", "off")}</td></tr>`).join("");
    } catch (e) { EVM.guardError(e); }
  }
  document.addEventListener("DOMContentLoaded", () => { load(); setInterval(load, 8000); });
})();
