/* The head of a delivery: how far it is, what happens now, what AAI already tried by itself, what is set aside, Pause,
   Resume and Cancel, and the completion report with its evidence. Data: /api/pipelines/{id}/progress and /completion. */
(() => {
  "use strict";
  const { h, api, t, label, num, fmt, icon, pill, toast, guarded, confirmed, can, fill, workLeft, S } = window.AAI;

  Object.assign(window.I18N.en, {
    dl_pause: "Pause", dl_resume: "Resume", dl_paused: "Paused by {by} on {at}. Nothing is lost: Resume goes on from here.", dl_done_tasks: "Completed tasks", dl_open_tasks: "Open tasks", dl_failed_tasks: "Failed tasks", dl_blocked_tasks: "Blocked tasks",
    dl_retries: "Retries", dl_parts: "Parts built", dl_left: "Work left", dl_aside: "Set aside for now", dl_aside_hint: "These steps could not be finished after all the ways AAI knows. Everything that does not depend on them goes on. AAI tries again by itself when what was missing is there.",
    dl_tried: "Tried", dl_history: "What AAI tried by itself", dl_retry: "tried again where it stopped", dl_new_start: "started the step again with the reason of the failure", dl_other_model: "tried with another model", dl_this_pc: "used this PC as the test server",
    dl_report: "Completion report", dl_download: "Download the report", dl_package: "Download the installation package", dl_agents: "Agents at work", dl_missing_times: "{n} steps were never measured on this installation and are not in the estimate.",
    dl_v_completed: "Completed", dl_v_completed_with_gaps: "Completed, with parts that could not be proven", dl_v_ready_for_deployment: "Ready for the production release", dl_v_partially_completed: "Partly completed", dl_v_cancelled: "Cancelled", dl_v_in_progress: "In progress",
    dl_c_traceability: "Requirements traced to code and tests", dl_c_rules: "Business rules", dl_c_database: "Database", dl_c_workflows: "Workflows", dl_c_access: "Sign-in and permissions", dl_c_integration: "Screens, API and data work together", dl_c_build: "Build",
    dl_c_tests: "System and performance tests", dl_c_defects: "Security, code review and defects", dl_c_regression: "Regression test", dl_c_documents: "Manuals and documents", dl_c_deployment: "Production release",
    partial: "Partly done", dl_auto: "Approved automatically, not reviewed by a person: {list}", dl_skipped: "Skipped",
  });
  Object.assign(window.I18N.ar, {
    dl_pause: "إيقاف مؤقت", dl_resume: "استئناف", dl_paused: "أوقفه {by} مؤقتاً بتاريخ {at}. لم يُفقد شيء: يواصل الاستئناف من هنا.", dl_done_tasks: "المهام المكتملة", dl_open_tasks: "المهام المفتوحة", dl_failed_tasks: "المهام الفاشلة", dl_blocked_tasks: "المهام المتوقفة",
    dl_retries: "المحاولات المعادة", dl_parts: "الأجزاء المبنية", dl_left: "العمل المتبقي", dl_aside: "مؤجلة حالياً", dl_aside_hint: "لم يمكن إنهاء هذه الخطوات بعد كل الطرق المتاحة للنظام. يستمر كل ما لا يعتمد عليها، ويعيد النظام المحاولة بنفسه عندما يتوفر ما كان ناقصاً.",
    dl_tried: "جُرّب", dl_history: "ما جرّبه النظام بنفسه", dl_retry: "أعاد المحاولة من حيث توقفت", dl_new_start: "بدأ الخطوة من جديد مع سبب الفشل", dl_other_model: "جرّب نموذجاً آخر", dl_this_pc: "استخدم هذا الجهاز خادماً للاختبار",
    dl_report: "تقرير الإنجاز", dl_download: "تنزيل التقرير", dl_package: "تنزيل حزمة التثبيت", dl_agents: "الوكلاء العاملون", dl_missing_times: "لم تُقَس {n} من الخطوات على هذا التثبيت، وهي غير محسوبة في التقدير.",
    dl_v_completed: "مكتمل", dl_v_completed_with_gaps: "مكتمل مع أجزاء لم يمكن إثباتها", dl_v_ready_for_deployment: "جاهز للإطلاق إلى الإنتاج", dl_v_partially_completed: "مكتمل جزئياً", dl_v_cancelled: "ملغى", dl_v_in_progress: "قيد التنفيذ",
    dl_c_traceability: "تتبع المتطلبات إلى الكود والاختبارات", dl_c_rules: "قواعد العمل", dl_c_database: "قاعدة البيانات", dl_c_workflows: "مسارات العمل", dl_c_access: "تسجيل الدخول والصلاحيات", dl_c_integration: "عمل الشاشات والواجهات والبيانات معاً", dl_c_build: "البناء",
    dl_c_tests: "اختبارات النظام والأداء", dl_c_defects: "الأمان ومراجعة الكود والعيوب", dl_c_regression: "اختبار الانحدار", dl_c_documents: "الأدلة والمستندات", dl_c_deployment: "الإطلاق إلى الإنتاج",
    partial: "منجز جزئياً", dl_auto: "اعتُمد تلقائياً دون مراجعة شخص: {list}", dl_skipped: "تم تخطيها",
  });
  const DECIDERS = ["administrator", "product_owner", "project_manager", "technical_lead"];
  const mayDecide = () => S.user.roles.some((r) => DECIDERS.includes(r));
  const OVER = ["completed", "cancelled"];
  const way = (k) => (["retry", "new_start", "other_model", "this_pc"].includes(k) ? t(`dl_${k}`) : label(k));

  /* p: the delivery; firstOpen: its first open step; jump(step) shows a step; post(path, body) does something and draws again. */
  function deliveryHead(p, { firstOpen, jump, post }) {
    const el = h("section", { class: "card", testid: "pipeline-overview" });
    const byKey = new Map(p.stages.map((s) => [s.key, s]));
    let last = "";
    function draw(d) {
      const finished = p.stages.filter((s) => ["succeeded", "skipped"].includes(s.status)).length, over = OVER.includes(p.status), paused = p.status === "paused";
      const open = new Set([...el.querySelectorAll("details[open]")].map((x) => x.dataset.key));
      // While AAI goes on with other steps, the step that runs is the news, not the one that is set aside.
      const running = d.now.find((s) => s.state === "running");
      const at = firstOpen && ["failed", "blocked"].includes(firstOpen.status) && running && p.status === "running" ? byKey.get(running.key) : firstOpen;
      const needs = at && ["waiting", "failed", "blocked"].includes(at.status);
      const figure = (key, value, tone) => h("div", { class: `stat ${tone || ""}`, testid: `progress-${key}` }, h("div", { class: "label" }, t(`dl_${key}`)), h("div", { class: "value" }, value));
      el.replaceChildren(...[h("div", { class: "card-head" }, h("h3", { dir: "auto" }, p.title), pill(p.status), h("span", { class: "muted small" }, `#${p.id} · ${t("cycle")} ${num(p.cycle)}`), h("span", { class: "spacer" }),
        !over && mayDecide() ? [h("button", { class: `btn small${paused ? " primary" : ""}`, testid: paused ? "pipeline-resume" : "pipeline-pause", onclick: () => post(paused ? "resume" : "pause", {}) }, t(paused ? "dl_resume" : "dl_pause")),
          h("button", { class: "btn small danger", testid: "pipeline-cancel", onclick: () => guarded(async () => { if (await confirmed(t("cancel_pipeline_question"), t("cancel_pipeline_yes"))) await post("cancel", {}); }) }, t("cancel_pipeline"))] : null),
      h("div", { class: "delivery-line" }, h("b", { class: "delivery-percent", dir: "ltr", testid: "delivery-percent" }, `${num(d.percent)}%`), h("div", { class: "delivery-track" },
        h("div", { class: "track", role: "group", "aria-label": t("all_stages") }, p.stages.map((s) => h("button", { class: `step s-step-${s.status}${s === at ? " now" : ""}`, type: "button", title: `${s.seq + 1}. ${s.title}: ${label(d.states[s.key])}`,
          "aria-label": `${s.seq + 1}. ${s.title}: ${label(d.states[s.key])}`, onclick: () => jump(s) }))), h("div", { class: "muted small" }, `${num(finished)} / ${num(p.stages.length)} ${t("stages_done")}`))),
      h("div", { class: "stats", testid: "delivery-figures" }, figure("done_tasks", num(d.tasks.completed)), figure("open_tasks", num(d.tasks.open), d.tasks.open ? "info" : ""), figure("failed_tasks", num(d.tasks.failed), d.tasks.failed ? "bad" : ""),
        figure("blocked_tasks", num(d.tasks.blocked), d.tasks.blocked ? "bad" : ""), figure("retries", num(d.retries)), d.parts.total ? figure("parts", `${num(d.parts.done)} / ${num(d.parts.total)}`) : null, over ? null : figure("left", d.estimate.minutes ? workLeft(d.estimate) : h("span", { class: "stat-word" }, workLeft(d.estimate)))),
      paused && d.paused ? h("div", { class: "next-step needs", testid: "next-step" }, h("span", {}, fill("dl_paused", { by: d.paused.by, at: fmt(d.paused.at) })))
        : at ? h("div", { class: `next-step ${needs ? "needs" : ""}`, testid: "next-step" }, h("div", {}, h("b", {}, needs ? t("your_turn") : t("working_now")), h("div", { dir: "auto" }, `${at.seq + 1}. ${at.title}`),
          at.message ? h("div", { class: "muted small", dir: "auto" }, at.message.slice(0, 240)) : null), h("button", { class: `btn ${needs ? "primary" : ""}`, onclick: () => jump(at) }, t("show_stage"))) : h("p", { class: "all-good" }, icon("check"), t("pipeline_finished")),
      d.set_aside.length ? h("div", { class: "aside", testid: "set-aside" }, h("h4", {}, t("dl_aside")), h("p", { class: "muted small" }, t("dl_aside_hint")), h("ul", { class: "plain" }, d.set_aside.map((x) => h("li", {}, h("button", { class: "linkish", onclick: () => jump(byKey.get(x.key)) }, x.title),
        h("div", { class: "small", dir: "auto" }, String(x.reason || "").slice(0, 400)), (x.tried || []).length ? h("div", { class: "muted small" }, `${t("dl_tried")}: ${[...new Set(x.tried)].map(way).join(", ")}`) : null)))) : null,
      d.recovery.length ? h("details", { "data-key": "history", testid: "recovery-history" }, h("summary", {}, `${t("dl_history")} (${num(d.recovery.length)})`), h("ol", { class: "timeline" }, [...d.recovery].reverse().map((r) => h("li", {}, h("div", {}, h("span", { class: "muted small" }, `${fmt(r.at)} · `), h("b", { dir: "auto" }, (byKey.get(r.stage) || {}).title || r.stage), `: ${way(r.strategy)}${r.model ? ` (${r.model})` : ""}`),
        h("div", { class: "muted small", dir: "auto" }, String(r.why || "").slice(0, 300)))))) : null,
      !over && d.estimate.minutes && d.estimate.not_measured.length ? h("p", { class: "muted small" }, fill("dl_missing_times", { n: num(d.estimate.not_measured.length) })) : null].filter(Boolean));
      el.querySelectorAll("details").forEach((x) => { if (open.has(x.dataset.key)) x.open = true; });
    }
    async function update() {
      const d = await api("GET", `/api/pipelines/${p.id}/progress`), sig = JSON.stringify(d);
      if (sig !== last) { last = sig; draw(d); }
    }
    return { el, update };
  }

  /* What is done, partly done, blocked or failed, each with the evidence. Nothing here is a promise. */
  async function completionReport(p) {
    const r = await api("GET", `/api/pipelines/${p.id}/completion`);
    const box = h("details", { class: "card", testid: "completion-report", open: OVER.includes(p.status) }, h("summary", {}, `${t("dl_report")}: `, h("span", { testid: "completion-verdict" }, t(`dl_v_${r.verdict}`))),
      h("div", { class: "table-wrap" }, h("table", { class: "report" }, h("tbody", {}, r.checks.map((c) => h("tr", { testid: `check-${c.key}` }, h("th", { scope: "row" }, t(`dl_c_${c.key}`)), h("td", {}, pill(c.state)), h("td", { dir: "auto" }, c.evidence)))))),
      r.skipped.length ? h("p", { class: "small" }, h("b", {}, `${t("dl_skipped")}: `), r.skipped.map((x) => `${x.title}${x.reason ? ` (${x.reason})` : ""}`).join("; ")) : null,
      r.not_reviewed_by_a_person.length ? h("p", { class: "muted small", testid: "automatic-approvals" }, fill("dl_auto", { list: r.not_reviewed_by_a_person.join(", ") })) : null,
      h("div", { class: "row" }, h("a", { class: "btn", href: `/api/pipelines/${p.id}/completion?format=md`, testid: "report-download" }, t("dl_download")),
        r.package ? h("a", { class: "btn primary", href: `/api/pipelines/${p.id}/package`, testid: "package-download" }, t("dl_package")) : null));
    return box;
  }
  Object.assign(window.AAI, { deliveryHead, completionReport });
})();
