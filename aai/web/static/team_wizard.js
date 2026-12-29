/* A new project in steps: what it is, who develops it (one AI agent or a team of AI agents), and for a team its members and
   a review. Nothing is stored before the last button. The same steps change an existing project over to a team. */
(() => {
  "use strict";
  const { h, api, t, teamWords: tr, label, num, icon, toast, guarded, dialog, confirmed, can, useProject, voiceInput, PAGES } = window.AAI;

  Object.assign(window.I18N.en, {
    tw_steps: "Steps of the new project", tw_step_info: "Project", tw_step_mode: "Who develops it", tw_step_roles: "Team size", tw_step_members: "Team members", tw_step_review: "Review",
    tw_next: "Next", tw_back: "Back", tw_step_of: "Step {a} of {b}", tw_info_hint: "Describe what the application must do. The first agent works from this text, so write the users, the screens and the rules you already know.",
    tw_more: "More about the project (optional)", tw_type: "Type of application", tw_domain: "Business domain", tw_domain_hint: "For example: transport, health, government services",
    tw_stack: "Technology stack", tw_stack_hint: "Frameworks or versions you need", tw_database: "Database", tw_complexity: "Expected complexity", tw_priority: "Priority", tw_no_choice: "No preference",
    tw_web: "Web application", tw_portal: "Public portal", tw_api: "Service or API", tw_admin: "Administration system", tw_mobile_web: "Mobile web application", tw_reporting: "Reporting system",
    tw_simple: "Simple", tw_medium: "Medium", tw_complex: "Complex", tw_low: "Low", tw_normal: "Normal", tw_high: "High",
    tw_mode_question: "How should AAI develop this project?", tw_single: "Single AI agent", tw_single_text: "One development agent goes through the delivery step by step, as AAI always did. It needs the least memory and is the easiest to follow.",
    tw_single_1: "One delivery with all its steps on the Delivery page", tw_single_2: "Works directly in the project folder", tw_single_3: "Best for small projects and small PCs",
    tw_team: "Multi-agent development team", tw_team_text: "A team of AI members with separate roles. An AI project manager plans, assigns and merges their work.",
    tw_team_1: "Each member works on its own Git branch", tw_team_2: "Testers check the work of developers independently", tw_team_3: "Dashboards show every member, task, merge and defect",
    tw_chosen: "Chosen", tw_choose: "Choose", tw_team_unavailable: "A team cannot work on this PC yet:", tw_create: "Create the project", tw_can_change: "You can change a project over to a team later. Finished work and its history stay.",
    tw_roles_hint: "Choose how many members each role has. 0 leaves a role out. A team needs at least one business analyst and one developer.", tw_total: "{n} members", tw_max: "at most {n}",
    tw_own_role: "Add your own role", tw_role_name: "Name of the role", tw_role_prefix: "Prefix of the member IDs", tw_role_base: "Works like", tw_role_specialization: "Specialization", tw_role_duties: "Responsibilities",
    tw_capacity: "What this PC runs at the same time", tw_capacity_text: "{w} workers and {s} model places: {n} members work at the same time, the others wait for their turn.",
    tw_capacity_one: "This PC runs one agent at a time. The team works in turns, so more members bring separate roles and independent testing, not more speed.",
    tw_capacity_change: "Change this under Local AI models and Settings.", tw_manager: "PM-01, the AI project manager, is always part of the team. It plans and assigns, and does not develop.",
    tw_member: "Member", tw_id: "Member ID", tw_member_name: "Name", tw_role: "Role", tw_specialization: "Specialization", tw_skills: "Technology skills", tw_skills_hint: "Separate with commas", tw_duties: "Responsibilities",
    tw_modules: "Modules it owns", tw_modules_hint: "Names of modules, separated with commas. Empty: the project manager divides the modules.", tw_remove: "Remove this member", tw_add_member: "Add a member",
    tw_reset: "Suggest the members again", tw_members_hint: "Open a member to change its ID, name, specialization, skills and modules.",
    tw_review_hint: "This is the plan before the project is created. You can go back and change everything.", tw_project: "Project", tw_composition: "Team", tw_first_tasks: "Planned tasks", tw_allocation: "Work of each member",
    tw_modules_know: "Modules you already know (optional)", tw_modules_know_hint: "One in each line. With modules the plan also shows the development and test tasks. Without them the project manager plans those after you approve the user stories.",
    tw_show_plan: "Show the plan", tw_ownership: "Who owns which module", tw_nobody_yet: "The project manager divides the modules when the user stories are approved.", tw_parallel: "Work that can run side by side",
    tw_parallel_text: "Step {n}: {list}", tw_side: "At most {n} members can work side by side in this plan.", tw_deliverables: "What each member delivers", tw_after: "After", tw_size: "Size", tw_col_step: "Step", tw_task: "Task", tw_needs_approval: "you approve",
    tw_missing: "Without these roles", tw_settings: "How the team works", tw_owner_merges: "A person approves every merge into the integration branch", tw_rounds: "Attempts for a task before a person is asked",
    tw_rebalance: "Give waiting tasks to a free member with the same role", tw_notify: "Notifications", tw_notify_all: "Every event", tw_notify_important: "Only what needs a person",
    tw_create_team: "Create the project and start the team", tw_change_over: "Change over to the team", tw_change_title: "Change this project over to an AI team",
    tw_change_text: "The project keeps its documents, code, tasks and history. Approved requirements and stories are not made again.", tw_change_running: "The running delivery of the single agent is cancelled. What it finished stays.",
    tw_change_confirm: "Change this project over to an AI team? The files, tasks and history stay.", tw_request: "What the project must do", tw_started: "The team is set up and starts now.", tw_name_missing: "Give the project a name.", tw_text_missing: "Describe what the project must do (at least 10 characters). The business analyst starts from it.",
    tw_leave: "The new project is kept while AAI is open in this window.", tw_language_missing: "Choose a programming language that AAI can build for a team.",
  });
  Object.assign(window.I18N.ar, {
    tw_steps: "خطوات المشروع الجديد", tw_step_info: "المشروع", tw_step_mode: "من يطوّره", tw_step_roles: "حجم الفريق", tw_step_members: "أعضاء الفريق", tw_step_review: "المراجعة",
    tw_next: "التالي", tw_back: "رجوع", tw_step_of: "الخطوة {a} من {b}", tw_info_hint: "صف ما يجب أن يفعله التطبيق. يعمل الوكيل الأول من هذا النص، فاكتب المستخدمين والشاشات والقواعد التي تعرفها.",
    tw_more: "المزيد عن المشروع (اختياري)", tw_type: "نوع التطبيق", tw_domain: "مجال العمل", tw_domain_hint: "مثال: النقل، الصحة، الخدمات الحكومية",
    tw_stack: "التقنيات", tw_stack_hint: "أطر العمل أو الإصدارات المطلوبة", tw_database: "قاعدة البيانات", tw_complexity: "التعقيد المتوقع", tw_priority: "الأولوية", tw_no_choice: "بلا تفضيل",
    tw_web: "تطبيق ويب", tw_portal: "بوابة عامة", tw_api: "خدمة أو واجهة برمجية", tw_admin: "نظام إداري", tw_mobile_web: "تطبيق ويب للجوال", tw_reporting: "نظام تقارير",
    tw_simple: "بسيط", tw_medium: "متوسط", tw_complex: "معقد", tw_low: "منخفضة", tw_normal: "عادية", tw_high: "عالية",
    tw_mode_question: "كيف تريد أن يطوّر AAI هذا المشروع؟", tw_single: "وكيل ذكاء اصطناعي واحد", tw_single_text: "وكيل تطوير واحد ينجز التسليم خطوة بخطوة كما كان AAI يعمل دائماً. يحتاج إلى أقل ذاكرة وهو الأسهل في المتابعة.",
    tw_single_1: "تسليم واحد بكل خطواته في صفحة التسليم", tw_single_2: "يعمل مباشرة في مجلد المشروع", tw_single_3: "الأنسب للمشاريع الصغيرة والأجهزة المحدودة",
    tw_team: "فريق تطوير متعدد الوكلاء", tw_team_text: "فريق من أعضاء الذكاء الاصطناعي بأدوار منفصلة. يخطط مدير مشروع ذكي عملهم ويوزعه ويدمجه.",
    tw_team_1: "يعمل كل عضو على فرع Git خاص به", tw_team_2: "يفحص المختبرون عمل المطورين باستقلالية", tw_team_3: "تعرض اللوحات كل عضو ومهمة ودمج وعيب",
    tw_chosen: "تم الاختيار", tw_choose: "اختيار", tw_team_unavailable: "لا يمكن لفريق أن يعمل على هذا الجهاز بعد:", tw_create: "إنشاء المشروع", tw_can_change: "يمكنك تحويل المشروع إلى فريق لاحقاً. يبقى العمل المنجز وسجله.",
    tw_roles_hint: "اختر عدد الأعضاء لكل دور. الصفر يستبعد الدور. يحتاج الفريق إلى محلل أعمال واحد ومطور واحد على الأقل.", tw_total: "{n} أعضاء", tw_max: "بحد أقصى {n}",
    tw_own_role: "إضافة دور خاص بك", tw_role_name: "اسم الدور", tw_role_prefix: "بادئة معرّفات الأعضاء", tw_role_base: "يعمل مثل", tw_role_specialization: "التخصص", tw_role_duties: "المسؤوليات",
    tw_capacity: "ما يشغّله هذا الجهاز في الوقت نفسه", tw_capacity_text: "{w} عاملين و{s} أماكن للنموذج: يعمل {n} أعضاء في الوقت نفسه وينتظر الآخرون دورهم.",
    tw_capacity_one: "يشغّل هذا الجهاز وكيلاً واحداً في كل مرة. يعمل الفريق بالتناوب، فزيادة الأعضاء تعطي أدواراً منفصلة واختباراً مستقلاً وليس سرعة أكبر.",
    tw_capacity_change: "يمكن تغيير ذلك في صفحتي نماذج الذكاء الاصطناعي المحلية والإعدادات.", tw_manager: "PM-01 مدير المشروع الذكي جزء من الفريق دائماً. يخطط ويوزع المهام ولا يطوّر.",
    tw_member: "العضو", tw_id: "معرّف العضو", tw_member_name: "الاسم", tw_role: "الدور", tw_specialization: "التخصص", tw_skills: "المهارات التقنية", tw_skills_hint: "افصل بينها بفواصل", tw_duties: "المسؤوليات",
    tw_modules: "الوحدات التي يملكها", tw_modules_hint: "أسماء الوحدات مفصولة بفواصل. إذا تُرك فارغاً يوزع مدير المشروع الوحدات.", tw_remove: "إزالة هذا العضو", tw_add_member: "إضافة عضو",
    tw_reset: "اقتراح الأعضاء من جديد", tw_members_hint: "افتح عضواً لتغيير معرّفه واسمه وتخصصه ومهاراته ووحداته.",
    tw_review_hint: "هذه هي الخطة قبل إنشاء المشروع. يمكنك الرجوع وتغيير كل شيء.", tw_project: "المشروع", tw_composition: "الفريق", tw_first_tasks: "المهام المخططة", tw_allocation: "عمل كل عضو",
    tw_modules_know: "وحدات تعرفها مسبقاً (اختياري)", tw_modules_know_hint: "واحدة في كل سطر. مع الوحدات تعرض الخطة مهام التطوير والاختبار أيضاً. بدونها يخططها مدير المشروع بعد موافقتك على قصص المستخدمين.",
    tw_show_plan: "عرض الخطة", tw_ownership: "من يملك أي وحدة", tw_nobody_yet: "يوزع مدير المشروع الوحدات عند الموافقة على قصص المستخدمين.", tw_parallel: "عمل يمكن أن يجري جنباً إلى جنب",
    tw_parallel_text: "الخطوة {n}: {list}", tw_side: "يمكن أن يعمل {n} أعضاء على الأكثر جنباً إلى جنب في هذه الخطة.", tw_deliverables: "ما يسلّمه كل عضو", tw_after: "بعد", tw_size: "الحجم", tw_col_step: "الخطوة", tw_task: "المهمة", tw_needs_approval: "تتطلب موافقتك",
    tw_missing: "بدون هذه الأدوار", tw_settings: "طريقة عمل الفريق", tw_owner_merges: "يوافق شخص على كل دمج في فرع التكامل", tw_rounds: "عدد المحاولات للمهمة قبل سؤال شخص",
    tw_rebalance: "إعطاء المهام المنتظرة لعضو متفرغ في الدور نفسه", tw_notify: "الإشعارات", tw_notify_all: "كل الأحداث", tw_notify_important: "ما يحتاج إلى شخص فقط",
    tw_create_team: "إنشاء المشروع وبدء الفريق", tw_change_over: "التحويل إلى الفريق", tw_change_title: "تحويل هذا المشروع إلى فريق ذكاء اصطناعي",
    tw_change_text: "يحتفظ المشروع بمستنداته وشفرته ومهامه وسجله. لا يُعاد إعداد المتطلبات والقصص الموافق عليها.", tw_change_running: "يُلغى التسليم الجاري للوكيل الواحد. يبقى ما أنجزه.",
    tw_change_confirm: "هل تريد تحويل هذا المشروع إلى فريق ذكاء اصطناعي؟ تبقى الملفات والمهام والسجل.", tw_request: "ما يجب أن يفعله المشروع", tw_started: "تم إعداد الفريق ويبدأ العمل الآن.", tw_name_missing: "أدخل اسماً للمشروع.", tw_text_missing: "صف ما يجب أن يفعله المشروع (10 أحرف على الأقل). يبدأ محلل الأعمال منه.",
    tw_leave: "يُحفظ المشروع الجديد ما دام AAI مفتوحاً في هذه النافذة.", tw_language_missing: "اختر لغة برمجة يستطيع AAI بناءها لفريق.",
  });
  const ltr = (...x) => h("bdi", { dir: "ltr" }, x);
  const fill = (key, values) => Object.entries(values).reduce((s, [k, v]) => s.replace(`{${k}}`, () => v), t(key));
  const SCENARIOS = ["new_application", "maintenance", "integration", "modernization"], LANGUAGES = ["java", "dotnet", "php", "python", "javascript", "typescript", "other"];
  const DATABASES = ["PostgreSQL", "Microsoft SQL Server", "Oracle", "MySQL / MariaDB", "IBM DB2", "SQLite"];
  // The values the agents read are English; the person sees them in the language of the page.
  const TYPES = [["Web application", "tw_web"], ["Public portal", "tw_portal"], ["Service or API", "tw_api"], ["Administration system", "tw_admin"], ["Mobile web application", "tw_mobile_web"], ["Reporting system", "tw_reporting"]];
  const COMPLEXITY = [["Simple", "tw_simple"], ["Medium", "tw_medium"], ["Complex", "tw_complex"]], PRIORITY = [["Low", "tw_low"], ["Normal", "tw_normal"], ["High", "tw_high"]];
  const USUAL = { business_analyst: 1, solution_architect: 1, ui_ux_designer: 1, developer: 2, tester: 1 };
  const fresh = (change) => ({ change: change || null, step: 0, mode: change ? "team" : "single", info: { scenario: "new_application", language: "java", automation_mode: "semi_automatic" }, counts: { ...USUAL }, members: null, drafted: "",
    modules: "", request: "", settings: { max_rounds: 4, owner_merges: false, rebalance: true, notify: "important" } });
  const kept = new Map();  // what the person filled in stays while the window is open: "new", or the id of the project that changes over
  let known = null;
  const roleName = (role) => { const r = known && known.roles.find((x) => x.key === role); return r ? tr(r.name) : tr(label(role)); };
  const stepsOf = (d) => (d.change ? ["roles", "members", "review"] : d.mode === "team" ? ["info", "mode", "roles", "members", "review"] : ["info", "mode"]);

  async function wizard(page, change) {
    const key = change ? change.id : "new";
    if (!kept.has(key)) kept.set(key, fresh(change));
    const d = kept.get(key);
    if (change) { d.change = change; d.request = d.request || change.request || ""; }
    known = await api("GET", "/api/team/roles");
    const box = h("div", { class: "tw", testid: "project-wizard" });
    page.append(box);
    let busy = 0;
    const go = async (by) => { d.step = Math.max(0, d.step + by); await draw(); window.scrollTo(0, 0); const first = box.querySelector("h2"); if (first) first.focus(); };
    // What is wrong stands above the buttons: a message in the corner would cover them.
    const problem = h("p", { class: "error", role: "alert", testid: "wizard-error" });
    const attempt = (fn) => guarded(async () => { problem.textContent = ""; try { await fn(); } catch (e) { problem.textContent = e.message; } });
    const foot = (...more) => [problem, h("div", { class: "tw-foot" }, d.step ? h("button", { class: "btn", type: "button", testid: "wizard-back", onclick: () => guarded(() => go(-1)) }, t("tw_back")) : null, h("span", { class: "spacer" }), more)];
    const next = (check) => h("button", { class: "btn primary", type: "button", testid: "wizard-next", onclick: () => attempt(async () => { if (check) await check(); await go(1); }) }, t("tw_next"));
    const head = (title, text) => [h("h2", { tabindex: "-1" }, title), text ? h("p", { class: "muted" }, text) : null];

    const drawers = {
      info() {
        const i = d.info;
        const put = (name) => (e) => { i[name] = e.target.value; };
        const field = (name, title, attrs, wide) => h("label", { class: wide ? "wide" : null }, h("span", {}, title), h("input", { name, value: i[name] || "", oninput: put(name), ...attrs }));
        const pick = (name, title, values, testid, none) => h("label", {}, h("span", {}, title), h("select", { name, testid, onchange: put(name) }, none ? h("option", { value: "" }, t("tw_no_choice")) : null,
          values.map(([v, text]) => h("option", { value: v, selected: (i[name] || "") === v }, text))));
        const about = h("textarea", { name: "description", rows: 7, testid: "project-description", value: i.description || "", oninput: put("description") });
        const form = h("form", { testid: "project-form", novalidate: true, onsubmit: (e) => { e.preventDefault(); form.closest(".tw").querySelector("[data-testid=wizard-next]").click(); } },
          field("name", t("name"), { required: true, maxlength: 120, testid: "project-name" }),
          h("div", { class: "field" }, h("label", {}, h("span", {}, t("description")), about), voiceInput(about)),
          h("div", { class: "fields" }, pick("scenario", t("scenario"), SCENARIOS.map((x) => [x, label(x)]), "project-scenario"), pick("language", t("program_language"), LANGUAGES.map((x) => [x, label(x)]), "project-language"),
            pick("automation_mode", t("mode"), ["semi_automatic", "fully_automatic", "autopilot"].map((x) => [x, label(x)]), "project-mode"), field("department", t("department"), { testid: "project-department", maxlength: 120 })),
          h("details", { class: "tw-more", testid: "project-more", open: ["type", "domain", "stack", "database", "complexity", "priority", "source_path"].some((k) => i[k]) }, h("summary", {}, t("tw_more")),
            h("div", { class: "fields" }, pick("type", t("tw_type"), TYPES.map(([v, k]) => [v, t(k)]), "project-type", true), field("domain", t("tw_domain"), { testid: "project-domain", placeholder: t("tw_domain_hint"), maxlength: 200 }),
              field("stack", t("tw_stack"), { testid: "project-stack", placeholder: t("tw_stack_hint"), maxlength: 300 }), pick("database", t("tw_database"), DATABASES.map((x) => [x, x]), "project-database", true),
              pick("complexity", t("tw_complexity"), COMPLEXITY.map(([v, k]) => [v, t(k)]), "project-complexity", true), pick("priority", t("tw_priority"), PRIORITY.map(([v, k]) => [v, t(k)]), "project-priority", true),
              field("source_path", t("source_path"), { testid: "project-source-path", dir: "ltr" }, true))),
          h("button", { type: "submit", hidden: true }));
        return [head(t("new_project"), t("tw_info_hint")), form, foot(next(() => { if (!String(i.name || "").trim()) { form.querySelector("[name=name]").focus(); throw new Error(t("tw_name_missing")); } }))];
      },
      mode() {
        const why = known.reasons || [];
        const card = (mode, sign, points) => {
          const on = d.mode === mode, off = mode === "team" && !known.available;
          return h("label", { class: `tw-mode${on ? " on" : ""}${off ? " off" : ""}`, testid: `mode-${mode}` },
            h("input", { type: "radio", name: "execution_mode", value: mode, checked: on, disabled: off, testid: `mode-${mode}-choice`, onchange: () => { d.mode = mode; guarded(draw); } }),
            h("span", { class: "tw-mode-head" }, icon(sign), h("b", {}, t(`tw_${mode}`)), on ? h("span", { class: "pill ok" }, t("tw_chosen")) : null),
            h("span", {}, t(`tw_${mode}_text`)), h("span", { class: "tw-points" }, points.map((p) => h("span", {}, icon("check"), t(p)))),
            off ? h("span", { class: "notice", testid: "mode-team-why" }, `${t("tw_team_unavailable")} ${why.map(tr).join(" ")}`) : null);
        };
        return [head(t("tw_mode_question")), h("div", { class: "tw-modes", role: "radiogroup", "aria-label": t("tw_mode_question") }, card("single", "build", ["tw_single_1", "tw_single_2", "tw_single_3"]), card("team", "team", ["tw_team_1", "tw_team_2", "tw_team_3"])),
          d.mode === "single" ? h("p", { class: "muted small" }, t("tw_can_change")) : capacity(),
          foot(d.mode === "single" ? h("button", { class: "btn primary", type: "button", testid: "project-create-button", onclick: () => attempt(createSingle) }, t("tw_create")) : next(() => {
            if (String(d.info.description || "").trim().length < 10) throw new Error(t("tw_text_missing"));
            if (d.info.language === "other") throw new Error(t("tw_language_missing"));
          }))];
      },
      roles() {
        const total = h("b", { testid: "team-total" }), say = () => { const n = Object.values(d.counts).reduce((a, b) => a + b, 0); total.textContent = fill("tw_total", { n: num(n) }); total.classList.toggle("error", n > known.max_members); };
        const row = (r) => {
          const n = h("input", { type: "number", min: 0, max: known.max_members, value: d.counts[r.key] || 0, testid: `count-${r.key}`, "aria-label": tr(r.name), dir: "ltr", oninput: () => { d.counts[r.key] = Math.max(0, Math.min(known.max_members, Math.floor(Number(n.value)) || 0)); say(); } });
          const step = (by, text) => h("button", { class: "btn small square", type: "button", "aria-label": `${text}: ${tr(r.name)}`, testid: `count-${r.key}-${by > 0 ? "more" : "less"}`, onclick: () => { n.value = Math.max(0, (d.counts[r.key] || 0) + by); n.dispatchEvent(new Event("input")); } }, by > 0 ? "+" : "−");
          return h("li", { testid: `role-${r.key}` }, h("div", {}, h("b", { dir: "auto" }, tr(r.name)), " ", h("code", { dir: "ltr" }, `${r.prefix}-01`), r.custom ? h("span", { class: "pill" }, `${t("tw_role_base")} ${roleName(r.base)}`) : null, h("div", { class: "muted small", dir: "auto" }, tr(r.responsibilities))),
            h("div", { class: "tw-count" }, step(-1, "−"), n, step(1, "+")));
        };
        say();
        return [head(d.change ? t("tw_change_title") : t("tw_step_roles"), t("tw_roles_hint")), d.change ? changeNote() : null, h("ul", { class: "tw-roles", testid: "role-list" }, known.roles.map(row)),
          h("div", { class: "row" }, total, h("span", { class: "muted small" }, fill("tw_max", { n: num(known.max_members) })), h("span", { class: "spacer" }), can("task.create") ? h("button", { class: "btn small", type: "button", testid: "role-new", onclick: ownRole }, t("tw_own_role")) : null),
          h("p", { class: "muted small" }, t("tw_manager")), capacity(), foot(next(draftMembers))];
      },
      members() {
        const called = (m) => (m.name && m.name !== m.code ? `${m.code} · ${m.name}` : m.code);
        const card = (m, i) => {
          const put = (name, list) => (e) => { m[name] = list ? e.target.value.split(",").map((x) => x.trim()).filter(Boolean) : e.target.value; if (name === "code" || name === "name") title.textContent = called(m); };
          const input = (name, text, attrs, list) => h("label", {}, h("span", {}, text), h("input", { value: list ? (m[name] || []).join(", ") : m[name] || "", testid: `member-${i}-${name}`, dir: "auto", oninput: put(name, list), ...attrs }));
          const title = h("bdi", {}, called(m)), specs = (known.roles.find((r) => r.key === m.role) || {}).specializations || [], id = `specs-${i}`;
          return h("details", { class: "tw-member", testid: `member-${i}`, "data-code": m.code }, h("summary", {}, h("b", {}, title), h("span", { class: "muted" }, roleName(m.role)), h("span", { class: "muted small", dir: "auto" }, tr(m.specialization))),
            h("div", { class: "fields" }, input("code", t("tw_id"), { maxlength: 20, dir: "ltr" }), input("name", t("tw_member_name"), { maxlength: 80 }), input("specialization", t("tw_specialization"), { list: id, maxlength: 120 }), h("datalist", { id }, specs.map((x) => h("option", { value: x }))),
              input("skills", t("tw_skills"), { placeholder: t("tw_skills_hint") }, true), input("modules", t("tw_modules"), { title: t("tw_modules_hint") }, true),
              h("label", { class: "wide" }, h("span", {}, t("tw_duties")), h("textarea", { rows: 2, maxlength: 2000, value: m.responsibilities || "", testid: `member-${i}-responsibilities`, dir: "auto", oninput: put("responsibilities") }))),
            h("p", { class: "muted small" }, t("tw_modules_hint")),
            h("div", { class: "row end" }, h("button", { class: "btn small", type: "button", testid: `member-${i}-remove`, onclick: () => { d.members.splice(i, 1); d.counts[m.role] = Math.max(0, (d.counts[m.role] || 1) - 1); d.drafted = JSON.stringify(d.counts); guarded(draw); } }, t("tw_remove"))));
        };
        return [head(t("tw_step_members"), t("tw_members_hint")), h("div", { class: "tw-members", testid: "member-list" }, d.members.map(card)),
          h("div", { class: "row" }, h("button", { class: "btn small", type: "button", testid: "members-reset", onclick: () => guarded(async () => { d.drafted = ""; await draftMembers(); await draw(); }) }, t("tw_reset"))), foot(next(plan))];
      },
      async review() {
        const p = d.plan || await plan(), i = d.info;
        const byMember = new Map(d.members.map((m) => [m.code.toUpperCase(), p.tasks.filter((x) => x.member === m.code.toUpperCase())]));
        const top = Math.max(1, ...Object.values(p.load));
        const known_ = h("textarea", { rows: 3, value: d.modules, testid: "team-modules", oninput: (e) => { d.modules = e.target.value; } });
        const want = h("textarea", { rows: 5, value: d.request, testid: "team-request", oninput: (e) => { d.request = e.target.value; } });
        const steps = [...new Set(p.tasks.map((x) => x.step))].map((n) => [n, p.tasks.filter((x) => x.step === n)]).filter(([, rows]) => new Set(rows.map((x) => x.member)).size > 1);
        const set = (name, attrs) => h("input", { type: "checkbox", checked: d.settings[name], testid: `setting-${name}`, onchange: (e) => { d.settings[name] = e.target.checked; }, ...attrs });
        const owned = Object.entries(p.ownership).filter(([, list]) => list.length);
        return [head(t("tw_step_review"), t("tw_review_hint")),
          p.problems.length ? h("div", { class: "notice", role: "alert", testid: "plan-problems" }, p.problems.map(tr).join(" ")) : null,
          p.reasons.length ? h("div", { class: "notice", role: "alert" }, p.reasons.map(tr).join(" ")) : null,
          d.change ? changeNote() : null,
          h("section", { class: "card" }, h("h3", {}, t("tw_project")), d.change ? [h("label", {}, h("span", {}, t("tw_request")), want), d.change.language ? null : h("label", {}, h("span", {}, t("program_language")), h("select", { testid: "team-language", onchange: (e) => { d.info.language = e.target.value; } }, LANGUAGES.filter((x) => x !== "other").map((x) => h("option", { value: x, selected: d.info.language === x }, label(x)))))] : h("dl", { class: "facts-grid" }, [[t("name"), i.name], [t("scenario"), label(i.scenario)], [t("program_language"), label(i.language)], [t("mode"), label(i.automation_mode)],
            [t("tw_type"), tr(i.type || "")], [t("tw_domain"), i.domain], [t("tw_database"), i.database], [t("tw_complexity"), tr(i.complexity || "")], [t("tw_priority"), tr(i.priority || "")]].filter(([, v]) => v).map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", { dir: "auto" }, v))))),
          h("section", { class: "card", testid: "plan-load" }, h("h3", {}, `${t("tw_composition")}: ${fill("tw_total", { n: num(d.members.length) })}`), h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, [t("tw_member"), t("tw_role"), t("tw_deliverables"), t("tw_allocation")].map((x) => h("th", {}, x)))),
            h("tbody", {}, d.members.map((m) => { const code = m.code.toUpperCase(), mine = byMember.get(code) || []; return h("tr", { testid: `plan-member-${code}` }, h("td", {}, h("b", { dir: "ltr" }, code), m.name !== m.code ? h("div", { class: "muted small", dir: "auto" }, m.name) : null),
              h("td", {}, roleName(m.role), h("div", { class: "muted small", dir: "auto" }, tr(m.specialization))), h("td", { dir: "auto" }, mine.length ? mine.map((x) => h("div", { class: "small" }, tr(x.title))) : h("span", { class: "muted small" }, t("tw_nobody_yet"))),
              h("td", { class: "tw-load", "data-sort": p.load[code] || 0 }, h("span", { class: "tm-bar" }, h("span", { style: `width:${(100 * (p.load[code] || 0)) / top}%` })), h("span", { class: "small" }, num(p.load[code] || 0)))); }))))),
          p.notes.length ? h("section", { class: "card", testid: "plan-notes" }, h("h3", {}, t("tw_missing")), h("ul", {}, p.notes.map((n) => h("li", { dir: "auto" }, tr(n.text))))) : null,
          h("section", { class: "card" }, h("h3", {}, t("tw_modules_know")), h("p", { class: "muted small" }, t("tw_modules_know_hint")), known_, h("div", { class: "row end" }, h("button", { class: "btn", type: "button", testid: "plan-refresh", onclick: () => guarded(async () => { await plan(); await draw(); }) }, t("tw_show_plan")))),
          h("section", { class: "card", testid: "plan-tasks" }, h("h3", {}, t("tw_first_tasks")), h("div", { class: "table-wrap" }, h("table", { testid: "plan-table" }, h("thead", {}, h("tr", {}, [t("tw_col_step"), t("tw_task"), t("tw_member"), t("tw_after"), t("tw_size")].map((x, n) => h("th", { class: n === 0 || n === 4 ? "num" : null }, x)))),
            h("tbody", {}, p.tasks.map((x) => h("tr", {}, h("td", { class: "num" }, num(x.step)), h("td", { dir: "auto" }, tr(x.title), x.approval ? [" ", h("span", { class: "pill warn" }, t("tw_needs_approval"))] : null, h("div", { class: "muted small", dir: "auto" }, tr(x.deliverable))), h("td", {}, ltr(x.member || "—")),
              h("td", { class: "small" }, x.deps.map((r) => { const o = p.tasks.find((y) => y.ref === r); return h("div", { dir: "auto" }, tr(o ? o.title : r)); })), h("td", { class: "num" }, num(x.weight)))))))),
          h("section", { class: "card" }, h("h3", {}, t("tw_ownership")), owned.length ? h("dl", { class: "facts-grid" }, owned.map(([code, list]) => h("div", {}, h("dt", { dir: "ltr" }, code), h("dd", { dir: "auto" }, list.join(", "))))) : h("p", { class: "muted" }, t("tw_nobody_yet")),
            h("h4", {}, t("tw_parallel")), steps.length ? h("ul", { class: "plain" }, steps.map(([n, rows]) => h("li", { dir: "auto" }, fill("tw_parallel_text", { n: num(n), list: rows.map((x) => `${x.member} ${tr(x.title)}`).join(" · ") })))) : null, h("p", {}, fill("tw_side", { n: num(p.side_by_side) })), capacity()),
          h("section", { class: "card" }, h("h3", {}, t("tw_settings")), h("label", { class: "check" }, set("owner_merges"), h("span", {}, t("tw_owner_merges"))), h("label", { class: "check" }, set("rebalance"), h("span", {}, t("tw_rebalance"))),
            h("div", { class: "fields" }, h("label", {}, h("span", {}, t("tw_rounds")), h("input", { type: "number", min: 1, max: 10, value: d.settings.max_rounds, testid: "setting-max_rounds", oninput: (e) => { d.settings.max_rounds = Math.max(1, Math.min(10, Number(e.target.value) || 4)); } })),
              h("label", {}, h("span", {}, t("tw_notify")), h("select", { testid: "setting-notify", onchange: (e) => { d.settings.notify = e.target.value; } }, ["important", "all"].map((x) => h("option", { value: x, selected: d.settings.notify === x }, t(`tw_notify_${x}`))))))),
          foot(h("button", { class: "btn primary", type: "button", testid: "team-create-button", disabled: Boolean(p.problems.length || p.reasons.length), onclick: () => attempt(d.change ? changeOver : createTeam) }, t(d.change ? "tw_change_over" : "tw_create_team")))];
      },
    };
    function capacity() {
      return h("div", { class: "notice info", testid: "team-capacity" }, h("b", {}, `${t("tw_capacity")}: `), known.really_parallel > 1 ? fill("tw_capacity_text", { w: num(known.workers), s: num(known.model_slots), n: num(known.really_parallel) }) : t("tw_capacity_one"), " ", h("span", { class: "muted small" }, t("tw_capacity_change")));
    }
    const changeNote = () => h("div", { class: "notice", testid: "change-note" }, h("b", { dir: "auto" }, d.change.name), " · ", t("tw_change_text"), d.change.running ? ` ${t("tw_change_running")}` : "");
    async function draftMembers() {
      const mark = JSON.stringify(d.counts);
      if (d.members && d.drafted === mark) return;
      const drafts = await api("POST", "/api/team/draft", { counts: Object.fromEntries(Object.entries(d.counts).filter(([, n]) => n > 0)) });
      const old = new Map((d.members || []).map((m) => [`${m.role}|${m.code}`, m]));  // what the person changed stays
      d.members = drafts.map((m) => old.get(`${m.role}|${m.code}`) || m); d.drafted = mark; d.plan = null;
    }
    const plan = async () => { d.plan = await api("POST", "/api/team/preview", { members: d.members, modules: d.modules.split("\n").map((x) => x.trim()).filter(Boolean), language: (d.change && d.change.language) || d.info.language || "" }); return d.plan; };
    function projectBody() {
      const i = d.info, profile = Object.fromEntries(["type", "domain", "stack", "database", "complexity", "priority"].filter((k) => String(i[k] || "").trim()).map((k) => [k, i[k].trim()]));
      return { name: i.name.trim(), scenario: i.scenario, description: i.description || "", automation_mode: i.automation_mode, technology: { language: i.language }, source_path: i.source_path || null, department: i.department || null, ...(Object.keys(profile).length ? { profile } : {}) };
    }
    async function createSingle() {
      const p = await api("POST", "/api/projects", projectBody());
      kept.delete("new"); useProject(p.id); location.hash = `#/projects/${p.id}`;
    }
    async function createTeam() {
      // The project is stored first; when the team cannot be set up, a second try uses the same project.
      if (!d.created) d.created = (await api("POST", "/api/projects", projectBody())).id;
      await api("POST", `/api/projects/${d.created}/team`, { members: d.members, request: d.info.description || "", settings: d.settings });
      const id = d.created; kept.delete("new"); useProject(id); toast(t("tw_started")); location.hash = "#/team";
    }
    async function changeOver() {
      if (d.change.begun && !await confirmed(`${t("tw_change_confirm")}${d.change.running ? ` ${t("tw_change_running")}` : ""}`, t("tw_change_over"))) return;
      await api("POST", `/api/projects/${d.change.id}/team`, { members: d.members, request: d.request, settings: d.settings, confirmed: true, language: d.change.language ? "" : d.info.language });
      kept.delete(d.change.id); useProject(d.change.id); toast(t("tw_started")); location.hash = "#/team";
    }
    function ownRole() {
      const f = h("form", { testid: "role-form" }, h("div", { class: "fields" }, h("label", {}, h("span", {}, t("tw_role_name")), h("input", { name: "name", required: true, minlength: 3, maxlength: 80, testid: "role-name" })),
        h("label", {}, h("span", {}, t("tw_role_prefix")), h("input", { name: "prefix", required: true, pattern: "[A-Za-z][A-Za-z0-9]{1,7}", maxlength: 8, dir: "ltr", placeholder: "SEC", testid: "role-prefix" })),
        h("label", {}, h("span", {}, t("tw_role_base")), h("select", { name: "base", testid: "role-base" }, known.roles.filter((r) => !r.custom).map((r) => h("option", { value: r.key }, tr(r.name))))),
        h("label", {}, h("span", {}, t("tw_role_specialization")), h("input", { name: "specialization", maxlength: 120, testid: "role-specialization" })),
        h("label", { class: "wide" }, h("span", {}, t("tw_role_duties")), h("textarea", { name: "responsibilities", rows: 3, maxlength: 2000, testid: "role-duties" }))),
      h("div", { class: "row end" }, h("button", { class: "btn primary", type: "submit", testid: "role-save" }, t("save"))));
      const win = dialog(t("tw_own_role"), f, "role-dialog");
      f.addEventListener("submit", (e) => { e.preventDefault(); guarded(async () => {
        const v = Object.fromEntries(new FormData(f)), key = `own_${v.prefix.toLowerCase()}`;
        await api("POST", "/api/team/roles", { key, ...v }); d.counts[key] = 1; known = await api("GET", "/api/team/roles"); win.close(); await draw();
      }); });
    }
    async function draw() {
      const mine = ++busy, names = stepsOf(d);
      d.step = Math.min(d.step, names.length - 1);
      const at = names[d.step];
      if (["members", "review"].includes(at) && !d.members) await draftMembers();
      const body = await drawers[at]();
      if (mine !== busy) return;
      box.replaceChildren(h("ol", { class: "tw-steps", "aria-label": t("tw_steps") }, names.map((n, i) => h("li", { class: i === d.step ? "now" : i < d.step ? "done" : null, "aria-current": i === d.step ? "step" : null }, h("span", { class: "n" }, i < d.step ? icon("check") : num(i + 1)), h("span", {}, t(`tw_step_${n}`))))),
        h("div", { class: "tw-body", testid: `wizard-${at}` }, body.flat(Infinity).filter(Boolean)));
    }
    await draw();
  }

  /* Change an existing project over to a team: #/team-setup/<project>. */
  PAGES["team-setup"] = async (page, arg) => {
    const pid = Number(arg), [p, team] = await Promise.all([api("GET", `/api/projects/${pid}`), api("GET", `/api/projects/${pid}/team`)]);
    if (team.mode === "team") { useProject(pid); location.replace("#/team"); return; }
    await wizard(page, { id: pid, name: p.name, begun: team.begun, running: team.running, request: team.request, language: team.language });
  };
  window.AAI.projectWizard = (page) => wizard(page, null);
  window.AAI.teamRoleName = roleName;
  window.AAI.teamRoles = async () => { known = known || await api("GET", "/api/team/roles"); return known.roles; };
})();
