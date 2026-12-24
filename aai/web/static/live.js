/* What the agents do right now, on every screen that shows a project: run time, current activity and the last steps of
   each running task, how far each project is, and the switch for the "Fully automated" mode. */
(() => {
  "use strict";
  const A = window.AAI;
  const { S, h, api, t, label, num, pill, icon, fmt, toast, guarded, dialog, confirmed, can, every } = A;

  Object.assign(window.I18N.en, {
    lv_title: "Working now", lv_nobody: "No agent is working at the moment.", lv_run_time: "Run time", lv_for: "for", lv_step: "step",
    lv_attempt: "attempt", lv_recent: "Last steps", lv_open: "Open", lv_stages: "stages done", lv_paused_by: "The agents of this project are paused while {by} edits the code.",
    lv_resume: "Resume the agents", lv_resumed: "The agents continue", lv_waits: "Waits for a person", lv_stopping: "stopping", lv_no_pipeline: "No delivery pipeline yet",
    lv_starting: "is starting", lv_thinking: "The AI model is writing the next step", lv_testing: "is testing the application", lv_preparing: "is checking what it needs",
    lv_criteria: "is writing acceptance criteria", lv_test_cases: "is writing test cases", lv_designing: "is designing a screen", lv_reviewing: "is reviewing", lv_phase: "is working on",
    lv_t_read_file: "is reading", lv_t_write_file: "is writing", lv_t_edit_file: "is changing", lv_t_delete_file: "is deleting", lv_t_list_files: "is looking at the files",
    lv_t_search_code: "is searching for", lv_t_run_command: "is running", lv_t_save_artifact: "is saving the document", lv_t_finish: "is finishing", lv_t_other: "is using",
    au_title: "Approvals", au_change: "Change", au_save: "Save", au_production: "Also release to production without asking",
    au_production_hint: "Only a person with the role Release manager can allow this. Without it the pipeline stops before the production release and asks.",
    au_semi_automatic: "Ask at every step", au_fully_automatic: "Ask at stage approvals only", au_autopilot: "Fully automated (no approvals)",
    au_semi_automatic_hint: "A person approves every task and every stage.",
    au_fully_automatic_hint: "Tasks start by themselves. A person approves the requirements, stories, tests, design and releases.",
    au_autopilot_hint: "AAI goes from stage to stage by itself: requirements, stories, tests, design, technology, development, test server, sign-offs. Every automatic approval is recorded. Failed builds, tests and security checks still stop the work.",
    au_since: "allowed by {by} on {at}", au_live_on: "Production release: without asking", au_live_off: "Production release: asks a person", au_off: "This mode is not active: the person who allowed it no longer has the role. Switch it on again.",
    au_done: "Saved.", au_approved: "{n} waiting approvals were approved automatically.", au_sure: "AAI will release to production without asking anybody. Continue?", au_sure_yes: "Yes, release without asking",
  });
  Object.assign(window.I18N.ar, {
    lv_title: "العمل الجاري الآن", lv_nobody: "لا يعمل أي وكيل في الوقت الحالي.", lv_run_time: "مدة التشغيل", lv_for: "منذ", lv_step: "الخطوة",
    lv_attempt: "المحاولة", lv_recent: "آخر الخطوات", lv_open: "فتح", lv_stages: "مراحل مكتملة", lv_paused_by: "وكلاء هذا المشروع متوقفون مؤقتاً أثناء تعديل {by} للكود.",
    lv_resume: "استئناف عمل الوكلاء", lv_resumed: "يواصل الوكلاء العمل", lv_waits: "ينتظر أحد الأشخاص", lv_stopping: "جارٍ الإيقاف", lv_no_pipeline: "لا يوجد مسار تسليم بعد",
    lv_starting: "يبدأ العمل", lv_thinking: "يكتب نموذج الذكاء الاصطناعي الخطوة التالية", lv_testing: "يختبر التطبيق", lv_preparing: "يفحص المتطلبات",
    lv_criteria: "يكتب معايير القبول", lv_test_cases: "يكتب حالات الاختبار", lv_designing: "يصمم شاشة", lv_reviewing: "يراجع", lv_phase: "يعمل على",
    lv_t_read_file: "يقرأ", lv_t_write_file: "يكتب", lv_t_edit_file: "يعدّل", lv_t_delete_file: "يحذف", lv_t_list_files: "يستعرض الملفات",
    lv_t_search_code: "يبحث عن", lv_t_run_command: "يشغّل", lv_t_save_artifact: "يحفظ المستند", lv_t_finish: "ينهي العمل", lv_t_other: "يستخدم",
    au_title: "الموافقات", au_change: "تغيير", au_save: "حفظ", au_production: "الإطلاق إلى الإنتاج أيضاً دون سؤال",
    au_production_hint: "لا يسمح بذلك إلا من لديه دور مدير الإصدارات. وبدونه يتوقف المسار قبل الإطلاق إلى الإنتاج ويسأل.",
    au_semi_automatic: "السؤال عند كل خطوة", au_fully_automatic: "السؤال عند اعتماد المراحل فقط", au_autopilot: "تلقائي بالكامل (دون موافقات)",
    au_semi_automatic_hint: "يوافق شخص على كل مهمة وكل مرحلة.",
    au_fully_automatic_hint: "تبدأ المهام تلقائياً، ويعتمد شخص المتطلبات والقصص والاختبارات والتصميم والإصدارات.",
    au_autopilot_hint: "ينتقل النظام من مرحلة إلى أخرى بنفسه: المتطلبات والقصص والاختبارات والتصميم والتقنية والتطوير وخادم الاختبار والتأكيدات. تُسجَّل كل موافقة تلقائية. ويظل فشل البناء أو الاختبارات أو الفحص الأمني يوقف العمل.",
    au_since: "سمح به {by} بتاريخ {at}", au_live_on: "الإطلاق إلى الإنتاج: دون سؤال", au_live_off: "الإطلاق إلى الإنتاج: يُسأل شخص", au_off: "هذا الوضع غير مفعّل: لم يعد لدى من سمح به الدور المطلوب. يرجى تفعيله من جديد.",
    au_done: "تم الحفظ.", au_approved: "تمت الموافقة تلقائياً على {n} من الطلبات المنتظرة.", au_sure: "سيطلق النظام التطبيق إلى الإنتاج دون سؤال أحد. هل تريد المتابعة؟", au_sure_yes: "نعم، الإطلاق دون سؤال",
  });

  const clock = (s) => { const x = Math.max(0, Math.floor(s)), p = (n) => String(n).padStart(2, "0"); return x >= 3600 ? `${Math.floor(x / 3600)}:${p(Math.floor(x / 60) % 60)}:${p(x % 60)}` : `${p(Math.floor(x / 60))}:${p(x % 60)}`; };
  const KNOWN = new Set(["read_file", "write_file", "edit_file", "delete_file", "list_files", "search_code", "run_command", "save_artifact", "finish"]);
  const toolText = (tool) => (KNOWN.has(tool) ? t(`lv_t_${tool}`) : `${t("lv_t_other")} ${label(tool)}`);
  function doing(x) {
    if (x.status !== "running") return t("lv_stopping");
    if (x.doing === "tool") return toolText(x.tool);
    if (x.doing === "phase") return `${t("lv_phase")} ${label(x.phase)}`;
    return t(`lv_${x.doing}`);
  }
  /* pid: one project; null: all projects. The box asks the server every three seconds and counts the seconds itself. */
  function liveBox(pid, { quiet } = {}) {
    const el = h("div", { class: "card live", testid: "live-now" });
    let data = null, at = 0, seen = "";
    const ticks = [];
    const tick = () => { for (const [node, from] of ticks) node.textContent = clock(from + (Date.now() - at) / 1000); };
    const taskRow = (x, names) => {
      const run = h("b", { class: "live-time", dir: "ltr", testid: `live-time-${x.id}`, title: t("lv_run_time") }), since = h("span", { dir: "ltr" });
      ticks.push([run, x.run_seconds], [since, x.activity_seconds]);
      return h("li", { class: "live-task", testid: `live-task-${x.id}` }, h("span", { class: "live-dot", "aria-hidden": "true" }), h("div", { class: "live-main" },
        h("div", {}, pid ? null : h("span", { class: "muted small", dir: "auto" }, `${names.get(x.project_id) || ""} · `), h("a", { href: `#/workflow/${x.id}`, dir: "auto" }, `#${x.id} ${x.title}`)),
        h("div", { testid: `live-doing-${x.id}` }, x.doing === "thinking" && x.status === "running" ? null : h("span", {}, label(x.agent_id), " "), h("span", {}, doing(x)), x.target ? [" ", h("code", { dir: "auto" }, x.target)] : null,
          h("span", { class: "muted small" }, ` · ${t("lv_for")} `, since, x.step ? ` · ${t("lv_step")} ${num(x.step)}` : "", x.attempt > 1 ? ` · ${t("lv_attempt")} ${num(x.attempt)}` : "")),
        x.recent.length ? h("details", { "data-key": x.id }, h("summary", {}, t("lv_recent")), h("ol", { class: "live-steps" }, x.recent.map((r) => h("li", {}, h("time", { class: "muted small" }, fmt(r.at)), " ", toolText(r.tool), " ", r.target ? h("code", { dir: "auto" }, r.target) : null)))) : null),
      run);
    };
    const projectRow = (p) => {
      const pipe = p.pipeline, now = pipe && pipe.current;
      return h("li", { class: "live-project", testid: `live-project-${p.id}` },
        pid ? null : h("a", { href: `#/projects/${p.id}`, dir: "auto" }, p.name),
        pipe ? [h("progress", { max: pipe.total || 1, value: pipe.done, "aria-label": `${p.name}: ${t("lv_stages")}` }), h("a", { href: `#/pipeline/${pipe.id}`, class: "small" }, `${num(pipe.done)} / ${num(pipe.total)} ${t("lv_stages")}`),
          now ? h("span", { class: "small", dir: "auto" }, `${now.seq + 1}. ${now.title}`) : null, now ? pill(now.status) : pill(pipe.status)] : h("span", { class: "muted small" }, t("lv_no_pipeline")));
    };
    function draw() {
      const open = new Set([...el.querySelectorAll("details[open]")].map((x) => x.dataset.key));
      ticks.length = 0;
      const names = new Map(data.projects.map((p) => [p.id, p.name]));
      const held = data.projects.filter((p) => p.hold);
      el.replaceChildren(h("div", { class: "card-head" }, h("h3", {}, t("lv_title")), data.tasks.length ? h("span", { class: "pill s-running" }, num(data.tasks.length)) : null),
        ...held.map((p) => h("div", { class: "notice live-hold", testid: `live-hold-${p.id}` }, h("span", { dir: "auto" }, `${pid ? "" : `${p.name}: `}${t("lv_paused_by").replace("{by}", () => p.hold.by)}`), " ",
          can("project.write") && can("task.control") ? h("button", { class: "btn small primary", testid: `resume-agents-${p.id}`, onclick: () => guarded(async () => { await api("POST", `/api/projects/${p.id}/ws/release`); toast(t("lv_resumed")); await update(true); }) }, t("lv_resume")) : null)),
        data.tasks.length ? h("ul", { class: "live-list" }, data.tasks.map((x) => taskRow(x, names))) : h("p", { class: "muted" }, t("lv_nobody")),
        data.projects.length && !quiet ? h("ul", { class: "live-list live-projects" }, data.projects.map(projectRow)) : "");
      el.querySelectorAll("details").forEach((x) => { if (open.has(x.dataset.key)) x.open = true; });
    }
    async function update(force) {
      data = await api("GET", `/api/live${pid ? `?project_id=${pid}` : ""}`); at = Date.now();
      // Drawn again only when something else happened; the clocks run on.
      const sig = JSON.stringify([data.projects, data.tasks.map(({ run_seconds, activity_seconds, ...x }) => x)]);
      if (force || sig !== seen) { seen = sig; draw(); } else data.tasks.forEach((x, i) => { ticks[2 * i][1] = x.run_seconds; ticks[2 * i + 1][1] = x.activity_seconds; });
      tick();
      return data;
    }
    every(3000, () => (el.isConnected ? update() : null));
    every(1000, async () => { if (data && el.isConnected) tick(); });
    return { el, update };
  }

  // ---------------- who approves in a project ----------------
  const MODES = ["semi_automatic", "fully_automatic", "autopilot"], DECIDERS = ["administrator", "product_owner", "project_manager", "technical_lead"];
  const hasRole = (list) => ((S.user && S.user.roles) || []).some((r) => list.includes(r));
  /* A line with the project's mode and a button that opens the choice. ``p`` is GET /api/projects/{id}. */
  function approvalMode(p, changed) {
    const s = p.autopilot || {}, on = p.automation_mode === "autopilot";
    return h("div", { class: "approval-mode", testid: "approval-mode" }, h("div", {}, h("b", {}, `${t("au_title")}: `), h("span", { testid: "approval-mode-now" }, t(`au_${p.automation_mode}`)),
      on && s.on ? h("div", { class: "muted small" }, `${t("au_since").replace("{by}", () => s.by).replace("{at}", fmt(s.at))} · ${t(s.live ? "au_live_on" : "au_live_off")}`) : null,
      on && !s.on ? h("div", { class: "error" }, t("au_off")) : null),
    hasRole(DECIDERS) ? h("button", { class: "btn small", testid: "approval-mode-change", onclick: () => modeDialog(p, changed) }, t("au_change")) : null);
  }
  function modeDialog(p, changed) {
    const s = p.autopilot || {}, manager = hasRole(["release_manager"]);
    const live = h("input", { type: "checkbox", checked: !!s.live, disabled: !manager && !s.live, testid: "mode-production" });
    const liveBoxEl = h("div", { class: "mode-live" }, h("label", { class: "check" }, live, h("span", {}, t("au_production"))), h("p", { class: "muted small" }, t("au_production_hint")));
    const radios = MODES.map((m) => h("input", { type: "radio", name: "automation-mode", value: m, checked: m === p.automation_mode, testid: `mode-${m}`, onchange: () => show() }));
    const now = () => radios.find((r) => r.checked).value;
    const show = () => { liveBoxEl.hidden = now() !== "autopilot"; };
    const box = dialog(`${t("au_title")} · ${p.name}`, [h("div", { class: "modes" }, MODES.map((m, i) => h("label", { class: "mode" }, radios[i], h("span", {}, h("b", {}, t(`au_${m}`)), h("span", { class: "muted small" }, t(`au_${m}_hint`)))))), liveBoxEl,
      h("div", { class: "row end" }, h("button", { class: "btn primary", testid: "mode-save", onclick: () => guarded(async () => {
        const production = now() === "autopilot" && live.checked;
        if (production && !s.live && !await confirmed(t("au_sure"), t("au_sure_yes"))) return;
        const r = await api("POST", `/api/projects/${p.id}/automation`, { mode: now(), production });
        box.close(); toast(r.approved_now && r.approved_now.length ? t("au_approved").replace("{n}", num(r.approved_now.length)) : t("au_done"));
        changed();
      }) }, t("au_save")))], "mode-dialog");
    show();
  }
  Object.assign(window.AAI, { liveBox, approvalMode, clock });
})();
