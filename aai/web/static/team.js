/* The pages of an AI team: dashboard, project manager, task board, code integration, defects, messages and activity.
   Every number comes from the records of the team; a page asks for them again every few seconds. */
(() => {
  "use strict";
  const { h, api, t, teamWords: tr, label, num, fmt, ago, icon, pill, empty, toast, guarded, dialog, confirmed, ask, can, every, projectPicker, rowOpens, PAGES } = window.AAI;

  Object.assign(window.I18N.en, {
    g_team: "AI team", team: "Team dashboard", "team-manager": "Project manager", "team-board": "Task board", "team-code": "Code integration", "team-defects": "Team defects", "team-messages": "Messages and decisions", "team-activity": "Activity",
    "team-task": "Team task", "team-member": "Team member", "team-merge": "Merge request", "team-setup": "Set up an AI team",
    tm_none: "This project is developed by a single AI agent.", tm_none_text: "An AI team has members with separate roles who work on their own branches. The project keeps its files, tasks and history when you change it over.", tm_set_up: "Set up an AI team", tm_delivery: "Open the delivery",
    tm_members: "Members", tm_tasks: "Tasks", tm_working: "Working now", tm_done: "Finished tasks", tm_blocked: "Blocked or failed", tm_defects: "Open defects", tm_critical: "{n} critical", tm_progress: "Finished work", tm_dev: "Development", tm_test: "Testing",
    tm_progress_hint: "Finished work counts the size of completed tasks. A task that is still worked on counts nothing.", tm_plan_later: "The development and test tasks are planned when the user stories are approved.",
    tm_by_status: "Tasks by status", tm_by_role: "Tasks by role", tm_load: "Open work of each member", tm_load_hint: "Sum of the sizes of the tasks that are not finished", tm_trend: "Finished work over time", tm_defect_trend: "Open defects over time", tm_modules: "Modules: development and testing",
    tm_no_trend: "The first points appear when the team has worked for a while.", tm_no_modules: "Modules appear when the user stories are approved.", tm_as_table: "Show as a table", tm_time: "Time",
    tm_pause: "Pause the team", tm_resume: "Continue", tm_cancel: "Cancel the team", tm_reopen: "Open again", tm_report: "Progress report", tm_settings: "Settings", tm_hand_over: "Hand over to a single agent", tm_hand_over_q: "End the work of the team and let a single agent go on? You can then start a delivery on this project, for example to deploy it. The records of the team stay, and you can open the team again.", tm_cancel_q: "Cancel the work of the whole team? What is merged stays. You can open the team again.",
    tm_member: "Member", tm_role: "Role", tm_state: "State", tm_now: "Now", tm_finished: "Finished", tm_assigned: "Assigned", tm_last: "Last activity", tm_blockers: "Blockers", tm_nothing: "Nothing", tm_add_member: "Add a member",
    tm_parallel: "This PC runs {n} member(s) at the same time.", tm_parallel_more: "Workers: {w}. Places of the model: {s}.", tm_untested: "Nobody tests this project independently.", tm_untested_text: "The team waits: add a tester, or accept that the result goes to the main branch without independent tests.", tm_accept_untested: "Accept without tests",
    tm_untested_by: "{by} accepted the result without independent tests: {why}", tm_reason: "Write why this is acceptable (at least 10 characters)", tm_queue: "Decisions that wait for you", tm_all_good: "Nothing waits for you.",
    tm_areas: "Areas", tm_of: "{a} of {b} tasks", tm_waits: "Waits for a person", tm_approval: "Approval", tm_question: "Question of {who}", tm_late: "Late", tm_unassigned: "Tasks without a member", tm_failed_checks: "Failed builds and tests", tm_conflicts: "Merge conflicts", tm_critical_defects: "Critical defects",
    tm_timeline: "Plan and dependencies", tm_timeline_hint: "Tasks in one column can run side by side. A task starts when the tasks it needs are finished.", tm_step: "Step {n}", tm_after: "after {list}", tm_new_task: "Add a task", tm_due: "Due", tm_priority: "Priority", tm_priority_1: "1, first", tm_priority_5: "5, last",
    tm_task: "Task", tm_all_members: "All members", tm_all_modules: "All modules", tm_module: "Module", tm_filter: "Show", tm_nobody: "nobody", tm_title: "Title", tm_what: "What must be done", tm_for_role: "Role", tm_owner: "Member", tm_choose_pm: "The project manager chooses", tm_criteria: "Acceptance criteria, one in each line", tm_size: "Size (1 to 8)",
    tm_open_merges: "Open merge requests", tm_merged: "Merged", tm_ahead: "Commits not on {b} yet", tm_failed_now: "Failing branches", tm_merges: "Merge requests", tm_branch: "Branch", tm_target: "Into", tm_review_by: "Review", tm_check: "Build and tests", tm_changed: "Changed", tm_no_merges: "The first merge request appears when a member finishes a task.",
    tm_checks: "Builds, tests and scans", tm_commits: "Commits on {b}", tm_flow: "{f} holds one task, {i} is the integration branch, {m} is the main branch. Nothing is merged before its build and tests pass and somebody other than the author accepts it.", tm_reused: "same files as before",
    tm_severity: "Severity", tm_defect: "Defect", tm_found_in: "Found in", tm_reporter: "Reported by", tm_assignee: "Corrected by", tm_fix: "Correction", tm_accept: "Accept as a risk", tm_accept_q: "Why is this risk acceptable? The reason is kept with your name (at least 10 characters).", tm_accepted: "Accepted as a risk by {by}: {why}", tm_no_defects: "The testers have not reported a defect.",
    tm_defect_flow: "A tester reports a defect. The developer of the module corrects it on a branch. The tester runs the test again. Only then the defect is closed. An open critical defect stops the completion.", tm_verify: "Verified", tm_reopen_defect: "Open again", tm_reject_defect: "Not a defect", tm_reject_q: "Why is it not a defect? (at least 10 characters)", tm_page_defects: "All defects of the project",
    tm_asks: "Questions for you", tm_answer: "Answer", tm_answer_q: "Your answer to {who}", tm_write: "Write to the team", tm_to: "To", tm_everyone: "Everyone", tm_send: "Send", tm_messages: "Messages", tm_decisions: "Decisions", tm_no_messages: "The members have not written yet.", tm_no_decisions: "No decision is recorded yet.", tm_sent: "Sent. They read it with their next task.",
    tm_no_activity: "Nothing has happened yet.", tm_more: "Show older entries", tm_wait_answer: "waits for an answer", tm_owner_word: "you", tm_works: "An AI team works on this project", tm_works_text: "Its plan, tasks, merges and defects are on the pages of the team. Earlier deliveries stay below.",
  });
  Object.assign(window.I18N.ar, {
    g_team: "فريق الذكاء الاصطناعي", team: "لوحة الفريق", "team-manager": "مدير المشروع", "team-board": "لوحة المهام", "team-code": "تكامل الشفرة", "team-defects": "عيوب الفريق", "team-messages": "الرسائل والقرارات", "team-activity": "النشاط",
    "team-task": "مهمة الفريق", "team-member": "عضو الفريق", "team-merge": "طلب الدمج", "team-setup": "إعداد فريق ذكاء اصطناعي",
    tm_none: "يطوّر هذا المشروع وكيل ذكاء اصطناعي واحد.", tm_none_text: "يضم فريق الذكاء الاصطناعي أعضاء بأدوار منفصلة يعملون على فروعهم. يحتفظ المشروع بملفاته ومهامه وسجله عند تحويله.", tm_set_up: "إعداد فريق ذكاء اصطناعي", tm_delivery: "فتح التسليم",
    tm_members: "الأعضاء", tm_tasks: "المهام", tm_working: "يعملون الآن", tm_done: "المهام المنتهية", tm_blocked: "متوقفة أو فاشلة", tm_defects: "العيوب المفتوحة", tm_critical: "{n} حرجة", tm_progress: "العمل المنجز", tm_dev: "التطوير", tm_test: "الاختبار",
    tm_progress_hint: "يحسب العمل المنجز حجم المهام المكتملة. المهمة التي ما زالت قيد العمل لا تُحسب.", tm_plan_later: "تُخطط مهام التطوير والاختبار عند الموافقة على قصص المستخدمين.",
    tm_by_status: "المهام حسب الحالة", tm_by_role: "المهام حسب الدور", tm_load: "العمل المفتوح لكل عضو", tm_load_hint: "مجموع أحجام المهام غير المنتهية", tm_trend: "العمل المنجز مع الوقت", tm_defect_trend: "العيوب المفتوحة مع الوقت", tm_modules: "الوحدات: التطوير والاختبار",
    tm_no_trend: "تظهر النقاط الأولى بعد أن يعمل الفريق فترة.", tm_no_modules: "تظهر الوحدات عند الموافقة على قصص المستخدمين.", tm_as_table: "عرض كجدول", tm_time: "الوقت",
    tm_pause: "إيقاف الفريق مؤقتاً", tm_resume: "متابعة", tm_cancel: "إلغاء الفريق", tm_reopen: "فتح من جديد", tm_report: "تقرير التقدم", tm_settings: "الإعدادات", tm_hand_over: "تسليم إلى وكيل واحد", tm_hand_over_q: "هل تريد إنهاء عمل الفريق ليتابع وكيل واحد؟ يمكنك بعدها بدء عملية تسليم لهذا المشروع، مثلاً لنشره. تبقى سجلات الفريق ويمكنك فتح الفريق من جديد.", tm_cancel_q: "هل تريد إلغاء عمل الفريق كله؟ يبقى ما تم دمجه. يمكنك فتح الفريق من جديد.",
    tm_member: "العضو", tm_role: "الدور", tm_state: "الحالة", tm_now: "الآن", tm_finished: "المنجز", tm_assigned: "المسند", tm_last: "آخر نشاط", tm_blockers: "العوائق", tm_nothing: "لا شيء", tm_add_member: "إضافة عضو",
    tm_parallel: "يشغّل هذا الجهاز {n} من الأعضاء في الوقت نفسه.", tm_parallel_more: "العاملون: {w}. أماكن النموذج: {s}.", tm_untested: "لا أحد يختبر هذا المشروع باستقلالية.", tm_untested_text: "ينتظر الفريق: أضف مختبراً، أو اقبل أن تصل النتيجة إلى الفرع الرئيسي دون اختبارات مستقلة.", tm_accept_untested: "قبول دون اختبارات",
    tm_untested_by: "قبل {by} النتيجة دون اختبارات مستقلة: {why}", tm_reason: "اكتب لماذا هذا مقبول (10 أحرف على الأقل)", tm_queue: "قرارات تنتظرك", tm_all_good: "لا شيء ينتظرك.",
    tm_areas: "المجالات", tm_of: "{a} من {b} مهام", tm_waits: "ينتظر شخصاً", tm_approval: "موافقة", tm_question: "سؤال من {who}", tm_late: "متأخرة", tm_unassigned: "مهام بلا عضو", tm_failed_checks: "عمليات بناء واختبارات فاشلة", tm_conflicts: "تعارضات الدمج", tm_critical_defects: "العيوب الحرجة",
    tm_timeline: "الخطة والاعتماديات", tm_timeline_hint: "يمكن أن تجري مهام العمود الواحد جنباً إلى جنب. تبدأ المهمة عندما تنتهي المهام التي تحتاجها.", tm_step: "الخطوة {n}", tm_after: "بعد {list}", tm_new_task: "إضافة مهمة", tm_due: "الاستحقاق", tm_priority: "الأولوية", tm_priority_1: "1، الأولى", tm_priority_5: "5، الأخيرة",
    tm_task: "المهمة", tm_all_members: "كل الأعضاء", tm_all_modules: "كل الوحدات", tm_module: "الوحدة", tm_filter: "عرض", tm_nobody: "لا أحد", tm_title: "العنوان", tm_what: "ما يجب إنجازه", tm_for_role: "الدور", tm_owner: "العضو", tm_choose_pm: "يختار مدير المشروع", tm_criteria: "معايير القبول، واحد في كل سطر", tm_size: "الحجم (1 إلى 8)",
    tm_open_merges: "طلبات الدمج المفتوحة", tm_merged: "المدمجة", tm_ahead: "التزامات ليست على {b} بعد", tm_failed_now: "فروع فاشلة", tm_merges: "طلبات الدمج", tm_branch: "الفرع", tm_target: "إلى", tm_review_by: "المراجعة", tm_check: "البناء والاختبارات", tm_changed: "التغيير", tm_no_merges: "يظهر أول طلب دمج عندما ينهي عضو مهمة.",
    tm_checks: "البناء والاختبارات والفحوص", tm_commits: "الالتزامات على {b}", tm_flow: "يحمل {f} مهمة واحدة، و{i} هو فرع التكامل، و{m} هو الفرع الرئيسي. لا يُدمج شيء قبل نجاح بنائه واختباراته وقبوله من شخص غير كاتبه.", tm_reused: "الملفات نفسها كما سبق",
    tm_severity: "الخطورة", tm_defect: "العيب", tm_found_in: "وُجد في", tm_reporter: "أبلغ عنه", tm_assignee: "يصححه", tm_fix: "التصحيح", tm_accept: "قبول كمخاطرة", tm_accept_q: "لماذا هذه المخاطرة مقبولة؟ يُحفظ السبب مع اسمك (10 أحرف على الأقل).", tm_accepted: "قبله {by} كمخاطرة: {why}", tm_no_defects: "لم يبلغ المختبرون عن أي عيب.",
    tm_defect_flow: "يبلغ المختبر عن العيب. يصححه مطور الوحدة على فرع. يعيد المختبر الاختبار. عندها فقط يُغلق العيب. العيب الحرج المفتوح يوقف الإنهاء.", tm_verify: "تم التحقق", tm_reopen_defect: "فتح من جديد", tm_reject_defect: "ليس عيباً", tm_reject_q: "لماذا ليس عيباً؟ (10 أحرف على الأقل)", tm_page_defects: "كل عيوب المشروع",
    tm_asks: "أسئلة لك", tm_answer: "إجابة", tm_answer_q: "إجابتك إلى {who}", tm_write: "الكتابة إلى الفريق", tm_to: "إلى", tm_everyone: "الجميع", tm_send: "إرسال", tm_messages: "الرسائل", tm_decisions: "القرارات", tm_no_messages: "لم يكتب الأعضاء بعد.", tm_no_decisions: "لا يوجد قرار مسجل بعد.", tm_sent: "تم الإرسال. يقرؤونها مع مهمتهم التالية.",
    tm_no_activity: "لم يحدث شيء بعد.", tm_more: "عرض إدخالات أقدم", tm_wait_answer: "ينتظر إجابة", tm_owner_word: "أنت", tm_works: "يعمل فريق ذكاء اصطناعي على هذا المشروع", tm_works_text: "خطته ومهامه وعمليات الدمج والعيوب في صفحات الفريق. تبقى عمليات التسليم السابقة أدناه.",
  });
  const ltr = (...x) => h("bdi", { dir: "ltr" }, x);
  const fill = (key, values) => Object.entries(values).reduce((s, [k, v]) => s.replace(`{${k}}`, () => v), t(key));
  const manage = () => can("task.create"), OPEN_DEFECT = ["open", "in_progress", "fixed"];
  const link = (kind, id, text, extra) => h("a", { href: `#/team-${kind}/${id}`, ...extra }, text);
  const roleOf = (key, names) => tr((names || {})[key] || label(key));
  const percentBar = (n, name) => h("div", { class: "tm-percent" }, h("progress", { max: 100, value: n, "aria-label": name }), h("b", { dir: "ltr" }, `${num(n)}%`));
  const card = (title, testid, ...kids) => h("section", { class: "card", testid }, title ? h("h3", {}, title) : null, kids);
  const grid = (cols, rows, testid, none) => (rows.length ? h("div", { class: "table-wrap" }, h("table", { testid }, h("thead", {}, h("tr", {}, cols.map((c) => h("th", {}, c)))), h("tbody", {}, rows))) : h("p", { class: "muted" }, none));
  const stat = (key, value, note, tone, href) => h(href ? "a" : "div", { class: `stat ${tone || ""}`, testid: `team-stat-${key}`, href }, h("div", { class: "label" }, t(`tm_${key}`)), h("div", { class: "value" }, value), note ? h("div", { class: "muted small" }, note) : null);

  /* Draws what a page shows, and again when the records changed. What the person opened, scrolled or types stays. */
  async function live(box, load, draw, ms = 5000) {
    let last = "";
    const show = async (force) => {
      const data = await load(), text = JSON.stringify(data);
      const typing = box.contains(document.activeElement) && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
      if (!force && (text === last || typing || document.querySelector("dialog[open]"))) return;
      const opened = new Set([...box.querySelectorAll("details[open][data-key]")].map((x) => x.dataset.key)), lanes = [...box.querySelectorAll("[data-scroll]")].map((x) => [x.dataset.scroll, x.scrollLeft, x.scrollTop]);
      last = text;
      box.replaceChildren(...[draw(data, () => show(true))].flat(Infinity).filter(Boolean));
      box.querySelectorAll("details[data-key]").forEach((x) => { if (opened.has(x.dataset.key)) x.open = true; });
      for (const [key, left, top] of lanes) { const x = box.querySelector(`[data-scroll="${key}"]`); if (x) { x.scrollLeft = left; x.scrollTop = top; } }
    };
    await show(true);
    every(ms, () => show(false));
    return () => show(true);
  }
  const act = (again, fn) => guarded(async () => { if (await fn() !== false) await again(); });

  /* A page of one project. Without a team it says so, and offers to set one up. */
  function teamPage(page, path, draw, ms) {
    return projectPicker(page, async (pid, body) => {
      const box = h("div", { class: "tm" });
      body.append(box);
      const first = await api("GET", `/api/projects/${pid}/team`);
      if (first.mode !== "team") {
        box.append(h("section", { class: "card", testid: "team-none" }, h("h3", {}, t("tm_none")), h("p", { class: "muted" }, t("tm_none_text")),
          h("div", { class: "row" }, manage() ? h("a", { class: "btn primary", href: `#/team-setup/${pid}`, testid: "team-set-up" }, t("tm_set_up")) : null, h("a", { class: "btn", href: "#/pipeline" }, t("tm_delivery")))));
        return;
      }
      await live(box, () => api("GET", `/api/projects/${pid}/team${path}`), (d, again) => draw(d, again, pid), ms);
    });
  }

  // ---------------- charts ----------------
  /* Bars with their number beside them: the length says how much, the colour only whether it is good or bad. */
  function bars(rows, testid) {
    const top = Math.max(1, ...rows.map((r) => r.n));
    return h("ul", { class: "tm-bars", testid }, rows.map((r) => h("li", { title: `${r.name}: ${num(r.n)}` }, h("span", { class: "tm-bar-name", dir: "auto" }, r.href ? h("a", { href: r.href }, r.name) : r.name),
      h("span", { class: "tm-bar" }, h("span", { class: r.tone || null, style: `width:${(100 * r.n) / top}%` })), h("span", { class: "tm-bar-n" }, r.text || num(r.n)))));
  }
  /* A line over time. The pointer or the arrow keys show the nearest point; the table below holds the same numbers. */
  function line(points, key, title, { max, unit = "", testid }) {
    const name = h("h4", {}, title);
    if (points.length < 2) return h("div", {}, name, h("p", { class: "muted" }, t("tm_no_trend")));
    const W = 600, H = 120, ns = "http://www.w3.org/2000/svg", at = points.map((p) => Date.parse(p.at)), from = at[0], span = Math.max(1, at.at(-1) - from), top = max || Math.max(1, ...points.map((p) => p[key] || 0));
    const rtl = document.documentElement.dir === "rtl", x = (i) => { const v = (at[i] - from) / span; return (rtl ? 1 - v : v) * W; }, y = (i) => H - ((points[i][key] || 0) / top) * (H - 6);
    const svg = document.createElementNS(ns, "svg"), path = document.createElementNS(ns, "path");
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("preserveAspectRatio", "none"); svg.setAttribute("aria-hidden", "true");
    // The number holds until it changes, so the line goes in steps.
    path.setAttribute("d", points.map((p, i) => (i ? `H${x(i).toFixed(1)}V${y(i).toFixed(1)}` : `M${x(0).toFixed(1)} ${y(0).toFixed(1)}`)).join("")); path.setAttribute("vector-effect", "non-scaling-stroke");
    svg.append(path);
    const tip = h("div", { class: "chart-tip", hidden: true, role: "status" }), cross = h("span", { class: "tm-cross", hidden: true }), dot = h("span", { class: "tm-dot", hidden: true });
    let now = points.length - 1;
    const say = (i) => { now = Math.max(0, Math.min(points.length - 1, i)); const left = (100 * x(now)) / W; tip.replaceChildren(h("b", {}, `${num(points[now][key] || 0)}${unit}`), h("span", {}, fmt(points[now].at))); tip.hidden = cross.hidden = dot.hidden = false;
      cross.style.left = dot.style.left = `${left}%`; dot.style.top = `${(100 * y(now)) / H}%`; tip.style.left = `${Math.min(Math.max(0, (left / 100) * plot.clientWidth - tip.offsetWidth / 2), plot.clientWidth - tip.offsetWidth)}px`; };
    const hide = () => { tip.hidden = cross.hidden = dot.hidden = true; };
    const plot = h("div", { class: "tm-line", tabindex: 0, role: "img", testid, "aria-label": `${title}: ${num(points.at(-1)[key] || 0)}${unit}`, onpointermove: (e) => { const b = plot.getBoundingClientRect(), px = ((e.clientX - b.left) / b.width) * W; let best = 0; points.forEach((p, i) => { if (Math.abs(x(i) - px) < Math.abs(x(best) - px)) best = i; }); say(best); },
      onpointerleave: hide, onblur: hide, onfocus: () => say(now), onkeydown: (e) => { const by = { ArrowLeft: rtl ? 1 : -1, ArrowRight: rtl ? -1 : 1 }[e.key]; if (by) { e.preventDefault(); say(now + by); } } }, svg, cross, dot, tip);
    return h("div", {}, name, h("div", { class: "tm-axis small muted", dir: "ltr" }, `${num(top)}${unit}`), plot, h("div", { class: "tm-ends small muted" }, h("span", {}, fmt(points[0].at)), h("span", {}, fmt(points.at(-1).at))),
      h("details", { "data-key": `table-${key}` }, h("summary", { class: "small" }, t("tm_as_table")), h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, t("tm_time")), h("th", { class: "num" }, title))), h("tbody", {}, points.map((p) => h("tr", {}, h("td", { "data-sort": p.at }, fmt(p.at)), h("td", { class: "num" }, num(p[key] || 0)))))))));
  }

  // ---------------- parts that several pages use ----------------
  function teamHead(team, pid, again, title) {
    const over = ["completed", "cancelled"].includes(team.status);
    const post = (action) => act(again, async () => { if (["cancel", "hand_over"].includes(action) && !await confirmed(t(`tm_${action}_q`), t(`tm_${action}`))) return false; await api("POST", `/api/projects/${pid}/team/control`, { action }); return true; });
    const button = (action, cls) => h("button", { class: `btn small ${cls || ""}`, testid: `team-${action}`, onclick: () => post(action) }, t(`tm_${action}`));
    return h("section", { class: "card", testid: "team-head" }, h("div", { class: "card-head" }, h("h3", {}, title), pill(team.status), h("span", { class: "spacer" }),
      h("div", { class: "row" }, h("a", { class: "btn small", href: `/api/projects/${pid}/team/report`, download: "", testid: "team-report" }, t("tm_report")),
        manage() ? [h("button", { class: "btn small", testid: "team-settings", onclick: () => settings(team, pid, again) }, t("tm_settings")), team.status === "running" ? button("pause") : null, team.status === "paused" ? button("resume", "primary") : null, team.status === "completed" && !team.handed_over ? button("hand_over") : null,
          over ? button("reopen") : button("cancel", "danger")] : null)),
    team.message ? h("p", { dir: "auto", testid: "team-message" }, tr(team.message)) : null, team.planned ? null : h("p", { class: "muted small" }, t("tm_plan_later")),
    team.asks_untested ? h("div", { class: "notice", role: "alert", testid: "team-untested" }, h("b", {}, t("tm_untested")), " ", t("tm_untested_text"), manage() ? h("div", { class: "row" }, h("button", { class: "btn small", testid: "accept-untested", onclick: () => act(again, async () => { const reason = await ask(t("tm_reason")); if (!reason) return false; await api("POST", `/api/projects/${pid}/team/accept-untested`, { reason }); return true; }) }, t("tm_accept_untested"))) : null) : null,
    team.untested ? h("p", { class: "muted", dir: "auto" }, fill("tm_untested_by", { by: team.untested.by, why: team.untested.reason })) : null);
  }
  function settings(team, pid, again) {
    const now = team.settings, check = (name, key) => h("label", { class: "check" }, h("input", { type: "checkbox", name, checked: Boolean(now[name]), testid: `team-setting-${name}` }), h("span", {}, t(key)));
    const f = h("form", {}, check("owner_merges", "tw_owner_merges"), check("rebalance", "tw_rebalance"), h("div", { class: "fields" }, h("label", {}, h("span", {}, t("tw_rounds")), h("input", { name: "max_rounds", type: "number", min: 1, max: 10, value: now.max_rounds, testid: "team-setting-max_rounds" })),
      h("label", {}, h("span", {}, t("tw_notify")), h("select", { name: "notify", testid: "team-setting-notify" }, ["important", "all"].map((x) => h("option", { value: x, selected: now.notify === x }, t(`tw_notify_${x}`)))))), h("div", { class: "row end" }, h("button", { class: "btn primary", type: "submit", testid: "team-settings-save" }, t("save"))));
    const win = dialog(t("tw_settings"), f, "team-settings-dialog");
    f.addEventListener("submit", (e) => { e.preventDefault(); act(again, async () => { const v = new FormData(f); await api("POST", `/api/projects/${pid}/team/settings`, { owner_merges: v.has("owner_merges"), rebalance: v.has("rebalance"), max_rounds: Number(v.get("max_rounds")), notify: v.get("notify") }); win.close(); }); });
  }
  const taskLine = (x) => h("li", { testid: `line-${x.code}` }, link("task", x.id, `${x.code} ${tr(x.title)}`, { dir: "auto" }), " ", pill(x.status), h("span", { class: "muted small", dir: "auto" }, ` ${x.member || t("tm_nobody")}${x.blocked_reason ? ` · ${x.blocked_reason.slice(0, 300)}` : ""}`));
  function memberTable(d, testid) {
    return grid([t("tm_member"), t("tm_role"), t("tm_state"), t("tm_now"), t("tm_finished"), t("tm_tasks"), t("tm_blockers"), t("tm_last")], d.members.map((m) => h("tr", { ...rowOpens(() => { location.hash = `#/team-member/${m.id}`; }), testid: `member-row-${m.code}` },
      h("td", {}, link("member", m.id, m.code, { dir: "ltr" }), m.name !== m.code ? h("div", { class: "muted small", dir: "auto" }, m.name) : null), h("td", {}, tr(m.role_name), h("div", { class: "muted small", dir: "auto" }, tr(m.specialization))), h("td", {}, pill(m.state)),
      h("td", { dir: "auto" }, m.current ? [link("task", m.current.task_id, m.current.code), h("div", { class: "small" }, `${m.current.kind === "work" ? "" : `${label(m.current.kind)}: `}${tr(m.current.title)}`)] : h("span", { class: "muted" }, t("tm_nothing"))),
      h("td", { class: "tm-cell", "data-sort": m.progress }, percentBar(m.progress, m.code)), h("td", { "data-sort": m.assigned }, ltr(`${num(m.completed)} / ${num(m.assigned)}`)), h("td", { class: "small", dir: "auto" }, m.blockers.length ? m.blockers.map((b) => h("div", {}, b.slice(0, 160))) : "—"), h("td", { "data-sort": m.last_activity_at || "" }, m.last_activity_at ? ago(m.last_activity_at) : "—"))), testid, "");
  }
  async function addMember(pid, again) {
    const roles = await window.AAI.teamRoles();
    const f = h("form", {}, h("div", { class: "fields" }, h("label", {}, h("span", {}, t("tw_role")), h("select", { name: "role", testid: "new-member-role" }, roles.map((r) => h("option", { value: r.key }, tr(r.name))))), h("label", {}, h("span", {}, t("tw_id")), h("input", { name: "code", dir: "ltr", maxlength: 20, placeholder: "DEV-03", testid: "new-member-code" })),
      h("label", {}, h("span", {}, t("tw_member_name")), h("input", { name: "name", maxlength: 80, testid: "new-member-name" })), h("label", {}, h("span", {}, t("tw_specialization")), h("input", { name: "specialization", maxlength: 120 }))), h("div", { class: "row end" }, h("button", { class: "btn primary", type: "submit", testid: "new-member-save" }, t("save"))));
    const win = dialog(t("tm_add_member"), f, "member-dialog");
    f.addEventListener("submit", (e) => { e.preventDefault(); act(again, async () => { await api("POST", `/api/projects/${pid}/team/members`, Object.fromEntries(new FormData(f))); win.close(); }); });
  }
  async function addTask(pid, again) {
    const [roles, b] = await Promise.all([window.AAI.teamRoles(), api("GET", `/api/projects/${pid}/team/board`)]);
    const f = h("form", { testid: "team-task-form" }, h("label", {}, h("span", {}, t("tm_title")), h("input", { name: "title", required: true, minlength: 5, maxlength: 300, testid: "new-task-title" })), h("label", {}, h("span", {}, t("tm_what")), h("textarea", { name: "description", rows: 4, maxlength: 8000, testid: "new-task-description" })),
      h("div", { class: "fields" }, h("label", {}, h("span", {}, t("tm_for_role")), h("select", { name: "role", testid: "new-task-role" }, roles.map((r) => h("option", { value: r.key, selected: r.key === "developer" }, tr(r.name))))), h("label", {}, h("span", {}, t("tm_owner")), h("select", { name: "member_id", testid: "new-task-member" }, h("option", { value: "" }, t("tm_choose_pm")), b.members.map((m) => h("option", { value: m.id }, m.code)))),
        h("label", {}, h("span", {}, t("tm_module")), h("input", { name: "module", maxlength: 200, list: "tm-modules" }), h("datalist", { id: "tm-modules" }, [...new Set(b.tasks.map((x) => x.module).filter(Boolean))].map((x) => h("option", { value: x })))), prioritySelect(3, { name: "priority" }), h("label", {}, h("span", {}, t("tm_size")), h("input", { name: "weight", type: "number", min: 1, max: 8, value: 2 }))),
      h("label", {}, h("span", {}, t("tm_criteria")), h("textarea", { name: "criteria", rows: 3 })), h("div", { class: "row end" }, h("button", { class: "btn primary", type: "submit", testid: "new-task-save" }, t("save"))));
    const win = dialog(t("tm_new_task"), f, "team-task-dialog");
    f.addEventListener("submit", (e) => { e.preventDefault(); act(again, async () => { const v = Object.fromEntries(new FormData(f)); await api("POST", `/api/projects/${pid}/team/tasks`, { ...v, member_id: v.member_id ? Number(v.member_id) : null, priority: Number(v.priority), weight: Number(v.weight), criteria: v.criteria.split("\n").map((x) => x.trim()).filter(Boolean) }); win.close(); }); });
  }
  const prioritySelect = (value, attrs) => h("label", {}, h("span", {}, t("tm_priority")), h("select", attrs, [1, 2, 3, 4, 5].map((n) => h("option", { value: n, selected: n === value }, n === 1 || n === 5 ? t(`tm_priority_${n}`) : num(n)))));

  // ---------------- dashboard ----------------
  const TONE = { completed: "good", blocked: "bad", failed: "bad", changes_requested: "warn", cancelled: "quiet" };
  PAGES.team = (page) => teamPage(page, "", (d, again, pid) => {
    const c = d.counts, working = (c.states.working || 0), stuck = (c.by_status.blocked || 0) + (c.by_status.failed || 0), busy = d.members.filter((m) => m.assigned);
    return [teamHead(d.team, pid, again, t("team")),
      h("div", { class: "stats", testid: "team-stats" }, stat("progress", `${num(d.progress)}%`), stat("done", `${num(c.by_status.completed || 0)} / ${num(c.tasks)}`, null, "", "#/team-board"), stat("members", num(c.members), fill("tm_parallel", { n: num(d.parallel.really_parallel) })), stat("working", num(working), null, working ? "info" : ""),
        stat("blocked", num(stuck), null, stuck ? "bad" : "", "#/team-manager"), stat("defects", num(c.defects_open), c.defects_critical ? fill("tm_critical", { n: num(c.defects_critical) }) : null, c.defects_critical ? "bad" : "", "#/team-defects")),
      h("section", { class: "card", testid: "team-members" }, h("div", { class: "card-head" }, h("h3", {}, t("tm_members")), h("span", { class: "spacer" }), manage() ? h("button", { class: "btn small", testid: "member-new", onclick: () => guarded(() => addMember(pid, again)) }, t("tm_add_member")) : null), memberTable(d, "team-member-table"), h("p", { class: "muted small" }, fill("tm_parallel_more", { w: num(d.parallel.workers), s: num(d.parallel.model_slots) }))),
      h("div", { class: "grid-2" }, card(t("tm_by_status"), "chart-status", bars(Object.entries(c.by_status).map(([k, n]) => ({ name: label(k), n, tone: TONE[k] })), "bars-status")), card(t("tm_by_role"), "chart-role", bars(Object.entries(c.by_role).map(([k, n]) => ({ name: roleOf(k, c.role_names), n })), "bars-role")),
        card(t("tm_load"), "chart-load", h("p", { class: "muted small" }, t("tm_load_hint")), bars(busy.map((m) => ({ name: m.code, n: m.load, href: `#/team-member/${m.id}` })), "bars-load")),
        card(t("tm_modules"), "chart-modules", d.modules.length ? h("ul", { class: "tm-modules" }, d.modules.map((m) => h("li", {}, h("b", { dir: "auto" }, m.module), h("div", { class: "tm-pair" }, h("span", { class: "small" }, t("tm_dev")), percentBar(m.development, `${m.module}: ${t("tm_dev")}`)), h("div", { class: "tm-pair" }, h("span", { class: "small" }, t("tm_test")), percentBar(m.testing, `${m.module}: ${t("tm_test")}`))))) : h("p", { class: "muted" }, t("tm_no_modules"))),
        card(null, "chart-trend", line(d.trend, "progress", t("tm_trend"), { max: 100, unit: "%", testid: "line-progress" }), h("p", { class: "muted small" }, t("tm_progress_hint"))), card(null, "chart-defects", line(d.trend, "defects_open", t("tm_defect_trend"), { testid: "line-defects" })))];
  });

  // ---------------- project manager ----------------
  PAGES["team-manager"] = (page) => teamPage(page, "/manager", (d, again, pid) => {
    const waits = [...d.approvals.map((a) => h("li", {}, h("b", {}, `${t("tm_approval")}: `), h("a", { href: `#/approvals/${a.id}`, dir: "auto" }, a.title), h("span", { class: "muted small" }, ` ${ago(a.requested_at)}`))),
      ...d.questions.map((q) => h("li", {}, h("b", {}, `${fill("tm_question", { who: q.sender })}: `), h("a", { href: "#/team-messages", dir: "auto" }, q.body.slice(0, 200))))];
    const list = (key, rows, testid) => (rows.length ? card(`${t(`tm_${key}`)} (${num(rows.length)})`, testid, h("ul", { class: "tm-list" }, rows)) : null);
    const steps = [...new Set(d.timeline.map((x) => x.step))].sort((a, b) => a - b);
    return [teamHead(d.team, pid, again, t("team-manager")), card(t("tm_queue"), "manager-waits", waits.length ? h("ul", { class: "tm-list" }, waits) : h("p", { class: "all-good" }, icon("check"), t("tm_all_good"))),
      h("div", { class: "grid-2" }, card(t("tm_areas"), "manager-areas", h("ul", { class: "tm-modules" }, d.areas.map((a) => h("li", {}, h("div", { class: "tm-pair" }, h("span", {}, label(a.area)), percentBar(a.progress, label(a.area))), h("span", { class: "muted small" }, fill("tm_of", { a: num(a.completed), b: num(a.tasks) })))))),
        card(t("tm_load"), "manager-load", bars(d.members.map((m) => ({ name: m.code, n: m.load, href: `#/team-member/${m.id}`, text: `${num(m.load)} · ${label(m.state)}` })))),
        list("blocked", d.blockers.map(taskLine), "manager-blockers"), list("late", d.late.map(taskLine), "manager-late"), list("unassigned", d.unassigned.map(taskLine), "manager-unassigned"),
        list("failed_checks", d.failed_checks.map((c) => h("li", {}, checkLink(c), " ", h("span", { class: "small", dir: "ltr" }, c.branch), " ", c.team_task_id ? link("task", c.team_task_id, c.code) : null, h("span", { class: "muted small" }, ` ${ago(c.finished_at || c.started_at)}`))), "manager-checks"),
        list("conflicts", d.conflicts.map((m) => h("li", {}, link("merge", m.id, `${m.code} ${tr(m.title)}`, { dir: "auto" }), h("div", { class: "small muted", dir: "ltr" }, m.conflicts.join(", ")))), "manager-conflicts"), list("critical_defects", d.critical_defects.map((x) => h("li", {}, h("a", { href: "#/team-defects", dir: "auto" }, `#${x.id} ${x.title}`), " ", pill(x.status))), "manager-defects")),
      h("section", { class: "card", testid: "manager-timeline" }, h("div", { class: "card-head" }, h("h3", {}, t("tm_timeline")), h("span", { class: "spacer" }), manage() ? h("button", { class: "btn small", testid: "team-task-new", onclick: () => guarded(() => addTask(pid, again)) }, t("tm_new_task")) : null), h("p", { class: "muted small" }, t("tm_timeline_hint")),
        h("div", { class: "tm-steps", "data-scroll": "steps", tabindex: 0, role: "region", "aria-label": t("tm_timeline") }, steps.map((n) => h("div", { class: "tm-step" }, h("h4", {}, fill("tm_step", { n: num(n) })), d.timeline.filter((x) => x.step === n).map((x) => h("a", { class: `task-card s-line-${{ completed: "succeeded", failed: "failed", blocked: "blocked" }[x.status] || x.status}`, href: `#/team-task/${x.id}`, testid: `plan-${x.code}` },
          h("div", { class: "t", dir: "auto" }, `${x.code} ${tr(x.title)}`), h("div", { class: "row" }, pill(x.status), h("span", { class: "small muted", dir: "ltr" }, x.member || t("tm_nobody"))), x.depends_on.length ? h("div", { class: "small muted" }, fill("tm_after", { list: x.depends_on.join(", ") })) : null, x.completed_at || x.started_at ? h("div", { class: "small muted" }, fmt(x.completed_at || x.started_at)) : null))))))];
  });

  // ---------------- board ----------------
  const shown = { member: "", module: "" };
  PAGES["team-board"] = (page) => teamPage(page, "/board", (d, again, pid) => {
    const holder = h("div"), modules = [...new Set(d.tasks.map((x) => x.module).filter(Boolean))].sort();
    if (!modules.includes(shown.module)) shown.module = "";
    if (!d.members.some((m) => String(m.id) === shown.member)) shown.member = "";
    const draw = () => {
      const rows = d.tasks.filter((x) => (!shown.member || String(x.member_id) === shown.member) && (!shown.module || x.module === shown.module));
      holder.replaceChildren(h("div", { class: "lanes tm-lanes", "data-scroll": "board", testid: "team-board" }, d.statuses.filter((s) => rows.some((x) => x.status === s) || ["ready", "in_progress", "pending_review", "completed"].includes(s)).map((s) => { const mine = rows.filter((x) => x.status === s);
        return h("section", { class: "lane", testid: `team-lane-${s}`, "aria-label": label(s) }, h("h3", {}, `${label(s)} (${num(mine.length)})`), h("div", { class: "lane-list", "data-scroll": `lane-${s}` }, mine.map((x) => h("a", { class: `task-card s-line-${{ completed: "succeeded", failed: "failed", blocked: "blocked" }[x.status] || x.status}`, href: `#/team-task/${x.id}`, testid: `card-${x.code}` },
          h("div", { class: "t", dir: "auto" }, `${x.code} ${tr(x.title)}`), h("div", { class: "row small" }, h("b", { dir: "ltr" }, x.member || t("tm_nobody")), x.module ? h("span", { class: "muted", dir: "auto" }, x.module) : null), x.late ? h("span", { class: "pill danger" }, `${t("tm_late")}: ${x.due_at}`) : null, x.merge && x.status !== "completed" ? h("div", { class: "small muted" }, `${t("team-merge")}: ${label(x.merge.status)}`) : null,
          x.blocked_reason && ["blocked", "failed"].includes(x.status) ? h("div", { class: "small error", dir: "auto" }, x.blocked_reason.slice(0, 180)) : null, h("progress", { max: 100, value: x.progress, "aria-label": `${x.code} ${num(x.progress)}%` })))));
      })));
    };
    const pick = (key, title, all, options) => h("label", { class: "inline" }, h("span", {}, title), h("select", { testid: `board-${key}`, onchange: (e) => { shown[key] = e.target.value; e.target.blur(); draw(); } }, h("option", { value: "" }, all), options.map(([v, text]) => h("option", { value: v, selected: shown[key] === String(v) }, text))));
    draw();
    return [h("div", { class: "card tm-tools" }, pill(d.team.status), pick("member", t("tm_member"), t("tm_all_members"), d.members.map((m) => [m.id, m.code])), modules.length ? pick("module", t("tm_module"), t("tm_all_modules"), modules.map((m) => [m, m])) : null, h("span", { class: "spacer" }), manage() ? h("button", { class: "btn small", testid: "team-task-new", onclick: () => guarded(() => addTask(pid, again)) }, t("tm_new_task")) : null), d.tasks.length ? holder : h("div", { class: "card" }, empty())];
  });

  // ---------------- code integration ----------------
  const checkLink = (c) => h("button", { class: "rn-link", type: "button", testid: `check-${c.id}`, onclick: () => guarded(async () => { const x = await api("GET", `/api/team/checks/${c.id}`); dialog(`${label(x.kind)} · ${x.branch}`, [h("p", {}, pill(x.status), " ", h("code", { dir: "ltr" }, x.command)), h("pre", { class: "ws-term tm-output", dir: "ltr", tabindex: 0 }, x.output || "—")], "check-dialog"); }) }, label(c.kind));
  const checkRow = (c) => h("tr", { testid: `check-row-${c.id}` }, h("td", {}, checkLink(c)), h("td", {}, pill(c.status), c.reused ? h("div", { class: "muted small" }, t("tm_reused")) : null), h("td", { class: "small" }, ltr(c.branch)), h("td", {}, c.team_task_id ? link("task", c.team_task_id, c.code) : "—"), h("td", { "data-sort": c.started_at }, fmt(c.finished_at || c.started_at)));
  const checkTable = (rows, testid) => grid([t("tm_check"), label("status"), t("tm_branch"), t("tm_task"), t("tm_time")], rows.map(checkRow), testid, t("tm_nothing"));
  const mergeRow = (m) => h("tr", { ...rowOpens(() => { location.hash = `#/team-merge/${m.id}`; }), testid: `merge-row-${m.id}` }, h("td", { dir: "auto" }, link("merge", m.id, `${m.code} ${tr(m.title)}`)), h("td", { class: "small" }, ltr(m.source)), h("td", {}, ltr(m.author || "—")), h("td", {}, pill(m.status)), h("td", {}, m.check ? pill(m.check.status) : "—"),
    h("td", {}, ltr(m.reviewer || "—"), m.verdict ? h("div", { class: "small muted" }, label(m.verdict)) : null), h("td", { class: "small" }, ltr(`+${num(m.additions)} −${num(m.deletions)}`)), h("td", { "data-sort": m.updated_at }, ago(m.updated_at)));
  const mergeTable = (rows, testid) => grid([t("tm_task"), t("tm_branch"), t("tm_member"), label("status"), t("tm_check"), t("tm_review_by"), t("tm_changed"), t("tm_last")], rows.map(mergeRow), testid, t("tm_no_merges"));
  PAGES["team-code"] = (page) => teamPage(page, "/code", (d, again, pid) => {
    const merged = d.merges.filter((m) => m.status === "merged").length, conflicts = d.merges.filter((m) => m.status === "conflict").length, failing = d.checks.filter((c) => c.latest && ["failed", "error"].includes(c.status)).length;
    const tile = (name, n, tone, testid) => h("div", { class: `stat ${tone || ""}`, testid }, h("div", { class: "label" }, name), h("div", { class: "value" }, num(n)));
    return [teamHead(d.team, pid, again, t("team-code")), d.error ? h("div", { class: "notice", role: "alert", dir: "auto" }, d.error) : null,
      h("div", { class: "stats" }, tile(t("tm_open_merges"), d.open, "", "code-open"), tile(t("tm_merged"), merged, "", "code-merged"), tile(t("tm_conflicts"), conflicts, conflicts ? "bad" : "", "code-conflicts"), tile(t("tm_failed_now"), failing, failing ? "bad" : "", "code-failing"), tile(fill("tm_ahead", { b: d.team.main_branch || "main" }), d.ahead, "", "code-ahead")),
      h("p", { class: "muted small" }, fill("tm_flow", { f: "feature/…", i: d.team.integration_branch, m: d.team.main_branch || "main" })), card(t("tm_merges"), "code-merges", mergeTable(d.merges, "merge-table")), card(t("tm_checks"), "code-checks", checkTable(d.checks, "check-table")),
      card(fill("tm_commits", { b: d.team.integration_branch }), "code-commits", d.commits.length ? commitList(d.commits) : h("p", { class: "muted" }, t("tm_nothing")))];
  });
  const commitList = (rows) => h("ul", { class: "tm-list" }, rows.map((c) => h("li", {}, h("code", { dir: "ltr" }, String(c.sha).slice(0, 8)), " ", h("span", { dir: "auto" }, c.subject || c.message), h("span", { class: "muted small", dir: "auto" }, ` ${c.author || ""} · ${fmt(c.at || c.date)}`))));

  // ---------------- defects ----------------
  function defectRow(x, again) {
    const settle = (status, question) => act(again, async () => { const note = question ? await ask(question) : ""; if (note === null) return false; await api("POST", `/api/defects/${x.id}/status`, { status, note }); return true; });
    const act_ = (key, fn, testid) => h("button", { class: "btn small", testid: `${testid}-${x.id}`, onclick: fn }, t(key));
    return h("tr", { testid: `defect-row-${x.id}` }, h("td", {}, h("b", { dir: "auto" }, `#${x.id} ${x.title}`), x.description ? h("details", { "data-key": `defect-${x.id}` }, h("summary", { class: "small" }, t("description")), h("p", { class: "small tm-text", dir: "auto" }, x.description)) : null, x.accepted_at ? h("div", { class: "small", dir: "auto" }, fill("tm_accepted", { by: x.accepted_by, why: x.accepted_reason })) : null),
      h("td", {}, pill(x.severity)), h("td", {}, pill(x.accepted_at ? "accepted_risk" : x.status)), h("td", {}, x.team_task_id ? link("task", x.team_task_id, x.task_code) : "—", x.module ? h("div", { class: "small muted", dir: "auto" }, x.module) : null), h("td", {}, ltr(x.reporter || "—")), h("td", {}, ltr(x.assignee || "—")),
      h("td", {}, x.fix_task ? [link("task", x.fix_task.id, x.fix_task.code), " ", pill(x.fix_task.status)] : "—"),
      h("td", {}, manage() && OPEN_DEFECT.includes(x.status) && !x.accepted_at ? h("div", { class: "row" }, x.status === "fixed" ? act_("tm_verify", () => settle("verified"), "defect-verify") : null, act_("tm_accept", () => act(again, async () => { const reason = await ask(t("tm_accept_q")); if (!reason) return false; await api("POST", `/api/team/defects/${x.id}/accept-risk`, { reason }); return true; }), "defect-accept"), act_("tm_reject_defect", () => settle("rejected", t("tm_reject_q")), "defect-reject")) : null));
  }
  const defectTable = (rows, again, testid) => grid([t("tm_defect"), t("tm_severity"), label("status"), t("tm_found_in"), t("tm_reporter"), t("tm_assignee"), t("tm_fix"), ""], rows.map((x) => defectRow(x, again)), testid, t("tm_no_defects"));
  PAGES["team-defects"] = (page) => teamPage(page, "/defects", (d, again, pid) => [teamHead(d.team, pid, again, t("team-defects")),
    h("div", { class: "stats" }, ["critical", "high", "medium", "low"].map((s) => h("div", { class: `stat ${s === "critical" && d.by_severity[s] ? "bad" : ""}`, testid: `defects-${s}` }, h("div", { class: "label" }, label(s)), h("div", { class: "value" }, num(d.by_severity[s] || 0))))),
    card(t("tm_defects"), "team-defects", h("p", { class: "muted small" }, t("tm_defect_flow")), defectTable(d.defects, again, "team-defect-table"), h("div", { class: "row" }, h("a", { class: "btn small", href: "#/defects" }, t("tm_page_defects"))))]);

  // ---------------- messages and decisions ----------------
  const messageItem = (m, again) => h("li", { testid: `message-${m.id}` }, h("div", { class: "tm-from" }, h("b", { dir: "ltr" }, `${m.sender} → ${m.recipient === "OWNER" ? t("tm_owner_word") : m.recipient === "ALL" ? t("tm_everyone") : m.recipient}`), h("span", { class: "pill" }, label(m.kind)), m.task_code ? link("task", m.team_task_id, m.task_code) : null, h("span", { class: "muted small" }, fmt(m.created_at)), m.status === "open" && ["question", "blocker", "interface_change"].includes(m.kind) ? h("span", { class: "pill warn" }, t("tm_wait_answer")) : null),
    h("p", { class: "tm-text", dir: "auto" }, m.body), manage() && m.status === "open" && ["question", "blocker", "interface_change"].includes(m.kind) ? h("button", { class: "btn small", testid: `answer-${m.id}`, onclick: () => act(again, async () => { const text = await ask(fill("tm_answer_q", { who: m.sender })); if (!text) return false; await api("POST", `/api/team/messages/${m.id}/answer`, { text }); return true; }) }, t("tm_answer")) : null);
  const messageList = (rows, again, testid) => (rows.length ? h("ul", { class: "tm-messages", testid }, rows.map((m) => messageItem(m, again))) : h("p", { class: "muted" }, t("tm_no_messages")));
  PAGES["team-messages"] = (page) => teamPage(page, "/messages", (d, again, pid) => {
    const text = h("textarea", { rows: 2, maxlength: 4000, "aria-label": t("tm_write"), testid: "note-text" }), to = h("select", { testid: "note-to" }, h("option", { value: "ALL" }, t("tm_everyone")), d.members.map((m) => h("option", { value: m }, m)));
    return [d.waiting.length ? card(`${t("tm_asks")} (${num(d.waiting.length)})`, "messages-waiting", messageList(d.waiting, again)) : null,
      manage() ? card(t("tm_write"), "note-form", h("label", {}, h("span", {}, t("tm_to")), to), text, h("div", { class: "row end" }, h("button", { class: "btn primary", testid: "note-send", onclick: () => act(again, async () => { if (text.value.trim().length < 3) { text.focus(); return false; } await api("POST", `/api/projects/${pid}/team/messages`, { to: to.value, text: text.value }); toast(t("tm_sent")); return true; }) }, t("tm_send")))) : null,
      h("div", { class: "grid-2" }, card(t("tm_messages"), "messages-all", messageList(d.messages, again, "message-list")), card(t("tm_decisions"), "messages-decisions", d.decisions.length ? h("ul", { class: "tm-messages" }, d.decisions.map((x) => h("li", {}, h("b", { dir: "auto" }, x.title), h("p", { class: "tm-text small", dir: "auto" }, x.body), h("span", { class: "muted small" }, `${x.author.replace(/^member:/, "")} · ${fmt(x.ts)}`)))) : h("p", { class: "muted" }, t("tm_no_decisions"))))];
  });

  // ---------------- activity ----------------
  const actionName = (a) => { const key = a.replace(/^team\./, "").replaceAll(".", "_"); return label(window.LABEL_EN[`act_${key}`] ? `act_${key}` : key); };
  const words = (x) => { const d = x.details || {}; return [d.task || d.code, d.title, d.member && d.member !== x.actor ? d.member : "", d.before && d.after ? `${label(d.before)} → ${label(d.after)}` : "", d.branch, d.reason || d.note].filter(Boolean).map((v) => String(v).slice(0, 220)).join(" · "); };
  const activityList = (rows) => (rows.length ? h("ol", { class: "timeline tm-activity", testid: "activity-list" }, rows.map((x) => h("li", {}, h("span", { class: "muted small" }, fmt(x.ts)), " ", h("b", { dir: "ltr" }, x.actor), " ", h("span", {}, actionName(x.action)), x.result && x.result !== "ok" ? [" ", pill(x.result)] : null, h("div", { class: "small", dir: "auto" }, words(x))))) : h("p", { class: "muted" }, t("tm_no_activity")));
  PAGES["team-activity"] = (page) => teamPage(page, "/activity", (rows, again, pid) => {
    const older = h("div");
    let last = rows.length ? rows.at(-1).id : 0;
    const more = h("button", { class: "btn small", hidden: rows.length < 100, testid: "activity-more", onclick: () => guarded(async () => { const next = await api("GET", `/api/projects/${pid}/team/activity?before=${last}`); older.append(activityList(next)); more.hidden = next.length < 100; if (next.length) last = next.at(-1).id; }) }, t("tm_more"));
    return card(t("team-activity"), "team-activity", activityList(rows), older, more);
  });

  window.AAI.teamParts = { fill, link, card, grid, percentBar, live, act, manage, prioritySelect, taskLine, mergeTable, checkTable, commitList, defectTable, messageList, activityList, bars, roleOf };
})();
