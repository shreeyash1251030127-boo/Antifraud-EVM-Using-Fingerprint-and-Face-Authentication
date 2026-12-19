(function () {
  const { $, api, esc, icon } = EVM;
  const flow = sessionStorage.getItem("evm_flow");
  let chosen = null, cands = [], timer, left = 0, info = null;
  const stage = () => $("#vote-stage");

  function bail(title, text) {
    stage().innerHTML = `<div class="card" style="text-align:center"><div class="alert warn" style="margin-bottom:16px">${icon("alert")}<div><strong>${esc(title)}</strong><p>${esc(text)}</p></div></div><a class="btn primary lg" href="verification.html">Start again</a></div>`;
  }
  function tickTimer() {
    left = Math.max(0, left - 1); const t = $("#timer"); if (t) t.textContent = Math.floor(left / 60) + ":" + String(left % 60).padStart(2, "0");
    if (left <= 0) { clearInterval(timer); api.post("/api/election/cancel", { flow }).catch(() => {}); sessionStorage.removeItem("evm_flow"); bail("Time is up", "The ballot timed out for safety."); }
  }
  function banner(b) {
    $("#ward-banner").innerHTML = b.inter_ward
      ? `<div class="ward-banner inter">${icon("info", "lg")}<div><div class="big">Inter-ward voting</div>Registered ward: <b>${esc(b.registered_ward.name)}</b> &middot; this polling station: <b>${esc(b.station.code)}</b> (in ${esc(b.station.ward_name)}). You are choosing among <b>${esc(b.registered_ward.name)}</b> candidates and your vote counts for ${esc(b.registered_ward.name)}.</div></div>`
      : `<div class="ward-banner same">${icon("check", "lg")}<div><div class="big">Same-ward voting</div>You are voting in your registered ward, <b>${esc(b.registered_ward.name)}</b>.</div></div>`;
  }
  function render(b) {
    stage().innerHTML = `<div class="row between" style="margin-bottom:14px"><div><h1>Choose your candidate</h1><p class="muted" style="margin:2px 0 0">${esc(b.election)} &middot; ${esc(b.registered_ward.name)} candidates</p></div><span class="pill warn plain">Time left <span class="ring-timer" id="timer"></span></span></div>
      <div class="cands" id="cands">${cands.map((c) => `<button class="cand" data-id="${c.id}" aria-pressed="false"><span class="sym" style="background:${esc(c.color)}">${esc(c.symbol || EVM.initials(c.name))}</span><span><div class="nm">${esc(c.name)}</div><div class="pt">${esc(c.party) || "Independent"}</div></span><span class="tick">${icon("check")}</span></button>`).join("")}</div>
      <div class="row" style="margin-top:20px;justify-content:space-between"><span class="muted">Select one candidate, then review.</span><button class="btn primary lg" id="review" disabled>Review my vote</button></div>`;
    $("#cands").addEventListener("click", (e) => {
      const x = e.target.closest(".cand"); if (!x) return; chosen = cands.find((c) => c.id == x.dataset.id);
      EVM.$$(".cand", stage()).forEach((y) => y.setAttribute("aria-pressed", y === x)); $("#review").disabled = false;
    });
    $("#review").addEventListener("click", () => {
      $("#cf-sym").style.background = chosen.color; $("#cf-sym").className = "sym"; $("#cf-sym").style.cssText += ";width:60px;height:60px;font-size:32px";
      $("#cf-sym").textContent = chosen.symbol || EVM.initials(chosen.name); $("#cf-name").textContent = chosen.name; $("#cf-party").textContent = chosen.party || "Independent";
      $("#cf-ward").textContent = "This vote will be counted for " + info.registered_ward.name + ".";
      $("#confirm-dlg").showModal();
    });
  }
  async function cast() {
    const btn = $("#cf-ok");
    try {
      const r = await EVM.busy(btn, () => api.post("/api/election/cast-vote", { flow, candidate_id: chosen.id }));
      $("#confirm-dlg").close(); clearInterval(timer); sessionStorage.removeItem("evm_flow"); chosen = null; $("#ward-banner").innerHTML = "";
      stage().innerHTML = `<div class="card success"><div class="badge">${icon("check")}</div><h1>Your vote has been recorded</h1>
        <p class="muted" style="margin:8px 0 6px">Counted for <b>${esc(r.counted_for_ward)}</b>${r.inter_ward ? ` (cast at polling station ${esc(r.cast_at_station)} - inter-ward vote)` : ""}.</p>
        <p class="muted" style="margin:0 0 22px">Your choice is not linked to your name. You cannot vote again at any polling station.</p><a class="btn primary lg" href="index.html">Finish</a><p class="muted" style="margin-top:14px">Returning to the home page in <b id="back">8</b> s</p></div>`;
      let n = 8; const t = setInterval(() => { n--; const x = $("#back"); if (x) x.textContent = n; if (n <= 0) { clearInterval(t); location.href = "index.html"; } }, 1000);
    } catch (x) { $("#confirm-dlg").close(); clearInterval(timer); bail(x.code === "ALREADY_VOTED" ? "Already voted" : x.code === "CENTRAL_DB_UNAVAILABLE" ? "Central database unavailable - vote not recorded" : "Vote not recorded", x.message); }
  }
  document.addEventListener("DOMContentLoaded", async () => {
    if (!flow) return bail("Verification needed", "Please verify your identity before voting.");
    $("#cf-back").addEventListener("click", () => $("#confirm-dlg").close());
    $("#cf-ok").addEventListener("click", cast);
    try {
      const b = await api.get("/api/election/ballot?flow=" + encodeURIComponent(flow));
      cands = b.candidates; left = b.seconds_left; info = b; banner(b); render(b);
      tickTimer(); left++; timer = setInterval(tickTimer, 1000);
    } catch (x) { bail("Cannot open the ballot", x.message); }
  });
})();
