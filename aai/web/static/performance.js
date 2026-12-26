/* Load tests: start one, follow the run in graphs, compare it with earlier ones and take the report along. Also the records of repairs
   on the page of a delivery. Every figure comes from files that JMeter or AAI wrote. */
(() => {
  "use strict";
  const { S, h, api, t, label, fmt, num, pill, guarded, table, can, projectPicker, evidenceRow, PAGES } = window.AAI;

  Object.assign(window.I18N.en, {
    pf_run: "Test the application under load", pf_note: "JMeter uses the application on the test server like many people at once. The account that it needs is made for the test and switched off afterwards.",
    pf_start: "Start", pf_running: "{k} is running. The page shows the result when it has finished.", pf_time: "about {n} minutes", pf_failed: "The last test could not finish", pf_last: "Last result", pf_people: "People at the same time", pf_rate: "Requests in a second", pf_slow: "95 of 100 answers within (ms)", pf_errors: "Failed requests",
    pf_history: "All tests", pf_as_table: "Show as a table", pf_second: "Second", pf_requests: "Requests", pf_p95: "p95 (ms)", pf_error_rate: "Failed", pf_none: "No load test has run in this project yet.", pf_figures: "Figures", pf_every: "Every request", pf_show: "Show",
    rp_title: "Repairs", rp_note: "A check failed and AAI corrected it. Each record holds what AAI saw itself; the cause is in the words of the agent.", rp_attempt: "attempt {n} of {m}", rp_failure: "Failure", rp_requirement: "Requirement", rp_test: "Test", rp_cause: "Cause", rp_files: "Files changed", rp_patch: "Change", rp_review: "Review", rp_applied: "Applied in",
    rp_again: "The failed check again", rp_regression: "All other checks", rp_outcome: "Outcome", rp_not_named: "not named", rp_lines: "+{a} −{r} lines, checkpoint {c}", rp_not_yet: "not executed",
  });
  Object.assign(window.I18N.ar, {
    pf_run: "اختبار التطبيق تحت الحمل", pf_note: "يستخدم JMeter التطبيق على خادم الاختبار مثل أشخاص كثيرين في الوقت نفسه. ويُنشأ الحساب اللازم للاختبار ثم يُعطَّل بعده.",
    pf_start: "بدء", pf_running: "{k} قيد التشغيل. تعرض الصفحة النتيجة عند الانتهاء.", pf_time: "حوالي {n} دقيقة", pf_failed: "تعذر إكمال الاختبار الأخير", pf_last: "آخر نتيجة", pf_people: "الأشخاص في الوقت نفسه", pf_rate: "الطلبات في الثانية", pf_slow: "95 من كل 100 إجابة خلال (مللي ثانية)", pf_errors: "الطلبات الفاشلة",
    pf_history: "كل الاختبارات", pf_as_table: "عرض كجدول", pf_second: "الثانية", pf_requests: "الطلبات", pf_p95: "p95 (مللي ثانية)", pf_error_rate: "الفاشلة", pf_none: "لم يُجرَ أي اختبار حمل في هذا المشروع بعد.", pf_figures: "الأرقام", pf_every: "كل الطلبات", pf_show: "عرض",
    rp_title: "الإصلاحات", rp_note: "فشل فحص وصحّحه AAI. يحتوي كل سجل ما رآه AAI بنفسه، أما السبب فبكلمات الوكيل.", rp_attempt: "المحاولة {n} من {m}", rp_failure: "الفشل", rp_requirement: "المتطلب", rp_test: "الاختبار", rp_cause: "السبب", rp_files: "الملفات المتغيرة", rp_patch: "التغيير", rp_review: "المراجعة", rp_applied: "طُبّق في",
    rp_again: "الفحص الفاشل من جديد", rp_regression: "كل الفحوص الأخرى", rp_outcome: "النتيجة", rp_not_named: "غير مذكور", rp_lines: "+{a} −{r} سطر، نقطة الحفظ {c}", rp_not_yet: "لم يُنفَّذ",
  });
  Object.assign(window.LABEL_EN, { load: "Load", stress: "Stress", spike: "Spike", endurance: "Endurance", repaired: "Repaired", failed_again: "Failed again" });
  Object.assign(window.LABEL_AR, { load: "الحمل", stress: "الإجهاد", spike: "الذروة المفاجئة", endurance: "التحمّل", repaired: "أُصلح", failed_again: "فشل مجدداً", stopped: "متوقف", open: "مفتوح" });
  const fill = (key, values) => Object.entries(values).reduce((s, [k, v]) => s.replace(`{${k}}`, () => v), t(key));
  const svg = (tag, attrs, ...kids) => { const el = document.createElementNS("http://www.w3.org/2000/svg", tag); Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v)); el.append(...kids.flat()); return el; };

  /* One figure over the time of the test. Each has its own graph and axis; the pointer or the arrow keys read a moment in all of them. */
  const LINES = [["people", "pf_people"], ["requests_per_second", "pf_rate"], ["p95_ms", "pf_slow"], ["errors", "pf_errors"]];
  function graphs(points) {
    if (points.length < 2) return null;
    const W = 360, H = 96, last = points.at(-1).second || 1, x = (p) => (p.second / last) * W, marks = [];
    const one = ([key, name]) => {
      const top = Math.max(1, ...points.map((p) => p[key] || 0)), y = (v) => H - (v / top) * (H - 6), have = points.filter((p) => p[key] !== null);
      const cursor = svg("line", { y1: 0, y2: H, class: "pf-cursor", visibility: "hidden" }), dot = svg("circle", { r: 4, class: `pf-dot ${key}`, visibility: "hidden" }), now = h("b", { class: "pf-now" }, "");
      marks.push((p) => { const at = p && p[key] !== null; [cursor, dot].forEach((m) => m.setAttribute("visibility", at ? "visible" : "hidden")); if (at) { cursor.setAttribute("x1", x(p)); cursor.setAttribute("x2", x(p)); dot.setAttribute("cx", x(p)); dot.setAttribute("cy", y(p[key])); } now.textContent = p ? `${num(p[key] ?? 0)} · ${num(p.second)} s` : ""; });
      return h("figure", { class: "pf-graph" }, h("figcaption", {}, h("span", {}, t(name)), now), h("div", { class: "pf-plot", dir: "ltr" }, h("span", { class: "muted small pf-top" }, num(top)),
        svg("svg", { viewBox: `-4 -4 ${W + 8} ${H + 8}`, preserveAspectRatio: "none", role: "img", "aria-label": `${t(name)}: ${num(top)}` }, svg("line", { x1: 0, x2: W, y1: H, y2: H, class: "pf-axis" }), svg("polyline", { points: have.map((p) => `${x(p)},${y(p[key])}`).join(" "), class: `pf-line ${key}` }), cursor, dot)),
      h("div", { class: "pf-foot muted small", dir: "ltr" }, h("span", {}, "0 s"), h("span", {}, `${num(last)} s`)));
    };
    const box = h("div", { class: "pf-graphs", tabindex: "0", role: "group", "aria-label": t("pf_last"), testid: "pf-graphs" }, LINES.map(one));
    let at = -1;
    const show = (i) => { at = i; marks.forEach((m) => m(points[i])); };
    box.addEventListener("pointermove", (e) => { const plot = e.target.closest(".pf-plot"); if (!plot) return; const r = plot.getBoundingClientRect(), second = ((e.clientX - r.left) / r.width) * last; show(points.reduce((best, p, i) => (Math.abs(p.second - second) < Math.abs(points[best].second - second) ? i : best), 0)); });
    box.addEventListener("pointerleave", () => show(-1)); box.addEventListener("blur", () => show(-1));
    box.addEventListener("keydown", (e) => { const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (!step) return; e.preventDefault(); show(Math.min(points.length - 1, Math.max(0, at + step))); });
    return h("div", {}, box, h("details", {}, h("summary", { class: "small" }, t("pf_as_table")), h("div", { class: "table-wrap" }, h("table", { testid: "pf-points" }, h("thead", {}, h("tr", {}, h("th", { class: "num" }, t("pf_second")), LINES.map(([, n]) => h("th", { class: "num" }, t(n))))),
      h("tbody", {}, points.map((p) => h("tr", {}, h("td", { class: "num" }, num(p.second)), LINES.map(([k]) => h("td", { class: "num" }, p[k] === null ? "–" : num(p[k])))))))))) ;
  }
  const stat = (value, name, cls = "") => h("div", { class: `stat ${cls}` }, h("div", { class: "value" }, value), h("div", { class: "label" }, name));
  function result(pid, r) {
    const file = (name, text, testid) => h("a", { class: "btn small", href: `/api/projects/${pid}/performance/reports/${encodeURIComponent(name.split("/").pop())}`, download: "", testid }, text);
    return h("div", { class: "card", testid: "pf-result" }, h("div", { class: "card-head" }, h("h3", {}, `${label(r.profile || "load")} · ${r.started ? r.started.replace(/^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d).*/, "$1-$2-$3 $4:$5") : ""}`), h("span", { class: "spacer" }), pill(r.ok ? "passed" : "failed")), r.question ? h("p", { class: "muted small", dir: "ltr" }, r.question) : null,
      h("div", { class: "stats" }, stat(num(r.requests), t("pf_requests")), stat(num(r.throughput_rps || 0), t("pf_rate")), stat(num(r.p95_ms), t("pf_p95")), stat(`${num((r.error_rate || 0) * 100)} %`, t("pf_error_rate"), r.error_rate ? "bad" : "")), graphs(r.timeline || []), h("div", { class: "row" }, file(r.file, t("pf_figures"), "pf-json"), r.jtl ? file(r.jtl, t("pf_every"), "pf-jtl") : null));
  }

  PAGES.performance = (page) => projectPicker(page, async function show(pid, body) {
    const d = await api("GET", `/api/projects/${pid}/performance`), busy = d.running && !d.running.ended, place = h("div");
    const start = (kind) => guarded(async () => { await api("POST", `/api/projects/${pid}/performance/run`, { kind }); await show(pid, body); });
    const kinds = h("div", { class: "grid wide" }, d.kinds.map((k) => h("div", { class: "card" }, h("h4", {}, label(k.id)), h("p", { class: "small", dir: "ltr" }, k.question), h("div", { class: "row" }, h("span", { class: "muted small" }, fill("pf_time", { n: num(Math.max(1, Math.round(k.seconds / 60))) })), h("span", { class: "spacer" }), can("task.create") ? h("button", { class: "btn small", testid: `pf-run-${k.id}`, disabled: Boolean(busy || d.not_possible), onclick: () => start(k.id) }, t("pf_start")) : null))));
    if (d.tests.length) place.append(result(pid, d.tests[0]));
    body.replaceChildren(h("div", { class: "card" }, h("h3", {}, t("pf_run")), h("p", { class: "muted small" }, t("pf_note")), d.not_possible ? h("p", { class: "notice", dir: "auto", testid: "pf-not-possible" }, d.not_possible) : null, busy ? h("p", { class: "notice", role: "status" }, fill("pf_running", { k: label(d.running.kind) })) : null,
      d.running && d.running.error ? h("p", { class: "notice bad", dir: "auto" }, `${t("pf_failed")}: ${d.running.error}`) : null, kinds), place,
    h("div", { class: "card" }, h("h3", {}, t("pf_history")), d.tests.length ? h("div", { class: "table-wrap" }, h("table", { testid: "pf-tests" }, h("thead", {}, h("tr", {}, [label("kind"), label("started_at"), t("pf_requests"), t("pf_p95"), t("pf_error_rate"), label("result"), ""].map((x) => h("th", {}, x)))), h("tbody", {}, d.tests.map((r) => h("tr", {}, h("td", {}, label(r.profile || "load")), h("td", { dir: "ltr" }, (r.started || "").replace(/^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d).*/, "$1-$2-$3 $4:$5")), h("td", { class: "num" }, num(r.requests)), h("td", { class: "num" }, num(r.p95_ms)), h("td", { class: "num" }, `${num((r.error_rate || 0) * 100)} %`), h("td", {}, pill(r.ok ? "passed" : "failed")), h("td", {}, h("button", { class: "btn small", onclick: () => { place.replaceChildren(result(pid, r)); place.scrollIntoView({ block: "nearest" }); } }, t("pf_show")))))))) : h("p", { class: "empty" }, t("pf_none"))),
    h("div", { class: "card" }, h("h3", {}, t("q_stages")), table(["title", "status", "finished_at", "evidence"], d.stages)), h("div", { class: "card" }, h("h3", {}, t("q_perf_runs")), d.runs.length ? d.runs.map(evidenceRow) : h("p", { class: "empty" }, t("no_data"))));
    if (busy) setTimeout(() => { if (body.isConnected && body.contains(place)) show(pid, body).catch(() => {}); }, 5000);
  });

  // ---------------- repairs of a delivery ----------------
  window.AAI.repairList = (records, stages) => {
    if (!records.length) return null;
    const title = (key) => (stages.find((s) => s.key === key) || { title: key }).title;
    const line = (name, value) => h("div", {}, h("dt", {}, name), h("dd", { dir: "auto" }, value));
    const said = (v) => (v === "failed" ? label("failed") : v ? label(v) : t("rp_not_yet"));
    return h("div", { class: "card", testid: "pipeline-repairs" }, h("h3", {}, `${t("rp_title")} (${num(records.length)})`), h("p", { class: "muted small" }, t("rp_note")), [...records].reverse().map((r) => { const p = r.patch || {};
      return h("details", { open: r.outcome === "open" }, h("summary", {}, `${num(r.n)}. ${title(r.stage)} · ${fill("rp_attempt", { n: num(r.iteration), m: num(r.limit) })} `, pill(r.outcome)), h("dl", { class: "readable" }, line(t("rp_failure"), (r.failure || "").slice(0, 600)), line(t("rp_requirement"), r.requirements.join(", ") || t("rp_not_named")), line(t("rp_test"), r.tests.join(", ") || title(r.stage)), line(t("rp_cause"), r.cause ? `${r.cause.text} (${r.cause.said_by})` : "–"),
        line(t("rp_files"), (r.files || []).join(", ") || "–"), line(t("rp_patch"), p.checkpoint ? fill("rp_lines", { a: num(p.added), r: num(p.removed), c: p.checkpoint }) : "–"), line(t("rp_review"), said(r.review)), line(t("rp_applied"), r.applied ? r.applied.where : "–"), line(t("rp_again"), said(r.checked_again)), line(t("rp_regression"), said(r.regression)), line(t("rp_outcome"), label(r.outcome)))); }));
  };
})();
