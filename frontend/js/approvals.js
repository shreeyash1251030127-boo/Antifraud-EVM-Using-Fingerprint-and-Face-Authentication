(function () {
  const { $, $$, api, esc, icon, pill } = EVM;
  let filter = "pending", rows = [], ops = [], rejectId = null;
  const FILTERS = [["pending", "Pending"], ["approved", "Approved"], ["rejected", "Rejected"], ["expired", "Expired"], ["failed", "Failed"], ["all", "History (all)"]];
  const tile = (lbl, val, sub, ic, cls) => `<div class="stat ${cls || ""}"><div class="lbl">${icon(ic)}${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
  const quorum = (v) => `<span class="quorum" title="${v.approvals} of ${v.required}">${Array.from({ length: v.required }, (_, i) => `<i class="${i < v.approvals ? "on" : ""}"></i>`).join("")}</span>`;
  const when = (v) => EVM.when(v.created_at);

  async function load() {
    try {
      const [s, l] = await Promise.all([api.get("/api/approvals/summary"), api.get("/api/approvals?status=" + filter)]);
      const me = s.admins.find((a) => a.is_me);
      ops = s.operations; rows = l.requests; $("#ap-ttl").textContent = s.ttl_minutes;
      $("#ap-tiles").innerHTML =
        tile("Administrators", s.total_admins, `${s.admins.filter((a) => a.online).length} signed in now`, "users") +
        tile("Waiting for you", me ? me.waiting_for_decision : 0, "requests you can approve or reject", "shield", "hl") +
        tile("Pending", s.counts.pending, `${s.counts.expired} expired`, "clock") +
        tile("Approved / rejected", `${s.counts.approved} / ${s.counts.rejected}`, `${s.counts.failed} failed to run`, "check");
      $("#ap-admins").innerHTML = s.admins.map((a) => `<div class="admin-row"><div class="av">${esc(EVM.initials(a.display_name))}</div><div><div class="nm">${esc(a.display_name)}${a.is_me ? ' <span class="faint">(you)</span>' : ""}</div><div class="sub">${esc(a.username)} &middot; last sign-in ${a.last_login_at ? EVM.when(a.last_login_at) : "never"}</div></div>
        <div class="end">${!a.is_active ? pill("Disabled", "bad") : a.online ? pill("Signed in", "ok") : pill("Signed out", "off")}<div class="sub">${a.waiting_for_decision} waiting</div></div></div>`).join("");
      $("#ap-filters").innerHTML = FILTERS.map(([k, t]) => `<button class="chip" data-f="${k}" aria-pressed="${k === filter}">${t}</button>`).join("");
      $("#ap-body").innerHTML = rows.length ? rows.map((v) => `<tr>
        <td class="code">#${v.id}</td>
        <td><div class="req-desc">${esc(v.description)}</div><div class="req-sub">${esc(v.label)}${v.error ? ' &middot; <span style="color:var(--red)">' + esc(v.error) + "</span>" : ""}${v.rejection_reason ? " &middot; reason: " + esc(v.rejection_reason) : ""}</div></td>
        <td>${esc(v.requested_by.name)}</td>
        <td>${quorum(v)}${v.approvals}/${v.required}<div class="req-sub">${v.approved_by.map((a) => esc(a.name)).join(", ")}</div></td>
        <td>${EVM.statusPill(v.status)}${v.status === "pending" ? `<div class="req-sub">expires in ${Math.ceil(v.seconds_left / 60)} min</div>` : ""}</td>
        <td>${when(v)}</td>
        <td class="num"><div class="row" style="justify-content:flex-end;flex-wrap:nowrap">
          ${v.can_approve ? `<button class="btn sm primary" data-ok="${v.id}">${icon("check")} Approve</button>` : ""}
          ${v.can_reject ? `<button class="btn sm danger" data-no="${v.id}">${icon("x")} Reject</button>` : ""}
          ${v.can_withdraw ? `<button class="btn sm" data-wd="${v.id}">Withdraw</button>` : ""}
          <button class="btn sm" data-d="${v.id}">View details</button></div></td></tr>`).join("")
        : `<tr><td colspan="7"><div class="empty">${icon("shield")}<p>No ${filter === "all" ? "" : filter + " "}requests.</p></div></td></tr>`;
      $("#ap-note").textContent = "Refreshes automatically. You cannot approve a request twice, and a request needs different administrators.";
    } catch (e) { EVM.guardError(e); }
  }

  async function decide(id, fn, msg) {
    try { const r = await fn(); const st = r.request.status; EVM.toast(st === "executed" ? "Approved - the operation has been carried out." : st === "failed" ? "Approved, but the operation could not run: " + r.request.error : msg || "Recorded", st === "failed" ? "bad" : "ok"); }
    catch (e) { EVM.fail(e); }
    load(); EVM.pollApprovalBadge(true);
  }

  async function details(id) {
    try {
      const { request: v } = await api.get("/api/approvals/" + id);
      const pay = Object.entries(v.payload || {}).map(([k, x]) => `<dt>${esc(k.replace(/_/g, " "))}</dt><dd>${esc(typeof x === "object" ? JSON.stringify(x) : x)}</dd>`).join("");
      const steps = v.votes.map((x) => `<li class="${x.decision === "reject" ? "rej" : ""}"><b>${esc(x.name)}</b> ${x.decision === "approve" ? "approved" : "rejected"} <span class="faint">${EVM.when(x.at)}</span>${x.reason ? `<div class="req-sub">Reason: ${esc(x.reason)}</div>` : ""}</li>`).join("") +
        (v.status === "pending" ? Array.from({ length: Math.max(0, v.required - v.approvals) }, () => `<li class="wait"><span class="muted">Waiting for another administrator</span></li>`).join("") : "");
      $("#det-box").innerHTML = `<div class="row between"><h2 style="margin:0">Request #${v.id}</h2>${EVM.statusPill(v.status)}</div>
        <p class="req-desc" style="margin:10px 0 2px">${esc(v.description)}</p><p class="muted" style="margin:0 0 14px">${esc(v.label)} &middot; needs ${v.required} of 3 administrators &middot; requested by ${esc(v.requested_by.name)} on ${EVM.when(v.created_at)}</p>
        <div class="grid g2"><div><h3>Approvals</h3><ul class="timeline">${steps}</ul></div><div><h3>Request data</h3><dl class="kvlist">${pay || "<dt>-</dt><dd>none</dd>"}</dl></div></div>
        ${v.error ? `<div class="alert bad" style="margin-top:12px">${icon("alert")}<p>${esc(v.error)}</p></div>` : ""}${v.rejection_reason ? `<div class="alert warn" style="margin-top:12px">${icon("alert")}<p>Rejected: ${esc(v.rejection_reason)}</p></div>` : ""}
        <h3 style="margin-top:16px">Audit trail</h3><div class="table-wrap"><table><thead><tr><th>Time</th><th>Who</th><th>Action</th></tr></thead><tbody>${v.audit.map((a) => `<tr><td>${EVM.when(a.at)}</td><td>${esc(a.actor)}</td><td>${esc(a.action)}</td></tr>`).join("")}</tbody></table></div>
        <div class="actions"><button class="btn primary" id="det-close">Close</button></div>`;
      $("#det-close").addEventListener("click", () => $("#det-dlg").close());
      $("#det-dlg").showModal();
    } catch (e) { EVM.fail(e); }
  }

  function syncNewForm() {
    const op = $("#n-op").value, show = (id, on) => ($(id).hidden = !on);
    show("#n-name-f", op === "election.settings"); show("#n-live-f", op === "election.settings"); show("#n-port-f", op === "system.serial_port");
    const need = op === "election.reset" ? "RESET" : op === "system.erase_sensor" ? "ERASE" : "";
    show("#n-confirm-f", !!need); $("#n-confirm-l").innerHTML = need ? `Type <b>${need}</b> to confirm` : "";
    const o = ops.find((x) => x.key === op); $("#n-hint").textContent = o ? `Needs ${o.required} of 3 administrators.` : "";
  }

  document.addEventListener("DOMContentLoaded", () => {
    load(); setInterval(load, 5000);
    $("#ap-filters").addEventListener("click", (e) => { const b = e.target.closest("[data-f]"); if (b) { filter = b.dataset.f; load(); } });
    $("#ap-body").addEventListener("click", async (e) => {
      const ok = e.target.closest("[data-ok]"), no = e.target.closest("[data-no]"), wd = e.target.closest("[data-wd]"), d = e.target.closest("[data-d]");
      if (ok) { const v = rows.find((x) => x.id == ok.dataset.ok); if (await EVM.confirm({ title: "Approve request #" + v.id + "?", message: v.description, okText: "Approve" })) decide(v.id, () => api.post("/api/approvals/" + v.id + "/approve")); }
      if (no) { const v = rows.find((x) => x.id == no.dataset.no); rejectId = v.id; $("#rej-what").textContent = "#" + v.id + " - " + v.description; $("#rej-reason").value = ""; $("#rej-err").textContent = ""; $("#rej-dlg").showModal(); }
      if (wd) { const v = rows.find((x) => x.id == wd.dataset.wd); if (await EVM.confirm({ title: "Withdraw request #" + v.id + "?", message: v.description, okText: "Withdraw", danger: true })) decide(v.id, () => api.post("/api/approvals/" + v.id + "/cancel"), "Request withdrawn"); }
      if (d) details(d.dataset.d);
    });
    $("#rej-cancel").addEventListener("click", () => $("#rej-dlg").close());
    $("#rej-ok").addEventListener("click", async () => {
      const reason = $("#rej-reason").value.trim(); if (reason.length < 3) { $("#rej-err").textContent = "Please give a reason."; return; }
      $("#rej-dlg").close(); decide(rejectId, () => api.post("/api/approvals/" + rejectId + "/reject", { reason }), "Request rejected - it will not be carried out");
    });
    $("#ap-new").addEventListener("click", () => {
      const keys = ["election.open", "election.close", "election.reset", "election.settings", "system.serial_port", "system.erase_sensor"];
      $("#n-op").innerHTML = keys.map((k) => { const o = ops.find((x) => x.key === k); return o ? `<option value="${k}">${esc(o.label)} (${o.required} of 3)</option>` : ""; }).join("");
      $("#n-err").textContent = ""; syncNewForm(); $("#new-dlg").showModal();
    });
    $("#n-op").addEventListener("change", syncNewForm);
    $("#n-cancel").addEventListener("click", () => $("#new-dlg").close());
    $("#new-form").addEventListener("submit", async (e) => {
      e.preventDefault(); const op = $("#n-op").value, p = {};
      if (op === "election.settings") { p.name = $("#n-name").value.trim() || undefined; p.live_results = $("#n-live").checked; }
      if (op === "system.serial_port") p.port = $("#n-port").value.trim();
      if (op === "election.reset" || op === "system.erase_sensor") p.confirm = $("#n-confirm").value.trim();
      try { const r = await api.post("/api/approvals", { operation: op, payload: p }); $("#new-dlg").close(); EVM.afterWrite(r); load(); }
      catch (x) { $("#n-err").textContent = x.message; }
    });
  });
})();
