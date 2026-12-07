/* 皮革鞣制台 · 鞣制转鼓 */
(function () {
  const api = "/api/drums";
  const title = "鞣制转鼓";
  async function refresh() {
    const rows = await LT.get(api);
    LT.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "status", "note"]);
    const sum = await LT.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }
  function bind() {
    LT.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => LT.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await LT.post(api, body);
        LT.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) { LT.flash(ex, true); }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await LT.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        LT.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { LT.flash(ex, true); }
    };
    document.getElementById("btn-acid-gate").onclick = () => loadAcidGate().catch((e) => LT.flash(e, true));
  }
  async function loadAcidGate() {
    const data = await LT.get(api + "/acid-gate");
    const box = document.getElementById("acid-gate-box");
    const rows = data.rows || [];
    if (!rows.length) { box.innerHTML = '<p class="muted">暂无开槽槽位</p>'; return; }
    box.innerHTML = "<table><thead><tr><th>pickle</th><th>定格酸</th><th>活改影子</th><th>读引用</th><th>进鼓</th><th>说明</th></tr></thead><tbody>" +
      rows.map(r => "<tr><td>" + r.pickle_no + "</td><td>" + r.frozen_ph + "</td><td>" + (r.live_shadow_ph ?? "—") +
        "</td><td>" + r.read_ref + "</td><td><span class=\"chip " + (r.green ? "ok" : "warn") + "\">" +
        (r.green ? "可进鼓" : "等候") + "</span></td><td class=\"muted\">" + r.hint + "</td></tr>").join("") +
      "</tbody></table>";
  }
  function start() {
    bind();
    setTimeout(async () => {
      try { await LT.boot(title); await refresh(); }
      catch (e) { LT.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
