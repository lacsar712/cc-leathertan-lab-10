/* 皮革鞣制台 · 出厂鞣制签 */
(function () {
  const api = "/api/certs";
  const title = "出厂鞣制签";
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
    const btnSign = document.getElementById("btn-signoff");
    if (btnSign) btnSign.onclick = async () => {
      const id = document.getElementById("detail-id").value.trim();
      const handover = document.getElementById("detail-handover").value.trim();
      if (!id) { LT.flash("请先填证印详情 id", true); return; }
      try {
        await LT.post(api + "/" + id + "/signoff", { handover_no: handover, reason: "客商交接单已签收" });
        LT.flash("签收锁已落：三册冻结锁同显", false);
        await loadDetail(id);
      } catch (ex) { LT.flash(ex, true); }
    };
    const btnRevert = document.getElementById("btn-revert");
    if (btnRevert) btnRevert.onclick = async () => {
      const id = document.getElementById("detail-id").value.trim();
      if (!id) { LT.flash("请先填证印详情 id", true); return; }
      try {
        const out = await LT.post(api + "/" + id + "/revert", { reason: "文控误点回褪" });
        LT.flash("回褪心愿已入旁路队列，撤证包已封；主证维持外发", false);
        document.getElementById("detail-out").textContent = JSON.stringify(out, null, 2);
        await loadDetail(id);
      } catch (ex) { LT.flash(ex, true); }
    };
    const btnDetail = document.getElementById("btn-detail");
    if (btnDetail) btnDetail.onclick = async () => {
      const id = document.getElementById("detail-id").value.trim();
      if (!id) { LT.flash("请先填证印详情 id", true); return; }
      try { await loadDetail(id); } catch (ex) { LT.flash(ex, true); }
    };
  }
  async function loadDetail(id) {
    const d = await LT.get(api + "/" + id);
    const locks = (d.locks || []).map(x => (x.locked ? "【冻结】" : "可动") + x.name).join(" · ");
    document.getElementById("detail-out").textContent =
      "冻结缘由：" + (d.freeze_reason || "") + "\n签收时刻：" + (d.signed_at || "—") +
      "\n交接单号：" + (d.handover_no || "—") + "\n冻结锁：" + locks +
      "\n撤证包：" + (d.packages || []).map(p => p.cert_no + "/" + p.state).join("、");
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
