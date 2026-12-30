/* Export and import: a whole project as one ZIP file, to go on with it on another computer that has AAI.
   Data: /api/projects/{id}/export and /api/project-import. */
(() => {
  "use strict";
  const { S, h, api, t, tr, fmt, num, size, can, toast, guarded, empty, PAGES, projectScope, useProject } = window.AAI;

  Object.assign(window.I18N.en, {
    transfer: "Export and import", tf_intro: "Save a complete project as one ZIP file, carry it to another computer that has AAI, and go on working there. No internet is needed.",
    tf_export: "Export this project", tf_pick: "Choose one project above to export it.", tf_all: "Everything of the project goes into the file:",
    tf_parts: "Prompts, requirements, stories, rules, data model, UI/UX screens, test cases and results, code, manuals, deliveries, tasks, approvals, conversations, defects, history, earlier versions, Git branches and the data in the test application.",
    tf_not: "Not in the file: accounts of people, passwords of connections and access keys. Downloaded libraries and build results are left out too, because they are made again.",
    tf_private: "Keep the file private. It holds the project as it is, also a password that somebody wrote into a file or a conversation.",
    tf_make: "Create export file", tf_again: "Create a new export file", tf_download: "Download", tf_ready: "The export file is ready", tf_where: "It is also on this computer in the folder", tf_busy: "An agent is working on this project now. The file is only complete when the work has finished or is paused.",
    tf_was_busy: "An agent was working while this file was made. Pause the delivery and create the file again before you move the project.", tf_unread: "{n} files could not be read, because another program uses them. Stop the application and create the file again.",
    tf_newer: "To take over later work, create the file again.", tf_left_name: "{n} files were left out, because Windows cannot write their names.",
    tf_import: "Import a project", tf_import_note: "Choose a ZIP file that was made on this page on another computer. The project is added as a new one. Your projects here are not changed.",
    tf_file: "Project file (.zip)", tf_check: "Check the file", tf_checking: "Reading the file…", tf_found: "This file holds", tf_made: "Exported", tf_name: "Name of the project here", tf_taken: "A project with the name \"{name}\" is here already, so another name is proposed.",
    tf_start: "Import the project", tf_cancel: "Choose another file", tf_done: "The project is here", tf_open: "Open the project", tf_admin: "Only an administrator can import a project.",
    tf_p_records: "Records", tf_p_files: "Files", tf_p_test_data: "Data of the test application", tf_p_versions: "Earlier versions", tf_p_git: "Git branches", tf_p_reports: "Reports and maps", tf_p_checking: "Checking the file", tf_p_unpacking: "Unpacking and checking", tf_p_index: "Making the search index",
    tf_c_deliveries: "Deliveries", tf_c_tasks: "Tasks", tf_c_stories: "User stories", tf_c_test_cases: "Test cases", tf_c_screens: "Screens", tf_c_rules: "Business rules", tf_c_models: "Models and blueprint", tf_c_approvals: "Approvals", tf_c_conversations: "Conversations", tf_c_defects: "Defects",
    tf_c_documents: "Document files", tf_c_code: "Code and other files", tf_c_versions: "Earlier versions", tf_size: "Size",
    tf_next: "What to do next", tf_n_deliveries: "Nothing started by itself. Open the delivery and press Resume to continue it.", tf_n_tasks: "{n} tasks are paused. Continue them on the page Agent Workflow.",
    tf_n_autopilot: "\"Fully automated\" is off, so AAI asks at every step. Choose it again on the page of the project if you want it here too.", tf_n_connections: "Connections are off. Enter their passwords again and switch them on, on the page Integration Manager:", tf_n_password: "needs its password",
    tf_n_test: "The test application is not running here yet. Open the delivery, continue it if it is paused, and press \"Deploy again on this PC\" in the test deployment. The test data came along.", tf_n_schedules: "{n} schedules are off. Switch them on where you need them.", tf_n_functions: "{n} business functions are off. Switch them on where you need them.",
    tf_n_channels: "{n} support channels are off and need a new key.", tf_n_team: "The AI development team is paused.", tf_n_accounts: "These people decided something in the project and have no account here. Their names stay in the history, but nobody can sign in with them:",
    tf_n_numbers: "Some numbers were in use here, so {n} was added to all numbers of this project. Task 12 is now task {example}. Numbers inside written texts stay as they were.", tf_n_git: "The Git history was not taken over, because Git is missing on this computer or its data could not be read. All files are here.",
    tf_n_index: "The search index could not be made. Press Index source code on the page of the project.", tf_n_other: "Do not go on with the same project on both computers. Work that is done in two places cannot be joined.",
  });
  Object.assign(window.I18N.ar, {
    transfer: "تصدير واستيراد", tf_intro: "احفظ مشروعًا كاملًا في ملف ZIP واحد، وانقله إلى حاسوب آخر عليه AAI، وأكمل العمل هناك. لا حاجة إلى الإنترنت.",
    tf_export: "تصدير هذا المشروع", tf_pick: "اختر مشروعًا واحدًا في الأعلى لتصديره.", tf_all: "يدخل كل ما في المشروع في الملف:",
    tf_parts: "الطلبات والمتطلبات والقصص والقواعد ونموذج البيانات وشاشات الواجهة وحالات الاختبار ونتائجها والشيفرة والأدلة وعمليات التسليم والمهام والموافقات والمحادثات والعيوب والسجل والإصدارات السابقة وفروع Git والبيانات في تطبيق الاختبار.",
    tf_not: "ليست في الملف: حسابات الأشخاص وكلمات مرور الاتصالات ومفاتيح الوصول. كما تُترك المكتبات المنزّلة ونتائج البناء لأنها تُنشأ من جديد.",
    tf_private: "حافظ على سرية الملف. يحتوي على المشروع كما هو، بما في ذلك كلمة مرور كتبها أحد في ملف أو محادثة.",
    tf_make: "إنشاء ملف التصدير", tf_again: "إنشاء ملف تصدير جديد", tf_download: "تنزيل", tf_ready: "ملف التصدير جاهز", tf_where: "وهو أيضًا على هذا الحاسوب في المجلد", tf_busy: "يعمل وكيل على هذا المشروع الآن. لا يكون الملف كاملًا إلا بعد انتهاء العمل أو إيقافه مؤقتًا.",
    tf_was_busy: "كان وكيل يعمل أثناء إنشاء هذا الملف. أوقف التسليم مؤقتًا وأنشئ الملف مرة أخرى قبل نقل المشروع.", tf_unread: "تعذرت قراءة {n} ملف لأن برنامجًا آخر يستخدمها. أوقف التطبيق وأنشئ الملف مرة أخرى.",
    tf_newer: "لنقل العمل اللاحق، أنشئ الملف مرة أخرى.", tf_left_name: "تُرك {n} ملف لأن Windows لا يستطيع كتابة أسمائها.",
    tf_import: "استيراد مشروع", tf_import_note: "اختر ملف ZIP أُنشئ في هذه الصفحة على حاسوب آخر. يُضاف المشروع كمشروع جديد، ولا تتغير مشاريعك هنا.",
    tf_file: "ملف المشروع (.zip)", tf_check: "فحص الملف", tf_checking: "جارٍ قراءة الملف…", tf_found: "يحتوي هذا الملف على", tf_made: "تاريخ التصدير", tf_name: "اسم المشروع هنا", tf_taken: "يوجد هنا مشروع بالاسم «{name}»، لذلك يُقترح اسم آخر.",
    tf_start: "استيراد المشروع", tf_cancel: "اختيار ملف آخر", tf_done: "المشروع موجود هنا", tf_open: "فتح المشروع", tf_admin: "يستطيع المسؤول فقط استيراد مشروع.",
    tf_p_records: "السجلات", tf_p_files: "الملفات", tf_p_test_data: "بيانات تطبيق الاختبار", tf_p_versions: "الإصدارات السابقة", tf_p_git: "فروع Git", tf_p_reports: "التقارير والخرائط", tf_p_checking: "فحص الملف", tf_p_unpacking: "فك الضغط والفحص", tf_p_index: "إنشاء فهرس البحث",
    tf_c_deliveries: "عمليات التسليم", tf_c_tasks: "المهام", tf_c_stories: "قصص المستخدم", tf_c_test_cases: "حالات الاختبار", tf_c_screens: "الشاشات", tf_c_rules: "قواعد العمل", tf_c_models: "النماذج والمخطط", tf_c_approvals: "الموافقات", tf_c_conversations: "المحادثات", tf_c_defects: "العيوب",
    tf_c_documents: "ملفات المستندات", tf_c_code: "الشيفرة وملفات أخرى", tf_c_versions: "الإصدارات السابقة", tf_size: "الحجم",
    tf_next: "الخطوات التالية", tf_n_deliveries: "لم يبدأ شيء تلقائيًا. افتح التسليم واضغط استئناف لمتابعته.", tf_n_tasks: "{n} مهمة متوقفة مؤقتًا. تابعها في صفحة سير عمل الوكلاء.",
    tf_n_autopilot: "وضع «تلقائي بالكامل» متوقف، لذلك يسأل AAI عند كل خطوة. اختره من جديد في صفحة المشروع إن أردته هنا أيضًا.", tf_n_connections: "الاتصالات متوقفة. أدخل كلمات مرورها من جديد وفعّلها في صفحة مدير التكامل:", tf_n_password: "يحتاج إلى كلمة المرور",
    tf_n_test: "لا يعمل تطبيق الاختبار هنا بعد. افتح التسليم وتابعه إن كان متوقفًا، ثم اضغط «إعادة النشر على هذا الجهاز» في خطوة النشر للاختبار. وقد نُقلت بيانات الاختبار.", tf_n_schedules: "{n} جدول زمني متوقف. فعّل ما تحتاج إليه.", tf_n_functions: "{n} وظيفة عمل متوقفة. فعّل ما تحتاج إليه.",
    tf_n_channels: "{n} قناة دعم متوقفة وتحتاج إلى مفتاح جديد.", tf_n_team: "فريق التطوير بالذكاء الاصطناعي متوقف مؤقتًا.", tf_n_accounts: "اتخذ هؤلاء الأشخاص قرارات في المشروع وليس لهم حساب هنا. تبقى أسماؤهم في السجل، لكن لا يستطيع أحد الدخول بها:",
    tf_n_numbers: "كانت بعض الأرقام مستخدمة هنا، لذلك أُضيف {n} إلى جميع أرقام هذا المشروع. المهمة 12 أصبحت المهمة {example}. تبقى الأرقام داخل النصوص المكتوبة كما كانت.", tf_n_git: "لم يُنقل سجل Git لأن Git غير موجود على هذا الحاسوب أو تعذرت قراءة بياناته. جميع الملفات موجودة.",
    tf_n_index: "تعذر إنشاء فهرس البحث. اضغط فهرسة الشيفرة في صفحة المشروع.", tf_n_other: "لا تكمل المشروع نفسه على الحاسوبين معًا. لا يمكن دمج عمل أُنجز في مكانين.",
  });
  Object.assign(window.TEXT_AR, {
    "Another export or import is running. Wait until it has finished.": "يجري الآن تصدير أو استيراد آخر. انتظر حتى ينتهي.", "Choose the file again.": "اختر الملف مرة أخرى.",
    "This is not a project file of AAI. Choose a ZIP file that was made on the page Export and import.": "هذا ليس ملف مشروع من AAI. اختر ملف ZIP أُنشئ في صفحة تصدير واستيراد.",
    "This is not a project file of AAI. Choose a ZIP file that was made on the page Export and import. If it is one, it is damaged or not complete: copy it again.": "هذا ليس ملف مشروع من AAI. اختر ملف ZIP أُنشئ في صفحة تصدير واستيراد. وإن كان كذلك فهو تالف أو غير مكتمل: انسخه مرة أخرى.",
    "A project with this name already exists. Choose another name.": "يوجد مشروع بهذا الاسم. اختر اسمًا آخر.", "The AI team of this project is being set up. Try again in a minute.": "يجري إعداد فريق الذكاء الاصطناعي لهذا المشروع. حاول مرة أخرى بعد دقيقة.",
    "The records in the file are not as AAI writes them. Nothing was imported.": "السجلات في الملف ليست كما يكتبها AAI. لم يُستورد شيء.",
    "The project has files whose names differ only in capital letters. Windows cannot keep both.": "في المشروع ملفات لا تختلف أسماؤها إلا في حالة الأحرف. لا يستطيع Windows حفظ كليهما.",
  });

  const PARTS = ["deliveries", "tasks", "stories", "test_cases", "screens", "rules", "models", "approvals", "conversations", "defects", "documents", "code", "versions"];
  const say = (key, n) => t(key).replace("{n}", num(n));
  const line = (name, value) => h("div", {}, h("dt", {}, name), h("dd", { dir: "auto" }, value));
  const counts = (c, bytes) => h("dl", { class: "readable tf-counts" }, PARTS.filter((k) => c[k]).map((k) => line(t(`tf_c_${k}`), num(c[k]))), line(t("tf_size"), size(bytes)));
  const working = (job) => {
    const name = t(`tf_p_${job.phase}`), pct = job.total ? Math.floor((job.done / job.total) * 100) : null;
    return h("div", { class: "tf-progress", testid: "tf-progress", role: "status" }, h("p", {}, name, pct === null ? "…" : h("span", { dir: "ltr" }, ` ${num(pct)}%`)),
      h("progress", pct === null ? { "aria-label": name } : { max: 100, value: pct, "aria-label": name }));
  };
  const failed = (text) => h("div", { class: "notice bad", role: "alert", testid: "tf-error" }, h("p", { dir: "auto" }, tr(text)));
  let coming = null;  // an import goes on when the person looks at another page meanwhile

  async function exportCard(pid) {
    const url = `/api/projects/${pid}/export`, state = h("div", { testid: "tf-export-state" });
    const start = h("button", { class: "btn primary", testid: "tf-make", onclick: () => guarded(async () => draw(await api("POST", url))) });
    const card = h("div", { class: "card", testid: "tf-export" }, h("h3", {}, t("tf_export")), h("p", {}, t("tf_all"), " ", t("tf_parts")));
    let last = "";
    function draw(d) {
      const now = JSON.stringify(d);
      if (now === last) return;
      last = now;
      const running = Boolean(d.job && d.job.running), left = d.left_out;
      start.disabled = running; start.textContent = t(d.file ? "tf_again" : "tf_make");
      state.replaceChildren(...[
        d.agent_is_working && !running ? h("div", { class: "notice", testid: "tf-agent" }, t("tf_busy")) : null,
        running ? working(d.job) : null, d.job && d.job.error ? failed(d.job.error) : null,
        d.file && !running ? h("div", { class: "notice good", testid: "tf-ready" }, h("strong", {}, t("tf_ready")), h("p", {}, h("bdi", { dir: "ltr" }, d.file.name), ` · ${size(d.file.bytes)} · `, fmt(d.file.at)),
          h("p", {}, h("a", { class: "btn primary", href: `${url}/file`, download: d.file.name, testid: "tf-download" }, t("tf_download"))), h("p", { class: "muted small" }, t("tf_where"), " ", h("bdi", { dir: "ltr" }, d.folder), ". ", t("tf_newer"))) : null,
        left && !running && left.agent_was_working ? h("div", { class: "notice bad" }, t("tf_was_busy")) : null,
        left && !running && left.unread_count ? h("div", { class: "notice bad", testid: "tf-unread" }, h("p", {}, say("tf_unread", left.unread_count)), h("ul", {}, left.unread.slice(0, 10).map((x) => h("li", { dir: "ltr" }, x)))) : null,
        left && !running && left.left_out.name ? h("div", { class: "notice" }, say("tf_left_name", left.left_out.name)) : null,
      ].filter(Boolean));
    }
    const [seen, first] = await Promise.all([api("GET", `${url}/contents`), api("GET", url)]);
    draw(first);
    S.timers.push(setInterval(() => { if (state.isConnected && !document.hidden) api("GET", url).then(draw).catch(() => {}); }, 1500));
    card.append(counts(seen.contents, seen.bytes), h("p", { class: "muted" }, t("tf_not")), h("p", {}, h("strong", {}, t("tf_private"))), h("div", { class: "row" }, start), state);
    return card;
  }

  function nextSteps(n) {
    const go = (key, page) => h("li", {}, t(key), " ", h("a", { href: `#/${page}` }, t(page)));
    return h("ul", { testid: "tf-next" }, [
      n.deliveries_paused ? go("tf_n_deliveries", "pipeline") : null,
      n.tasks_paused ? h("li", {}, say("tf_n_tasks", n.tasks_paused)) : null,
      n.team_paused ? h("li", {}, t("tf_n_team")) : null,
      n.autopilot ? h("li", {}, t("tf_n_autopilot")) : null,
      n.test_server ? go("tf_n_test", "pipeline") : null,
      n.connections ? h("li", {}, t("tf_n_connections"), h("ul", {}, n.connections.map((c) => h("li", {}, h("bdi", {}, c.name), c.password ? ` (${t("tf_n_password")})` : "")))) : null,
      ...["schedules", "functions", "channels"].map((k) => (n[k] ? h("li", {}, say(`tf_n_${k}`, n[k])) : null)),
      n.numbers_raised_by ? h("li", { testid: "tf-numbers" }, say("tf_n_numbers", n.numbers_raised_by).replace("{example}", num(12 + n.numbers_raised_by))) : null,
      n.accounts ? h("li", {}, t("tf_n_accounts"), " ", h("bdi", {}, n.accounts.join(", "))) : null,
      n.no_git ? h("li", {}, t("tf_n_git")) : null, n.not_indexed ? h("li", {}, t("tf_n_index")) : null,
      h("li", {}, t("tf_n_other")),
    ].filter(Boolean));
  }

  function importCard() {
    const card = h("div", { class: "card", testid: "tf-import" }), body = h("div");
    card.append(h("h3", {}, t("tf_import")), h("p", {}, t("tf_import_note")), body);
    const choose = (error) => {
      coming = null;
      const file = h("input", { type: "file", accept: ".zip", testid: "tf-file" }), out = h("div", { role: "status" });
      const check = h("button", { class: "btn primary", testid: "tf-check", onclick: async () => {
        if (!file.files[0]) { file.focus(); return; }
        check.disabled = true; out.replaceChildren(h("p", {}, t("tf_checking")), h("progress", { "aria-label": t("tf_checking") }));
        try { coming = { seen: await api("POST", "/api/project-import", new Blob([file.files[0]], { type: "application/zip" })) }; found(); } catch (e) { out.replaceChildren(failed(e.message)); }
        check.disabled = false; } }, t("tf_check"));
      body.replaceChildren(...(error ? [failed(error)] : []), h("label", {}, h("span", {}, t("tf_file")), file), h("div", { class: "row" }, check), out);
    };
    const found = (error) => {
      const { seen } = coming, name = h("input", { testid: "tf-name", maxlength: 200, value: coming.name || seen.free_name, dir: "auto" });
      const go = h("button", { class: "btn primary", testid: "tf-start", onclick: () => guarded(async () => {
        if (!name.value.trim()) { name.focus(); return; }
        coming.name = name.value; follow(await api("POST", `/api/project-import/${seen.token}`, { name: name.value })); }) }, t("tf_start"));
      body.replaceChildren(...(error ? [failed(error)] : []), h("div", { testid: "tf-found" }, h("h4", {}, t("tf_found")), h("p", {}, h("strong", { dir: "auto" }, seen.name)),
        h("p", { class: "muted" }, t("tf_made"), " ", fmt(seen.made_at), " · ", h("bdi", {}, seen.made_by), " · ", h("bdi", { dir: "ltr" }, `AAI ${seen.aai_version}`)), counts(seen.contents, seen.bytes)),
      seen.free_name !== seen.name ? h("div", { class: "notice" }, t("tf_taken").replace("{name}", () => seen.name)) : "", h("label", {}, h("span", {}, t("tf_name")), name),
      h("div", { class: "row" }, go, h("button", { class: "btn", testid: "tf-other", onclick: () => { api("DELETE", `/api/project-import/${seen.token}`).catch(() => {}); choose(); } }, t("tf_cancel"))));
    };
    let timer = null;
    const follow = (job) => {
      if (job.running) {
        coming.running = true;
        body.replaceChildren(working(job));
        if (!timer) {
          timer = setInterval(() => { if (body.isConnected) api("GET", `/api/project-import/${coming.seen.token}`).then(follow).catch(() => {}); }, 700);
          S.timers.push(timer);
        }
        return;
      }
      clearInterval(timer); timer = null; coming.running = false;
      if (job.error) { found(job.error); return; }
      const r = job.result;
      coming = null;
      useProject(r.project_id);
      toast(t("tf_done"));
      body.replaceChildren(h("div", { class: "notice good", testid: "tf-done" }, h("strong", {}, t("tf_done")), h("p", { dir: "auto" }, r.name), h("a", { class: "btn primary", href: `#/projects/${r.project_id}`, testid: "tf-open" }, t("tf_open"))),
        h("h4", {}, t("tf_next")), nextSteps(r.notes));
    };
    if (coming && coming.running) guarded(async () => follow(await api("GET", `/api/project-import/${coming.seen.token}`)));
    else if (coming) found();
    else choose();
    return card;
  }

  PAGES.transfer = async (page) => {
    page.append(h("div", { class: "card" }, h("p", {}, t("tf_intro"))));
    const receive = can("system.control") ? importCard() : h("div", { class: "card" }, h("h3", {}, t("tf_import")), h("p", {}, t("tf_admin")));  // stays when another project is chosen
    await projectScope(page, async (pid, body) => { body.append(pid ? await exportCard(pid) : h("div", { class: "card" }, h("h3", {}, t("tf_export")), empty(t("tf_pick")))); });
    page.append(receive);
  };
})();
