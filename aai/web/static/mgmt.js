/* Management: AI Command Center and Agent Performance Scorecard. All text is inserted with textContent. */
(() => {
  "use strict";
  const { h, api, t, tr, label, confirmed, rowOpens, show, readable, empty, pill, fmt, guarded, table, voiceInput, PAGES, can, toast, projectScope, ALL_PROJECTS } = window.AAI;

  Object.assign(window.I18N.en, {
    g_management: "Management", command: "AI Command Center", scorecard: "Agent Scorecard",
    cc_ask: "Ask", cc_placeholder: "e.g. Which projects are delayed? Which agents are blocked? How many defects were fixed this week?",
    cc_examples: "Examples", cc_history: "Your recent questions", cc_scope: "Projects included", cc_mode_records: "Answered from records",
    cc_mode_model: "Summary written by the local model from the records below; check the references",
    cc_legend: "verified = read from a record; estimate = derived by the stated rule; unavailable = AAI has no record of it",
    sc_by_agent: "By agent", sc_by_model: "By model", sc_period: "Period", sc_all: "All time", sc_days: "Last {n} days",
    sc_note: "Quality = share of finished work, weighted by task complexity (1-5), that passed its verification commands. Lines of code are never counted.",
    sc_recs: "Recommendations", sc_not_measured: "Not measured",
    rp_generate: "Generate report", rp_kind: "Report", rp_format: "Format", rp_language: "Language", rp_project: "Project",
    rp_all: "All my projects", rp_days: "Days covered", rp_runs: "Generated reports", rp_download: "Download",
    rp_schedules: "Scheduled reports", rp_new_schedule: "New schedule", rp_frequency: "Frequency", rp_weekday: "Weekday",
    rp_time: "Time", rp_recipients: "Recipients (AAI user names, comma separated)", rp_run_now: "Run and send now",
    rp_note: "Reports are built from recorded data only. Scheduled reports are e-mailed only to AAI users with an e-mail address who may see every project in the report.",
    rp_management: "Weekly management report", rp_project_status: "Project status", rp_scorecard: "Agent scorecard",
    rp_security: "Security findings", rp_defects: "Defects", rp_tests: "Build and test results", rp_traceability: "Traceability matrix",
    rp_en: "English", rp_ar: "Arabic", rp_both: "English and Arabic", rp_daily: "Daily", rp_weekly: "Weekly", rp_monthly: "Monthly (1st)",
    enable: "Enable", disable: "Disable", delete: "Delete",
  });
  Object.assign(window.I18N.ar, {
    g_management: "الإدارة", command: "مركز القيادة الذكي", scorecard: "بطاقة أداء الوكلاء",
    cc_ask: "اسأل", cc_placeholder: "مثال: ما المشاريع المتأخرة؟ ما الوكلاء المتوقفون؟ كم عيباً تم إصلاحه هذا الأسبوع؟",
    cc_examples: "أمثلة", cc_history: "أسئلتك الأخيرة", cc_scope: "المشاريع المشمولة", cc_mode_records: "الإجابة من السجلات",
    cc_mode_model: "ملخص كتبه النموذج المحلي من السجلات أدناه؛ راجع المراجع",
    cc_legend: "مؤكد = من سجل؛ تقدير = محسوب بالقاعدة المذكورة؛ غير متاح = لا يوجد سجل لدى AAI",
    sc_by_agent: "حسب الوكيل", sc_by_model: "حسب النموذج", sc_period: "الفترة", sc_all: "كل الفترات", sc_days: "آخر {n} يوماً",
    sc_note: "الجودة = نسبة العمل المنجز، موزونة بتعقيد المهمة (1-5)، التي اجتازت أوامر التحقق. لا يتم احتساب عدد أسطر الكود.",
    sc_recs: "التوصيات", sc_not_measured: "غير مقاس",
    rp_generate: "إنشاء التقرير", rp_kind: "التقرير", rp_format: "الصيغة", rp_language: "اللغة", rp_project: "المشروع",
    rp_all: "جميع مشاريعي", rp_days: "عدد الأيام", rp_runs: "التقارير المنشأة", rp_download: "تنزيل",
    rp_schedules: "التقارير المجدولة", rp_new_schedule: "جدولة جديدة", rp_frequency: "التكرار", rp_weekday: "اليوم",
    rp_time: "الوقت", rp_recipients: "المستلمون (أسماء مستخدمي AAI مفصولة بفواصل)", rp_run_now: "تشغيل وإرسال الآن",
    rp_note: "تُبنى التقارير من البيانات المسجلة فقط. تُرسل التقارير المجدولة بالبريد فقط لمستخدمي AAI الذين لديهم بريد ويحق لهم رؤية جميع مشاريع التقرير.",
    rp_management: "التقرير الإداري الأسبوعي", rp_project_status: "حالة المشاريع", rp_scorecard: "بطاقة أداء الوكلاء",
    rp_security: "نتائج الفحص الأمني", rp_defects: "العيوب", rp_tests: "نتائج البناء والاختبار", rp_traceability: "مصفوفة التتبع",
    rp_en: "الإنجليزية", rp_ar: "العربية", rp_both: "الإنجليزية والعربية", rp_daily: "يومي", rp_weekly: "أسبوعي", rp_monthly: "شهري (اليوم الأول)",
    enable: "تفعيل", disable: "تعطيل", delete: "حذف",
  });

  const EXAMPLES = {
    en: ["Show me the status of all active projects", "Which projects are delayed?", "Which agents are blocked?",
      "Which project has the highest security risk?", "How many defects were fixed this week?",
      "Which applications are ready for demonstration?", "How many Java projects are active?",
      "What is consuming the GPU?", "Which approvals are pending?", "Generate the weekly management report"],
    ar: ["ما حالة جميع المشاريع النشطة؟", "ما المشاريع المتأخرة؟", "ما الوكلاء المتوقفون؟", "ما المشروع الأعلى في مخاطر الأمن؟",
      "كم عيباً تم إصلاحه هذا الأسبوع؟", "ما الموافقات المعلقة؟", "تقرير أسبوعي للإدارة"],
  };

  function factList(facts) {
    return h("ul", { class: "facts", testid: "cc-facts" }, facts.map((f, i) => h("li", { testid: `cc-fact-${i}` },
      pill(f.status), " ", f.text,
      f.references.length ? h("div", { class: "refs" }, f.references.map((r) =>
        r.link ? h("a", { href: r.link, testid: "cc-ref" }, `${r.type} ${r.label}`) : h("span", { class: "muted" }, `${r.type} ${r.label}`))) : null)));
  }

  PAGES.command = (page) => projectScope(page, command, { first: ALL_PROJECTS });
  async function command(pid, page) {
    const lang = () => (document.documentElement.lang === "ar" ? "ar" : "en");
    const q = h("textarea", { rows: 2, testid: "cc-question", placeholder: t("cc_placeholder"), maxlength: 1000 });
    const out = h("div", { testid: "cc-answer" });
    const hist = h("div");
    const ask = (text) => guarded(async () => {
      if (text) q.value = text;
      if (!q.value.trim()) return;
      out.replaceChildren(h("p", { class: "muted" }, "…"));
      const r = await api("POST", "/api/command/ask", { question: q.value, lang: lang(), project_id: pid });
      out.replaceChildren(h("div", { class: "card" },
        h("div", { class: "row" }, pill(r.mode === "model_summary" ? "estimate" : "verified"),
          h("span", { class: "muted" }, r.mode === "model_summary" ? t("cc_mode_model") : t("cc_mode_records"))),
        h("p", { class: "answer", testid: "cc-answer-text" }, r.answer),
        factList(r.facts),
        h("p", { class: "muted" }, `${t("cc_scope")}: ${r.scope.join(", ") || "—"} · ${fmt(r.generated_at)}`),
        h("p", { class: "muted" }, t("cc_legend"))));
      await loadHistory();
    });
    const loadHistory = async () => {
      const rows = await api("GET", "/api/command/history");
      hist.replaceChildren(h("h3", {}, t("cc_history")), rows.length ? h("ul", { class: "facts" }, rows.map((r) =>
        h("li", {}, h("a", { href: "#/command", onclick: (e) => { e.preventDefault(); ask(r.question); } }, r.question),
          h("span", { class: "muted" }, ` · ${fmt(r.ts)}`)))) : h("p", { class: "empty" }, t("no_data")));
    };
    q.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } });
    page.append(h("div", { class: "card" }, q,
      h("div", { class: "row" }, h("button", { class: "btn primary", testid: "cc-ask", onclick: () => ask() }, t("cc_ask")), voiceInput(q, { bind_type: "command" })),
      h("details", {}, h("summary", {}, t("cc_examples")), h("div", { class: "row" },
        (EXAMPLES[lang()] || EXAMPLES.en).map((x) => h("button", { class: "btn", onclick: () => ask(x) }, x))))),
    out, h("div", { class: "card" }, hist));
    await loadHistory();
  }

  const pct = (v) => (v === null || v === undefined ? "—" : `${Math.round(v * 100)}%`);
  const num = (v) => (v === null || v === undefined ? "—" : v);

  PAGES.scorecard = (page) => projectScope(page, scorecard, { first: ALL_PROJECTS });
  async function scorecard(pid, page) {
    const group = h("select", { testid: "sc-group" }, h("option", { value: "agent" }, t("sc_by_agent")), h("option", { value: "model" }, t("sc_by_model")));
    const days = h("select", { testid: "sc-days" }, [0, 7, 30, 90].map((n) => h("option", { value: n }, n ? t("sc_days").replace("{n}", n) : t("sc_all"))));
    const body = h("div");
    const load = async () => {
      const d = await api("GET", `/api/scorecard?group=${group.value}&days=${days.value}${pid ? `&project_id=${pid}` : ""}`);
      const cols = ["name", "quality", "assigned", "completed", "verified_successful", "failed", "reopened", "first_time_right",
        "build_success", "test_success", "defects_corrected", "avg_complexity", "avg_run_seconds", "retry_frequency", "tool_error_rate", "tokens"];
      const rows = d.rows.map((r) => ({ ...r, quality: pct(r.quality_score), first_time_right: pct(r.first_time_right),
        build_success: r.builds_run ? `${pct(r.build_success)} (${r.builds_run})` : "—",
        test_success: r.tests_run ? `${pct(r.test_success)} (${r.tests_run})` : "—",
        retry_frequency: num(r.retry_frequency), tool_error_rate: pct(r.tool_error_rate), tokens: num(r.tokens),
        avg_run_seconds: num(r.avg_run_seconds) }));
      body.replaceChildren(h("div", { class: "card" }, h("p", { class: "muted" }, t("sc_note")), table(cols, rows, null, "sc-table")),
        ...(group.value === "agent" ? d.rows.map((r) => h("div", { class: "card", testid: `sc-recs-${r.key}` }, h("h3", {}, `${r.name} — ${t("sc_recs")}`),
          r.recommendations.map((x) => h("div", { class: "rec" }, h("strong", {}, x.area), ": ", x.text)))) : []),
        d.rows.length ? h("div", { class: "card" }, h("h3", {}, t("sc_not_measured")), h("ul", {}, d.rows[0].not_measured.map((x) => h("li", {}, x)))) : "");
    };
    group.addEventListener("change", () => guarded(load));
    days.addEventListener("change", () => guarded(load));
    page.append(h("div", { class: "card row" }, group, h("span", {}, t("sc_period")), days), body);
    await load();
  }

  const field = (label, el) => h("label", {}, h("span", {}, label), el);
  const opts = (vals, prefix) => vals.map((v) => h("option", { value: v }, t(`${prefix}${v}`)));
  const WEEKDAYS = { en: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    ar: ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"] };

  PAGES.reports = (page) => projectScope(page, reports, { first: ALL_PROJECTS });
  async function reports(pid, page, projects) {
    const load = () => api("GET", `/api/reports${pid ? `?project_id=${pid}` : ""}`), d = await load();
    const projSel = () => { const el = h("select", { testid: "rp-project" }, h("option", { value: "" }, t("rp_all")), projects.map((p) => h("option", { value: p.id }, p.name))); if (pid) el.value = String(pid); return el; };
    const kind = h("select", { testid: "rp-kind" }, opts(d.kinds, "rp_"));
    const format = h("select", { testid: "rp-format" }, d.formats.map((x) => h("option", { value: x }, x.toUpperCase())));
    const language = h("select", { testid: "rp-language" }, opts(d.languages, "rp_"));
    language.value = document.documentElement.lang === "ar" ? "ar" : "en";
    const project = projSel();
    const days = h("input", { type: "number", min: 1, max: 366, value: 7, testid: "rp-days" });
    const runs = h("div");
    const scheds = h("div");
    const download = (r) => h("a", { class: "btn", href: `/api/reports/${r.id}/file`, testid: `rp-download-${r.id}` }, t("rp_download"));
    const renderRuns = (rows) => runs.replaceChildren(h("h3", {}, t("rp_runs")), rows.length ? h("div", { class: "table-wrap" }, h("table", { testid: "rp-runs" },
      h("thead", {}, h("tr", {}, ["id", "rp_kind", "rp_format", "rp_language", "status", "created_by", "created_at", "sha256", ""].map((c) => h("th", {}, label(c))))),
      h("tbody", {}, rows.map((r) => h("tr", {}, h("td", {}, r.id), h("td", {}, t(`rp_${r.kind}`)), h("td", {}, r.format.toUpperCase()),
        h("td", {}, t(`rp_${r.language}`)), h("td", {}, pill(r.status), r.error ? h("div", { class: "muted" }, r.error) : null), h("td", {}, r.created_by),
        h("td", {}, fmt(r.created_at)), h("td", { dir: "ltr", class: "muted" }, (r.sha256 || "").slice(0, 12)),
        h("td", {}, r.status === "completed" ? download(r) : null)))))) : h("p", { class: "empty" }, t("no_data")));
    const reload = async () => { const x = await load(); renderRuns(x.runs); renderScheds(x.schedules); };
    const gen = h("button", { class: "btn primary", testid: "rp-generate", onclick: () => guarded(async () => {
      gen.disabled = true;
      try {
        const r = await api("POST", "/api/reports", { kind: kind.value, format: format.value, language: language.value,
          project_id: project.value ? Number(project.value) : null, days: Number(days.value) || 7 });
        toast(`${t("rp_runs")}: #${r.id}`);
        await reload();
      } finally { gen.disabled = false; }
    }) }, t("rp_generate"));
    function renderScheds(rows) {
      const kids = [h("h3", {}, t("rp_schedules")), rows.length ? table(["id", "kind", "format", "language", "frequency", "time_of_day", "recipients", "next_run_at", "enabled", "created_by"],
        rows.map((s) => ({ ...s, recipients: s.recipients.join(", "), next_run_at: fmt(s.next_run_at), enabled: s.enabled ? "✔" : "✖" })), null, "rp-schedules") : h("p", { class: "empty" }, t("no_data"))];
      if (can("reports.manage")) {
        rows.forEach((s) => kids.push(h("div", { class: "row" }, h("span", {}, `#${s.id}`),
          h("button", { class: "btn", onclick: () => guarded(async () => { const r = await api("POST", `/api/report-schedules/${s.id}/run`); toast(r.email ? `${r.email.status}: ${r.email.recipients.join(", ")}` : (r.run.error || "ok")); await reload(); }) }, t("rp_run_now")),
          h("button", { class: "btn", onclick: () => guarded(async () => { await api("PATCH", `/api/report-schedules/${s.id}`, { enabled: !s.enabled }); await reload(); }) }, s.enabled ? t("disable") : t("enable")),
          h("button", { class: "btn danger", onclick: () => guarded(async () => { if (!await confirmed(`${t("delete")}: ${s.name || s.id}?`, t("delete"))) return; await api("DELETE", `/api/report-schedules/${s.id}`); await reload(); }) }, t("delete")))));
        const sk = h("select", {}, opts(d.kinds, "rp_")); const sf = h("select", {}, d.formats.map((x) => h("option", { value: x }, x.toUpperCase())));
        const sl = h("select", {}, opts(d.languages, "rp_")); const sp = projSel(); const fr = h("select", { testid: "rp-frequency" }, opts(d.frequencies, "rp_"));
        fr.value = "weekly";
        const wd = h("select", {}, (WEEKDAYS[document.documentElement.lang] || WEEKDAYS.en).map((n, i) => h("option", { value: i }, n)));
        const tm = h("input", { type: "time", value: "08:00" }); const rc = h("input", { testid: "rp-recipients", placeholder: "pm1, director" });
        kids.push(h("div", { class: "card", testid: "rp-schedule-form" }, h("h3", {}, t("rp_new_schedule")), h("div", { class: "grid-2" },
          field(t("rp_kind"), sk), field(t("rp_format"), sf), field(t("rp_language"), sl), field(t("rp_project"), sp),
          field(t("rp_frequency"), fr), field(t("rp_weekday"), wd), field(t("rp_time"), tm), field(t("rp_recipients"), rc)),
        h("button", { class: "btn primary", onclick: () => guarded(async () => {
          await api("POST", "/api/report-schedules", { kind: sk.value, format: sf.value, language: sl.value, project_id: sp.value ? Number(sp.value) : null,
            frequency: fr.value, weekday: Number(wd.value), time_of_day: tm.value, recipients: rc.value.split(",").map((x) => x.trim()).filter(Boolean) });
          await reload();
        }) }, t("rp_new_schedule"))));
      }
      scheds.replaceChildren(...kids);
    }
    page.append(h("div", { class: "card" }, h("p", { class: "muted" }, t("rp_note")), h("div", { class: "grid-2" },
      field(t("rp_kind"), kind), field(t("rp_format"), format), field(t("rp_language"), language), field(t("rp_project"), project),
      field(t("rp_days"), days)), gen), h("div", { class: "card" }, runs), h("div", { class: "card" }, scheds));
    renderRuns(d.runs); renderScheds(d.schedules);
  }
})();
