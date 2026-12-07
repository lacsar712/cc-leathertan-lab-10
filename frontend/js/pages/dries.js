/* 皮革鞣制台 · 干燥定型 */
(function () {
  const api = "/api/dries";
  const title = "干燥定型";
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
    const btnHang = document.getElementById("btn-hang");
    if (btnHang) btnHang.onclick = async () => {
      try {
        const board = await LT.get("/api/dries/hang-board");
        const quota = await LT.get("/api/dries/hang-quota");
        const rows = (board.items || []).map(x =>
          `<li><span class="chip ${x.color}">${x.state}</span> ${x.dry_no} · 缸=${x.drum_no} · 证=${x.cert_no || "—"}${x.locked ? " · 冻结锁" : ""}</li>`
        ).join("");
        document.getElementById("hang-out").innerHTML =
          `<p class="muted">锁定额度：${quota.locked_certs} · 撤证件：${quota.revoked_certs}</p><ul>${rows}</ul>`;
      } catch (ex) { LT.flash(ex, true); }
    };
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
