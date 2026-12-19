(function () {
  const { $, $$, api, esc, icon, pill } = EVM;
  let voters = [], cam, current = null, enrolling = false;
  const sel = () => voters.find((v) => v.id == $("#voter-pick").value);

  async function loadVoters(keep) {
    const d = await api.get("/api/voters?filter=eligible");
    voters = d.voters;
    const want = keep || new URLSearchParams(location.search).get("voter");
    $("#voter-pick").innerHTML = voters.length ? voters.map((v) => `<option value="${v.id}">${esc(v.voter_code)} - ${esc(v.full_name)}</option>`).join("") : `<option value="">No eligible voters - add one first</option>`;
    if (want && voters.some((v) => v.id == want)) $("#voter-pick").value = want;
    render();
  }
  function render() {
    const v = current = sel();
    const none = !v;
    ["#cam-start", "#fp-enroll"].forEach((s) => ($(s).disabled = none));
    $("#voter-state").innerHTML = v ? `${pill("ID " + v.voter_code, "plain")}${v.face_enrolled && v.fingerprint_enrolled ? pill("Fully enrolled", "ok") : pill("Enrolment incomplete", "warn")}` : "";
    $("#face-pill").innerHTML = v ? (v.face_enrolled ? pill("Enrolled", "ok") : pill("Not enrolled", "warn")) : "";
    $("#fp-pill").innerHTML = v ? (v.fingerprint_enrolled ? pill("Template #" + v.fingerprint_template_id, "ok") : pill("Not enrolled", "warn")) : "";
    $("#face-remove").hidden = true; $("#fp-remove").hidden = !(v && (v.face_enrolled || v.fingerprint_enrolled));
    $("#fp-enroll").innerHTML = icon("fingerprint") + (v && v.fingerprint_enrolled ? " Already enrolled" : " Enrol fingerprint");
    $("#cam-capture").innerHTML = icon("camera") + (v && v.face_enrolled ? " Already enrolled" : " Capture and enrol");
    if (v && v.fingerprint_enrolled) $("#fp-enroll").disabled = true;
    $("#cam-capture").disabled = none || !cam.active || !!(v && v.face_enrolled);
  }
  async function hw() {
    try {
      const s = await api.get("/api/system/status");
      const x = s.serial;
      $("#fp-hw").innerHTML = `<div><dt>Arduino USB</dt><dd>${x.connected ? pill("Connected " + esc(x.port), "ok") : pill("Not connected", "bad")}</dd></div><div><dt>Fingerprint sensor</dt><dd>${x.connected && x.sensor_ok ? pill("Ready - " + x.templates + " stored", "ok") : pill("Not detected", "bad")}</dd></div>`;
      if (!enrolling) $("#fp-enroll").disabled = !current || !(x.connected && x.sensor_ok);
    } catch (e) { EVM.guardError(e); }
  }
  function camState(on, text) {
    $("#cam-cap").style.display = on ? "none" : ""; $("#guide").hidden = !on;
    if (!on) $("#cam-cap").innerHTML = icon("camera", "xl") + `<p>${esc(text || "Camera is off")}</p>`;
    $("#cam-start").disabled = on || !current; $("#cam-stop").disabled = !on; $("#cam-capture").disabled = !on || !current;
  }
  async function startCam() {
    try { await cam.start(); camState(true); $("#face-msg").innerHTML = ""; }
    catch (e) { camState(false, "Camera unavailable"); $("#face-msg").innerHTML = `<div class="alert bad" style="margin-bottom:12px">${icon("alert")}<p>${esc(EVM.Camera.explain(e))}</p></div>`; }
  }
  async function captureFace() {
    const btn = $("#cam-capture"), frames = [];
    try {
      btn.disabled = true;
      for (let i = 3; i >= 1; i--) {
        $("#count").textContent = i; await EVM.sleep(800);
        frames.push(cam.capture(640)); $("#count").textContent = "";
        await EVM.sleep(250);
      }
      $("#face-msg").innerHTML = `<div class="alert" style="margin-bottom:12px">${icon("info")}<p>Analysing the face…</p></div>`;
      const r = await api.post("/api/face/enroll", { voter_id: current.id, images: frames });
      $("#face-msg").innerHTML = `<div class="alert ok" style="margin-bottom:12px">${icon("check")}<div><strong>Face enrolled</strong><p>${r.samples} clear pictures were combined into one encrypted signature. The pictures were not saved.</p></div></div>`;
      cam.stop(); camState(false); await loadVoters(current.id);
    } catch (e) {
      $("#count").textContent = "";
      $("#face-msg").innerHTML = `<div class="alert bad" style="margin-bottom:12px">${icon("alert")}<div><strong>Face not enrolled</strong><p>${esc(e.message)}</p></div></div>`;
      btn.disabled = !cam.active;
    }
  }
  const STEP_ORDER = ["place_finger", "remove_finger", "place_again", "storing"];
  let lastStep = -1;
  function showStep(step) {
    // "scanning" is an in-between message: keep the highlighted step instead of clearing the list
    const found = STEP_ORDER.indexOf(step);
    const idx = step === null ? (lastStep = -1) : found >= 0 ? (lastStep = found) : lastStep;
    $$("#fp-steps li").forEach((li, i) => { li.classList.toggle("on", i === idx); li.classList.toggle("done", idx > i); });
  }
  async function enrollFp() {
    enrolling = true; const btn = $("#fp-enroll"); btn.disabled = true; $("#fp-msg").innerHTML = ""; showStep(null);
    $$("#fp-steps li").forEach((li) => li.classList.remove("on", "done"));
    try {
      const r = await api.post("/api/fingerprint/enroll", { voter_id: current.id });
      $("#fp-msg").innerHTML = `<div class="alert">${icon("info")}<p>Follow the steps above. Template ID <b>${r.template_id}</b> is reserved for this voter.</p></div>`;
      const j = await EVM.pollJob(r.job_id, null, (job) => showStep(job.step));
      if (j.outcome === "enrolled") { $$("#fp-steps li").forEach((li) => { li.classList.remove("on"); li.classList.add("done"); }); $("#fp-msg").innerHTML = `<div class="alert ok">${icon("check")}<div><strong>Fingerprint enrolled</strong><p>${esc(j.message)}</p></div></div>`; await loadVoters(current.id); }
      else $("#fp-msg").innerHTML = `<div class="alert bad">${icon("alert")}<div><strong>Enrolment failed</strong><p>${esc(j.message || "Unknown error")} Press “Enrol fingerprint” to try again.</p></div></div>`;
    } catch (e) { $("#fp-msg").innerHTML = `<div class="alert bad">${icon("alert")}<div><strong>Cannot enrol</strong><p>${esc(e.message)}</p></div></div>`; if (e.status === 401) EVM.guardError(e); }
    enrolling = false; hw();
  }
  document.addEventListener("DOMContentLoaded", async () => {
    cam = new EVM.Camera($("#cam"));
    camState(false);
    $("#cam-start").addEventListener("click", startCam);
    $("#cam-stop").addEventListener("click", () => { cam.stop(); camState(false); });
    $("#cam-capture").addEventListener("click", captureFace);
    $("#fp-enroll").addEventListener("click", enrollFp);
    $("#voter-pick").addEventListener("change", () => { render(); camState(cam.active); $("#face-msg").innerHTML = ""; $("#fp-msg").innerHTML = ""; });
    $("#fp-remove").addEventListener("click", async () => { if (await EVM.confirm({ title: "Request biometric reset?", message: "Deletes this voter's enrolled face AND fingerprint so they can be enrolled again. Needs approval from 2 administrators; nothing is deleted until then.", okText: "Send request", danger: true })) try { EVM.afterWrite(await api.del("/api/fingerprint/" + current.id)); } catch (e) { EVM.fail(e); } });
    window.addEventListener("beforeunload", () => cam.stop());
    try { await loadVoters(); } catch (e) { EVM.guardError(e); }
    hw(); setInterval(hw, 5000);
  });
})();
