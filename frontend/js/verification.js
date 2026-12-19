(function () {
  const { $, api, esc, icon } = EVM;
  let flow = null, voter = null, cam = null, idle = null, station = null, stations = [];
  const stage = () => $("#stage");
  const store = {
    get: () => { try { return localStorage.getItem("evm_station"); } catch (e) { return null; } },
    set: (v) => { try { localStorage.setItem("evm_station", v); } catch (e) { /* storage blocked: station is asked again */ } },
  };

  function steps(active, done, fail) {
    EVM.$$(".st").forEach((s) => {
      const k = s.dataset.st; s.className = "st" + (done.includes(k) ? " done" : "") + (k === active ? (fail ? " fail" : " active") : "");
      const dot = s.querySelector(".dot"), n = ["id", "face", "finger", "done"].indexOf(k) + 1;
      dot.innerHTML = done.includes(k) ? icon("check") : fail && k === active ? icon("x") : n;
    });
  }
  function resetIdle() { clearTimeout(idle); idle = setTimeout(() => restart("Session timed out for safety."), 3 * 60 * 1000); }
  async function restart(msg) {
    if (cam) cam.stop();
    if (flow) { try { await api.post("/api/election/cancel", { flow }); } catch (e) { /* ignore */ } }
    flow = null; sessionStorage.removeItem("evm_flow"); renderId(msg);
  }
  // Before both biometric checks only a MASKED name is shown (no ward, no full name).
  const whoCard = () => `<div class="who-card"><div class="av">${esc(EVM.initials(voter.display_name))}</div><div><b>${esc(voter.display_name)}</b><div class="muted">Voter ID ${esc(voter.voter_code)}</div></div></div>`;
  const alertBox = (tone, title, text) => `<div class="alert ${tone}" style="margin-bottom:16px">${icon(tone === "ok" ? "check" : "alert")}<div><strong>${esc(title)}</strong><p>${esc(text)}</p></div></div>`;
  const TITLES = { ALREADY_VOTED: "Already voted", VOTER_NOT_FOUND: "Voter ID not found", NOT_ELIGIBLE: "Not eligible to vote", VOTER_INACTIVE: "Voter record not active",
    VOTER_IN_PROGRESS: "Voting already in progress", NO_WARD: "No registered ward", NOT_ENROLLED: "Enrolment incomplete", STATION_UNAUTHORIZED: "Polling station not authorised",
    CENTRAL_DB_UNAVAILABLE: "Central database unavailable - voting suspended", ELECTION_CLOSED: "Voting is not open" };

  function stationBar(canChange) {
    const b = $("#station-bar");
    if (!station) { b.hidden = true; return; }
    b.hidden = false;
    b.innerHTML = `<span class="grow">${icon("id")} <b>Polling station:</b> ${esc(station.station_code)} &middot; located in <b>${esc(station.ward_name)}</b></span>${canChange ? '<button class="btn sm" id="chg-station">Change station</button>' : ""}`;
    if (canChange) $("#chg-station").addEventListener("click", renderStation);
  }

  /* ---- step 0: polling station ---- */
  function renderStation() {
    steps("id", []); stationBar(false);
    stage().innerHTML = `<div class="card"><h2 class="big-msg">Select this polling station</h2><p class="muted">Choose where this device is. You may vote here even if you are registered in another ward - you will still get your own ward's candidates.</p>
      <div class="station-grid">${stations.map((s) => `<button class="station-btn" data-id="${s.id}"><b>${esc(s.station_code)}</b><span>${esc(s.name)}<br>Located in ${esc(s.ward_name)}</span></button>`).join("")}</div></div>`;
    stage().addEventListener("click", function pick(e) {
      const b = e.target.closest(".station-btn"); if (!b) return;
      stage().removeEventListener("click", pick);
      station = stations.find((s) => s.id == b.dataset.id); store.set(station.id); history.replaceState(null, "", "verification.html"); renderId();
    });
  }

  /* ---- step 1 ---- */
  function renderId(msg, title) {
    steps("id", []); stationBar(true);
    stage().innerHTML = `<div class="card"><h2 class="big-msg">Enter your voter ID</h2><p class="muted">It is printed on your voter slip, for example <b>EVM0001</b>.</p>
      ${msg ? alertBox(title ? "bad" : "warn", title || "Notice", msg) : ""}<form id="id-form" class="stack" novalidate><input id="vid" class="input lg" maxlength="16" autocomplete="off" autofocus placeholder="EVM0001" aria-label="Voter ID">
      <div id="id-err" class="form-error" role="alert"></div><button class="btn primary lg" type="submit">Continue</button></form></div>`;
    $("#vid").focus();
    $("#id-form").addEventListener("submit", async (e) => {
      e.preventDefault(); const code = $("#vid").value.trim(), err = $("#id-err"); err.textContent = "";
      if (code.length < 3) { err.textContent = "Please type your voter ID."; return; }
      try {
        const r = await EVM.busy(e.target.querySelector("button"), () => api.post("/api/election/begin", { voter_code: code, station_id: station.id }));
        flow = r.flow; voter = r.voter; sessionStorage.setItem("evm_flow", flow); resetIdle(); renderFace();
      } catch (x) {
        if (x.code === "STATION_UNAUTHORIZED") { store.set(""); station = null; await loadStations(); return renderStation(); }
        stage().querySelector(".alert") && stage().querySelector(".alert").remove();
        err.innerHTML = `<div class="alert bad">${icon("alert")}<div><strong>${esc(TITLES[x.code] || "Cannot continue")}</strong><p>${esc(x.message)}</p></div></div>`; $("#vid").select();
      }
    });
  }

  /* ---- step 2 ---- */
  async function renderFace(note) {
    steps("face", ["id"]); stationBar(false);
    stage().innerHTML = `<div class="card">${whoCard()}<h2 class="big-msg">Look at the camera</h2><p class="muted">Keep your face inside the oval, in good light, with nobody else in view.</p>
      <div id="f-note">${note || ""}</div><div class="camera" style="margin-bottom:18px"><video id="vcam" playsinline muted></video><div class="guide" id="vguide" hidden></div><div class="cap" id="vcap">${icon("camera", "xl")}<p>Starting camera…</p></div></div>
      <div class="row"><button class="btn primary lg" id="face-go" disabled>${icon("camera")} Verify my face</button><button class="btn ghost" id="cancel">Cancel</button></div></div>`;
    $("#cancel").addEventListener("click", () => restart());
    cam = new EVM.Camera($("#vcam"));
    try { await cam.start(); $("#vcap").style.display = "none"; $("#vguide").hidden = false; $("#face-go").disabled = false; }
    catch (e) { $("#vcap").innerHTML = icon("camera", "xl") + `<p>${esc(EVM.Camera.explain(e))}</p>`; $("#f-note").innerHTML = alertBox("bad", "Camera unavailable", EVM.Camera.explain(e)); steps("face", ["id"], true); return; }
    $("#face-go").addEventListener("click", async () => {
      resetIdle(); const btn = $("#face-go");
      try {
        await EVM.busy(btn, async () => { await EVM.sleep(200); await api.post("/api/face/verify", { flow, image: cam.capture(640) }); });
        cam.stop(); renderFinger();
      } catch (x) {
        if (["TOO_MANY_ATTEMPTS", "SESSION_EXPIRED", "SESSION_INVALID", "CENTRAL_DB_UNAVAILABLE"].includes(x.code)) { cam.stop(); return fatal(x.message, x.code); }
        const left = x.data && x.data.attempts_left != null ? ` ${x.data.attempts_left} attempt${x.data.attempts_left === 1 ? "" : "s"} left.` : "";
        $("#f-note").innerHTML = alertBox("bad", x.code === "FACE_MISMATCH" ? "Biometric check failed: face does not match" : "Could not check your face", x.message + left);
        steps("face", ["id"], true);
        setTimeout(() => steps("face", ["id"]), 1600);
      }
    });
  }

  /* ---- step 3 ---- */
  const PROMPT = { place_finger: "Place your finger on the sensor", matching: "Checking…", scanning: "Checking…" };
  function renderFinger(note) {
    steps("finger", ["id", "face"]);
    stage().innerHTML = `<div class="card" style="text-align:center">${whoCard().replace("who-card", "who-card\" style=\"text-align:left")}<h2 class="big-msg" id="fp-title">Touch the fingerprint sensor</h2><p class="muted" id="fp-sub">Press “Start scan”, then place the finger you registered on the glass.</p>
      <div id="fp-note">${note || ""}</div><div class="fp"><div class="fp-disc" id="fp-disc">${icon("fingerprint")}</div></div>
      <div class="row" style="justify-content:center"><button class="btn primary lg" id="fp-go">${icon("fingerprint")} Start scan</button><button class="btn ghost" id="cancel">Cancel</button></div></div>`;
    $("#cancel").addEventListener("click", () => restart());
    $("#fp-go").addEventListener("click", scan);
  }
  async function scan() {
    resetIdle(); const btn = $("#fp-go"), disc = $("#fp-disc"); btn.disabled = true; $("#fp-note").innerHTML = ""; disc.className = "fp-disc scan";
    try {
      const r = await api.post("/api/fingerprint/verify", { flow });
      if (r.already) return authorize();
      $("#fp-title").textContent = "Place your finger on the sensor"; $("#fp-sub").textContent = "Hold it still until the scan finishes.";
      const j = await EVM.pollJob(r.job_id, flow, (job) => { $("#fp-title").textContent = PROMPT[job.step] || "Working…"; });
      if (j.outcome === "match") { disc.className = "fp-disc ok"; return authorize(); }
      disc.className = "fp-disc bad"; steps("finger", ["id", "face"], true);
      $("#fp-title").textContent = "Biometric check failed: fingerprint not accepted"; $("#fp-sub").textContent = "";
      const guide = { mismatch: "Use the finger registered for this voter.", unknown: "Clean the sensor glass and your finger, then try again.", timeout: "Place your finger on the sensor after pressing Start scan.", hardware_error: "Tell the election officer." }[j.outcome] || "Try again.";
      $("#fp-note").innerHTML = alertBox("bad", j.message || "Scan failed", guide);
      btn.disabled = false; btn.innerHTML = icon("refresh") + " Try again";
    } catch (x) {
      disc.className = "fp-disc bad"; steps("finger", ["id", "face"], true);
      if (["TOO_MANY_ATTEMPTS", "SESSION_EXPIRED", "SESSION_INVALID", "ELECTION_CLOSED", "CENTRAL_DB_UNAVAILABLE"].includes(x.code)) return fatal(x.message, x.code);
      $("#fp-title").textContent = "Fingerprint check unavailable";
      $("#fp-note").innerHTML = alertBox("bad", x.code === "HARDWARE_UNAVAILABLE" ? "Sensor not available" : "Could not scan", x.message + " Voting cannot continue until this is fixed.");
      btn.disabled = false; btn.innerHTML = icon("refresh") + " Try again";
    }
  }

  /* ---- step 4: central database check + ward comparison ---- */
  async function authorize() {
    try {
      const a = await api.post("/api/election/authorize-voter", { flow });
      steps("done", ["id", "face", "finger"]); clearTimeout(idle);
      const reg = a.registered_ward, st = a.station;
      stage().innerHTML = a.inter_ward
        ? `<div class="card"><div class="ward-banner inter">${icon("info", "lg")}<div><div class="big">Inter-ward voting</div>You are voting away from your own ward. Your vote will still be counted for <b>${esc(reg.name)}</b>.</div></div>
           <table class="ward-table"><tr><td>Your registered ward</td><td>${esc(reg.name)}</td></tr><tr><td>This polling station</td><td>${esc(st.code)} (in ${esc(st.ward_name)})</td></tr><tr><td>Candidates you will see</td><td>${esc(reg.name)} candidates</td></tr><tr><td>Your vote is counted for</td><td>${esc(reg.name)}</td></tr></table>
           <p class="muted">You can vote only once, at any polling station.</p><button class="btn primary lg" id="go-ballot">Continue to my ${esc(reg.name)} ballot</button></div>`
        : `<div class="card"><div class="ward-banner same">${icon("check", "lg")}<div><div class="big">Verified - same-ward voting</div>You are registered in <b>${esc(reg.name)}</b> and this is the ${esc(st.ward_name)} polling station.</div></div>
           <button class="btn primary lg" id="go-ballot">Continue to the ballot</button></div>`;
      $("#go-ballot").addEventListener("click", () => (location.href = "voting.html"));
    } catch (x) { fatal(x.message, x.code); }
  }
  function fatal(msg, code) {
    steps("id", [], true);
    stage().innerHTML = `<div class="card" style="text-align:center">${alertBox("bad", TITLES[code] || "Cannot continue", msg)}<button class="btn primary lg" id="again">Start again</button></div>`;
    $("#again").addEventListener("click", () => restart());
  }

  async function loadStations() { stations = (await api.get("/api/stations")).stations; }
  document.addEventListener("DOMContentLoaded", async () => {
    window.addEventListener("beforeunload", () => cam && cam.stop());
    try {
      const st = await api.get("/api/election/status");
      if (st.election.status !== "open") {
        stage().innerHTML = `<div class="card" style="text-align:center">${alertBox("warn", st.election.status === "closed" ? "Voting is closed" : "Voting has not started", "Please ask the election officer.")}<a class="btn" href="index.html">Back to home</a></div>`;
        return;
      }
      await loadStations();
    } catch (e) { stage().innerHTML = `<div class="card">${alertBox("bad", "Server not reachable", e.message)}</div>`; return; }
    const saved = store.get(); station = stations.find((s) => String(s.id) === saved) || null;
    if (!station || location.hash === "#station") renderStation(); else renderId();
  });
})();
