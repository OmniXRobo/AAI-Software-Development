/* The engineering model: business rules that run. A rule is edited as rows; what the rows cannot show (nested conditions,
   exceptions, values to set) is edited as JSON. The server checks every rule, this page only shows what it answers. */
(() => {
  "use strict";
  const { h, api, t, label, ask, fmt, num, pill, guarded, dialog, toast, can, empty, table, readable, projectPicker, PAGES } = window.AAI;

  Object.assign(window.I18N.en, {
    e_new_rule: "New rule", e_edit_rule: "Edit rule", e_save: "Save as draft", e_check: "Check the rule", e_try: "Try the rules", e_run: "Decide",
    e_code: "Download program code", e_find: "Find contradictions", e_none: "No contradictions or doubles were found.", e_fields: "Fields the rule looks at",
    e_conditions: "When", e_all: "all of these are true", e_any: "one of these is true", e_then: "Then", e_add_field: "Add field", e_add_condition: "Add condition",
    e_advanced: "Edit as JSON", e_simple: "Edit as rows", e_too_rich: "This rule has parts that rows cannot show, so it is edited as JSON.",
    e_field_or_value: "Value or other field", e_trigger: "Event (empty: always)", e_roles: "Only for these roles (comma)", e_priority: "Priority",
    e_from: "In effect from", e_to: "In effect until", e_depends: "Depends on rules (comma)", e_message: "Message for the user", e_approver: "Role that approves",
    e_purpose: "Purpose", e_cases: "Test cases", e_cases_note: "AAI derives these from the rule: below, at and above each limit. Read them: they show what you approve.",
    e_not_all: "Only a part of all combinations was tried.", e_words_only: "Described in words only; AAI cannot test it", e_not_ready: "Cannot run yet",
    e_drafts: "Include drafts", e_day: "On this day", e_no_logic: "No rule has logic yet. Edit a rule and say when it applies.", e_input_note: "Separate several values with a comma.",
    e_new_version: "The approved version stays in effect until somebody else approves this draft.", e_result: "Result", e_reject_reason: "Why is the rule rejected?", reopen: "Open again",
    r_title: "Stories: what is open and how far they are", r_note: "AAI finds these points by fixed rules, without a language model. Read them before you approve the stories.", r_clear: "AAI found nothing missing, unclear, double or contradictory.",
    r_trace: "From the story to the result", r_trace_note: "\"Not executed\" means that AAI has not run a test for this story. A finished plan item is not a result.", r_no_stories: "There are no user stories yet.",
  });
  Object.assign(window.I18N.ar, {
    e_new_rule: "قاعدة جديدة", e_edit_rule: "تعديل القاعدة", e_save: "حفظ كمسودة", e_check: "فحص القاعدة", e_try: "تجربة القواعد", e_run: "قرّر",
    e_code: "تنزيل الشيفرة البرمجية", e_find: "البحث عن التناقضات", e_none: "لم يُعثر على تناقضات أو تكرار.", e_fields: "الحقول التي تنظر إليها القاعدة",
    e_conditions: "عندما", e_all: "تتحقق كل هذه الشروط", e_any: "يتحقق أحد هذه الشروط", e_then: "عندها", e_add_field: "إضافة حقل", e_add_condition: "إضافة شرط",
    e_advanced: "التعديل بصيغة JSON", e_simple: "التعديل بالصفوف", e_too_rich: "في هذه القاعدة أجزاء لا تعرضها الصفوف، لذلك تُعدَّل بصيغة JSON.",
    e_field_or_value: "قيمة أو حقل آخر", e_trigger: "الحدث (فارغ: دائماً)", e_roles: "لهذه الأدوار فقط (بفاصلة)", e_priority: "الأولوية",
    e_from: "سارية من", e_to: "سارية حتى", e_depends: "تعتمد على القواعد (بفاصلة)", e_message: "الرسالة للمستخدم", e_approver: "الدور الذي يوافق",
    e_purpose: "الغرض", e_cases: "حالات الاختبار", e_cases_note: "يستنتجها AAI من القاعدة: تحت كل حد وعنده وفوقه. اقرأها، فهي تبيّن ما توافق عليه.",
    e_not_all: "جُرّب جزء فقط من كل التركيبات.", e_words_only: "موصوفة بالكلمات فقط ولا يستطيع AAI اختبارها", e_not_ready: "لا يمكن تشغيلها بعد",
    e_drafts: "مع المسودات", e_day: "في هذا اليوم", e_no_logic: "لا توجد قاعدة لها منطق بعد. عدّل قاعدة وحدد متى تنطبق.", e_input_note: "افصل بين القيم المتعددة بفاصلة.",
    e_new_version: "تبقى النسخة المعتمدة سارية حتى يوافق شخص آخر على هذه المسودة.", e_result: "النتيجة", e_reject_reason: "لماذا تُرفض القاعدة؟", r_title: "القصص: ما هو ناقص وإلى أين وصلت", r_note: "يجد AAI هذه النقاط بقواعد ثابتة دون نموذج لغوي. اقرأها قبل اعتماد القصص.", r_clear: "لم يجد AAI شيئاً ناقصاً أو غامضاً أو مكرراً أو متناقضاً.",
    r_trace: "من القصة إلى النتيجة", r_trace_note: "«لم يُنفَّذ» تعني أن AAI لم يشغّل اختباراً لهذه القصة. انتهاء بند في الخطة ليس نتيجة.", r_no_stories: "لا توجد قصص مستخدم بعد.",
    reopen: "إعادة فتح",
  });
  Object.assign(window.LABEL_EN, { untested: "Without a test case", contradictory: "Contradictory", ambiguous: "Unclear", missing: "Missing", duplicate: "Double", "not executed": "Not executed", "not started": "Not started", "not checked": "Not checked", design_screen: "Design", require_approval: "Ask for approval", deny: "Refuse", allow: "Permit", warn: "Warn", invalid_input: "Input is not valid", datetime: "Date and time", boolean: "Yes or no",
    "=": "is", "!=": "is not", "<": "is less than", "<=": "is at most", ">": "is more than", ">=": "is at least", in: "is one of", not_in: "is none of" });
  Object.assign(window.LABEL_AR, { untested: "دون حالة اختبار", contradictory: "متناقض", ambiguous: "غامض", missing: "ناقص", duplicate: "مكرر", dependency: "الاعتماديات", "not executed": "لم يُنفَّذ", "not started": "لم يبدأ", "not checked": "لم يُفحص", design_screen: "التصميم", story: "القصة", development: "التطوير", code: "الشيفرة", test_cases: "حالات الاختبار", executed: "وقت التنفيذ", allowed_values: "القيم المسموحة", edit: "تعديل", remove: "إزالة", require_approval: "طلب موافقة", deny: "رفض", allow: "سماح", warn: "تحذير", invalid_input: "مدخلات غير صالحة", datetime: "تاريخ ووقت", boolean: "نعم أو لا", number: "رقم", date: "تاريخ",
    "=": "يساوي", "!=": "لا يساوي", "<": "أقل من", "<=": "على الأكثر", ">": "أكثر من", ">=": "على الأقل", in: "واحد من", not_in: "ليس من", between: "بين", is_empty: "فارغ", is_not_empty: "غير فارغ",
    overruled: "تم تجاوزها", warnings: "التحذيرات", approvers: "الموافقون", superseded: "حلّت محلها نسخة أحدث", retired: "متقاعدة", rule: "القاعدة", rules: "القواعد", reasons: "الأسباب", problems: "المشكلات", values: "القيم" });

  const KINDS = ["number", "text", "date", "datetime", "boolean"];
  const OPS = ["=", "!=", "<", "<=", ">", ">=", "between", "in", "not_in", "is_empty", "is_not_empty"];
  const MANY = ["between", "in", "not_in"], NONE = ["is_empty", "is_not_empty"];
  const field = (text, el) => h("label", {}, h("span", {}, text), el);
  const select = (options, value, attrs) => h("select", { ...attrs, value }, options.map((o) => h("option", { value: o, selected: o === value }, label(o))));
  const list = (text) => text.split(",").map((x) => x.trim()).filter(Boolean);
  const button = (text, testid, onclick, kind = "") => h("button", { type: "button", class: `btn ${kind}`, testid, onclick }, text);

  /* Whether rows can show all of this logic. */
  function flat(l) {
    const leaf = (c) => c && c.field && !("times" in c) && !("plus" in c);
    const when = l.when || {}, group = when.all || when.any;
    return !l.otherwise && !(l.exceptions || []).length && !(l.then && l.then.set) && (group ? group.every(leaf) : !Object.keys(when).length || leaf(when));
  }

  function rows(logic) {
    const inputs = h("tbody"), conditions = h("tbody");
    const remove = () => h("td", {}, h("button", { type: "button", class: "btn ghost small", "aria-label": label("remove"), onclick: (e) => e.target.closest("tr").remove() }, "×"));
    const addInput = (name = "", s = { type: "number" }) => inputs.append(h("tr", {}, h("td", {}, h("input", { value: name, class: "ltr", "aria-label": label("field"), "data-k": "name" })),
      h("td", {}, select(KINDS, s.type, { "aria-label": label("type"), "data-k": "type" })),
      h("td", {}, h("input", { type: "checkbox", checked: s.required !== false, "aria-label": label("required"), "data-k": "required" })),
      h("td", {}, h("input", { value: (s.values || []).join(", "), "aria-label": label("allowed_values"), "data-k": "values" })), remove()));
    const addCondition = (c = { op: "=" }) => {
      const right = "other" in c ? c.other : [c.value ?? ""].flat().join(", ");
      conditions.append(h("tr", {}, h("td", {}, h("input", { value: c.field || "", class: "ltr", "aria-label": label("field"), "data-k": "field" })),
        h("td", {}, select(OPS, c.op, { "aria-label": label("condition"), "data-k": "op" })),
        h("td", {}, h("input", { value: String(right), "aria-label": t("e_field_or_value"), "data-k": "right" })), remove()));
    };
    const when = logic.when || {}, then = logic.then || { decision: "deny" };
    Object.entries(logic.inputs || {}).forEach(([n, s]) => addInput(n, s));
    (when.all || when.any || (when.field ? [when] : [])).forEach(addCondition);
    if (!inputs.children.length) addInput();
    if (!conditions.children.length) addCondition();
    const mode = h("select", { testid: "rule-mode", "aria-label": t("e_conditions") }, h("option", { value: "all" }, t("e_all")), h("option", { value: "any", selected: Boolean(when.any) }, t("e_any")));
    const text = (value, testid, attrs) => h("input", { value: value ?? "", testid, ...attrs });
    const f = { decision: select(["allow", "warn", "require_approval", "deny"], then.decision || "deny", { testid: "rule-decision" }), message: text(then.message, "rule-message"), approver: text(then.approver, "rule-approver"),
      purpose: text(logic.purpose), trigger: text(logic.trigger, "rule-trigger"), roles: text((logic.roles || []).join(", ")), depends_on: text((logic.depends_on || []).join(", ")),
      priority: text(logic.priority || 0, null, { type: "number" }), effective_from: text(logic.effective_from, null, { type: "date" }), effective_to: text(logic.effective_to, null, { type: "date" }) };
    const head = (cols) => h("thead", {}, h("tr", {}, [...cols, ""].map((c) => h("th", {}, c))));
    const el = h("div", {}, h("h4", {}, t("e_fields")), h("div", { class: "table-wrap" }, h("table", { testid: "rule-inputs" }, head([label("field"), label("type"), label("required"), label("allowed_values")]), inputs)),
      button(t("e_add_field"), "rule-add-field", () => addInput(), "small"),
      h("h4", {}, t("e_conditions")), mode, h("div", { class: "table-wrap" }, h("table", { testid: "rule-conditions" }, head([label("field"), label("condition"), t("e_field_or_value")]), conditions)),
      button(t("e_add_condition"), "rule-add-condition", () => addCondition(), "small"), h("p", { class: "muted small" }, t("e_input_note")),
      h("h4", {}, t("e_then")), h("div", { class: "two" }, field(label("decision"), f.decision), field(t("e_message"), f.message), field(t("e_approver"), f.approver), field(t("e_purpose"), f.purpose),
        field(t("e_trigger"), f.trigger), field(t("e_roles"), f.roles), field(t("e_priority"), f.priority), field(t("e_depends"), f.depends_on), field(t("e_from"), f.effective_from), field(t("e_to"), f.effective_to)));
    const read = () => {
      const get = (tr, k) => tr.querySelector(`[data-k=${k}]`), out = { inputs: {} };
      for (const tr of inputs.children) {
        const name = get(tr, "name").value.trim(), values = list(get(tr, "values").value);
        if (name) out.inputs[name] = { type: get(tr, "type").value, required: get(tr, "required").checked, ...(values.length ? { values } : {}) };
      }
      const leaves = [...conditions.children].map((tr) => {
        const op = get(tr, "op").value, right = get(tr, "right").value.trim(), c = { field: get(tr, "field").value.trim(), op };
        if (NONE.includes(op)) return c;
        if (MANY.includes(op)) return { ...c, value: list(right) };
        return Object.hasOwn(out.inputs, right) ? { ...c, other: right } : { ...c, value: right };
      }).filter((c) => c.field);
      out.when = leaves.length === 1 ? leaves[0] : { [mode.value]: leaves };
      out.then = { decision: f.decision.value };
      if (f.message.value.trim()) out.then.message = f.message.value.trim();
      if (f.approver.value.trim()) out.then.approver = f.approver.value.trim();
      for (const k of ["purpose", "trigger", "effective_from", "effective_to"]) if (f[k].value.trim()) out[k] = f[k].value.trim();
      for (const k of ["roles", "depends_on"]) if (f[k].value.trim()) out[k] = list(f[k].value);
      if (Number(f.priority.value)) out.priority = Number(f.priority.value);
      return out;
    };
    return { el, read };
  }

  const problemList = (items) => h("div", { class: "notice", testid: "rule-problems" }, h("b", {}, t("e_not_ready")), h("ul", {}, items.map((p) => h("li", { dir: "ltr" }, p))));
  function caseTable(r) {
    const names = Object.keys((r.cases[0] || { given: {} }).given);
    return h("div", {}, h("h4", {}, `${t("e_cases")} (${num(r.cases.length)})`), h("p", { class: "muted small" }, t("e_cases_note"), r.complete ? "" : ` ${t("e_not_all")}`),
      h("p", { dir: "ltr" }, r.condition), r.findings.length ? h("ul", { class: "notice" }, r.findings.map((x) => h("li", { dir: "ltr" }, x))) : null,
      h("div", { class: "table-wrap" }, h("table", { testid: "rule-cases" }, h("thead", {}, h("tr", {}, names.map((n) => h("th", { dir: "ltr" }, n)), h("th", {}, t("e_result")))),
        h("tbody", {}, r.cases.map((c) => h("tr", {}, names.map((n) => h("td", { dir: "auto" }, c.given[n] ?? "–")), h("td", {}, pill(c.outcome))))))));
  }

  function editRule(pid, rule, done) {
    const logic = rule && rule.logic || {}, canRows = flat(logic);
    const key = h("input", { value: rule ? rule.rule_key : "", required: true, readonly: Boolean(rule), class: "ltr", testid: "rule-key" });
    const name = h("input", { value: rule ? rule.name : "", required: true, testid: "rule-name" });
    const description = h("textarea", { rows: 2, required: true, testid: "rule-description" }); description.value = rule ? rule.description : "";
    const json = h("textarea", { rows: 18, class: "ltr", spellcheck: "false", "aria-label": t("e_advanced"), testid: "rule-json" });
    const place = h("div"), answer = h("div", { "aria-live": "polite" });
    let form = null;
    const parsed = () => { try { return JSON.parse(json.value || "{}"); } catch (e) { throw new Error(`JSON: ${e.message}`); } };
    const asRows = (l) => { form = rows(l); place.replaceChildren(form.el, button(t("e_advanced"), "rule-advanced", () => asJson(form.read()), "small")); };
    const asJson = (l) => { form = null; json.value = JSON.stringify(l, null, 2);
      place.replaceChildren(flat(l) ? "" : h("p", { class: "muted" }, t("e_too_rich")), json, button(t("e_simple"), "rule-simple", () => guarded(async () => { const x = parsed(); if (!flat(x)) throw new Error(t("e_too_rich")); asRows(x); }), "small")); };
    const read = () => (form ? form.read() : parsed());
    if (canRows) asRows(logic); else asJson(logic);
    const check = async () => { const r = await api("POST", "/api/rules/check", { logic: read() }); answer.replaceChildren(r.problems.length ? problemList(r.problems) : caseTable(r)); };
    const el = dialog(t(rule ? "e_edit_rule" : "e_new_rule"), h("form", { testid: "rule-form", onsubmit: (e) => { e.preventDefault(); guarded(async () => {
      await api("POST", `/api/projects/${pid}/rules`, { rule_key: key.value.trim(), name: name.value.trim(), description: description.value.trim(), source: rule ? rule.source : "", body: { ...(rule && typeof rule.body === "object" ? rule.body : {}), logic: read() } });
      el.close(); done();
    }); } }, rule && rule.status === "approved" ? h("p", { class: "notice" }, t("e_new_version")) : null,
    h("div", { class: "two" }, field(label("rule_key"), key), field(label("name"), name)), field(label("description"), description), place,
    h("div", { class: "row end" }, button(t("e_check"), "rule-check", () => guarded(check)), h("button", { class: "btn primary", testid: "rule-save" }, t("e_save"))), answer), "rule-dialog");
    el.classList.add("wide");
  }

  function tryBox(pid, rules) {
    const inputs = new Map();
    rules.forEach((r) => Object.entries(r.logic.inputs).forEach(([n, s]) => { if (!inputs.has(n)) inputs.set(n, s); }));
    if (!inputs.size) return h("div", { class: "card" }, h("h3", {}, t("e_try")), empty(t("e_no_logic")));
    const kinds = { number: "text", text: "text", date: "date", datetime: "datetime-local" }, el = {};
    for (const [n, s] of inputs) {
      el[n] = s.type === "boolean" || s.values && s.values.length ? h("select", { testid: `try-${n}` }, h("option", { value: "" }, "–"), (s.values && s.values.length ? s.values : ["true", "false"]).map((v) => h("option", { value: v }, String(v))))
        : h("input", { type: kinds[s.type], inputmode: s.type === "number" ? "decimal" : null, testid: `try-${n}` });
    }
    const drafts = h("input", { type: "checkbox", checked: true, testid: "try-drafts" }), trigger = h("input", { testid: "try-trigger" }), roles = h("input", {}), day = h("input", { type: "date" });
    const answer = h("div", { "aria-live": "polite", testid: "try-answer" });
    return h("form", { class: "card", testid: "try-form", onsubmit: (e) => { e.preventDefault(); guarded(async () => {
      const r = await api("POST", `/api/projects/${pid}/rules/try`, { data: Object.fromEntries(Object.entries(el).map(([n, x]) => [n, x.value])), trigger: trigger.value.trim(), roles: list(roles.value), today: day.value, drafts: drafts.checked });
      answer.replaceChildren(h("p", {}, t("e_result"), ": ", pill(r.outcome)), readable({ reasons: r.reasons, problems: r.problems, approvers: r.approvers, warnings: r.warnings, values: r.values, rules: r.rules, overruled: r.overruled }));
    }); } }, h("h3", {}, t("e_try")), h("div", { class: "two" }, [...inputs.keys()].map((n) => field(n, el[n])), field(t("e_trigger"), trigger), field(t("e_roles"), roles), field(t("e_day"), day)),
    h("div", { class: "row" }, h("label", { class: "row" }, drafts, h("span", {}, t("e_drafts"))), h("button", { class: "btn primary", testid: "try-run" }, t("e_run"))), answer);
  }

  async function downloadZip(path, name) {
    const r = await fetch(path, { credentials: "same-origin" });
    if (!r.ok) throw new Error((await r.json()).detail);
    const url = URL.createObjectURL(await r.blob());
    h("a", { href: url, download: name }).click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  }
  async function requirements(pid) {
    const d = await api("GET", `/api/projects/${pid}/requirements`);
    const kinds = [...new Set(d.findings.map((x) => x.kind))];
    return h("div", { class: "card", testid: "requirements-check" }, h("h3", {}, t("r_title")),
      !d.stories ? empty(t("r_no_stories")) : [h("p", { class: "muted" }, t("r_note")),
        kinds.length ? kinds.map((k) => { const list = d.findings.filter((x) => x.kind === k);
          return h("details", { open: ["contradictory", "duplicate", "dependency"].includes(k), testid: `req-${k}` }, h("summary", {}, `${label(k)} (${num(list.length)})`),
            h("ul", {}, list.slice(0, 100).map((x) => h("li", {}, h("span", { dir: "auto" }, x.story ? h("b", {}, `${x.story} `) : null, x.message))), list.length > 100 ? h("li", {}, `… ${num(list.length - 100)}`) : null)); }) : h("p", { testid: "req-clear" }, t("r_clear")),
        h("h4", {}, t("r_trace")), h("p", { class: "muted small" }, t("r_trace_note")),
        table(["story", "title", "design_screen", "development", "code", "test_cases", "tests", "executed", "result"], d.trace.map((r) => ({ ...r,
          design_screen: r.design || (r.design_missing ? label("missing") : ""), development: r.development.join(", "), code: r.code.join(", "), test_cases: r.test_cases.join(", "),
          tests: r.tests.join(", "), result: label(r.result) })), null, "trace-table")]);
  }

  window.AAI.engineering = { requirements, downloadZip, field, select, list, button, ruleRows: rows, ruleIsFlat: flat };

  PAGES.rules = (page) => projectPicker(page, async function draw(pid, body) {
    const { rules, conflicts, may_decide: decides } = await api("GET", `/api/projects/${pid}/rules`);
    const again = () => draw(pid, body);
    const set = (r, status, comment = "") => guarded(async () => { await api("POST", `/api/rules/${r.id}/status`, { status, comment }); await again(); });
    const act = (r, status, word, kind = "") => h("button", { class: `btn small ${kind}`, testid: `rule-${word}-${r.id}`, onclick: () => set(r, status) }, t(word));
    const reject = (r) => h("button", { class: "btn small danger", testid: `rule-reject-${r.id}`, onclick: async () => { const why = await ask(t("e_reject_reason")); if (why) await set(r, "rejected", why); } }, t("reject"));
    const ready = rules.filter((r) => r.logic && !r.problems.length), found = h("div", { "aria-live": "polite" });
    const language = h("select", { testid: "rule-language", style: "width:auto", "aria-label": label("language") }, [["java", "Java"], ["javascript", "JavaScript"], ["python", "Python"]].map(([v, n]) => h("option", { value: v }, n)));
    const download = () => guarded(() => downloadZip(`/api/projects/${pid}/rules/code?language=${language.value}`, `business_rules_${language.value}.zip`));
    const contradictions = () => guarded(async () => {
      const c = await api("GET", `/api/projects/${pid}/rules/contradictions`);
      if (!c.length) toast(t("e_none"));
      found.replaceChildren(c.length ? h("div", { class: "notice", testid: "rule-contradictions" }, c.map((x) => h("p", { dir: "ltr" }, h("b", {}, x.rules.join(" / ")), ` ${x.issue}`,
        x.example ? h("span", { class: "muted small" }, ` ${Object.entries(x.example).map(([k, v]) => `${k} = ${v ?? "–"}`).join(", ")}`) : null))) : "");
    });
    body.replaceChildren(
      h("div", { class: "card row" }, can("project.write") ? button(t("e_new_rule"), "rule-new", () => editRule(pid, null, again), "primary") : null,
        button(t("e_find"), "rule-contradict", contradictions), language, button(t("e_code"), "rule-code", download)), found,
      conflicts.length ? h("div", { class: "notice" }, h("b", {}, t("possible_duplicates")), readable(conflicts)) : "",
      rules.length ? h("div", { class: "card" }, h("div", { class: "table-wrap" }, h("table", { testid: "rules-table" },
        h("thead", {}, h("tr", {}, ["rule_key", "version", "name", "description", "source", "status", ""].map((c) => h("th", {}, label(c))))),
        h("tbody", {}, rules.map((r) => h("tr", {}, h("td", {}, r.rule_key), h("td", {}, r.version), h("td", {}, r.name),
          h("td", {}, h("div", { dir: "auto" }, r.description), r.condition ? h("div", { class: "small", dir: "ltr" }, r.condition) : r.problems.length ? h("div", { class: "small bad", title: r.problems.join("\n") }, t("e_not_ready"))
            : h("div", { class: "muted small" }, t("e_words_only"))),
          h("td", {}, r.source), h("td", {}, pill(r.status), r.decided_by ? h("div", { class: "muted small" }, `${r.decided_by} · ${fmt(r.decided_at)}`) : null, r.decision_comment ? h("div", { class: "small", dir: "auto" }, r.decision_comment) : null),
          h("td", { class: "row" }, can("project.write") && r.status !== "rejected" ? h("button", { class: "btn small", testid: `rule-edit-${r.rule_key}`, onclick: () => editRule(pid, r, again) }, label("edit")) : null,
            r.status === "draft" ? [decides ? act(r, "approved", "approve") : null, can("project.write") ? reject(r) : null]
              : r.status === "approved" && decides ? act(r, "retired", "retire", "danger") : r.status === "rejected" && can("project.write") ? act(r, "draft", "reopen") : null))))))) : h("div", { class: "card" }, empty()),
      tryBox(pid, ready));
  });
})();
