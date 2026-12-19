(function () {
  const { $, api, esc, icon, pill } = EVM;
  const tile = (lbl, val, sub, ic, cls) => `<div class="stat ${cls || ""}"><div class="lbl">${icon(ic)}${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
  function bars(r) {
    if (!r.allowed) return `<div class="empty">${icon("lock")}<p>${esc(r.message)}</p></div>`;
    if (!r.total_ballots) return `<div class="empty">${icon("chart")}<p>No ballots recorded yet.</p></div>`;
    return EVM.barsHtml(r);
  }

  async function load() {
    try {
      const s = await api.get("/api/dashboard/stats");
      const st = s.election.status;
      $("#tiles").innerHTML =
        tile("Registered voters", s.voters_active, `${s.voters_total - s.voters_active} deactivated`, "users") +
        tile("Eligible voters", s.eligible, `${s.fully_enrolled} fully enrolled`, "id") +
        tile("Face enrolled", s.face_enrolled, `of ${s.voters_active} active`, "camera") +
        tile("Fingerprint enrolled", s.fingerprint_enrolled, `of ${s.voters_active} active`, "fingerprint") +
        tile("Votes cast", s.votes_cast, `${s.remaining} eligible still to vote`, "vote", "hl") +
        tile("Candidates", s.candidates, "on the ballot", "list") +
        tile("Election", `<span style="font-size:24px">${st === "open" ? "Open" : st === "closed" ? "Closed" : "Setup"}</span>`, esc(s.election.name), "shield") +
        tile("Face engine", `<span style="font-size:24px">${s.face_engine.ready ? "Ready" : "Not ready"}</span>`, esc(s.face_engine.message), "cpu");
      $("#dash-wards").innerHTML = `<div class="table-wrap"><table><thead><tr><th>Ward</th><th class="num">Voters</th><th class="num">Voted</th><th class="num">Candidates</th></tr></thead><tbody>${s.wards.map((w) => `<tr><td><b>${esc(w.name)}</b></td><td class="num">${w.voters}</td><td class="num">${w.voted}</td><td class="num">${w.candidates}</td></tr>`).join("")}</tbody></table></div><p class="muted" style="margin:10px 0 0">${s.inter_ward_votes} inter-ward vote${s.inter_ward_votes === 1 ? "" : "s"} so far (cast away from the voter's own ward, counted for it).${s.voters_without_ward ? ` <b style="color:var(--red)">${s.voters_without_ward} voter(s) have no ward.</b>` : ""}</p>`;
      api.get("/api/approvals/summary").then((a) => {
        $("#dash-admins").className = "";
        $("#dash-admins").innerHTML = `<p class="muted" style="margin:0 0 6px"><b>${a.total_admins}</b> administrators &middot; <b>${a.counts.pending}</b> pending &middot; <b>${a.counts.approved}</b> approved &middot; <b>${a.counts.rejected}</b> rejected</p>` +
          a.admins.map((x) => `<div class="admin-row"><div class="av">${esc(EVM.initials(x.display_name))}</div><div><div class="nm">${esc(x.display_name)}${x.is_me ? ' <span class="faint">(you)</span>' : ""}</div></div><div class="end">${!x.is_active ? pill("Disabled", "bad") : x.online ? pill("Signed in", "ok") : pill("Signed out", "off")}</div></div>`).join("");
      }).catch(() => {});
      $("#dash-results").className = ""; $("#dash-results").innerHTML = bars(s.results); EVM.animateBars($("#dash-results"));
      $("#dash-events").innerHTML = s.recent_events.length ? `<div class="table-wrap"><table><thead><tr><th>Event</th><th>Type</th><th>Finger ID</th><th>Status</th><th class="num">Elapsed (s)</th></tr></thead><tbody>${s.recent_events.map((e) => `<tr><td class="code">${esc(e.event_id)}</td><td>${esc(e.event_type)}</td><td>${e.fingerprint_id ?? "-"}</td><td>${esc(e.status)}</td><td class="num">${e.elapsed_seconds}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">${icon("cpu")}<p>No hardware events yet.</p></div>`;
      const h = s.hardware;
      $("#dash-hw").innerHTML = `<div><dt>Arduino</dt><dd>${h.arduino ? pill("Connected " + esc(h.port), "ok") : pill("Not connected", "bad")}</dd></div><div><dt>Fingerprint sensor</dt><dd>${h.sensor ? pill("Ready", "ok") : pill("Not detected", "bad")}</dd></div><div><dt>Camera</dt><dd id="cam-st">${pill("Checking", "off")}</dd></div>`;
      if (navigator.mediaDevices && navigator.mediaDevices.enumerateDevices) navigator.mediaDevices.enumerateDevices().then((d) => { const n = d.filter((x) => x.kind === "videoinput").length; const e = $("#cam-st"); if (e) e.innerHTML = n ? pill(n + " camera found", "ok") : pill("No camera", "bad"); });
      if (!h.arduino && h.error) $("#dash-alert").innerHTML = `<div class="alert warn" style="margin-bottom:18px">${icon("alert")}<div><strong>Arduino not connected</strong><p>${esc(h.error)}</p></div></div>`; else $("#dash-alert").innerHTML = "";
      const steps = [
        ["Add at least 2 candidates per ward", s.candidates >= 2, "candidates.html"],
        ["Register voters", s.voters_active >= 1, "voters.html"],
        ["Enrol a face and a fingerprint", s.fully_enrolled >= 1, "biometric-registration.html"],
        ["Open voting (2 administrators approve)", st !== "setup", "approvals.html"],
        ["Close voting and view results", st === "closed", "settings.html"]];
      let next = steps.findIndex((x) => !x[1]);
      $("#todo").innerHTML = steps.map((x, i) => `<li class="${x[1] ? "done" : i === next ? "next" : ""}"><span class="mark">${x[1] ? icon("check") : ""}</span><span>${x[0]}</span>${x[1] ? "" : `<a href="${x[2]}">Go</a>`}</li>`).join("");
    } catch (e) { EVM.guardError(e); }
  }
  document.addEventListener("DOMContentLoaded", () => { load(); setInterval(load, 6000); });
})();
