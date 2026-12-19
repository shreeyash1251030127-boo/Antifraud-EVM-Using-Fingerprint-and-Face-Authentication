(function () {
  const { $, $$, api, esc, icon, pill } = EVM;
  let status = "setup";
  function tab(name) {
    $$(".tab").forEach((t) => t.setAttribute("aria-selected", t.dataset.tab === name));
    $$(".panel").forEach((p) => (p.hidden = p.id !== "p-" + name));
    history.replaceState(null, "", "#" + name);
    if (name === "hardware") { loadHw(); loadEvents(); } if (name === "security") loadSec(); if (name === "activity") loadAudit();
  }
  /* ---- election ---- */
  async function loadElection() {
    try {
      const [s, d] = await Promise.all([api.get("/api/dashboard/stats"), api.get("/api/candidates")]);
      status = s.election.status;
      $("#el-pill").innerHTML = pill(status === "open" ? "Voting open" : status === "closed" ? "Voting closed" : "Setup", status === "open" ? "ok" : status === "closed" ? "bad" : "warn");
      $("#el-name").value = s.election.name; $("#el-live").checked = s.election.live_results;
      $("#el-open").disabled = status !== "setup"; $("#el-close").disabled = status !== "open";
      const chk = [["At least 2 candidates", s.candidates >= 2, "candidates.html"], ["Arduino and sensor ready", s.hardware.arduino && s.hardware.sensor, "#hardware"], ["Face engine ready", s.face_engine.ready, "#hardware"], ["One voter fully enrolled", s.fully_enrolled >= 1, "biometric-registration.html"]];
      $("#el-todo").innerHTML = chk.map((c) => `<li class="${c[1] ? "done" : "next"}"><span class="mark">${c[1] ? icon("check") : ""}</span><span>${c[0]}</span>${c[1] ? "" : `<a href="${c[2]}">Fix</a>`}</li>`).join("");
    } catch (e) { EVM.guardError(e); }
  }
  async function state(action, extra) {
    try { EVM.afterWrite(await api.post("/api/election/state", Object.assign({ action }, extra || {})), "Done"); loadElection(); } catch (e) { EVM.fail(e); }
  }
  /* ---- hardware ---- */
  const row = (k, v) => `<div><dt>${k}</dt><dd>${v}</dd></div>`;
  async function loadHw() {
    try {
      const s = await api.get("/api/system/status"), x = s.serial, f = s.face;
      $("#diag").innerHTML = row("Serial bridge", x.connected ? pill("Running", "ok") : pill("Waiting", "bad")) + row("Arduino link", x.connected ? pill("Connected", "ok") : pill("Not connected", "bad")) +
        row("COM port", esc(x.port || "-")) + row("Firmware", esc(x.firmware || "-")) + row("Last message", x.seconds_since_message == null ? "-" : x.seconds_since_message + " s ago") +
        row("Fingerprint sensor", x.connected && x.sensor_ok ? pill("Initialised - " + x.templates + " templates", "ok") : pill("Not detected", "bad")) +
        row("Face engine", f.ready ? pill("Ready (OpenCV " + esc(f.opencv) + ")", "ok") : pill(esc(f.message), "bad")) +
        row("Laptop camera", `<span id="cam-diag">${pill("Checking", "off")}</span>`) + row("Database", s.database.ok ? pill("Connected", "ok") : pill(esc(s.database.message), "bad"));
      if (navigator.mediaDevices && navigator.mediaDevices.enumerateDevices) navigator.mediaDevices.enumerateDevices().then((d) => { const n = d.filter((z) => z.kind === "videoinput").length; $("#cam-diag").innerHTML = n ? pill(n + " camera found", "ok") : pill("No camera", "bad"); });
      $("#port-pick").innerHTML = `<option value="">Auto-detect</option>` + s.ports.map((p) => `<option value="${esc(p.device)}" ${p.device === x.configured_port ? "selected" : ""}>${esc(p.device)} - ${esc(p.description)}${p.likely_arduino ? " (likely Arduino)" : ""}</option>`).join("");
      let tips = [];
      if (!x.connected) tips.push("Plug the Arduino into a USB port and wait 3 seconds.", "Close the Arduino IDE Serial Monitor - only one program can use the COM port.", "Check Device Manager → Ports (COM &amp; LPT) for the Arduino's COM number.", "Make sure smart_evm.ino has been uploaded.");
      else if (!x.sensor_ok) tips.push("Switch the USB off, then check sensor wires: VCC, GND, TX to D2, RX to D3 (see the wiring guide).", "Confirm the 6-pin connector orientation against the “1” marking on the sensor board.");
      if (!f.ready) tips.push("Run <b>python download_models.py</b> in the backend folder to get the face models.");
      $("#port-help").innerHTML = (x.last_error ? `<div class="alert warn">${icon("alert")}<div><strong>Last message</strong><p>${esc(x.last_error)}</p></div></div>` : "") + (tips.length ? `<ul class="tip-list">${tips.map((t) => "<li>" + t + "</li>").join("")}</ul>` : `<div class="alert ok">${icon("check")}<p>Hardware looks healthy.</p></div>`);
    } catch (e) { EVM.guardError(e); }
  }
  async function loadEvents() {
    try {
      const e = await api.get("/api/system/events");
      $("#ev-table").innerHTML = e.events.length ? `<div class="table-wrap"><table><thead><tr><th>Event ID</th><th>Type</th><th>Finger ID</th><th>Status</th><th class="num">Elapsed (s)</th><th>Recorded</th></tr></thead><tbody>${e.events.map((v) => `<tr><td class="code">${esc(v.event_id)}</td><td>${esc(v.event_type)}</td><td>${v.fingerprint_id ?? "-"}</td><td>${esc(v.status)}</td><td class="num">${v.elapsed_seconds}</td><td>${EVM.when(v.recorded_at)}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">${icon("cpu")}<p>No events yet.</p></div>`;
    } catch (x) { EVM.guardError(x); }
  }
  /* ---- security ---- */
  async function loadSec() {
    try {
      const s = await api.get("/api/system/status"), i = s.integrity;
      $("#integrity").innerHTML = `<dl class="kv">${row("Ballots stored", i.ballots)}${row("Voters marked as voted", i.voters_marked_voted)}${row("Counts match", i.consistent ? pill("Yes", "ok") : pill("No - investigate", "bad"))}</dl>`;
      $("#backup-list").textContent = s.backups.length ? "Latest backups: " + s.backups.join(", ") : "No backups yet.";
    } catch (e) { EVM.guardError(e); }
  }
  async function loadAudit() {
    try {
      const d = await api.get("/api/system/events");
      $("#audit").innerHTML = `<div class="table-wrap"><table><thead><tr><th>Time (UTC)</th><th>Who</th><th>Action</th><th>Detail</th></tr></thead><tbody>${d.audit.map((a) => `<tr><td>${esc(a.at)}</td><td>${esc(a.actor)}</td><td>${esc(a.action)}</td><td>${esc(a.detail)}</td></tr>`).join("")}</tbody></table></div>`;
    } catch (e) { EVM.guardError(e); }
  }
  document.addEventListener("DOMContentLoaded", () => {
    $("#tabs").addEventListener("click", (e) => { const t = e.target.closest(".tab"); if (t) tab(t.dataset.tab); });
    loadElection(); const fromHash = () => { const h = location.hash.slice(1); if (["election", "hardware", "security", "activity"].includes(h)) tab(h); };
    fromHash(); window.addEventListener("hashchange", fromHash);   // makes the "Fix" links in the checklist switch tabs
    $("#el-save").addEventListener("click", () => state("settings", { name: $("#el-name").value.trim(), live_results: $("#el-live").checked }));
    $("#el-open").addEventListener("click", async () => { if (await EVM.confirm({ title: "Open voting?", message: "This sends a request. Voting opens when a second administrator approves it. Candidates will then be locked.", okText: "Request to open" })) state("open"); });
    $("#el-close").addEventListener("click", async () => { if (await EVM.confirm({ title: "Close voting?", message: "This sends a request. Voting closes when a second administrator approves it.", okText: "Request to close", danger: true })) state("close"); });
    $("#el-reset").addEventListener("click", async () => { const t = await EVM.confirm({ title: "Reset the election?", message: "ALL THREE administrators must approve. All ballots and voting records are deleted and every voter can vote again.", okText: "Request reset", danger: true, typed: "RESET" }); if (t) state("reset", { confirm: "RESET" }); });
    $("#hw-refresh").addEventListener("click", () => { loadHw(); loadEvents(); });
    $("#port-save").addEventListener("click", async () => { try { EVM.afterWrite(await api.post("/api/system/serial", { port: $("#port-pick").value }), "Reconnecting…"); } catch (e) { EVM.fail(e); } });
    $("#erase").addEventListener("click", async () => { const t = await EVM.confirm({ title: "Erase the sensor?", message: "Needs 2 administrators. Every stored fingerprint is deleted.", okText: "Request erase", danger: true, typed: "ERASE" }); if (t) try { EVM.afterWrite(await api.post("/api/fingerprint/erase-all", { confirm: "ERASE" }), "Sensor erased"); loadHw(); } catch (e) { EVM.fail(e); } });
    $("#backup").addEventListener("click", async () => { try { const r = await api.post("/api/system/backup"); EVM.toast("Saved " + r.file, "ok"); loadSec(); } catch (e) { EVM.fail(e); } });
    $("#act-refresh").addEventListener("click", loadAudit);
    $("#pw-form").addEventListener("submit", async (e) => { e.preventDefault(); $("#pw-err").textContent = ""; try { await api.post("/api/auth/change-password", { current_password: $("#pw-cur").value, new_password: $("#pw-new").value }); EVM.toast("Password updated", "ok"); e.target.reset(); } catch (x) { $("#pw-err").textContent = x.message; } });
  });
})();
