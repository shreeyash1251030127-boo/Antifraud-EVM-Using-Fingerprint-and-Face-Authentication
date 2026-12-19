/* Smart EVM - shared helpers (API client, UI helpers, camera). No external libraries. */
(function () {
  "use strict";
  const EVM = (window.EVM = {});

  /* ---------- tiny DOM helpers ---------- */
  EVM.$ = (sel, root) => (root || document).querySelector(sel);
  EVM.$$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  EVM.esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  EVM.icon = (name, cls) => `<svg class="i ${cls || ""}" aria-hidden="true"><use href="#i-${name}"/></svg>`;
  EVM.pill = (text, tone) => `<span class="pill ${tone || ""}">${EVM.esc(text)}</span>`;
  EVM.sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  EVM.initials = (name) => (name || "?").split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
  EVM.when = (s) => (s ? s.replace("T", " ").slice(0, 16) + " UTC" : "-");

  /* ---------- API client with CSRF ---------- */
  let csrf = null;
  class ApiError extends Error {
    constructor(data, status) { super(data.message || "Request failed"); this.code = data.error || "ERROR"; this.status = status; this.data = data; }
  }
  EVM.ApiError = ApiError;

  async function ensureCsrf(force) {
    if (csrf && !force) return csrf;
    const r = await fetch("/api/auth/me", { credentials: "same-origin" });
    const d = await r.json();
    csrf = d.csrf_token;
    return csrf;
  }

  async function request(method, url, body, isForm, retried) {
    const opts = { method, credentials: "same-origin", headers: {} };
    if (method !== "GET") opts.headers["X-CSRF-Token"] = await ensureCsrf();
    if (body !== undefined) {
      if (isForm) opts.body = body; else { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    }
    let res;
    try { res = await fetch(url, opts); }
    catch (e) { throw new ApiError({ error: "NETWORK", message: "Cannot reach the Smart EVM server. Is the console window still running?" }, 0); }
    let data = {};
    try { data = await res.json(); } catch (e) { /* non-JSON */ }
    if (res.status === 403 && data.error === "CSRF" && !retried) { await ensureCsrf(true); return request(method, url, body, isForm, true); }
    if (!res.ok || data.ok === false) throw new ApiError(data.ok === undefined ? { error: "HTTP_" + res.status, message: "Unexpected server response." } : data, res.status);
    return data;
  }
  EVM.api = {
    get: (u) => request("GET", u),
    post: (u, b) => request("POST", u, b || {}),
    put: (u, b) => request("PUT", u, b || {}),
    del: (u, b) => request("DELETE", u, b),
    refreshCsrf: () => ensureCsrf(true),
  };

  /* ---------- toast + confirm ---------- */
  EVM.toast = function (msg, tone) {
    let box = EVM.$("#toasts");
    if (!box) { box = document.createElement("div"); box.id = "toasts"; box.setAttribute("role", "status"); document.body.appendChild(box); }
    const t = document.createElement("div");
    t.className = "toast " + (tone || "");
    t.innerHTML = EVM.icon(tone === "bad" || tone === "warn" ? "alert" : "check") + "<span>" + EVM.esc(msg) + "</span>";
    box.appendChild(t);
    setTimeout(() => t.remove(), tone === "bad" || tone === "warn" ? 7500 : 3800);
  };
  EVM.fail = (err) => EVM.toast(err && err.message ? err.message : "Something went wrong.", "bad");

  EVM.confirm = function ({ title, message, okText, danger, typed }) {
    return new Promise((resolve) => {
      const d = document.createElement("dialog");
      d.className = "modal";
      d.innerHTML = `<div class="box"><h2>${EVM.esc(title)}</h2><p class="muted">${EVM.esc(message || "")}</p>
        ${typed ? `<div class="field"><label>Type <b>${EVM.esc(typed)}</b> to confirm</label><input class="input" autocomplete="off"></div>` : ""}
        <div class="actions"><button class="btn" value="no">Cancel</button><button class="btn ${danger ? "danger solid" : "primary"}" value="yes" ${typed ? "disabled" : ""}>${EVM.esc(okText || "Confirm")}</button></div></div>`;
      document.body.appendChild(d);
      const ok = d.querySelector('[value="yes"]'), inp = d.querySelector("input");
      if (inp) inp.addEventListener("input", () => (ok.disabled = inp.value.trim() !== typed));
      d.addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { d._res = b.value === "yes"; d.close(); } });
      d.addEventListener("close", () => { const r = !!d._res; d.remove(); resolve(r ? (typed ? typed : true) : false); });
      d.showModal();
    });
  };

  /* ---------- busy button ---------- */
  EVM.busy = async function (btn, fn) {
    const html = btn.innerHTML; btn.disabled = true; btn.innerHTML = '<span class="spin"></span> Working…';
    try { return await fn(); } finally { btn.disabled = false; btn.innerHTML = html; }
  };

  /* ---------- camera (browser getUserMedia; frames go to Flask) ---------- */
  EVM.Camera = class {
    constructor(video) { this.video = video; this.stream = null; }
    static explain(e) {
      const n = e && e.name;
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return "This browser cannot use the camera here. Open http://localhost:5000 in Chrome or Edge.";
      if (n === "NotAllowedError" || n === "SecurityError") return "Camera permission was denied. Click the camera icon in the address bar, allow access, then try again.";
      if (n === "NotFoundError" || n === "OverconstrainedError") return "No camera was found on this laptop.";
      if (n === "NotReadableError" || n === "AbortError") return "The camera is busy. Close other apps that use it (Zoom, Teams, Camera) and try again.";
      return "Could not start the camera.";
    }
    async start() {
      if (this.stream) return;
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) throw Object.assign(new Error(), { name: "Unsupported" });
      this.stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 960 }, height: { ideal: 720 }, facingMode: "user" }, audio: false });
      this.video.srcObject = this.stream;
      await this.video.play();
    }
    get active() { return !!this.stream; }
    capture(maxW) {
      if (!this.stream || !this.video.videoWidth) throw new Error("Camera is not ready yet.");
      const w = Math.min(maxW || 640, this.video.videoWidth), h = Math.round((w * this.video.videoHeight) / this.video.videoWidth);
      const c = document.createElement("canvas"); c.width = w; c.height = h;
      c.getContext("2d").drawImage(this.video, 0, 0, w, h);
      return c.toDataURL("image/jpeg", 0.88);
    }
    stop() {
      if (this.stream) this.stream.getTracks().forEach((t) => t.stop());   // releases the camera light
      this.stream = null; this.video.srcObject = null;
    }
  };

  /* ---------- admin pages: guard, sidebar, hardware pills ---------- */
  EVM.requireAdmin = async function () {
    const d = await EVM.api.get("/api/auth/me");
    if (!d.authenticated) { location.replace("login.html?next=" + encodeURIComponent(location.pathname.split("/").pop() + location.search)); return null; }
    document.body.dataset.guard = "ok";
    const who = EVM.$("#who-name"); if (who) who.textContent = (d.admin && d.admin.display_name) || d.username;
    EVM.me = d.admin || { id: 0, username: d.username, display_name: d.username };
    return d;
  };

  function hwPills(h) {
    const box = EVM.$("#hw-pills"); if (!box) return;
    box.innerHTML = EVM.pill("Arduino", h.arduino ? "ok" : "bad") + EVM.pill("Sensor", h.sensor ? "ok" : "bad") + EVM.pill("Face engine", h.face_engine ? "ok" : "warn");
  }
  EVM.pollHardware = function () {
    const tick = () => EVM.api.get("/api/hardware/status").then(hwPills).catch(() => {});
    tick(); setInterval(tick, 5000);
  };

  EVM.initAdminShell = async function () {
    EVM.$$("[data-logout]").forEach((b) => b.addEventListener("click", async () => {
      try { await EVM.api.post("/api/auth/logout"); } catch (e) { /* ignore */ }
      location.href = "login.html";
    }));
    const m = EVM.$("#menu-btn"); if (m) m.addEventListener("click", () => document.body.classList.toggle("nav-open"));
    document.addEventListener("click", (e) => { if (document.body.classList.contains("nav-open") && !e.target.closest(".side") && !e.target.closest("#menu-btn")) document.body.classList.remove("nav-open"); });
    const me = await EVM.requireAdmin();
    if (me) { EVM.pollHardware(); EVM.pollApprovalBadge(); }
    return me;
  };

  /* Sensitive changes do not happen immediately: the server answers "202 pending approval". */
  EVM.afterWrite = function (r, doneMsg) {
    if (r && r.pending_approval) {
      const q = r.request;
      EVM.toast("Sent for approval as request #" + q.id + " (" + q.approvals + " of " + q.required + " approvals). Nothing has changed yet - another administrator must approve it in Approvals.", "warn");
      EVM.pollApprovalBadge(true);
      return true;
    }
    EVM.toast(doneMsg || "Done", "ok");
    return false;
  };
  EVM.statusPill = (s) => {
    const m = { pending: ["Pending approval", "warn"], executing: ["Executing", "warn"], executed: ["Approved & executed", "ok"], rejected: ["Rejected", "bad"],
      cancelled: ["Withdrawn", "off"], expired: ["Expired", "off"], failed: ["Approved, failed to run", "bad"] }[s] || [s, "off"];
    return EVM.pill(m[0], m[1]);
  };
  EVM.pollApprovalBadge = function (once) {
    const tick = () => EVM.api.get("/api/approvals/summary").then((d) => {
      const me = d.admins.find((a) => a.is_me), n = me ? me.waiting_for_decision : 0, b = EVM.$("#nav-pending");
      if (b) { b.hidden = !n; b.textContent = n; b.title = n + " request(s) waiting for your decision"; }
    }).catch(() => {});
    tick();
    if (!once && !EVM._badgeTimer) EVM._badgeTimer = setInterval(tick, 8000);
  };
  /* Results grouped by ward (each candidate belongs to exactly one ward) */
  EVM.barsHtml = function (r) {
    const bar = (c) => `<div class="bar-row"><div class="who"><span class="sym" style="background:${EVM.esc(c.color)}">${EVM.esc(c.symbol || EVM.initials(c.name))}</span><span class="n">${EVM.esc(c.name)}</span></div><div class="track"><div class="fill" data-w="${c.percent}" style="background:${EVM.esc(c.color)}"></div></div><div class="v">${c.votes}<small>${c.percent}%</small></div></div>`;
    return (r.wards || []).map((w) => `<div class="ward-h"><h3 style="margin:0">${EVM.esc(w.name)}</h3><small>${w.total_ballots} ballot${w.total_ballots === 1 ? "" : "s"}${w.winners.length ? " - " + (w.winners.length > 1 ? "tie: " : "winner: ") + w.winners.map(EVM.esc).join(", ") : ""}</small></div><div class="bars">${w.candidates.map(bar).join("")}</div>`).join("");
  };
  EVM.animateBars = (root) => requestAnimationFrame(() => EVM.$$(".fill", root).forEach((f) => (f.style.width = f.dataset.w + "%")));

  /* auth errors on admin pages send the user back to sign in */
  EVM.guardError = function (err) {
    if (err && err.status === 401 && document.body.dataset.admin) { location.replace("login.html?next=" + encodeURIComponent(location.pathname.split("/").pop())); return true; }
    EVM.fail(err); return false;
  };

  /* simple job poller for fingerprint operations */
  EVM.pollJob = async function (jobId, flow, onStep, maxMs) {
    const end = Date.now() + (maxMs || 90000);
    let last = "";
    while (Date.now() < end) {
      const d = await EVM.api.get("/api/fingerprint/job/" + jobId + (flow ? "?flow=" + encodeURIComponent(flow) : ""));
      const j = d.job;
      if (j.step !== last) { last = j.step; if (onStep) onStep(j); }
      if (j.finished) return j;
      await EVM.sleep(350);
    }
    throw new Error("The sensor did not finish in time.");
  };

  document.addEventListener("DOMContentLoaded", () => { if (document.body.dataset.admin) EVM.initAdminShell(); });
})();
