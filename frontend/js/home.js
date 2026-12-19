(function () {
  const { $, api, icon } = EVM;
  const led = (id, ok, yes, no) => { const e = $(id); e.className = "led " + (ok ? "ok" : "bad"); e.textContent = ok ? yes : no; };
  async function tick() {
    try {
      const [el, hw] = await Promise.all([api.get("/api/election/status"), api.get("/api/hardware/status")]);
      const st = el.election.status, chip = $("#elec-chip"), btn = $("#start-btn"), note = $("#start-note");
      chip.className = "pill " + (st === "open" ? "ok" : st === "closed" ? "bad" : "warn");
      chip.textContent = el.election.name + " - " + (st === "open" ? "voting is open" : st === "closed" ? "voting is closed" : "not open yet");
      const ready = st === "open" && hw.sensor && hw.face_engine;
      btn.classList.toggle("is-disabled", !ready);
      note.textContent = st !== "open" ? "Voting is not open. Ask the election officer." : !hw.sensor ? "The fingerprint sensor is not ready. Ask the election officer." : !hw.face_engine ? "The face engine is not ready (models missing)." : "";
      led("#led-face", hw.face_engine, "Ready", "Not ready");
      led("#led-fp", hw.sensor, "Ready", "Not detected");
      led("#led-usb", hw.arduino, "Connected", "Not connected");
      $("#board-time").textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    } catch (e) { $("#elec-chip").textContent = "Server not reachable"; $("#elec-chip").className = "pill bad"; }
  }
  async function station() {
    const box = $("#home-station");
    try {
      const d = await api.get("/api/stations"); let id = null;
      try { id = localStorage.getItem("evm_station"); } catch (e) { /* storage blocked */ }
      const st = d.stations.find((s) => String(s.id) === id);
      box.hidden = false;
      box.innerHTML = st ? `<span class="grow"><b>Polling station:</b> ${EVM.esc(st.station_code)} &middot; ${EVM.esc(st.ward_name)}</span><a class="btn sm" href="verification.html#station">Change station</a>`
        : `<span class="grow">No polling station selected yet.</span><a class="btn sm primary" href="verification.html#station">Select station</a>`;
    } catch (e) { box.hidden = true; }
  }
  tick(); station(); setInterval(tick, 5000);
})();
