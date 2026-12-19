(function () {
  const { $, api, icon } = EVM;
  const form = $("#login-form"), err = $("#login-err");
  api.get("/api/auth/me").then((d) => { if (d.authenticated) location.replace("dashboard.html"); });
  $("#show-pw").addEventListener("click", (e) => {
    const p = $("#p"), show = p.type === "password"; p.type = show ? "text" : "password";
    e.currentTarget.innerHTML = icon(show ? "eyeoff" : "eye") + (show ? " Hide" : " Show");
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault(); err.textContent = "";
    const u = $("#u").value.trim(), p = $("#p").value;
    if (!u || !p) { err.textContent = "Enter both username and password."; return; }
    const btn = form.querySelector('button[type="submit"]');
    try {
      await EVM.busy(btn, () => api.post("/api/auth/login", { username: u, password: p }));
      await api.refreshCsrf();
      const next = new URLSearchParams(location.search).get("next") || "";
      location.href = /^[a-z-]+\.html(\?[\w=&-]*)?$/.test(next) ? next : "dashboard.html";
    } catch (ex) { err.textContent = ex.message; $("#p").select(); }
  });
})();
