/* The demo data of the application on the test server: the button that starts the Demo Data Agent, how far it is, and what it made
   in each table. Data: /api/pipelines/{id}/demo_data. */
(() => {
  "use strict";
  const { S, h, api, t, num, fmt, pill, toast, guarded, confirmed, can, every } = window.AAI;

  Object.assign(window.I18N.en, {
    dd_title: "Demo data", dd_fill: "Fill with demo data", dd_again: "Fill the empty tables again",
    dd_hint: "The Demo Data Agent fills the dropdown lists, the listing tables and the transactions of the application on the test server with records that fit together. Tables that have records stay as they are.",
    dd_ask: "The agent enters demo records in every empty table of the application on the test server of this PC. They cannot be removed with one click afterwards. Continue?", dd_started: "The Demo Data Agent has started",
    dd_working: "Filling the application", dd_made: "{records} records in {filled} of {all} tables, {steps} workflow steps", dd_kept: "{n} tables had records already and were left as they are",
    dd_table: "Table", dd_records: "Demo records", dd_before: "There before", dd_states: "Status", dd_why: "Why it is empty", dd_show: "Records in each table", dd_partly: "stopped before the end",
  });
  Object.assign(window.I18N.ar, {
    dd_title: "البيانات التجريبية", dd_fill: "تعبئة ببيانات تجريبية", dd_again: "تعبئة الجداول الفارغة مرة أخرى",
    dd_hint: "يملأ وكيل البيانات التجريبية القوائم المنسدلة وجداول العرض والمعاملات في التطبيق على خادم الاختبار بسجلات مترابطة. وتبقى الجداول التي فيها سجلات كما هي.",
    dd_ask: "يُدخل الوكيل سجلات تجريبية في كل جدول فارغ من التطبيق على خادم الاختبار في هذا الجهاز، ولا يمكن حذفها بعد ذلك بنقرة واحدة. هل تريد المتابعة؟", dd_started: "بدأ وكيل البيانات التجريبية العمل",
    dd_working: "تجري تعبئة التطبيق", dd_made: "{records} سجلاً في {filled} من {all} جدولاً، و{steps} خطوة في مسارات العمل", dd_kept: "{n} جدولاً كانت فيها سجلات وبقيت كما هي",
    dd_table: "الجدول", dd_records: "السجلات التجريبية", dd_before: "الموجودة سابقاً", dd_states: "الحالة", dd_why: "سبب بقائه فارغاً", dd_show: "السجلات في كل جدول", dd_partly: "توقفت قبل النهاية",
  });
  const OVER = ["succeeded", "failed", "cancelled", "blocked"];
  const put = (key, values) => Object.entries(values).reduce((s, [k, v]) => s.replace(`{${k}}`, num(v)), t(key));

  function made(r) {
    const rows = Object.values(r.tables).sort((a, b) => b.made - a.made), gaps = r.empty.length;
    return [h("p", { testid: "demo-data-made" }, `${put("dd_made", { records: r.made, filled: r.filled, all: rows.length, steps: r.steps })}${r.stopped ? ` (${t("dd_partly")})` : ""}`, h("span", { class: "muted small" }, ` · ${fmt(r.finished)}`)),
      r.kept ? h("p", { class: "muted" }, put("dd_kept", { n: r.kept })) : null,
      h("details", { "data-testid": "demo-data-tables" }, h("summary", {}, t("dd_show")), h("div", { class: "table-wrap" }, h("table", {},
        h("thead", {}, h("tr", {}, ["dd_table", "dd_records", "dd_before", "dd_states", ...(gaps ? ["dd_why"] : [])].map((k) => h("th", {}, t(k))))),
        h("tbody", {}, rows.map((x) => h("tr", {}, h("td", { dir: "auto" }, S.lang === "ar" ? x.label_ar : x.label), h("td", {}, num(x.made)), h("td", {}, num(x.before)),
          h("td", { dir: "auto" }, Object.entries(x.states).map(([k, n]) => `${k.replace(/_/g, " ")} ${num(n)}`).join(", ")), gaps ? h("td", { dir: "auto" }, x.why) : null))))))];
  }

  /* The box below the test deployment of a delivery. */
  function demoData(id) {
    const el = h("div", { class: "demo-data", testid: "demo-data" });
    let last = "", waited = 0;
    async function update() {
      const d = await api("GET", `/api/pipelines/${id}/demo_data`), now = JSON.stringify(d);
      if (now === last) return;
      const first = !last, open = el.querySelector("details[open]");
      last = now;
      const busy = d.task && !OVER.includes(d.task.status);
      if (!busy && waited && d.task && d.task.status === "succeeded") toast(put("dd_made", { records: d.report.made, filled: d.report.filled, all: Object.keys(d.report.tables).length, steps: d.report.steps }));
      waited = busy;
      if (!d.ready && !d.report && first) { el.hidden = true; return; }
      el.hidden = false;
      el.replaceChildren(...[h("strong", {}, t("dd_title")), h("p", { class: "muted" }, t("dd_hint")),
        busy ? h("p", { testid: "demo-data-busy" }, `${t("dd_working")}${d.progress.batch ? ` ${num(d.progress.batch)}/${num(d.progress.total)}` : ""} `, pill(d.task.status), d.progress.table ? h("span", { class: "muted", dir: "auto" }, ` ${d.progress.table} `) : " ", h("a", { href: `#/workflow/${d.task.id}` }, `${t("task")} #${d.task.id}`)) : null,
        !busy && d.task && d.task.status === "failed" ? h("p", { class: "error", dir: "auto" }, d.task.error) : null,
        ...(d.report && !busy ? made(d.report) : []),
        !busy && can("integrations.manage") ? h("div", { class: "row" }, h("button", { class: d.report ? "btn" : "btn primary", testid: "demo-data-fill", disabled: !d.ready, title: d.reason || null, onclick: () => guarded(async () => {
          if (!await confirmed(t("dd_ask"), t("dd_fill"))) return;
          await api("POST", `/api/pipelines/${id}/demo_data`, {}); toast(t("dd_started")); await update();
        }) }, t(d.report ? "dd_again" : "dd_fill"))) : null].filter(Boolean));
      if (open && el.querySelector("details")) el.querySelector("details").open = true;
    }
    guarded(update);
    every(3000, async () => { if (el.isConnected) await update(); });
    return el;
  }
  Object.assign(window.AAI, { demoData });
})();
