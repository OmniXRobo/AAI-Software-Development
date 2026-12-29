/* The application blueprint: one document from which AAI makes the application. This page keeps one draft for each project, with undo,
   and saves, checks, compares, approves, generates and verifies it. The parts are drawn by designer.js. */
(() => {
  "use strict";
  const { S, h, api, t, label, ask, fmt, num, pill, guarded, toast, dialog, confirmed, can, empty, projectPicker, PAGES } = window.AAI;
  const { field, button } = window.AAI.engineering;
  const { section } = window.AAI.models;
  const { tabs: PARTS, line, pick, tick, act, put, part, said, jsonBox } = window.AAI.designer;

  Object.assign(window.I18N.en, {
    blueprint: "Application Designer", b_overview: "Overview", b_technology: "Technology", b_versions: "Versions", b_build: "Application", b_document: "Document",
    b_none: "There is no blueprint yet. Let AAI put it together from the approved data model, workflows, rules and stories, or start with a complete example.", b_compose: "Put it together", b_take_over: "Take over approved parts", b_compose_note: "Takes over the approved data model, workflows and rules. What people changed in the blueprint stays.",
    b_example: "Start with this example", b_new: "Start empty", b_save: "Save", b_saved: "Saved as version {n}.", b_undo: "Undo", b_redo: "Do again", b_unsaved: "Not saved", b_check: "Check", b_ok: "Everything fits together.", b_wrong: "{n} points must be corrected before it can be approved",
    b_approve: "Approve", b_reject: "Reject", b_reject_why: "What must be changed?", b_discard: "Drop my changes", b_discard_ask: "Drop everything that is not saved?", b_left_out: "Left out",
    b_name: "Name of the application", b_name_ar: "Name in Arabic", b_domain: "Field of work", b_summary: "What it is for", b_languages: "Languages", b_currency: "Currency (three letters)", b_zone: "Time zone",
    b_waiting: "Waits for a person", b_waiting_note: "AAI suggested these points. Nothing here counts as confirmed until a person says so.", b_yes: "This is right", b_no: "This is wrong", b_by_ai: "Suggested by AI", b_by_user: "From a person", b_by_document: "From a document", b_add: "Add", b_text: "Text", b_source: "Source", b_advice: "Worth a look",
    requirements_of: "Requirements", assumptions: "Assumptions", risks: "Risks", security_requirements: "Security requirements", test_scenarios: "Test scenarios", acceptance_criteria: "Acceptance criteria", deployment_requirements: "Requirements for the operation", documentation_requirements: "Requirements for the documents",
    b_recommend: "AAI recommends", b_choose: "Choose", b_chosen: "Chosen", b_missing: "Not on this computer", b_all_here: "All tools are on this computer.", b_not_ready: "no tested generator", b_facts: "What follows from the choice", b_stack_note: "AAI never changes this by itself. After the application was generated, another choice replaces its server part, and AAI asks again before it does so.",
    language: "Language", framework: "Framework", frontend: "User interface", orm: "Access to the database", ui_test: "Tests in the browser", unit_test: "Unit tests", performance_test: "Load tests", package_manager: "Packages", build_tool: "Build tools", deployment: "Place of operation",
    b_compare: "Compare", b_with: "Compare with version", b_again: "Take this version again", b_changes: "Changes", b_touches: "Changed tables", b_depends: "Tables that depend on them", b_covers: "Requirements to test again", b_database: "Steps for the database", b_loses: "Data that will be deleted", b_blocked: "AAI does not do this by itself", b_whole: "Concerns the whole application", b_before: "Before", b_after: "After", b_same: "The versions are the same.", b_stack_other: "The technology is another one.",
    b_not_made: "Nothing has been generated yet.", b_made: "{f}, {n} files, {s} steps of the database", b_current: "It matches the approved blueprint.", b_old: "The approved blueprint is newer than the application.", b_preview: "Show what would change", b_generate: "Generate the application", b_generated: "Written. The checkpoint before it is {c}.", b_need_approved: "Approve a version first. AAI generates only what a person approved.",
    new_files: "New", changed: "Changed", same: "Unchanged", kept: "Changed by people: stays, the new text stands beside it as .aai-new", removed: "Removed", kept_old: "No longer needed, but changed by people: stays", b_ask_loss: "This deletes data in the database of the application:", b_ask_stack: "This replaces the server part of the application. Files that people changed stay.", b_yes_delete: "Yes, delete it", b_yes_replace: "Yes, replace it",
    b_verify: "Build and check the application", b_verifying: "AAI builds, tests, starts and checks the application. This takes a few minutes.", b_results: "Result of the last check", b_verify_failed: "The check could not run", area: "Area", check: "Check", detail: "Detail", b_docs_note: "The whole blueprint as text, for parts without a page of their own, such as personas and terms.",
  });
  Object.assign(window.I18N.ar, {
    blueprint: "مصمم التطبيق", b_overview: "نظرة عامة", b_technology: "التقنية", b_versions: "الإصدارات", b_build: "التطبيق", b_document: "المستند",
    b_none: "لا يوجد مخطط بعد. دع AAI يجمعه من نموذج البيانات ومسارات العمل والقواعد والقصص المعتمدة، أو ابدأ بمثال كامل.", b_compose: "اجمعه", b_take_over: "أخذ الأجزاء المعتمدة", b_compose_note: "يأخذ نموذج البيانات ومسارات العمل والقواعد المعتمدة، ويبقى ما غيّره الأشخاص في المخطط.",
    b_example: "ابدأ بهذا المثال", b_new: "ابدأ من الصفر", b_save: "حفظ", b_saved: "حُفظ كإصدار {n}.", b_undo: "تراجع", b_redo: "إعادة", b_unsaved: "غير محفوظ", b_check: "فحص", b_ok: "كل شيء متوافق.", b_wrong: "يجب تصحيح {n} من النقاط قبل الموافقة",
    b_approve: "موافقة", b_reject: "رفض", b_reject_why: "ما الذي يجب تغييره؟", b_discard: "إلغاء تغييراتي", b_discard_ask: "هل تريد إلغاء كل ما لم يُحفظ؟", b_left_out: "لم يؤخذ",
    b_name: "اسم التطبيق", b_name_ar: "الاسم بالعربية", b_domain: "مجال العمل", b_summary: "الغرض منه", b_languages: "اللغات", b_currency: "العملة (ثلاثة أحرف)", b_zone: "المنطقة الزمنية",
    b_waiting: "بانتظار شخص", b_waiting_note: "اقترح AAI هذه النقاط، ولا يُعد أي منها مؤكداً حتى يقول ذلك شخص.", b_yes: "هذا صحيح", b_no: "هذا خطأ", b_by_ai: "اقتراح الذكاء الاصطناعي", b_by_user: "من شخص", b_by_document: "من مستند", b_add: "إضافة", b_text: "النص", b_source: "المصدر", b_advice: "يستحق النظر",
    requirements_of: "المتطلبات", assumptions: "الافتراضات", risks: "المخاطر", security_requirements: "متطلبات الأمان", test_scenarios: "سيناريوهات الاختبار", acceptance_criteria: "معايير القبول", deployment_requirements: "متطلبات التشغيل", documentation_requirements: "متطلبات المستندات",
    b_recommend: "يوصي AAI بـ", b_choose: "اختيار", b_chosen: "المختار", b_missing: "غير موجود على هذا الحاسوب", b_all_here: "كل الأدوات موجودة على هذا الحاسوب.", b_not_ready: "لا يوجد مولّد مجرَّب", b_facts: "ما ينتج عن الاختيار", b_stack_note: "لا يغيّر AAI هذا من تلقاء نفسه. وبعد توليد التطبيق يستبدل الاختيار الجديد جزء الخادم، ويسأل AAI مرة أخرى قبل ذلك.",
    language: "لغة البرمجة", framework: "إطار العمل", frontend: "واجهة المستخدم", orm: "الوصول إلى قاعدة البيانات", ui_test: "الاختبار في المتصفح", unit_test: "اختبارات الوحدات", performance_test: "اختبارات الحمل", package_manager: "الحزم", build_tool: "أدوات البناء", deployment: "مكان التشغيل",
    b_compare: "مقارنة", b_with: "المقارنة مع الإصدار", b_again: "استخدام هذا الإصدار من جديد", b_changes: "التغييرات", b_touches: "الجداول المتغيرة", b_depends: "الجداول التي تعتمد عليها", b_covers: "متطلبات يجب اختبارها من جديد", b_database: "خطوات قاعدة البيانات", b_loses: "بيانات ستُحذف", b_blocked: "لا يفعله AAI من تلقاء نفسه", b_whole: "يخص التطبيق كله", b_before: "قبل", b_after: "بعد", b_same: "الإصداران متطابقان.", b_stack_other: "التقنية مختلفة.",
    b_not_made: "لم يُولَّد شيء بعد.", b_made: "{f}، {n} ملف، {s} خطوات لقاعدة البيانات", b_current: "يطابق المخطط المعتمد.", b_old: "المخطط المعتمد أحدث من التطبيق.", b_preview: "عرض ما سيتغير", b_generate: "توليد التطبيق", b_generated: "تمت الكتابة. نقطة الحفظ قبلها هي {c}.", b_need_approved: "وافق على إصدار أولاً، فلا يولّد AAI إلا ما وافق عليه شخص.",
    new_files: "جديد", changed: "تغيّر", same: "دون تغيير", kept: "غيّره أشخاص: يبقى، والنص الجديد بجانبه باسم .aai-new", removed: "أُزيل", kept_old: "لم يعد لازماً لكن غيّره أشخاص: يبقى", b_ask_loss: "هذا يحذف بيانات من قاعدة بيانات التطبيق:", b_ask_stack: "هذا يستبدل جزء الخادم في التطبيق. وتبقى الملفات التي غيّرها الأشخاص.", b_yes_delete: "نعم، احذفها", b_yes_replace: "نعم، استبدله",
    b_verify: "بناء التطبيق وفحصه", b_verifying: "يبني AAI التطبيق ويختبره ويشغّله ويفحصه. يستغرق هذا بضع دقائق.", b_results: "نتيجة آخر فحص", b_verify_failed: "تعذر تشغيل الفحص", area: "المجال", check: "الفحص", detail: "التفاصيل", b_docs_note: "المخطط كله كنص، للأجزاء التي ليس لها صفحة خاصة مثل الشخصيات والمصطلحات.",
  });
  Object.assign(window.LABEL_EN, { not_executed: "Not executed", not_applicable: "Not applicable", passed: "Passed", postgresql: "PostgreSQL" });
  Object.assign(window.LABEL_AR, { decided_by: "قرّره", not_executed: "لم يُنفَّذ", not_applicable: "لا ينطبق", passed: "ناجح", proposed: "مقترح" });

  const STATEMENTS = ["requirements", "assumptions", "risks", "security_requirements", "test_scenarios", "acceptance_criteria", "deployment_requirements", "documentation_requirements"];
  const nameOf = (p) => t(p === "requirements" ? "requirements_of" : p);
  const fill = (key, values) => Object.entries(values).reduce((s, [k, v]) => s.replace(`{${k}}`, () => v), t(key));
  const EMPTY = (name) => ({ format: 1, stack: { framework: "laravel", frontend: "react", database: "postgresql", deployment: "windows" }, project: { name }, localization: { languages: ["en", "ar"], currency: "AED", timezone: "Asia/Dubai" }, requirements: [], assumptions: [],
    roles: [{ key: "user", label: "User", label_ar: "مستخدم" }, { key: "manager", label: "Manager", label_ar: "مدير", inherits: ["user"] }], modules: [{ key: "main", label: "Main", label_ar: "الرئيسية", entities: ["item"] }],
    data_model: { entities: { item: { fields: { name: { type: "text", length: 100, required: true } }, access: { read: ["*"], create: ["user"], update: ["user"], delete: ["manager"] } } } }, entities: { item: { label: "Item", label_ar: "عنصر", plural: "Items", plural_ar: "العناصر", title: ["name"] } }, fields: { item: { name: { label: "Name", label_ar: "الاسم" } } } });

  // ---------------- the draft ----------------
  const drafts = new Map(); // what a person changed stays while they look at other pages
  window.addEventListener("beforeunload", (e) => { if ([...drafts.values()].some((d) => d.dirty)) e.preventDefault(); });
  const stamp = (v) => (v ? `${v.id} ${v.updated_at}` : "");

  function begin(pid, got) {
    const d = { pid, body: structuredClone(got.current.body), id: got.current.id, seen: stamp(got.versions[0]), undo: [], redo: [], dirty: false, sel: {}, tab: "overview", checked: null, documents: got.documents, readonly: !can("project.write") };
    /* Every change of the draft goes through here. ``key``: typing in one place is one step to undo. ``quiet``: the panel stays as it is. */
    d.change = (fn, { key, quiet } = {}) => {
      const now = Date.now(), before = JSON.stringify(d.body);
      if (!(key && d.last && d.last.key === key && now - d.last.at < 3000)) { d.undo.push(before); if (d.undo.length > 100) d.undo.shift(); }
      d.last = { key, at: now }; d.redo = [];
      fn();
      d.dirty = true; d.checked = null; d.folded = true; // the list moves nothing under the pointer while somebody works
      clearTimeout(d.soon); d.soon = setTimeout(() => { if (d.test && d.dirty) d.test(); }, 900);
      if (quiet) { d.quiet = true; if (d.paint) d.paint(); d.quiet = false; d.bar(); } else d.draw();
    };
    d.back = (from, to) => { if (!from.length) return; to.push(JSON.stringify(d.body)); d.body = JSON.parse(from.pop()); d.dirty = true; d.checked = null; d.last = null; d.draw(); };
    return d;
  }

  // ---------------- overview ----------------
  function statements(d) {
    const newId = (p) => { const start = { requirements: "R", assumptions: "A", risks: "RI", security_requirements: "S", test_scenarios: "T", acceptance_criteria: "AC", deployment_requirements: "D", documentation_requirements: "DOC" }[p], ids = (d.body[p] || []).map((s) => s.id); let i = ids.length + 1; while (ids.includes(`${start}-${i}`)) i += 1; return `${start}-${i}`; };
    const decide = (p, s, status) => d.change(() => { d.body[p].find((x) => x.id === s.id).status = status; });
    const one = (p, s) => h("li", { class: "bp-point", testid: `bp-point-${s.id}` }, h("div", {}, h("b", { dir: "ltr" }, s.id), " ", h("span", { dir: "auto" }, s.text), h("div", { class: "muted small" }, t({ ai: "b_by_ai", document: "b_by_document" }[s.origin] || "b_by_user"), s.source ? ` · ${s.source}` : "", s.answer ? ` · ${s.answer}` : "")), h("span", { class: "spacer" }), pill(s.status || "proposed"),
      d.readonly || (s.status || "proposed") !== "proposed" ? (d.readonly ? null : button("↺", `bp-reopen-${s.id}`, () => decide(p, s, "proposed"), "ghost small")) : [button(t("b_yes"), `bp-yes-${s.id}`, () => decide(p, s, "approved"), "small"), button(t("b_no"), `bp-no-${s.id}`, () => decide(p, s, "rejected"), "small")]);
    const waiting = STATEMENTS.flatMap((p) => (d.body[p] || []).filter((s) => (s.status || "proposed") === "proposed").map((s) => [p, s]));
    const add = () => { const kind = h("select", { testid: "bp-new-kind" }, STATEMENTS.map((p) => h("option", { value: p }, nameOf(p)))), text = h("textarea", { rows: 3, required: true, testid: "bp-new-text" });
      const el = dialog(t("b_add"), h("form", { onsubmit: (e) => { e.preventDefault(); const p = kind.value, v = text.value.trim(); if (!v) return; el.close(); d.change(() => { d.body[p] = [...(d.body[p] || []), { id: newId(p), text: v, origin: "user", status: "approved" }]; }); } }, field(label("kind"), kind), field(t("b_text"), text), h("div", { class: "row end" }, h("button", { class: "btn primary", type: "submit", testid: "bp-new-ok" }, t("b_add")))), "bp-new"); };
    return [waiting.length ? h("div", { class: "card", testid: "bp-waiting" }, h("h3", {}, `${t("b_waiting")} (${num(waiting.length)})`), h("p", { class: "muted small" }, t("b_waiting_note")), h("ul", { class: "bp-points" }, waiting.map(([p, s]) => one(p, s)))) : null,
      STATEMENTS.filter((p) => (d.body[p] || []).length).map((p) => section(`${nameOf(p)} (${num(d.body[p].length)})`, false, h("ul", { class: "bp-points" }, d.body[p].map((s) => one(p, s))))), d.readonly ? null : h("div", { class: "row" }, button(t("b_add"), "bp-add", add, "small"))];
  }
  function overview(d, box) {
    const p = d.body.project, place = d.body.localization || {}, set = (k) => (v) => put(d.body.project, k, v), setPlace = (k) => (v) => put(part(d, "localization"), k, v);
    const speaks = place.languages || ["en"], facts = d.documents && d.documents.problems.length === 0 ? d.documents : null, open = (tab, sel) => () => { d.sel = sel || {}; d.open(tab); };
    const count = (tab, n) => h("button", { type: "button", class: "stat ds-count", testid: `bp-count-${tab}`, onclick: open(tab) }, h("span", { class: "value" }, num(n)), h("span", { class: "label" }, t(PARTS[tab][0])));
    box.append(h("div", { class: "stats" }, count("tables", Object.keys(d.body.data_model.entities).length), count("flows", Object.keys(d.body.workflows || {}).length), count("rules", Object.keys(d.body.business_rules || {}).length), count("dashboard", (d.body.reports || []).length), count("roles", d.body.roles.length)),
      h("div", { class: "card" }, h("div", { class: "two" }, line(d, t("b_name"), p.name, (v) => { p.name = v; d.body.project.name = v; }, { testid: "bp-name" }), line(d, t("b_name_ar"), p.name_ar, set("name_ar"), { dir: "rtl", lang: "ar" }), line(d, t("b_domain"), p.domain, set("domain")), line(d, t("b_summary"), p.summary, set("summary")),
        line(d, t("b_currency"), place.currency, (v) => setPlace("currency")(v.toUpperCase()), { dir: "ltr", maxlength: 3 }), line(d, t("b_zone"), place.timezone, setPlace("timezone"), { dir: "ltr" })),
      h("div", { class: "row" }, h("span", { class: "small" }, t("b_languages")), [["en", "English"], ["ar", "العربية"]].map(([k, n]) => tick(d, n, speaks.includes(k), (on) => { const next = on ? ["en", "ar"].filter((x) => x === k || speaks.includes(x)) : speaks.filter((x) => x !== k); part(d, "localization").languages = next.length ? next : speaks; }, `bp-lang-${k}`)))),
      ...statements(d).flat().filter(Boolean),
      facts && facts.advice.filter((a) => !a.advice.startsWith("Suggested by AI")).length ? section(`${t("b_advice")} (${num(facts.advice.filter((a) => !a.advice.startsWith("Suggested by AI")).length)})`, false, h("ul", {}, facts.advice.filter((a) => !a.advice.startsWith("Suggested by AI")).map((a) => h("li", { dir: "ltr" }, h("code", {}, a.where), " ", a.advice)))) : "");
  }

  // ---------------- technology ----------------
  async function technology(d, box) {
    const got = await api("GET", `/api/projects/${d.pid}/blueprint/technology`), now = { ...got.standard, ...(d.body.stack || {}) }, best = got.recommendation;
    const set = (k, v) => d.change(() => { d.body.stack = { ...now, [k]: v }; });
    const cards = got.choices.framework.map((c) => { const o = best && best.options.find((x) => x.id === c.id), missing = o ? o.missing_tools : got.needs[c.id].filter((x) => !got.installed.includes(x)), on = now.framework === c.id;
      return h("div", { class: `card bp-stack${on ? " on" : ""}`, testid: `bp-stack-${c.id}` }, h("h4", {}, c.label), best && best.choice.framework === c.id ? h("p", { class: "small" }, h("b", {}, t("b_recommend"))) : null, o ? h("p", { class: "small", dir: "ltr" }, o.for_and_against) : null, h("p", { class: missing.length ? "small bp-missing" : "small muted" }, missing.length ? `${t("b_missing")}: ${missing.join(", ")}` : t("b_all_here")),
        on ? h("b", {}, t("b_chosen")) : d.readonly ? null : button(t("b_choose"), `bp-choose-${c.id}`, () => set("framework", c.id), "small")); });
    const rest = ["frontend", "database", "deployment"].map((k) => field(t(k === "database" ? "m_database" : k), h("select", { disabled: d.readonly, testid: `bp-${k}`, onchange: (e) => set(k, e.target.value) }, got.choices[k].map((c) => h("option", { value: c.id, selected: c.id === now[k], disabled: !c.ready }, c.ready ? c.label : `${c.label} (${t("b_not_ready")})`)))));
    const facts = { ...got.described[now.framework], ...Object.fromEntries(["frontend", "database", "deployment"].map((k) => [k, (got.choices[k].find((c) => c.id === now[k]) || {}).label || now[k]])) };
    box.replaceChildren(h("div", { class: "card" }, h("p", { class: "muted small" }, t("b_stack_note")), best ? h("ul", { class: "small" }, best.reasons.map((r) => h("li", { dir: "ltr" }, r))) : null), h("div", { class: "grid wide" }, cards), h("div", { class: "card fields" }, rest),
      h("div", { class: "card" }, h("h3", {}, t("b_facts")), h("div", { class: "table-wrap" }, h("table", { testid: "bp-facts", "data-enhanced": "1" }, h("tbody", {}, Object.entries(facts).map(([k, v]) => h("tr", {}, h("th", { scope: "row" }, k === "database" ? t("m_database") : k === "api" ? "API" : t(k)), h("td", { dir: "ltr" }, v))))))));
  }

  // ---------------- versions ----------------
  const short = (v) => { const s = v === undefined ? "" : typeof v === "string" ? v : JSON.stringify(v); return s.length > 240 ? `${s.slice(0, 239)}…` : s; };
  function impactView(r) {
    const names = (title, items, testid) => (items && items.length ? h("div", { class: "card", testid }, h("h4", {}, title), h("p", { dir: "ltr" }, items.join(", "))) : null);
    if (!r.changes.length) return h("p", { class: "notice" }, t("b_same"));
    const db = r.database || {};
    return h("div", { testid: "bp-impact" }, r.problems && r.problems.length ? h("div", { class: "notice" }, h("ul", {}, r.problems.map((x) => h("li", { dir: "ltr" }, x)))) : null, r.stack_changed ? h("p", { class: "notice" }, t("b_stack_other")) : null,
      (db.loses || []).length ? h("div", { class: "notice bad", testid: "bp-loses" }, h("b", {}, t("b_loses")), h("ul", {}, db.loses.map((x) => h("li", { dir: "ltr" }, x)))) : null, (db.blocked || []).length ? h("div", { class: "notice" }, h("b", {}, t("b_blocked")), h("ul", {}, db.blocked.map((x) => h("li", { dir: "ltr" }, x)))) : null,
      h("div", { class: "grid wide" }, names(t("b_touches"), r.entities), names(t("b_depends"), r.depending), names(t("b_covers"), r.requirements), names(t("b_whole"), r.whole_application)),
      h("div", { class: "card" }, h("h4", {}, `${t("b_changes")} (${num(r.changes.length)})`), h("div", { class: "table-wrap" }, h("table", { testid: "bp-changes" }, h("thead", {}, h("tr", {}, [label("where"), label("action"), t("b_before"), t("b_after")].map((x) => h("th", {}, x)))), h("tbody", {}, r.changes.map((c) => h("tr", { class: `bp-${c.change}` }, h("td", { dir: "ltr" }, c.path), h("td", {}, label(c.change)), h("td", { dir: "auto" }, short(c.old)), h("td", { dir: "auto" }, short(c.new)))))))),
      (db.statements || []).length ? section(`${t("b_database")} (${num(db.statements.length)})`, false, h("pre", { class: "log", dir: "ltr" }, db.statements.join(";\n\n"))) : null);
  }
  function versions(d, box) {
    const all = d.state.versions, out = h("div");
    const compare = (id, before) => guarded(async () => { out.replaceChildren(impactView(await api("GET", `/api/projects/${d.pid}/blueprint/${id}/compare?before=${before}`))); out.scrollIntoView({ block: "nearest" }); });
    const again = (v) => guarded(async () => {
      if (d.dirty && !(await confirmed(t("b_discard_ask"), t("b_discard")))) return;
      await api("POST", `/api/projects/${d.pid}/blueprint/${v.id}/restore`); drafts.delete(d.pid); await d.reload("versions");
    });
    const row = (v, i) => h("tr", {}, h("td", {}, num(v.version)), h("td", {}, pill(v.status)), h("td", { dir: "auto" }, `${v.source || ""} ${v.editors.join(", ")}`.trim()), h("td", { "data-sort": v.updated_at }, fmt(v.updated_at)),
      h("td", { dir: "auto" }, [v.decided_by, v.decision_comment].filter(Boolean).join(": ")),
      h("td", {}, h("div", { class: "row" }, i < all.length - 1 ? button(t("b_compare"), `bp-compare-${v.version}`, () => compare(v.id, all[i + 1].id), "small") : null, i && !d.readonly ? button(t("b_again"), `bp-restore-${v.version}`, () => again(v), "small") : null)));
    const heads = [label("version"), label("status"), t("b_source"), label("updated_at"), label("decided_by"), ""];
    const other = all.length > 2 ? field(t("b_with"), h("select", { testid: "bp-with", onchange: (e) => { if (e.target.value) compare(all[0].id, e.target.value); } }, h("option", { value: "" }, "–"), all.slice(1).map((v) => h("option", { value: v.id }, `${num(v.version)} · ${label(v.status)}`)))) : null;
    box.append(h("div", { class: "card" }, h("div", { class: "table-wrap" }, h("table", { testid: "bp-versions" }, h("thead", {}, h("tr", {}, heads.map((x) => h("th", {}, x)))), h("tbody", {}, all.map(row)))), other), out);
  }

  // ---------------- the application ----------------
  const RESULTS = ["passed", "failed", "blocked", "not_executed", "not_applicable"];
  function files(made) {
    return ["new", "changed", "removed", "kept", "kept_old", "same"].filter((k) => (made.files[k] || []).length).map((k) => section(`${t(k === "new" ? "new_files" : k)} (${num(made.files[k].length)})`, ["changed", "removed", "kept"].includes(k), h("ul", { class: "bp-files", dir: "ltr", testid: `bp-files-${k}` }, made.files[k].map((f) => h("li", {}, f)))));
  }
  function application(d, box) {
    const g = d.state.generated, v = d.state.verification, effect = d.state.versions.find((x) => x.status === "approved"), out = h("div", { testid: "bp-made" });
    const preview = () => api("GET", `/api/projects/${d.pid}/blueprint/preview`);
    const generate = () => guarded(async () => {
      const plan = await preview(), want = {};
      if (plan.stack_changed) { if (!(await confirmed(t("b_ask_stack"), t("b_yes_replace")))) return; want.change_stack = true; }
      if (plan.loses.length) { if (!(await confirmed(`${t("b_ask_loss")} ${plan.loses.join("; ")}`, t("b_yes_delete")))) return; want.accept_loss = true; }
      const made = await api("POST", `/api/projects/${d.pid}/blueprint/generate`, want);
      await d.reload("build"); toast(fill("b_generated", { c: made.checkpoint }));
      const place = document.querySelector("[data-testid=bp-made]"); if (place) place.replaceChildren(...files(made));
    });
    const last = v.last, load = last && last.load;
    box.append(...[h("div", { class: "card" }, g ? [h("p", {}, h("b", {}, fill("b_made", { f: g.framework, n: num(g.files), s: num(g.database_steps) }))), h("p", { testid: "bp-state" }, t(g.up_to_date ? "b_current" : "b_old"))] : h("p", { testid: "bp-state" }, t("b_not_made")), effect ? null : h("p", { class: "notice" }, t("b_need_approved")),
      h("div", { class: "row" }, effect ? button(t("b_preview"), "bp-preview", () => guarded(async () => { const plan = await preview(); out.replaceChildren(...(plan.loses.length ? [h("div", { class: "notice bad" }, h("b", {}, t("b_loses")), h("ul", {}, plan.loses.map((x) => h("li", { dir: "ltr" }, x))))] : []), ...files(plan)); })) : null, effect && !d.readonly ? button(t("b_generate"), "bp-generate", generate, "primary") : null,
        g && can("task.create") && !v.running ? button(t("b_verify"), "bp-verify", () => guarded(async () => { await api("POST", `/api/projects/${d.pid}/blueprint/verify`); await d.reload("build"); })) : null)),
    v.running ? h("p", { class: "notice", role: "status", testid: "bp-verifying" }, t("b_verifying")) : null, v.error ? h("p", { class: "notice bad" }, `${t("b_verify_failed")}: ${v.error}`) : null, out,
    last ? h("div", { class: "card", testid: "bp-results" }, h("div", { class: "card-head" }, h("h3", {}, t("b_results")), h("span", { class: "spacer" }), pill(String(last.verdict).toLowerCase()), h("span", { class: "muted small" }, `${fmt(last.started)}${last.seconds ? ` · ${num(Math.round(last.seconds))} s` : ""}`)),
      h("div", { class: "stats" }, RESULTS.map((k) => h("div", { class: `stat${k === "failed" && last.summary[k] ? " bad" : ["blocked", "not_executed"].includes(k) && last.summary[k] ? " warn" : ""}` }, h("div", { class: "value" }, num(last.summary[k] || 0)), h("div", { class: "label" }, label(k))))),
      load && load.requests ? h("p", { class: "small" }, `JMeter: ${num(load.requests)} · p95 ${num(load.p95_ms)} ms · ${label("errors")}: ${num(load.errors || 0)}`) : null,
      h("div", { class: "table-wrap" }, h("table", { testid: "bp-result-table" }, h("thead", {}, h("tr", {}, ["area", "check", "result", "detail"].map((c) => h("th", {}, c === "result" ? label(c) : t(c))))), h("tbody", {}, last.results.map((r) => h("tr", {}, h("td", {}, label(r.area)), h("td", { dir: "auto" }, r.check), h("td", {}, pill(r.result)), h("td", { dir: "auto" }, short(r.detail)))))))) : null].filter(Boolean));
    if (v.running) d.later = setTimeout(() => { if (box.isConnected && d.tab === "build") guarded(() => d.reload("build")); }, 5000);
  }
  const text = (d, box) => box.append(h("p", { class: "muted small" }, t("b_docs_note")), jsonBox(d, d.body, (v) => { d.body = v; }, "bp-json"));

  const TABS = { overview: ["b_overview", overview], ...PARTS, technology: ["b_technology", technology], versions: ["b_versions", versions], build: ["b_build", application], document: ["b_document", text] };

  // ---------------- the page ----------------
  function first(pid, body, got, reload) {
    const go = (path, data) => guarded(async () => { const r = await api("POST", `/api/projects/${pid}/blueprint/${path}`, data); if (r.left_out && r.left_out.length) toast(`${t("b_left_out")}: ${r.left_out.map((x) => (typeof x === "string" ? x : Object.values(x).join(" "))).join("; ").slice(0, 400)}`, true); await reload(); });
    if (!can("project.write")) { body.replaceChildren(h("div", { class: "card" }, empty(t("b_none")))); return; }
    body.replaceChildren(h("div", { class: "card" }, h("p", {}, t("b_none")), h("div", { class: "row" }, button(t("b_compose"), "bp-compose", () => go("compose"), "primary"), button(t("b_new"), "bp-empty", () => guarded(async () => { await api("POST", `/api/projects/${pid}/models`, { kind: "blueprint", key: "application", name: "Application", body: EMPTY("Application"), expected: "" }); await reload(); })))),
      h("div", { class: "grid wide" }, got.examples.map((x) => h("div", { class: "card" }, h("h3", {}, x.name), h("p", { class: "small", dir: "auto" }, x.summary), button(t("b_example"), `bp-example-${x.id}`, () => go("example", { name: x.id }), "small")))));
  }

  PAGES.blueprint = (page) => projectPicker(page, async function show(pid, body, tab) {
    const got = await api("GET", `/api/projects/${pid}/blueprint`), wanted = typeof tab === "string" ? tab : null;
    if (!got.current) { drafts.delete(pid); first(pid, body, got, () => show(pid, body)); return; }
    let d = drafts.get(pid);
    if (!d || !d.dirty) { const kept = d; got.documents = (await api("GET", `/api/models/${got.current.id}`)).documents; d = begin(pid, got); if (kept) { d.tab = kept.tab; d.sel = kept.sel; } drafts.set(pid, d); d.checked = d.documents.problems; }
    d.state = got; if (wanted) d.tab = wanted; if (!TABS[d.tab]) d.tab = "overview";
    d.reload = (next) => show(pid, body, next || d.tab);
    d.open = (next) => { d.tab = next; d.draw(); };
    const check = async () => { const x = await api("POST", "/api/models/check", { kind: "blueprint", key: "application", body: d.body }); d.documents = x; d.checked = x.problems; d.folded = false; d.bar(); return x.problems; };
    // While a person designs, mistakes show by themselves. An answer about an older state of the draft is not shown.
    d.test = async () => { const asked = JSON.stringify(d.body); try { const x = await api("POST", "/api/models/check", { kind: "blueprint", key: "application", body: JSON.parse(asked) }); if (JSON.stringify(d.body) !== asked) return; d.documents = x; d.checked = x.problems; d.bar(); if (d.paint && ["tables", "screens"].includes(d.tab)) { d.quiet = true; d.paint(); d.quiet = false; } } catch { /* the button Check says why */ } };
    const store = () => guarded(async () => {
      await api("POST", `/api/projects/${pid}/models`, { kind: "blueprint", key: "application", name: d.body.project.name, body: d.body, expected: d.seen });
      drafts.delete(pid); const at = { tab: d.tab, sel: d.sel }; await show(pid, body, at.tab); const now = drafts.get(pid); now.sel = at.sel; now.draw(); toast(fill("b_saved", { n: num(now.state.current.version) }));
    });
    const decide = (status) => guarded(async () => { const comment = status === "rejected" ? await ask(t("b_reject_why")) : ""; if (comment === null) return; await api("POST", `/api/models/${got.current.id}/status`, { status, comment }); await d.reload(); });
    const bar = h("div", { class: "card bp-bar", testid: "bp-bar" }), place = h("div", { class: "bp-body", id: `bp-panel-${pid}`, role: "tabpanel" }), list = h("div", { class: "tabs", role: "tablist", "aria-label": t("blueprint") });
    const undo = button(t("b_undo"), "bp-undo", () => d.back(d.undo, d.redo), "small"), redo = button(t("b_redo"), "bp-redo", () => d.back(d.redo, d.undo), "small"), save = button(t("b_save"), "bp-save", store, "primary small"), state = h("span", { testid: "bp-dirty", role: "status" }), wrong = h("div"), points = h("button", { type: "button", class: "btn ghost small bp-points-open", testid: "bp-live-problems", hidden: true, onclick: () => { d.folded = false; d.bar(); } });
    const m = got.current, drop = button(t("b_discard"), "bp-discard", () => guarded(async () => { if (await confirmed(t("b_discard_ask"), t("b_discard"))) { drafts.delete(pid); await show(pid, body, d.tab); } }), "small"), decides = h("span", { class: "row" });
    bar.append(h("div", { class: "row" }, h("b", { dir: "auto" }, d.body.project.name), h("span", { class: "muted" }, `${label("version")} ${num(m.version)}`), pill(m.status), state, points, h("span", { class: "spacer" }), d.readonly ? null : [undo, redo, drop], button(t("b_check"), "bp-check", () => guarded(async () => { if (!(await check()).length) toast(t("b_ok")); }), "small"), d.readonly ? null : save, decides,
      d.readonly || m.status === "draft" && d.dirty ? null : button(t("b_take_over"), "bp-compose", () => guarded(async () => { if (!(await confirmed(t("b_compose_note"), t("b_take_over")))) return; if (d.dirty) throw new Error(t("b_unsaved")); await api("POST", `/api/projects/${pid}/blueprint/compose`); drafts.delete(pid); await show(pid, body, d.tab); }), "ghost small")), wrong);
    d.bar = () => {
      undo.disabled = !d.undo.length; redo.disabled = !d.redo.length; save.disabled = !d.dirty; drop.hidden = !d.dirty; state.className = d.dirty ? "pill warn" : ""; state.textContent = d.dirty ? t("b_unsaved") : "";
      decides.replaceChildren(...(m.status === "draft" && !d.dirty ? [got.may_decide && d.checked && !d.checked.length ? button(t("b_approve"), "bp-approve", () => decide("approved"), "small") : null, can("project.write") ? button(t("b_reject"), "bp-reject", () => decide("rejected"), "small") : null].filter(Boolean) : []));
      points.hidden = !(d.folded && d.checked && d.checked.length); points.textContent = points.hidden ? "" : `⚠ ${num(d.checked.length)}`; points.title = points.hidden ? "" : fill("b_wrong", { n: num(d.checked.length) }); points.setAttribute("aria-label", points.title);
      wrong.replaceChildren(...(!d.folded && d.checked && d.checked.length ? [h("div", { class: "notice", testid: "bp-problems" }, h("b", {}, fill("b_wrong", { n: num(d.checked.length) })), h("ul", {}, d.checked.slice(0, 12).map((p) => h("li", { dir: "ltr" }, p))))] : []));
    };
    d.draw = () => {
      clearTimeout(d.later);
      const on = document.activeElement, back = on && place.contains(on) ? on.dataset.testid : null, top = [...place.querySelectorAll(".ds-panel,.ds-side")].map((x) => x.scrollTop);
      list.replaceChildren(...Object.entries(TABS).map(([k, [name]]) => h("button", { type: "button", role: "tab", id: `bp-tab-${pid}-${k}`, "aria-selected": String(k === d.tab), "aria-controls": place.id, tabindex: k === d.tab ? "0" : "-1", testid: `bp-tab-${k}`, onclick: () => { d.open(k); }, onkeydown: (e) => { const all = Object.keys(TABS), step = { ArrowRight: S.lang === "ar" ? -1 : 1, ArrowLeft: S.lang === "ar" ? 1 : -1 }[e.key]; if (!step) return; e.preventDefault(); d.open(all[(all.indexOf(k) + step + all.length) % all.length]); list.querySelector("[aria-selected=true]").focus(); } }, t(name))));
      place.setAttribute("aria-labelledby", `bp-tab-${pid}-${d.tab}`);
      place.replaceChildren(); d.paint = null; d.bar();
      try { const made = TABS[d.tab][1](d, place); if (made && made.catch) made.catch((e) => toast(e.message, true)); } catch (e) { // a draft that was written as JSON can be incomplete
        place.replaceChildren(h("p", { class: "notice" }, String(e.message)), jsonBox(d, d.body, (v) => { d.body = v; }, "bp-json")); }
      place.querySelectorAll(".ds-panel,.ds-side").forEach((x, i) => { x.scrollTop = top[i] || 0; });
      if (back) { const again = place.querySelector(`[data-testid="${CSS.escape(back)}"]`); if (again) again.focus({ preventScroll: true }); }
    };
    body.replaceChildren(bar, list, place); d.draw();
  });
})();
