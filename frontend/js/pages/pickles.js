/* 皮革鞣制台 · 软化浸酸 */
(function () {
  const api = "/api/pickles";
  const title = "软化浸酸";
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
    document.getElementById("btn-lock-load").onclick = () => loadDetail().catch((e) => LT.flash(e, true));
    document.getElementById("ph-change-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const id = pickId();
        const fd = new FormData(e.target);
        const body = { ph: fd.get("ph"), reason: fd.get("reason") };
        const out = await LT.post(api + "/" + id + "/ph-change", body);
        document.getElementById("ph-change-out").textContent = JSON.stringify(out, null, 2);
        LT.flash("改酸心愿已入切流账册，主档恒零", false);
        await loadDetail();
      } catch (ex) { LT.flash(ex, true); }
    };
  }
  function pickId() {
    const v = document.getElementById("lock-id").value.trim();
    if (!v) throw new Error("请先填写槽位 ID");
    return v;
  }
  async function loadDetail() {
    const id = pickId();
    const d = await LT.get(api + "/" + id);
    const box = document.getElementById("lock-card");
    const tone = d.health === "drift" ? "warn" : (d.locked ? "ok" : "");
    box.innerHTML =
      `<span class="chip ${tone}">${d.health}</span> ` +
      `<span class="muted">主档 ph=${d.item.ph} · 定格酸=${d.frozen_ph ?? "—"} · 槽态=${d.slot_state ?? "—"}</span><br/>` +
      `<span class="muted">影子 ph=${d.shadow_ph ?? "—"} · 读轨=${d.read_track} · 活改=${d.open_change ? "有" : "无"}</span><br/>` +
      (d.lock_reason ? `<span class="chip ${d.locked ? "warn" : ""}">${d.lock_reason}</span>` : "");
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
