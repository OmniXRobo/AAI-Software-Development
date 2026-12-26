/* The visual application designer: tables, screens, menu, reports, workflows, rules and roles of the application blueprint.
   Every part changes one draft in memory (blueprint.js keeps, checks and saves it). What can be dragged can also be moved with
   Alt and the arrow keys, and with the buttons in the panel, so nobody needs a mouse. */
(() => {
  "use strict";
  const { S, h, api, t, label, ask, num, toast, pill, guarded, dialog, confirmed, empty } = window.AAI;
  const { field, select, list, button, ruleRows, ruleIsFlat } = window.AAI.engineering;
  const { modelDrawing, flowDrawing, flowRows, section } = window.AAI.models;

  Object.assign(window.I18N.en, {
    d_tables: "Tables", d_screens: "Screens", d_menu: "Menu", d_dash: "Dashboard and reports", d_flows: "Workflows", d_rules: "Business rules", d_roles: "Roles and permissions", d_api: "API and connections",
    d_add_table: "Add table", d_add_field: "Add field", d_add_section: "Add section", d_add_module: "Add menu group", d_add_report: "Add report", d_add_role: "Add role", d_add_flow: "Add workflow", d_add_rule: "Add rule", d_add_notice: "Add notification", d_add_condition: "Add condition", d_add_link: "Add connection",
    d_name_new: "Short name (small letters, digits and _)", d_label: "Text (English)", d_label_ar: "Text (Arabic)", d_plural: "Several (English)", d_plural_ar: "Several (Arabic)", d_help: "Help text (English)", d_help_ar: "Help text (Arabic)",
    d_type: "Type", d_length: "Longest text", d_links: "Chosen from the table", d_required: "Must be filled in", d_unique: "No value twice", d_personal: "Personal data", d_values: "Permitted values (comma)", d_format: "Shown as", d_min: "Smallest value", d_max: "Largest value", d_default: "Value at the start",
    d_depends: "The list depends on", d_calc: "Calculated by AAI", d_calc_from: "From these fields", d_total_of: "Total of", d_read: "Who sees this field", d_write: "Who changes this field", d_all_who: "Nobody chosen: everybody who may open the record.",
    d_rename: "Rename", d_remove: "Remove", d_up: "Earlier", d_down: "Later", d_place: "Place on the form", d_not_placed: "Not on the form", d_not_shown: "Not in the list", d_form: "Form", d_list: "List", d_view_as: "Show it as", d_everyone: "Everybody",
    d_drag: "Drag to move, or press Alt with an arrow key. Click to change.", d_columns: "Columns", d_section: "Section", d_sort: "Sorted by", d_descending: "Largest or newest first", d_hidden: "Not in the menu", d_empty_zone: "Drag something here", d_nothing: "Click a part to change it.",
    d_title_fields: "Name of a record (fields, comma)", d_number: "Letters of the running number", d_files: "Files can be attached", d_unique_groups: "Combinations that exist only once (one per line, fields with a comma)", d_locked: "Cannot be changed in these states",
    d_on_dash: "On the dashboard", d_only_report: "Only on the reports page", d_measure: "Measure", d_group: "For each", d_of: "Of the field", d_shown: "Shown as", d_who_sees: "Who sees it", d_where: "Only records where", d_state: "State of the workflow", d_shape: "The figures come from the finished application.",
    d_event: "When", d_who: "Who is told", d_message: "Message (English)", d_message_ar: "Message (Arabic)", d_notices: "Notifications", d_entity: "Table", d_json: "Edit as JSON", d_json_bad: "This is not correct JSON, so it was not taken over.", d_rule_from: "Where the value comes from", d_own_field: "Field of this table",
    d_inherits: "Also has the rights of", d_matrix: "Who may do what", d_matrix_note: "C create, R read, U change, D delete. A dotted letter comes from another role.", d_scope: "Which records", d_no_limit: "All records", d_restricted: "Fields with limits", d_everybody: "Everybody who is signed in",
    d_api_note: "These addresses follow from the tables and workflows. Their full description is written into the application as OpenAPI.", d_links_out: "Connections to other systems", d_links_note: "AAI writes them down as requirements. The development agent builds them; nothing connects to another system by itself.",
    d_also: "This went or changed too", d_drawing: "Drawing", d_settings: "Settings of this table", d_menu_note: "The order here is the order in the menu.", d_no_group: "In no group (at the end of the menu)", d_calc_tag: "calculated", d_total_tag: "total", d_locked_tag: "limited", d_moves: "Moves", 
  });
  Object.assign(window.I18N.ar, {
    d_tables: "الجداول", d_screens: "الشاشات", d_menu: "القائمة", d_dash: "لوحة المعلومات والتقارير", d_flows: "مسارات العمل", d_rules: "قواعد العمل", d_roles: "الأدوار والصلاحيات", d_api: "الواجهة البرمجية والاتصالات",
    d_add_table: "إضافة جدول", d_add_field: "إضافة حقل", d_add_section: "إضافة قسم", d_add_module: "إضافة مجموعة", d_add_report: "إضافة تقرير", d_add_role: "إضافة دور", d_add_flow: "إضافة مسار عمل", d_add_rule: "إضافة قاعدة", d_add_notice: "إضافة إشعار", d_add_condition: "إضافة شرط", d_add_link: "إضافة اتصال",
    d_name_new: "اسم مختصر (أحرف لاتينية صغيرة وأرقام و_)", d_label: "النص (بالإنجليزية)", d_label_ar: "النص (بالعربية)", d_plural: "الجمع (بالإنجليزية)", d_plural_ar: "الجمع (بالعربية)", d_help: "نص المساعدة (بالإنجليزية)", d_help_ar: "نص المساعدة (بالعربية)",
    d_type: "النوع", d_length: "أطول نص", d_links: "يُختار من الجدول", d_required: "إلزامي", d_unique: "لا تتكرر القيمة", d_personal: "بيانات شخصية", d_values: "القيم المسموحة (بفاصلة)", d_format: "طريقة العرض", d_min: "أصغر قيمة", d_max: "أكبر قيمة", d_default: "القيمة في البداية",
    d_depends: "تعتمد القائمة على", d_calc: "يحسبه التطبيق", d_calc_from: "من هذه الحقول", d_total_of: "مجموع", d_read: "من يرى هذا الحقل", d_write: "من يغيّر هذا الحقل", d_all_who: "دون اختيار: كل من يستطيع فتح السجل.",
    d_rename: "إعادة التسمية", d_remove: "إزالة", d_up: "إلى الأمام", d_down: "إلى الخلف", d_place: "المكان في النموذج", d_not_placed: "ليس في النموذج", d_not_shown: "ليس في القائمة", d_form: "النموذج", d_list: "القائمة", d_view_as: "العرض كما يراه", d_everyone: "الجميع",
    d_drag: "اسحب للنقل، أو اضغط Alt مع سهم. انقر للتغيير.", d_columns: "الأعمدة", d_section: "القسم", d_sort: "الترتيب حسب", d_descending: "الأكبر أو الأحدث أولاً", d_hidden: "لا يظهر في القائمة", d_empty_zone: "اسحب شيئاً إلى هنا", d_nothing: "انقر على جزء لتغييره.",
    d_title_fields: "اسم السجل (حقول بفاصلة)", d_number: "أحرف الرقم التسلسلي", d_files: "يمكن إرفاق ملفات", d_unique_groups: "تركيبات لا تتكرر (واحدة في كل سطر، والحقول بفاصلة)", d_locked: "لا يمكن تغييره في هذه الحالات",
    d_on_dash: "على لوحة المعلومات", d_only_report: "في صفحة التقارير فقط", d_measure: "القياس", d_group: "لكل", d_of: "من الحقل", d_shown: "العرض", d_who_sees: "من يراه", d_where: "فقط السجلات التي فيها", d_state: "حالة مسار العمل", d_shape: "تأتي الأرقام من التطبيق بعد اكتماله.",
    d_event: "عند", d_who: "من يُبلَّغ", d_message: "الرسالة (بالإنجليزية)", d_message_ar: "الرسالة (بالعربية)", d_notices: "الإشعارات", d_entity: "الجدول", d_json: "التعديل بصيغة JSON", d_json_bad: "صيغة JSON غير صحيحة، لذلك لم تُعتمد.", d_rule_from: "مصدر القيمة", d_own_field: "حقل من هذا الجدول",
    d_inherits: "له أيضاً حقوق", d_matrix: "من يستطيع ماذا", d_matrix_note: "C إنشاء، R قراءة، U تغيير، D حذف. الحرف المنقّط يأتي من دور آخر.", d_scope: "أي سجلات", d_no_limit: "كل السجلات", d_restricted: "حقول محدودة", d_everybody: "كل من سجّل الدخول",
    d_api_note: "تنتج هذه العناوين من الجداول ومسارات العمل، ويُكتب وصفها الكامل في التطبيق بصيغة OpenAPI.", d_links_out: "اتصالات بأنظمة أخرى", d_links_note: "يسجلها AAI كمتطلبات ويبنيها وكيل التطوير، ولا يتصل شيء بنظام آخر من تلقاء نفسه.",
    d_also: "أُزيل أو تغيّر أيضاً", d_drawing: "الرسم", d_settings: "إعدادات هذا الجدول", d_menu_note: "الترتيب هنا هو الترتيب في القائمة.", d_no_group: "دون مجموعة (في آخر القائمة)", d_calc_tag: "محسوب", d_total_tag: "مجموع", d_locked_tag: "محدود", d_moves: "الانتقالات",
  });
  Object.assign(window.LABEL_EN, { multiply: "Multiply", add: "Add", subtract: "Subtract", count: "Number of records", sum: "Sum", average: "Average", minimum: "Smallest", maximum: "Largest", bar: "Bars", figure: "One figure", own: "Own records", branch: "Own branch", company: "Own company",
    currency: "Amount of money", percent: "Percent", phone: "Telephone", multiline: "Long text", reference: "Choice from another table", text: "Text", decimal: "Number with decimals", integer: "Whole number", "department": "Department" });
  Object.assign(window.LABEL_AR, { multiply: "ضرب", add: "جمع", subtract: "طرح", count: "عدد السجلات", sum: "المجموع", average: "المتوسط", minimum: "الأصغر", maximum: "الأكبر", bar: "أعمدة", figure: "رقم واحد", own: "سجلاته فقط", branch: "فرعه", company: "شركته", department: "القسم", all: "الكل",
    currency: "مبلغ مالي", percent: "نسبة مئوية", phone: "هاتف", multiline: "نص طويل", email: "بريد إلكتروني", url: "عنوان ويب", reference: "اختيار من جدول آخر", text: "نص", decimal: "رقم عشري", integer: "رقم صحيح", table: "جدول", create: "إنشاء", update: "تغيير", delete: "حذف", read: "قراءة",
    operation: "العملية", method: "الطريقة", path: "العنوان", field: "الحقل" });

  const TYPES = ["text", "integer", "decimal", "boolean", "date", "datetime", "reference"], NUMBERS = ["integer", "decimal"];
  const words = (n) => { const x = String(n).replaceAll("_", " ").trim(); return x ? x[0].toUpperCase() + x.slice(1) : ""; };
  const said = (x, fallback) => (S.lang === "ar" && x && (x.label_ar || x.title_ar)) || (x && (x.label || x.title || x.name)) || words(fallback);
  const ent = (d, n) => d.body.data_model.entities[n];
  const entFacts = (d, n) => (d.body.entities || {})[n] || {};
  const facts = (d, n, f) => ((d.body.fields || {})[n] || {})[f] || {};
  const entName = (d, n) => said(entFacts(d, n), n);
  const fieldName = (d, n, f) => (f === "sys_state" ? t("d_state") : said(facts(d, n, f), f));
  const flowOf = (d, n) => Object.values(d.body.workflows || {}).find((w) => w.entity === n);
  /* The part of the draft at ``keys``, made when it is not there. Only used inside a change. */
  const part = (d, ...keys) => keys.reduce((o, k) => (o[k] = o[k] || {}), d.body);
  const put = (o, k, v) => { if (v === "" || v === undefined || v === null || v === false || (Array.isArray(v) && !v.length)) delete o[k]; else o[k] = v; };
  const tidy = (d, n, f) => { const x = ((d.body.fields || {})[n] || {})[f]; if (x && !Object.keys(x).length) delete d.body.fields[n][f]; };

  // ---------------- controls that write into the draft ----------------
  const line = (d, name, value, set, attrs = {}) => field(name, h("input", { value: value ?? "", readonly: d.readonly, dir: "auto", oninput: (e) => { const v = e.target.value; d.change(() => set(v.trim()), { key: attrs.testid || name, quiet: true }); }, ...attrs }));
  const pick = (d, name, options, value, set, attrs = {}) => field(name, h("select", { disabled: d.readonly, ...attrs, onchange: (e) => { const v = e.target.value; d.change(() => set(v)); } }, options.map(([v, text]) => h("option", { value: v, selected: v === (value ?? "") }, text))));
  const tick = (d, name, on, set, testid) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: Boolean(on), disabled: d.readonly, testid, onchange: (e) => { const v = e.target.checked; d.change(() => set(v)); } }), h("span", {}, name));
  const roleChoice = (d, name, chosen, set, { note, everybody, testid } = {}) => h("fieldset", { class: "ds-roles", testid }, h("legend", {}, name), note ? h("p", { class: "muted small" }, note) : null,
    [...(everybody ? [{ key: "*", label: t("d_everybody"), label_ar: t("d_everybody") }] : []), ...d.body.roles].map((r) => tick(d, said(r, r.key), chosen.includes(r.key), (on) => set(on ? [...chosen, r.key] : chosen.filter((x) => x !== r.key)))));
  const act = (d, text, testid, run, kind = "small") => (d.readonly ? null : button(text, testid, () => guarded(run), kind));

  // ---------------- drag, drop and keyboard ----------------
  /* A zone shows a list of the draft. ``get`` gives the list, ``set`` stores another one; both run inside a change. */
  let held = null;
  function move(d, from, index, to, at) {
    d.change(() => {
      const a = [...from.get()], [x] = a.splice(index, 1);
      if (from === to) { a.splice(at > index ? at - 1 : at, 0, x); from.set(a); return; }
      from.set(a);
      const b = [...to.get()]; b.splice(Math.min(at, b.length), 0, x); to.set(b);
    });
  }
  function item(d, zone, index, el) {
    if (d.readonly) return el;
    el.draggable = true; el.dataset.item = index;
    el.addEventListener("dragstart", (e) => { e.stopPropagation(); held = { zone, index }; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", String(zone.get()[index])); el.classList.add("held"); });
    el.addEventListener("dragend", () => { held = null; el.classList.remove("held"); document.querySelectorAll(".drop-here").forEach((x) => x.classList.remove("drop-here")); });
    el.addEventListener("keydown", (e) => {
      const step = { ArrowUp: -1, ArrowDown: 1, ArrowLeft: S.lang === "ar" ? 1 : -1, ArrowRight: S.lang === "ar" ? -1 : 1 }[e.key];
      if (!e.altKey || !step || (e.target !== el && e.target.dataset.handle !== "own")) return;
      e.preventDefault(); e.stopPropagation();
      const at = index + step;
      if (at >= 0 && at < zone.get().length) move(d, zone, index, zone, step > 0 ? at + 1 : at);
    });
    return el;
  }
  function drop(d, zone, el) {
    if (d.readonly) return el;
    const place = (e) => {
      const kids = [...el.children].filter((x) => x.dataset.item !== undefined);
      const rtl = getComputedStyle(el).direction === "rtl";
      const i = kids.findIndex((x) => { const r = x.getBoundingClientRect(), side = r.width < el.getBoundingClientRect().width * 0.7;
        return side ? e.clientY < r.top || (e.clientY < r.bottom && (rtl ? e.clientX > r.left + r.width / 2 : e.clientX < r.left + r.width / 2)) : e.clientY < r.top + r.height / 2; });
      return i < 0 ? kids.length : i;
    };
    el.addEventListener("dragover", (e) => { if (!held || held.zone.group !== zone.group) return; e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = "move"; el.classList.add("drop-here"); });
    el.addEventListener("dragleave", (e) => { if (!el.contains(e.relatedTarget)) el.classList.remove("drop-here"); });
    el.addEventListener("drop", (e) => { if (!held || held.zone.group !== zone.group) return; e.preventDefault(); e.stopPropagation(); const { zone: from, index } = held; held = null; move(d, from, index, zone, place(e)); });
    return el;
  }
  const mover = (d, zone, index) => (d.readonly || index < 0 ? null : h("div", { class: "row" }, button(t("d_up"), "ds-up", () => { if (index > 0) move(d, zone, index, zone, index - 1); }, "small"), button(t("d_down"), "ds-down", () => { if (index < zone.get().length - 1) move(d, zone, index, zone, index + 2); }, "small")));
  /* A tile that opens the panel. */
  const tile = (cls, on, open, testid, ...kids) => h("div", { class: `${cls}${on ? " on" : ""}`, tabindex: "0", role: "button", "aria-pressed": String(on), testid, onclick: (e) => { e.stopPropagation(); open(); },
    onkeydown: (e) => { if (e.target === e.currentTarget && !e.altKey && ["Enter", " "].includes(e.key)) { e.preventDefault(); open(); } } }, kids);

  // ---------------- names ----------------
  function newName(title, taken, more) {
    return new Promise((done) => {
      let answer = null;
      const name = h("input", { class: "ltr", required: true, pattern: "[a-z][a-z0-9_]{0,29}", autocomplete: "off", testid: "ds-new-name" });
      const el = dialog(title, h("form", { onsubmit: (e) => { e.preventDefault(); const v = name.value.trim(); if (taken.includes(v)) { toast(t("ds_taken").replace("{n}", v), true); return; } answer = v; el.close(); } }, field(t("d_name_new"), name), more || null,
        h("div", { class: "row end" }, h("button", { class: "btn", type: "button", onclick: () => el.close() }, t("keep")), h("button", { class: "btn primary", type: "submit", testid: "ds-new-ok" }, t("yes_continue")))), "ds-new-dialog");
      el.addEventListener("close", () => done(answer)); name.focus();
    });
  }
  Object.assign(window.I18N.en, { ds_taken: "The name {n} exists already." }); Object.assign(window.I18N.ar, { ds_taken: "الاسم {n} موجود بالفعل." });
  /* The server renames and removes: it knows every place where a name stands. */
  async function edit(d, kind, name, to, entity = "") {
    const got = await api("POST", `/api/projects/${d.pid}/blueprint/edit`, { body: d.body, kind, name, entity, to });
    d.change(() => { d.body = got.body; });
    if (got.also.length) dialog(t("d_also"), h("ul", { testid: "ds-also" }, got.also.map((x) => h("li", { dir: "auto" }, x))), "ds-also-dialog");
  }
  async function rename(d, kind, name, taken, entity, after) {
    const to = await newName(`${t("d_rename")}: ${name}`, taken);
    if (!to || to === name) return;
    after(to); await edit(d, kind, name, to, entity);
  }
  const remove = async (d, kind, name, entity, after) => { if (await confirmed(`${t("d_remove")}: ${name}?`, t("d_remove"))) { after(); await edit(d, kind, name, null, entity); } };

  // ---------------- one field ----------------
  function fieldPanel(d, n, f) {
    const spec = ent(d, n).fields[f], x = facts(d, n, f), own = ent(d, n).fields, ents = Object.keys(d.body.data_model.entities);
    const set = (k) => (v) => { put(part(d, "fields", n, f), k, v); tidy(d, n, f); };
    const raw = (k, turn = (v) => v) => (v) => put(own[f], k, v === "" ? "" : turn(v));
    const amount = (v) => (Number.isFinite(Number(v)) ? Number(v) : v);
    const calc = x.compute ? x.compute.op : x.rollup ? "total" : "";
    const children = ents.flatMap((e) => Object.entries(ent(d, e).fields).filter(([, s]) => s.type === "reference" && s.to === n).map(([l]) => [e, l]));
    // The list of this field can depend on another choice when its table points to the table of that choice.
    const parents = spec.type !== "reference" || !ent(d, spec.to) ? [] : Object.entries(own).filter(([p, s]) => p !== f && s.type === "reference").flatMap(([p, s]) => Object.entries(ent(d, spec.to).fields).filter(([, l]) => l.type === "reference" && l.to === s.to).map(([l]) => [p, l]));
    const changeType = (type) => { const { required, description, personal, was } = own[f]; Object.keys(own[f]).forEach((k) => delete own[f][k]); Object.assign(own[f], { type }, required ? { required } : {}, description ? { description } : {}, personal ? { personal } : {}, was ? { was } : {});
      if (type === "text") own[f].length = 100; if (type === "decimal") Object.assign(own[f], { precision: 14, scale: 2 }); if (type === "reference") own[f].to = ents.find((e) => e !== n) || n;
      const y = part(d, "fields", n, f); ["filter_by", "compute", "rollup", "values", "format"].forEach((k) => delete y[k]); tidy(d, n, f); };
    const setCalc = (v) => { const y = part(d, "fields", n, f); delete y.compute; delete y.rollup;
      if (v === "total") { const [e, l] = children[0]; const c = Object.entries(ent(d, e).fields).find(([, s]) => NUMBERS.includes(s.type)); y.rollup = { entity: e, link: l, ...(c ? { field: c[0], fn: "sum" } : { fn: "count" }) }; }
      else if (v) y.compute = { op: v, fields: Object.entries(own).filter(([k, s]) => k !== f && NUMBERS.includes(s.type)).map(([k]) => k).slice(0, 2) };
      tidy(d, n, f); };
    return h("div", { class: "ds-props", testid: "ds-field-panel" }, h("h4", {}, fieldName(d, n, f), " ", h("code", { dir: "ltr" }, `${n}.${f}`)),
      d.readonly ? null : h("div", { class: "row" }, act(d, t("d_rename"), "ds-field-rename", () => rename(d, "field", f, Object.keys(own), n, (to) => { d.sel.field = to; })), act(d, t("d_remove"), "ds-field-remove", () => remove(d, "field", f, n, () => { d.sel.field = null; }), "small danger")),
      line(d, t("d_label"), x.label, set("label"), { testid: "ds-label", dir: "ltr" }), line(d, t("d_label_ar"), x.label_ar, set("label_ar"), { testid: "ds-label-ar", dir: "rtl", lang: "ar" }),
      pick(d, t("d_type"), TYPES.map((v) => [v, label(v)]), spec.type, changeType, { testid: "ds-type" }),
      spec.type === "reference" ? pick(d, t("d_links"), ents.map((e) => [e, entName(d, e)]), spec.to, (v) => { own[f].to = v; delete part(d, "fields", n, f).filter_by; tidy(d, n, f); }, { testid: "ds-to" }) : null,
      spec.type === "text" ? line(d, t("d_length"), spec.length, raw("length", amount), { type: "number", min: 1, testid: "ds-length" }) : null,
      NUMBERS.includes(spec.type) ? h("div", { class: "two" }, line(d, t("d_min"), spec.min, raw("min", amount), { type: "number", step: "any" }), line(d, t("d_max"), spec.max, raw("max", amount), { type: "number", step: "any" })) : null,
      tick(d, t("d_required"), spec.required, raw("required"), "ds-required"), tick(d, t("d_unique"), spec.unique, raw("unique")), tick(d, t("d_personal"), spec.personal, raw("personal")),
      ["text", "integer"].includes(spec.type) ? line(d, t("d_values"), (spec.values || []).join(", "), (v) => { put(own[f], "values", list(v).map((i) => (spec.type === "integer" ? amount(i) : i))); const y = facts(d, n, f).values; if (y) Object.keys(y).filter((k) => !list(v).includes(k)).forEach((k) => delete y[k]); }, { testid: "ds-values", dir: "ltr" }) : null,
      ["text", "integer", "decimal"].includes(spec.type) ? pick(d, t("d_format"), [["", "–"], ...(spec.type === "text" ? ["multiline", "email", "phone", "url"] : ["currency", "percent"]).map((v) => [v, label(v)])], x.format, set("format"), { testid: "ds-format" }) : null,
      parents.length ? pick(d, t("d_depends"), [["", "–"], ...parents.map(([p]) => [p, fieldName(d, n, p)])], Object.keys(x.filter_by || {})[0], (v) => set("filter_by")(v ? { [v]: parents.find(([p]) => p === v)[1] } : ""), { testid: "ds-depends" }) : null,
      NUMBERS.includes(spec.type) ? pick(d, t("d_calc"), [["", "–"], ...["multiply", "add", "subtract"].map((v) => [v, label(v)]), ...(children.length ? [["total", t("d_total_of")]] : [])], calc, setCalc, { testid: "ds-calc" }) : null,
      x.compute ? h("fieldset", {}, h("legend", {}, t("d_calc_from")), Object.entries(own).filter(([k, s]) => k !== f && NUMBERS.includes(s.type)).map(([k]) => tick(d, fieldName(d, n, k), x.compute.fields.includes(k), (on) => { const y = facts(d, n, f).compute; y.fields = on ? [...y.fields, k] : y.fields.filter((i) => i !== k); }))) : null,
      x.rollup ? pick(d, t("d_total_of"), children.flatMap(([e, l]) => [[`${e}|${l}|`, `${entName(d, e)}: ${label("count")}`], ...Object.entries(ent(d, e).fields).filter(([, s]) => NUMBERS.includes(s.type)).map(([c]) => [`${e}|${l}|${c}`, `${entName(d, e)}: ${fieldName(d, e, c)}`])]),
        `${x.rollup.entity}|${x.rollup.link}|${x.rollup.field || ""}`, (v) => { const [entity, link, c] = v.split("|"); facts(d, n, f).rollup = { entity, link, ...(c ? { field: c, fn: "sum" } : { fn: "count" }) }; }, { testid: "ds-rollup" }) : null,
      line(d, t("d_help"), x.help, set("help"), { dir: "ltr" }), line(d, t("d_help_ar"), x.help_ar, set("help_ar"), { dir: "rtl", lang: "ar" }),
      roleChoice(d, t("d_read"), x.read_roles || [], set("read_roles"), { note: t("d_all_who"), testid: "ds-read-roles" }), roleChoice(d, t("d_write"), x.write_roles || [], set("write_roles"), { testid: "ds-write-roles" }));
  }

  async function addField(d, n, after) {
    const type = select(TYPES, "text", { testid: "ds-new-type" });
    const f = await newName(t("d_add_field"), Object.keys(ent(d, n).fields), field(t("d_type"), type));
    if (!f) return;
    d.sel.field = f;
    d.change(() => {
      const v = type.value;
      ent(d, n).fields[f] = { type: v, ...(v === "text" ? { length: 100 } : v === "decimal" ? { precision: 14, scale: 2 } : v === "reference" ? { to: Object.keys(d.body.data_model.entities).find((e) => e !== n) || n } : {}) };
      part(d, "fields", n)[f] = { label: words(f) };
      const s = (d.body.screens || {})[n];
      if (after) after(f); else if (s && (s.sections || []).length) s.sections.at(-1).fields.push(f);
    });
  }
  const tablePick = (d) => field(t("d_entity"), h("select", { testid: "ds-table", onchange: (e) => { d.sel = { entity: e.target.value }; d.draw(); } }, Object.keys(d.body.data_model.entities).map((n) => h("option", { value: n, selected: n === d.sel.entity }, entName(d, n)))));
  const chosenTable = (d) => { const all = Object.keys(d.body.data_model.entities); if (!all.includes(d.sel.entity)) d.sel = { ...d.sel, entity: all[0], field: null }; return d.sel.entity; };
  const keyOrder = (o, keys) => { const kept = { ...o }; Object.keys(o).forEach((k) => delete o[k]); keys.forEach((k) => { o[k] = kept[k]; }); };

  // ---------------- tables ----------------
  function tables(d, box) {
    const n = chosenTable(d), m = d.body.data_model, all = { group: "table", get: () => Object.keys(m.entities), set: (a) => keyOrder(d.body.data_model.entities, a) };
    const canvas = h("div"), panel = h("aside", { class: "card ds-panel" });
    const choose = (f) => { d.sel.field = f; d.draw(); };
    if (!n) { box.append(h("div", { class: "card" }, empty(), act(d, t("d_add_table"), "ds-add-table", addTable, "primary"))); return; }
    if (d.sel.field && !ent(d, n).fields[d.sel.field]) d.sel.field = null;
    async function addTable() {
      const name = await newName(t("d_add_table"), Object.keys(m.entities));
      if (!name) return;
      d.sel = { entity: name };
      d.change(() => { d.body.data_model.entities[name] = { fields: { name: { type: "text", length: 100, required: true } }, access: { read: ["*"], create: [], update: [], delete: [] } };
        part(d, "entities")[name] = { label: words(name), title: ["name"] }; part(d, "fields", name).name = { label: "Name", label_ar: "الاسم" };
        d.body.modules = d.body.modules || []; if (!d.body.modules.length) d.body.modules.push({ key: "main", label: "Main", label_ar: "الرئيسية", entities: [] }); d.body.modules.at(-1).entities.push(name); });
    }
    const fieldsZone = { group: "field", get: () => Object.keys(ent(d, n).fields), set: (a) => keyOrder(ent(d, n).fields, a) };
    d.paint = () => {
      const e = ent(d, n), x = entFacts(d, n), set = (k) => (v) => put(part(d, "entities", n), k, v), flow = flowOf(d, n);
      const tag = (f, s) => { const y = facts(d, n, f); return [s.required ? "*" : "", s.unique ? label("unique") : "", y.compute ? t("d_calc_tag") : "", y.rollup ? t("d_total_tag") : "", y.read_roles || y.write_roles ? t("d_locked_tag") : ""].filter(Boolean).join(" · "); };
      const rows = drop(d, fieldsZone, h("div", { class: "ds-rows", testid: "ds-fields" }, Object.entries(e.fields).map(([f, s], i) => item(d, fieldsZone, i, tile("ds-row", d.sel.field === f, () => choose(f), `ds-field-${f}`,
        h("b", {}, fieldName(d, n, f)), h("code", { dir: "ltr" }, f), h("span", { class: "muted" }, s.type === "reference" ? `→ ${entName(d, s.to)}` : `${label(s.type)}${s.length ? ` (${num(s.length)})` : ""}`), h("span", { class: "muted small" }, tag(f, s)))))));
      const keep = canvas.querySelector("details") && canvas.querySelector("details").open;
      const settings = section(t("d_settings"), keep, h("div", { class: "two" }, line(d, t("d_label"), x.label, set("label"), { dir: "ltr" }), line(d, t("d_label_ar"), x.label_ar, set("label_ar"), { dir: "rtl", lang: "ar" }), line(d, t("d_plural"), x.plural, set("plural"), { dir: "ltr" }), line(d, t("d_plural_ar"), x.plural_ar, set("plural_ar"), { dir: "rtl", lang: "ar" }),
        line(d, label("description"), e.description, (v) => put(e, "description", v)), line(d, t("d_title_fields"), (x.title || []).join(", "), (v) => set("title")(list(v)), { dir: "ltr" }), line(d, t("d_number"), x.number, (v) => set("number")(v.toUpperCase()), { dir: "ltr", maxlength: 8 }),
        flow ? line(d, t("d_locked"), (x.locked_states || []).join(", "), (v) => set("locked_states")(list(v)), { dir: "ltr", placeholder: Object.keys(flow.states || {}).join(", ") }) : null),
      tick(d, t("d_files"), x.attachments, set("attachments")), field(t("d_unique_groups"), h("textarea", { rows: 2, class: "ltr", readonly: d.readonly, oninput: (ev) => { const v = ev.target.value; d.change(() => put(e, "unique", v.split("\n").map(list).filter((g) => g.length)), { key: "unique", quiet: true }); } }, (e.unique || []).map((g) => g.join(", ")).join("\n"))));
      // What a person types in stays: only the rows are drawn again.
      if (canvas.children.length && d.quiet) canvas.querySelector(".ds-rows").replaceWith(rows);
      else canvas.replaceChildren(h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, entName(d, n), " ", h("code", { dir: "ltr" }, n)), h("span", { class: "spacer" }), act(d, t("d_rename"), "ds-table-rename", () => rename(d, "entity", n, Object.keys(m.entities), "", (to) => { d.sel = { entity: to }; })), act(d, t("d_remove"), "ds-table-remove", () => remove(d, "entity", n, "", () => { d.sel = {}; }), "small danger")),
        h("p", { class: "muted small" }, t("d_drag")), rows, act(d, t("d_add_field"), "ds-add-field", () => addField(d, n))), settings, section(t("d_drawing"), false, modelDrawing(d.body.data_model)));
    };
    d.paint();
    panel.append(d.sel.field ? fieldPanel(d, n, d.sel.field) : h("p", { class: "muted" }, t("d_nothing")));
    const names = drop(d, all, h("div", { class: "ds-rows", testid: "ds-tables" }, Object.keys(m.entities).map((e, i) => item(d, all, i, tile("ds-row", e === n, () => { d.sel = { entity: e }; d.draw(); }, `ds-table-${e}`, h("b", {}, entName(d, e)), h("span", { class: "muted small" }, num(Object.keys(ent(d, e).fields).length)))))));
    box.append(h("div", { class: "ds" }, h("aside", { class: "card ds-side" }, h("h4", {}, t("d_tables")), names, act(d, t("d_add_table"), "ds-add-table", addTable)), canvas, panel));
  }

  // ---------------- screens ----------------
  /* Rights of a role with everything it takes over, to show a screen as that role sees it. */
  const withInherited = (d, role) => { const seen = new Set(), add = (r) => { if (seen.has(r)) return; seen.add(r); ((d.body.roles.find((x) => x.key === r) || {}).inherits || []).forEach(add); }; add(role); return seen; };
  function screens(d, box) {
    const n = chosenTable(d);
    if (!n) { box.append(h("div", { class: "card" }, empty())); return; }
    const view = d.sel.view || "form", all = Object.keys(ent(d, n).fields), screen = () => (d.body.screens || {})[n] || {};
    const sections = () => (screen().sections || []).length ? screen().sections : [{ title: "", fields: all, columns: 2, whole: true }];
    const own = () => { const s = part(d, "screens", n); if (!(s.sections || []).length) s.sections = [{ title: entFacts(d, n).label || words(n), ...(entFacts(d, n).label_ar ? { title_ar: entFacts(d, n).label_ar } : {}), fields: [...all], columns: 2 }]; return s.sections; };
    const columns = () => screen().columns && screen().columns.length ? screen().columns : all.filter((f) => facts(d, n, f).format !== "multiline").slice(0, 7);
    const rights = d.sel.role ? withInherited(d, d.sel.role) : null, open = (names) => !rights || !names || !names.length || names.some((r) => rights.has(r));
    const zones = sections().map((s, i) => ({ group: "place", get: () => sections()[i].fields, set: (a) => { own()[i].fields = a; } }));
    const placed = () => new Set(sections().flatMap((s) => s.fields));
    const palette = view === "form" ? { group: "place", get: () => all.filter((f) => !placed().has(f)), set: () => {} } : { group: "place", get: () => all.filter((f) => !columns().includes(f)), set: () => {} };
    const listZone = { group: "place", get: () => [...columns()], set: (a) => put(part(d, "screens", n), "columns", a) };
    const choose = (f) => { d.sel.field = f; d.sel.section = null; d.draw(); };
    const mock = (f) => { const s = ent(d, n).fields[f], x = facts(d, n, f), text = x.compute || x.rollup ? "—" : s.values ? ((x.values || {})[s.values[0]] ? said(x.values[s.values[0]], s.values[0]) : words(s.values[0])) : s.type === "reference" ? `${entName(d, s.to)}…` : "";
      return h("span", { class: `ds-mock ${s.type}${x.format === "multiline" ? " tall" : ""}${s.values || s.type === "reference" ? " choice" : ""}${x.compute || x.rollup || !open(x.write_roles) ? " off" : ""}` }, s.type === "boolean" ? "" : text); };
    const canvas = h("div"), panel = h("aside", { class: "card ds-panel" });
    d.paint = () => {
      const notes = (f) => { const s = ent(d, n).fields[f], x = facts(d, n, f); return [...Object.keys(x.filter_by || {}).map((p) => `↳ ${fieldName(d, n, p)}`), x.compute ? t("d_calc_tag") : "", x.rollup ? t("d_total_tag") : "", x.read_roles ? t("d_locked_tag") : "", s.personal ? label("personal") : ""].filter(Boolean).join(" · "); };
      const one = (zone, f, i) => item(d, zone, i, tile(`ds-cell${facts(d, n, f).format === "multiline" ? " wide" : ""}${open(facts(d, n, f).read_roles) ? "" : " unseen"}`, d.sel.field === f, () => choose(f), `ds-cell-${f}`,
        h("span", { class: "ds-cell-name" }, fieldName(d, n, f), ent(d, n).fields[f].required ? h("b", { class: "error" }, " *") : null), mock(f), h("span", { class: "muted small" }, notes(f))));
      const form = sections().map((s, i) => h("section", { class: `ds-section${d.sel.section === i ? " on" : ""}`, testid: `ds-section-${i}` },
        h("div", { class: "ds-section-head" }, h("button", { type: "button", class: "btn ghost small", testid: `ds-section-open-${i}`, onclick: () => { d.sel.section = i; d.sel.field = null; if (s.whole && !d.readonly) d.change(own); else d.draw(); } }, said(s, entName(d, n)) || t("d_section"))),
        drop(d, zones[i], h("div", { class: `ds-grid c${s.columns || 2}`, testid: `ds-zone-${i}` }, s.fields.map((f, k) => one(zones[i], f, k)), s.fields.length ? null : h("p", { class: "muted small ds-hint" }, t("d_empty_zone"))))));
      const table = drop(d, listZone, h("div", { class: "ds-columns", testid: "ds-columns" }, columns().map((f, i) => item(d, listZone, i, tile(`ds-column${open(facts(d, n, f).read_roles) ? "" : " unseen"}`, d.sel.field === f, () => choose(f), `ds-column-${f}`, h("b", {}, fieldName(d, n, f)), h("span", { class: "ds-line" }), h("span", { class: "ds-line" }), h("span", { class: "ds-line" }))))));
      canvas.replaceChildren(h("div", { class: "card ds-canvas", testid: "ds-canvas" }, view === "form" ? [form, act(d, t("d_add_section"), "ds-add-section", () => { d.sel.section = sections().length; d.sel.field = null; d.change(() => own().push({ title: t("d_section"), fields: [], columns: 2 })); })] : table));
    };
    d.paint();
    if (d.sel.field && ent(d, n).fields[d.sel.field]) {
      const f = d.sel.field, at = sections().findIndex((s) => s.fields.includes(f)), zone = view === "form" ? zones[at] : listZone, i = zone ? zone.get().indexOf(f) : -1;
      panel.append(view === "form" ? pick(d, t("d_place"), [["", t("d_not_placed")], ...sections().map((s, k) => [String(k), said(s, entName(d, n)) || `${t("d_section")} ${k + 1}`])], at < 0 ? "" : String(at), (v) => { own().forEach((s) => { s.fields = s.fields.filter((y) => y !== f); }); if (v !== "") own()[Number(v)].fields.push(f); }, { testid: "ds-place" })
        : tick(d, t("d_list"), i >= 0, (on) => listZone.set(on ? [...columns(), f] : columns().filter((y) => y !== f)), "ds-in-list"), i >= 0 ? mover(d, zone, i) : "", fieldPanel(d, n, f));
    } else if (view === "form" && d.sel.section !== null && d.sel.section !== undefined && sections()[d.sel.section] && !sections()[d.sel.section].whole) {
      const i = d.sel.section, s = sections()[i], order = { group: "section", get: () => own(), set: (a) => { part(d, "screens", n).sections = a; } };
      panel.append(h("div", { class: "ds-props", testid: "ds-section-panel" }, h("h4", {}, t("d_section")), line(d, t("d_label"), s.title, (v) => { own()[i].title = v; }, { testid: "ds-section-title", dir: "ltr" }), line(d, t("d_label_ar"), s.title_ar, (v) => put(own()[i], "title_ar", v), { dir: "rtl", lang: "ar" }),
        pick(d, t("d_columns"), ["1", "2", "3"].map((v) => [v, num(v)]), String(s.columns || 2), (v) => { own()[i].columns = Number(v); }, { testid: "ds-section-columns" }), mover(d, order, i),
        act(d, t("d_remove"), "ds-section-remove", () => { d.sel.section = null; d.change(() => { own().splice(i, 1); }); }, "small danger")));
    } else {
      panel.append(h("p", { class: "muted" }, t("d_nothing")), pick(d, t("d_sort"), [["", "–"], ...all.map((f) => [f, fieldName(d, n, f)])], screen().sort, (v) => put(part(d, "screens", n), "sort", v), { testid: "ds-sort" }), tick(d, t("d_descending"), screen().descending, (v) => put(part(d, "screens", n), "descending", v)), tick(d, t("d_hidden"), screen().hidden, (v) => put(part(d, "screens", n), "hidden", v)));
    }
    const rest = palette.get(), side = drop(d, palette, h("div", { class: "ds-rows", testid: "ds-palette" }, rest.map((f, i) => item(d, palette, i, tile("ds-row", d.sel.field === f, () => choose(f), `ds-rest-${f}`, h("b", {}, fieldName(d, n, f)), h("span", { class: "muted small" }, label(ent(d, n).fields[f].type))))), rest.length ? null : h("p", { class: "muted small ds-hint" }, "—")));
    const views = h("div", { class: "row" }, ["form", "list"].map((v) => h("button", { type: "button", class: `btn small${v === view ? " primary" : ""}`, "aria-pressed": String(v === view), testid: `ds-view-${v}`, onclick: () => { d.sel = { entity: n, role: d.sel.role, view: v }; d.draw(); } }, t(v === "form" ? "d_form" : "d_list"))));
    const as = field(t("d_view_as"), h("select", { testid: "ds-as", onchange: (e) => { d.sel.role = e.target.value; d.draw(); } }, h("option", { value: "" }, t("d_everyone")), d.body.roles.map((r) => h("option", { value: r.key, selected: r.key === d.sel.role }, said(r, r.key)))));
    box.append(h("div", { class: "ds" }, h("aside", { class: "card ds-side" }, tablePick(d), views, as, h("h4", {}, t(view === "form" ? "d_not_placed" : "d_not_shown")), side, act(d, t("d_add_field"), "ds-add-field", () => addField(d, n)), h("p", { class: "muted small" }, t("d_drag"))), canvas, panel));
  }

  // ---------------- menu ----------------
  function menu(d, box) {
    const modules = () => d.body.modules || [], canvas = h("div"), panel = h("aside", { class: "card ds-panel" });
    const order = { group: "module", get: modules, set: (a) => { d.body.modules = a; } }, rest = { group: "entry", get: () => Object.keys(d.body.data_model.entities).filter((n) => !modules().some((m) => m.entities.includes(n))), set: () => {} };
    const zones = modules().map((m, i) => ({ group: "entry", get: () => modules()[i].entities, set: (a) => { modules()[i].entities = a; } }));
    const entry = (zone, n, i) => item(d, zone, i, h("div", { class: `ds-row${((d.body.screens || {})[n] || {}).hidden ? " unseen" : ""}`, tabindex: "0", role: "listitem", testid: `ds-entry-${n}` }, h("b", {}, said({ label: entFacts(d, n).plural, label_ar: entFacts(d, n).plural_ar }, n)), ((d.body.screens || {})[n] || {}).hidden ? h("span", { class: "muted small" }, t("d_hidden")) : null,
      d.readonly ? null : h("select", { class: "ds-to", "aria-label": `${t("d_moves")}: ${entName(d, n)}`, onchange: (e) => { const to = e.target.value; d.change(() => { modules().forEach((m) => { m.entities = m.entities.filter((x) => x !== n); }); if (to) modules().find((m) => m.key === to).entities.push(n); }); } }, h("option", { value: "" }, t("d_no_group")), modules().map((m) => h("option", { value: m.key, selected: m.entities.includes(n) }, said(m, m.key))))));
    d.paint = () => canvas.replaceChildren(h("div", { class: "card" }, h("p", { class: "muted small" }, t("d_menu_note"), " ", t("d_drag")), drop(d, order, h("div", { class: "ds-modules", testid: "ds-modules" }, modules().map((m, i) => item(d, order, i, h("section", { class: `ds-module${d.sel.module === m.key ? " on" : ""}`, "aria-label": said(m, m.key) },
      h("button", { type: "button", class: "btn ghost small", "data-handle": "own", "aria-pressed": String(d.sel.module === m.key), testid: `ds-module-${m.key}`, onclick: () => { d.sel.module = m.key; d.draw(); } }, h("b", {}, said(m, m.key))),
      drop(d, zones[i], h("div", { class: "ds-rows", role: "list", testid: `ds-module-zone-${m.key}` }, m.entities.map((n, k) => entry(zones[i], n, k)), m.entities.length ? null : h("p", { class: "muted small ds-hint" }, t("d_empty_zone"))))))))),
    act(d, t("d_add_module"), "ds-add-module", async () => { const key = await newName(t("d_add_module"), modules().map((m) => m.key)); if (key) { d.sel.module = key; d.change(() => { d.body.modules = [...modules(), { key, label: words(key), entities: [] }]; }); } }),
    rest.get().length ? [h("h4", {}, t("d_no_group")), drop(d, rest, h("div", { class: "ds-rows", role: "list" }, rest.get().map((n, i) => entry(rest, n, i))))] : null));
    d.paint();
    const i = modules().findIndex((m) => m.key === d.sel.module), m = modules()[i];
    panel.append(m ? h("div", { class: "ds-props" }, h("h4", {}, said(m, m.key)), line(d, t("d_label"), m.label, (v) => { modules()[i].label = v; }, { testid: "ds-module-label", dir: "ltr" }), line(d, t("d_label_ar"), m.label_ar, (v) => put(modules()[i], "label_ar", v), { dir: "rtl", lang: "ar" }), mover(d, order, i),
      act(d, t("d_remove"), "ds-module-remove", () => { d.sel.module = null; d.change(() => modules().splice(i, 1)); }, "small danger")) : h("p", { class: "muted" }, t("d_nothing")));
    box.append(h("div", { class: "ds two-parts" }, canvas, panel));
  }

  // ---------------- conditions, dashboard and reports ----------------
  const OPS = ["=", "!=", "<", "<=", ">", ">=", "in", "is_empty", "is_not_empty"];
  function conditions(d, n, all, set) {
    const fields = [...Object.keys(ent(d, n).fields), ...(flowOf(d, n) ? ["sys_state"] : [])], typed = (f, v) => { const s = ent(d, n).fields[f] || {}; return NUMBERS.includes(s.type) && v !== "" && Number.isFinite(Number(v)) ? Number(v) : s.type === "boolean" ? v === "true" : v; };
    const store = (i, c) => set(all.map((x, k) => (k === i ? c : x)));
    return h("fieldset", { testid: "ds-where" }, h("legend", {}, t("d_where")), all.map((c, i) => { const bare = ["is_empty", "is_not_empty"].includes(c.op), text = [c.value ?? ""].flat().join(", ");
      return h("div", { class: "ds-where" }, h("select", { "aria-label": label("field"), disabled: d.readonly, onchange: (e) => { const v = e.target.value; d.change(() => store(i, { ...c, field: v })); } }, fields.map((f) => h("option", { value: f, selected: f === c.field }, fieldName(d, n, f)))),
        h("select", { "aria-label": label("condition"), disabled: d.readonly, onchange: (e) => { const v = e.target.value; d.change(() => { const x = { field: c.field, op: v }; if (!["is_empty", "is_not_empty"].includes(v)) x.value = v === "in" ? list(text).map((y) => typed(c.field, y)) : typed(c.field, text); store(i, x); }); } }, OPS.map((o) => h("option", { value: o, selected: o === c.op }, label(o)))),
        bare ? null : c.user ? h("code", {}, `user.${c.user}`) : h("input", { value: text, "aria-label": label("value"), readonly: d.readonly, onchange: (e) => { const v = e.target.value; d.change(() => store(i, { ...c, value: c.op === "in" ? list(v).map((y) => typed(c.field, y)) : typed(c.field, v.trim()) })); } }),
        d.readonly ? null : h("button", { type: "button", class: "btn ghost small", "aria-label": label("remove"), onclick: () => d.change(() => set(all.filter((_, k) => k !== i))) }, "×")); }),
    act(d, t("d_add_condition"), "ds-add-where", () => d.change(() => set([...all, { field: fields[0], op: "is_not_empty" }]))));
  }
  function dashboard(d, box) {
    const all = () => d.body.reports || [], canvas = h("div"), panel = h("aside", { class: "card ds-panel" });
    const shown = { group: "report", get: () => all().filter((r) => r.dashboard), set: (a) => { a.forEach((r) => { r.dashboard = true; }); d.body.reports = [...a, ...all().filter((r) => !a.includes(r) && !r.dashboard)]; } };
    const others = { group: "report", get: () => all().filter((r) => !r.dashboard), set: (a) => { a.forEach((r) => { delete r.dashboard; }); d.body.reports = [...all().filter((r) => !a.includes(r) && r.dashboard), ...a]; } };
    const shape = (r) => ((r.chart || (r.group_by ? "bar" : "figure")) === "figure" ? h("span", { class: "ds-figure" }, "—") : (r.chart || "bar") === "table" ? h("span", { class: "ds-lines" }, h("i"), h("i"), h("i")) : h("span", { class: "ds-bars" }, h("i"), h("i"), h("i"), h("i")));
    const card = (zone, r, i) => item(d, zone, i, tile("ds-report", d.sel.report === r.key, () => { d.sel.report = r.key; d.draw(); }, `ds-report-${r.key}`, h("b", {}, said(r, r.key)), shape(r), h("span", { class: "muted small" }, `${label(r.measure)}${r.field ? `: ${fieldName(d, r.entity, r.field)}` : ""} · ${entName(d, r.entity)}${r.group_by ? ` · ${t("d_group")} ${fieldName(d, r.entity, r.group_by)}` : ""}`)));
    const zone = (z, testid) => drop(d, z, h("div", { class: "ds-dash", testid }, z.get().map((r, i) => card(z, r, i)), z.get().length ? null : h("p", { class: "muted small ds-hint" }, t("d_empty_zone"))));
    d.paint = () => canvas.replaceChildren(h("div", { class: "card" }, h("p", { class: "muted small" }, t("d_shape"), " ", t("d_drag")), h("h4", {}, t("d_on_dash")), zone(shown, "ds-dashboard"), h("h4", {}, t("d_only_report")), zone(others, "ds-reports"),
      act(d, t("d_add_report"), "ds-add-report", async () => { const key = await newName(t("d_add_report"), all().map((r) => r.key)); if (key) { d.sel.report = key; d.change(() => { d.body.reports = [...all(), { key, label: words(key), entity: Object.keys(d.body.data_model.entities)[0], measure: "count", dashboard: true }]; }); } })));
    d.paint();
    const r = all().find((x) => x.key === d.sel.report);
    if (!r) panel.append(h("p", { class: "muted" }, t("d_nothing")));
    else {
      const now = () => all().find((x) => x.key === d.sel.report), set = (k) => (v) => put(now(), k, v), fields = Object.entries(ent(d, r.entity) ? ent(d, r.entity).fields : {}), z = r.dashboard ? shown : others;
      panel.append(h("div", { class: "ds-props", testid: "ds-report-panel" }, h("h4", {}, said(r, r.key), " ", h("code", { dir: "ltr" }, r.key)), line(d, t("d_label"), r.label, set("label"), { testid: "ds-report-label", dir: "ltr" }), line(d, t("d_label_ar"), r.label_ar, set("label_ar"), { dir: "rtl", lang: "ar" }),
        pick(d, t("d_entity"), Object.keys(d.body.data_model.entities).map((n) => [n, entName(d, n)]), r.entity, (v) => { const x = now(); x.entity = v; x.measure = "count"; delete x.field; delete x.group_by; delete x.where; }, { testid: "ds-report-table" }),
        pick(d, t("d_measure"), ["count", "sum", "average", "minimum", "maximum"].map((v) => [v, label(v)]), r.measure, (v) => { const x = now(); x.measure = v; if (v === "count") delete x.field; else if (!x.field) { const c = fields.find(([, s]) => NUMBERS.includes(s.type)); if (c) x.field = c[0]; } }, { testid: "ds-report-measure" }),
        r.measure === "count" ? null : pick(d, t("d_of"), fields.filter(([, s]) => NUMBERS.includes(s.type)).map(([f]) => [f, fieldName(d, r.entity, f)]), r.field, set("field"), { testid: "ds-report-field" }),
        pick(d, t("d_group"), [["", "–"], ...(flowOf(d, r.entity) ? [["sys_state", t("d_state")]] : []), ...fields.map(([f]) => [f, fieldName(d, r.entity, f)])], r.group_by, set("group_by"), { testid: "ds-report-group" }), pick(d, t("d_shown"), [["", "–"], ...["bar", "table", "figure"].map((v) => [v, label(v)])], r.chart, set("chart")),
        tick(d, t("d_on_dash"), r.dashboard, set("dashboard"), "ds-report-dash"), conditions(d, r.entity, r.where || [], (a) => put(now(), "where", a)), roleChoice(d, t("d_who_sees"), r.roles || [], set("roles"), { note: t("d_all_who") }), mover(d, z, z.get().indexOf(r)),
        act(d, t("d_remove"), "ds-report-remove", () => { const key = r.key; d.sel.report = null; d.change(() => { d.body.reports = all().filter((x) => x.key !== key); }); }, "small danger")));
    }
    box.append(h("div", { class: "ds two-parts" }, canvas, panel));
  }

  // ---------------- workflows ----------------
  const jsonBox = (d, value, set, testid) => section(t("d_json"), false, (() => { const area = h("textarea", { rows: 16, class: "ltr", dir: "ltr", spellcheck: "false", readonly: d.readonly, testid, "aria-label": t("d_json") }); area.value = JSON.stringify(value, null, 2);
    return h("div", {}, area, act(d, t("m_do"), `${testid}-take`, () => { let v; try { v = JSON.parse(area.value); } catch { throw new Error(t("d_json_bad")); } d.change(() => set(v)); })); })());
  /* An editor of rows that is read again after everything a person does in it. */
  function live(d, editor, key, set) {
    let last = JSON.stringify(editor.read());
    const read = () => { let v; try { v = editor.read(); } catch { return; } const now = JSON.stringify(v); if (now !== last) { last = now; d.change(() => set(v), { key, quiet: true }); } };
    if (!d.readonly) for (const e of ["input", "change", "click"]) editor.el.addEventListener(e, read);
    return h("fieldset", { class: "ds-plain", disabled: d.readonly }, editor.el);
  }
  /* The other places of the blueprint that name a state or a transition of this workflow. */
  function followFlow(d, n, kind, old, now) {
    const x = entFacts(d, n), swap = (a) => a && a.forEach((v, i) => { if (v === old) a[i] = now; });
    if (kind === "state") {
      swap(x.locked_states); swap((x.reversal || {}).states);
      [...(d.body.reports || []).filter((r) => r.entity === n).map((r) => r.where || []), ...Object.values(x.filters || {})].flat().filter((c) => c.field === "sys_state").forEach((c) => { if (c.value === old) c.value = now; else if (Array.isArray(c.value)) swap(c.value); });
    } else {
      (d.body.notifications || []).forEach((m) => { if (m.event === `${n}.${old}`) m.event = `${n}.${now}`; });
      Object.values(d.body.business_rules || {}).forEach((r) => { if (r.entity === n && r.logic.trigger === old) r.logic.trigger = now; });
    }
  }
  function flows(d, box) {
    const all = () => d.body.workflows || {}, keys = Object.keys(all()), k = keys.includes(d.sel.flow) ? d.sel.flow : keys[0], canvas = h("div", { class: "card" }), drawn = h("div");
    const side = h("aside", { class: "card ds-side" }, h("h4", {}, t("d_flows")), h("div", { class: "ds-rows" }, keys.map((x) => tile("ds-row", x === k, () => { d.sel.flow = x; d.draw(); }, `ds-flow-${x}`, h("b", {}, words(x)), h("span", { class: "muted small" }, entName(d, all()[x].entity))))),
      act(d, t("d_add_flow"), "ds-add-flow", async () => { const free = Object.keys(d.body.data_model.entities).filter((n) => !flowOf(d, n)), of = h("select", { testid: "ds-flow-table" }, free.map((n) => h("option", { value: n }, entName(d, n)))), key = await newName(t("d_add_flow"), keys, field(t("d_entity"), of)); if (!key) return; d.sel.flow = key;
        const who = d.body.roles[0].key, boss = (d.body.roles[1] || d.body.roles[0]).key;
        d.change(() => { part(d, "workflows")[key] = { entity: of.value, initial: "draft", states: { draft: {}, submitted: {}, approved: { final: true } }, transitions: { submit: { from: ["draft"], to: "submitted", roles: [who] }, confirm: { from: ["submitted"], to: "approved", roles: [boss], not_by: ["submit"] }, send_back: { from: ["submitted"], to: "draft", roles: [boss], comment: true } } }; }); }));
    if (k) {
      const flow = all()[k];
      d.paint = () => { try { drawn.replaceChildren(flowDrawing(all()[k])); } catch { drawn.replaceChildren(h("p", { class: "muted" }, "…")); } };
      canvas.append(h("div", { class: "card-head" }, h("h3", {}, words(k), " · ", entName(d, flow.entity)), h("span", { class: "spacer" }), act(d, t("d_remove"), "ds-flow-remove", async () => { if (await confirmed(`${t("d_remove")}: ${k}?`, t("d_remove"))) d.change(() => { delete all()[k]; }); }, "small danger")),
        drawn, live(d, flowRows(flow, (kind, old, now) => d.change(() => followFlow(d, flow.entity, kind, old, now), { key: `flow-${k}`, quiet: true })), `flow-${k}`, (v) => { all()[k] = v; }), jsonBox(d, flow, (v) => { all()[k] = v; }, "ds-flow-json"));
      d.paint();
    } else canvas.append(empty());
    const notices = () => d.body.notifications || [], events = Object.keys(d.body.data_model.entities).flatMap((n) => ["create", "update", "delete", ...Object.keys((flowOf(d, n) || {}).transitions || {})].map((e) => [`${n}.${e}`, `${entName(d, n)}: ${["create", "update", "delete"].includes(e) ? label(e) : words(e)}`]));
    const told = h("div", { class: "card", testid: "ds-notices" }, h("h3", {}, t("d_notices")), notices().map((x, i) => h("fieldset", { class: "ds-notice" }, h("div", { class: "two" }, pick(d, t("d_event"), events, x.event, (v) => { notices()[i].event = v; }), h("div"), line(d, t("d_message"), x.text, (v) => { notices()[i].text = v; }, { dir: "ltr", testid: `ds-notice-${i}` }), line(d, t("d_message_ar"), x.text_ar, (v) => put(notices()[i], "text_ar", v), { dir: "rtl", lang: "ar" })),
      roleChoice(d, t("d_who"), x.roles, (v) => { notices()[i].roles = v; }), act(d, t("d_remove"), `ds-notice-remove-${i}`, () => d.change(() => notices().splice(i, 1)), "small danger"))),
    act(d, t("d_add_notice"), "ds-add-notice", () => d.change(() => { d.body.notifications = [...notices(), { event: events[0][0], roles: [d.body.roles[0].key], text: "" }]; })));
    box.append(h("div", { class: "ds left-only" }, side, h("div", {}, canvas, told)));
  }

  // ---------------- business rules ----------------
  function rules(d, box) {
    const all = () => d.body.business_rules || {}, keys = Object.keys(all()), k = keys.includes(d.sel.rule) ? d.sel.rule : keys[0], canvas = h("div", { class: "card" });
    const side = h("aside", { class: "card ds-side" }, h("h4", {}, t("d_rules")), h("div", { class: "ds-rows" }, keys.map((x) => tile("ds-row", x === k, () => { d.sel.rule = x; d.draw(); }, `ds-rule-${x}`, h("b", {}, all()[x].name || x), h("span", { class: "muted small" }, entName(d, all()[x].entity))))),
      act(d, t("d_add_rule"), "ds-add-rule", async () => { const n = Object.keys(d.body.data_model.entities)[0], key = await newName(t("d_add_rule"), keys); if (!key) return; d.sel.rule = key;
        const [f, s] = Object.entries(ent(d, n).fields)[0], type = { integer: "number", decimal: "number", reference: "number" }[s.type] || s.type;
        d.change(() => { part(d, "business_rules")[key] = { name: words(key), entity: n, logic: { inputs: { [f]: { type, required: false } }, when: { field: f, op: "is_empty" }, then: { decision: "warn", message: `${words(f)} is empty.` } } }; }); }));
    if (k) {
      const r = all()[k], kinds = { integer: "number", decimal: "number", reference: "number" }, sources = () => { const own = ent(d, r.entity) ? ent(d, r.entity).fields : {};
        return Object.keys(r.logic.inputs || {}).filter((i) => !own[i] || (r.sources || {})[i]).map((i) => pick(d, `${t("d_rule_from")}: ${i}`, [["", own[i] ? t("d_own_field") : "–"], ...Object.entries(own).filter(([, s]) => s.type === "reference" && ent(d, s.to)).flatMap(([l, s]) => Object.entries(ent(d, s.to).fields).filter(([, y]) => (kinds[y.type] || y.type) === r.logic.inputs[i].type).map(([g]) => [`${l}.${g}`, `${fieldName(d, r.entity, l)} → ${fieldName(d, s.to, g)}`]))],
          (r.sources || {})[i], (v) => { const x = all()[k]; x.sources = x.sources || {}; put(x.sources, i, v); if (!Object.keys(x.sources).length) delete x.sources; }, { testid: `ds-source-${i}` })); };
      const from = h("div", { class: "two" });
      d.paint = () => from.replaceChildren(...sources()); d.paint();
      canvas.append(h("div", { class: "card-head" }, h("h3", {}, r.name || k, " ", h("code", { dir: "ltr" }, k)), h("span", { class: "spacer" }), act(d, t("d_remove"), "ds-rule-remove", async () => { if (await confirmed(`${t("d_remove")}: ${k}?`, t("d_remove"))) d.change(() => { delete all()[k]; }); }, "small danger")),
        h("div", { class: "two" }, line(d, label("name"), r.name, (v) => { all()[k].name = v; }, { testid: "ds-rule-name" }), pick(d, t("d_entity"), Object.keys(d.body.data_model.entities).map((n) => [n, entName(d, n)]), r.entity, (v) => { all()[k].entity = v; delete all()[k].sources; }, { testid: "ds-rule-table" })),
        ruleIsFlat(r.logic) ? live(d, keepRich(ruleRows(r.logic), r.logic), `rule-${k}`, (v) => { r.logic = v; all()[k].logic = v; }) : h("p", { class: "notice" }, t("e_too_rich")), from, jsonBox(d, r.logic, (v) => { all()[k].logic = v; }, "ds-rule-json"));
    } else canvas.append(empty());
    box.append(h("div", { class: "ds left-only" }, side, canvas));
  }
  /* The rows write every value as text; what a person did not touch keeps its type (true, 30), so nothing changes by looking at it. */
  function keepRich(editor, logic) {
    const typed = (v, type) => (Array.isArray(v) ? v.map((x) => typed(x, type)) : typeof v !== "string" ? v : type === "number" && v.trim() !== "" && Number.isFinite(Number(v)) ? Number(v) : type === "boolean" && ["true", "false"].includes(v.toLowerCase()) ? v.toLowerCase() === "true" : v);
    const read = () => { const out = editor.read(), leaves = out.when ? out.when.all || out.when.any || [out.when] : []; leaves.forEach((c) => { if ("value" in c && c.field) c.value = typed(c.value, (out.inputs[c.field] || {}).type); });
      Object.keys(logic).forEach((k) => { if (!(k in out) && !["inputs", "when", "then", "purpose", "trigger", "effective_from", "effective_to", "roles", "depends_on", "priority"].includes(k)) out[k] = logic[k]; }); return out; };
    return { el: editor.el, read };
  }

  // ---------------- roles and permissions ----------------
  function roles(d, box) {
    const ents = Object.keys(d.body.data_model.entities), all = d.body.roles;
    const person = (r, i) => h("fieldset", { class: "ds-role", testid: `ds-role-${r.key}` }, h("legend", {}, h("code", { dir: "ltr" }, r.key)), h("div", { class: "two" }, line(d, t("d_label"), r.label, (v) => { d.body.roles[i].label = v; }, { testid: `ds-role-label-${r.key}`, dir: "ltr" }), line(d, t("d_label_ar"), r.label_ar, (v) => put(d.body.roles[i], "label_ar", v), { dir: "rtl", lang: "ar" })),
      h("div", { class: "row" }, h("span", { class: "small" }, t("d_inherits")), all.filter((x) => x.key !== r.key).map((x) => tick(d, said(x, x.key), (r.inherits || []).includes(x.key), (on) => put(d.body.roles[i], "inherits", on ? [...(r.inherits || []), x.key] : r.inherits.filter((y) => y !== x.key))))),
      d.readonly ? null : h("div", { class: "row" }, act(d, t("d_rename"), `ds-role-rename-${r.key}`, () => rename(d, "role", r.key, all.map((x) => x.key), "", () => {})), act(d, t("d_remove"), `ds-role-remove-${r.key}`, () => remove(d, "role", r.key, "", () => {}), "small danger")));
    const letter = (n, role, op) => { const names = ((ent(d, n).access || {})[op] || []), direct = names.includes(role), other = !direct && role !== "*" && (names.includes("*") || [...withInherited(d, role)].some((x) => names.includes(x)));
      return h("button", { type: "button", class: `ds-right${direct ? " on" : other ? " from" : ""}`, "aria-pressed": String(direct), disabled: d.readonly, title: `${label(op)}: ${entName(d, n)}`, "aria-label": `${role === "*" ? t("d_everybody") : said(all.find((r) => r.key === role), role)}, ${entName(d, n)}: ${label(op)}`, testid: `ds-right-${n}-${role === "*" ? "all" : role}-${op}`,
        onclick: () => d.change(() => { const a = (ent(d, n).access = ent(d, n).access || {}); a[op] = direct ? names.filter((x) => x !== role) : [...names, role]; }) }, op[0].toUpperCase()); };
    const cell = (n, role) => h("td", {}, h("span", { class: "ds-rights" }, ["create", "read", "update", "delete"].map((op) => letter(n, role, op))), role === "*" ? null : h("select", { "aria-label": `${t("d_scope")}: ${said(all.find((r) => r.key === role), role)}, ${entName(d, n)}`, disabled: d.readonly, testid: `ds-scope-${n}-${role}`, onchange: (e) => { const v = e.target.value; d.change(() => { const x = part(d, "entities", n); x.scopes = x.scopes || {}; put(x.scopes, role, v); if (!Object.keys(x.scopes).length) delete x.scopes; }); } },
      [["", t("d_no_limit")], ...["own", "department", "branch", "company", "all"].map((s) => [s, label(s)])].map(([v, text]) => h("option", { value: v, selected: v === ((entFacts(d, n).scopes || {})[role] || "") }, text))));
    const limited = ents.flatMap((n) => Object.entries((d.body.fields || {})[n] || {}).filter(([, x]) => x.read_roles || x.write_roles).map(([f, x]) => h("tr", {}, h("td", {}, h("button", { type: "button", class: "btn ghost small", onclick: () => { d.sel = { entity: n, field: f }; d.open("tables"); } }, `${entName(d, n)}: ${fieldName(d, n, f)}`)), h("td", {}, (x.read_roles || []).join(", ") || "–"), h("td", {}, (x.write_roles || []).join(", ") || "–"))));
    box.append(h("div", { class: "card" }, h("div", { class: "grid wide" }, all.map(person)), act(d, t("d_add_role"), "ds-add-role", async () => { const key = await newName(t("d_add_role"), all.map((r) => r.key)); if (key) d.change(() => { d.body.roles.push({ key, label: words(key) }); }); })),
      h("div", { class: "card" }, h("h3", {}, t("d_matrix")), h("p", { class: "muted small" }, t("d_matrix_note")), h("div", { class: "table-wrap" }, h("table", { class: "ds-matrix", testid: "ds-matrix", "data-enhanced": "1" }, h("thead", {}, h("tr", {}, h("th", {}, t("d_entity")), h("th", {}, t("d_everybody")), all.map((r) => h("th", {}, said(r, r.key))))),
        h("tbody", {}, ents.map((n) => h("tr", {}, h("th", { scope: "row" }, entName(d, n)), cell(n, "*"), all.map((r) => cell(n, r.key)))))))),
      limited.length ? h("div", { class: "card" }, h("h3", {}, t("d_restricted")), h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, [label("field"), t("d_read"), t("d_write")].map((x) => h("th", {}, x)))), h("tbody", {}, limited)))) : null);
  }

  // ---------------- addresses and connections ----------------
  function connections(d, box) {
    const links = () => d.body.integrations || [], calls = d.documents && d.documents.derived ? d.documents.derived.api : [];
    box.append(h("div", { class: "card", testid: "ds-links" }, h("h3", {}, t("d_links_out")), h("p", { class: "muted small" }, t("d_links_note")), links().map((x, i) => h("fieldset", {}, h("div", { class: "two" }, line(d, label("name"), x.name, (v) => { links()[i].name = v; }, { testid: `ds-link-name-${i}` }), line(d, label("kind"), x.kind, (v) => { links()[i].kind = v; }, { testid: `ds-link-kind-${i}` })), line(d, label("description"), x.description, (v) => put(links()[i], "description", v)), pill(x.status || "proposed"), " ",
      act(d, t("d_remove"), `ds-link-remove-${i}`, () => d.change(() => links().splice(i, 1)), "small danger"))), act(d, t("d_add_link"), "ds-add-link", () => d.change(() => { d.body.integrations = [...links(), { name: "", kind: "", status: "proposed" }]; }))),
    h("div", { class: "card" }, h("h3", {}, "API"), h("p", { class: "muted small" }, t("d_api_note")), calls.length ? h("div", { class: "table-wrap" }, h("table", { testid: "ds-api" }, h("thead", {}, h("tr", {}, ["method", "path", "operation", "roles"].map((c) => h("th", {}, label(c))))),
      h("tbody", {}, calls.map((c) => h("tr", {}, h("td", {}, h("code", {}, c.method)), h("td", {}, h("code", { dir: "ltr" }, c.path)), h("td", {}, label(c.operation)), h("td", {}, c.roles.includes("*") ? t("d_everybody") : c.roles.join(", "))))))) : empty()));
  }

  window.AAI.designer = { tabs: { tables: ["d_tables", tables], screens: ["d_screens", screens], menu: ["d_menu", menu], dashboard: ["d_dash", dashboard], flows: ["d_flows", flows], rules: ["d_rules", rules], roles: ["d_roles", roles], connections: ["d_api", connections] }, line, pick, tick, act, put, part, jsonBox, said, words, newName };
})();
