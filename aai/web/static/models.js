/* Data models and workflows: versions, documents, a drawing, scripts and a trial. Edited as rows or as JSON; whatever a row does not
   show is kept as it is. The server checks everything and makes all documents. */
(() => {
  "use strict";
  const { h, api, t, label, ask, fmt, num, toast, pill, guarded, dialog, can, empty, projectPicker, PAGES } = window.AAI;
  const { downloadZip, field, select, list, button } = window.AAI.engineering;

  Object.assign(window.I18N.en, {
    datamodel: "Data Model", flows: "Workflows", m_new_data_model: "New data model", m_new_workflow: "New workflow", m_edit: "Change", m_open: "Open", m_none: "Nothing here yet. Write one, or let an analysis agent propose it.",
    m_key: "Short name of the workflow", m_check: "Check", m_problems: "Correct this before it can be approved", m_drawing: "Drawing", m_dictionary: "Data dictionary", m_access: "Who may do what (C create, R read, U change, D delete)",
    m_validation: "Checks and what must be refused", m_advice: "Advice", m_proof_ok: "AAI made this database just now and tried correct and wrong records. It behaved as described.", m_proof_bad: "The test database did not behave as described",
    m_attempts: "attempts", m_script: "Download scripts", m_database: "Database", m_not_run: "not tried on a real server", m_new_db: "For a new database", m_from_version: "Change from version", m_matrix: "Transitions", m_try: "Try the workflow",
    m_person: "Person", m_roles: "Roles (comma)", m_action: "Action", m_to: "Give the vote to", m_hours: "Hours pass before it", m_restart: "Start again", m_do: "Do it", m_history: "What happened", m_waits: "Waits for", m_state: "State",
    m_tests: "Test cases", m_permitted: "permitted", m_refused: "refused", m_never: "No case could complete these transitions", m_add_entity: "Add table", m_add_field: "Add field", m_add_state: "Add state", m_add_transition: "Add transition",
    m_states_hint: "States (final ones end the workflow)", m_steps_hint: "Approvals: roles in order, for example manager, 2 finance", m_code: "Download program code", m_length_to: "Length or linked table", m_start_state: "First state", m_versions: "Versions", m_propose: "Let an agent propose it", m_proposing: "The agent works on it. The draft appears here when it is done. Task",
  });
  Object.assign(window.I18N.ar, {
    datamodel: "نموذج البيانات", flows: "مسارات العمل", m_new_data_model: "نموذج بيانات جديد", m_new_workflow: "مسار عمل جديد", m_edit: "تغيير", m_open: "فتح", m_none: "لا يوجد شيء بعد. اكتب واحداً أو دع وكيل التحليل يقترحه.",
    m_key: "الاسم المختصر لمسار العمل", m_check: "فحص", m_problems: "صحّح هذا قبل الموافقة", m_drawing: "الرسم", m_dictionary: "قاموس البيانات", m_access: "من يستطيع ماذا (C إنشاء، R قراءة، U تغيير، D حذف)",
    m_validation: "الفحوص وما يجب رفضه", m_advice: "نصائح", m_proof_ok: "أنشأ AAI قاعدة البيانات هذه الآن وجرّب سجلات صحيحة وخاطئة، فتصرفت كما هو موصوف.", m_proof_bad: "قاعدة البيانات التجريبية لم تتصرف كما هو موصوف",
    m_attempts: "محاولة", m_script: "تنزيل نصوص قاعدة البيانات", m_database: "قاعدة البيانات", m_not_run: "لم تُجرَّب على خادم حقيقي", m_new_db: "لقاعدة بيانات جديدة", m_from_version: "تغيير من الإصدار", m_matrix: "الانتقالات", m_try: "تجربة مسار العمل",
    m_person: "الشخص", m_roles: "الأدوار (بفاصلة)", m_action: "الإجراء", m_to: "إعطاء الصوت إلى", m_hours: "ساعات تمر قبله", m_restart: "البدء من جديد", m_do: "نفّذ", m_history: "ما حدث", m_waits: "ينتظر", m_state: "الحالة",
    m_tests: "حالات الاختبار", m_permitted: "مسموح", m_refused: "مرفوض", m_never: "لم تتمكن أي حالة من إكمال هذه الانتقالات", m_add_entity: "إضافة جدول", m_add_field: "إضافة حقل", m_add_state: "إضافة حالة", m_add_transition: "إضافة انتقال",
    m_states_hint: "الحالات (النهائية تُنهي مسار العمل)", m_steps_hint: "الموافقات: الأدوار بالترتيب، مثل manager, 2 finance", m_code: "تنزيل الشيفرة البرمجية", m_length_to: "الطول أو الجدول المرتبط", m_start_state: "الحالة الأولى", m_versions: "الإصدارات", m_propose: "دع وكيلاً يقترحه", m_proposing: "يعمل الوكيل عليه، وتظهر المسودة هنا عند انتهائه. المهمة",
  });
  Object.assign(window.LABEL_EN, { delegate: "Give my vote to somebody", withdraw: "Take back the request" });
  Object.assign(window.LABEL_AR, { approve: "موافقة", delegate: "إعطاء صوتي لشخص آخر", withdraw: "سحب الطلب", entity: "الجدول", rules: "القواعد", personal: "بيانات شخصية", check: "الفحص", refuse: "يجب رفض", from: "من", to: "إلى", transition: "الانتقال",
    roles: "الأدوار", approvals: "الموافقات", rejected_to: "عند الرفض إلى", notify: "إشعار", unique: "فريد", final: "نهائية", state: "الحالة", advice: "النصيحة", where: "المكان", integer: "عدد صحيح", decimal: "عدد عشري", reference: "ارتباط", start: "بدء", escalate: "تصعيد" });

  // ---------------- drawing ----------------
  const svg = (tag, attrs, ...kids) => {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
    kids.flat().forEach((k) => el.append(k));
    return el;
  };
  /* Boxes in columns by distance from the first ones, lines between them. ``nodes``: {id, lines}; ``edges``: {from, to, text}. */
  function drawing(nodes, edges, roots, title) {
    const level = new Map(), out = (id) => edges.filter((e) => e.from === id && e.to !== id).map((e) => e.to);
    const visit = (starts) => { let now = starts.filter((r) => !level.has(r)), n = 0; now.forEach((r) => level.set(r, 0));
      while (now.length) { n += 1; now = [...new Set(now.flatMap(out))].filter((x) => !level.has(x)); now.forEach((x) => level.set(x, n)); } };
    visit(roots); nodes.forEach((n) => visit([n.id]));
    const columns = []; nodes.forEach((n) => { const c = level.get(n.id); (columns[c] = columns[c] || []).push(n); });
    const at = new Map(), wide = 190, gap = 120; let high = 0;
    columns.forEach((list, c) => { let y = 24 + (c % 2) * 22; list.forEach((n) => { const height = 26 + n.lines.length * 17 + (n.lines.length ? 8 : 6); at.set(n.id, { x: 12 + c * (wide + gap), y, height }); y += height + 46; }); high = Math.max(high, y); });
    const width = columns.length * (wide + gap) - gap + 90, lines = [], words = [], pairs = new Map();
    edges.forEach((e) => { const k = `${e.from}>${e.to}`; if (pairs.has(k)) pairs.get(k).text += `, ${e.text}`; else pairs.set(k, { ...e }); });
    [...pairs.values()].forEach((e, i) => {
      const a = at.get(e.from), b = at.get(e.to), ya = a.y + Math.min(a.height / 2, 14) , yb = b.y + Math.min(b.height / 2, 14) + (i % 3) * 5;
      let d, x, y;
      if (e.from === e.to) { const r = a.x + wide, low = a.y + a.height - 26; d = `M${r} ${low} C${r + 46} ${low - 16} ${r + 46} ${low + 36} ${r} ${low + 16}`; x = r + 8; y = low + 34; }
      else if (b.x === a.x) { const r = a.x + wide, out = 40 + (i % 3) * 12; d = `M${r} ${ya} C${r + out} ${ya} ${r + out} ${yb} ${r} ${yb}`; x = r + out * 0.6; y = (ya + yb) / 2; }
      else if (b.x > a.x) { const s = a.x + wide, m = (s + b.x) / 2; d = `M${s} ${ya} C${m} ${ya} ${m} ${yb} ${b.x} ${yb}`; x = b.x - gap + 8 + (s === b.x - gap ? 0 : 10); y = (s === b.x - gap ? (ya + yb) / 2 : yb) - 6; }
      else { const down = Math.max(a.y + a.height, b.y + b.height) + 14 + (i % 4) * 8, s = a.x + wide / 2, g = b.x + wide / 2 + 14; d = `M${s} ${a.y + a.height} C${s} ${down + 14} ${g} ${down + 14} ${g} ${b.y + b.height}`; x = (s + g) / 2 - 30; y = down + 10; high = Math.max(high, down + 30); }
      lines.push(svg("path", { d, class: "edge", "marker-end": "url(#m-arrow)" }));
      words.push(svg("text", { x, y, class: "edge-text" }, e.text.length > 34 ? `${e.text.slice(0, 33)}…` : e.text));
    });
    const boxes = nodes.map((n) => { const p = at.get(n.id); return svg("g", {}, svg("rect", { x: p.x, y: p.y, width: wide, height: p.height, rx: 6, class: n.strong ? "box strong" : "box" }),
      svg("text", { x: p.x + 10, y: p.y + 18, class: "box-title" }, n.id), n.lines.map((x, i) => svg("text", { x: p.x + 10, y: p.y + 40 + i * 17, class: "box-line" }, x.length > 27 ? `${x.slice(0, 26)}…` : x))); });
    return h("div", { class: "table-wrap model-drawing", dir: "ltr", tabindex: "0", testid: "model-drawing" }, svg("svg", { viewBox: `0 0 ${width} ${high}`, width, height: high, role: "img", "aria-label": title },
      svg("defs", {}, svg("marker", { id: "m-arrow", viewBox: "0 0 8 8", refX: 8, refY: 4, markerWidth: 7, markerHeight: 7, orient: "auto" }, svg("path", { d: "M0 0L8 4L0 8z", class: "arrow" }))), lines, boxes, words));
  }
  const modelDrawing = (m) => drawing(Object.entries(m.entities).map(([id, e]) => ({ id, lines: Object.entries(e.fields).map(([f, s]) => `${f}${s.required ? "" : "?"} : ${s.type === "reference" ? `→ ${s.to}` : s.type}`) })),
    Object.entries(m.entities).flatMap(([id, e]) => Object.entries(e.fields).filter(([, s]) => s.type === "reference").map(([f, s]) => ({ from: id, to: s.to, text: f }))),
    Object.keys(m.entities).filter((n) => !Object.entries(m.entities).some(([o, e]) => o !== n && Object.values(e.fields).some((s) => s.to === n))), t("datamodel"));
  const flowDrawing = (f) => drawing(Object.entries(f.states).map(([id, s]) => ({ id, strong: s.final, lines: [] })),
    Object.entries(f.transitions).flatMap(([n, x]) => x.from.flatMap((s) => [{ from: s, to: x.to, text: x.approvals ? `${n} ✓` : n }, ...(x.approvals && x.approvals.reject_to ? [{ from: s, to: x.approvals.reject_to, text: `${n} ✗` }] : [])])), [f.initial], t("flows"));

  // ---------------- editing as rows ----------------
  const input = (value, name, attrs) => h("input", { value: value ?? "", class: "ltr", "aria-label": label(name), "data-k": name, ...attrs });
  const check = (on, name) => h("input", { type: "checkbox", checked: Boolean(on), "aria-label": label(name), "data-k": name });
  const get = (tr, k) => tr.querySelector(`[data-k=${k}]`);
  const row = (kept, ...cells) => { const tr = h("tr", {}, cells.map((c) => h("td", {}, c)), h("td", {}, h("button", { type: "button", class: "btn ghost small", "aria-label": label("remove"), onclick: () => tr.remove() }, "×"))); tr.kept = kept; return tr; };
  const grid = (heads, body, testid) => h("div", { class: "table-wrap" }, h("table", { testid }, h("thead", {}, h("tr", {}, [...heads, ""].map((x) => h("th", {}, x)))), body));
  const TYPES = ["integer", "decimal", "text", "boolean", "date", "datetime", "reference"];

  /* ``base``: the approved version. A renamed table or field remembers its name there, so its records are kept. */
  function modelRows(m, base) {
    const before = (base && base.entities) || {};
    const cards = h("div");
    const addEntity = (name, e) => {
      const body = h("tbody"), title = input(name, "entity", { testid: "entity-name" }), words = input(e.description, "description", { class: "" });
      const addField = (f, s) => body.append(row({ name: f, spec: s }, input(f, "name"), select(TYPES, s.type, { "aria-label": label("type"), "data-k": "type" }), input(s.type === "reference" ? s.to : s.length, "size", { "aria-label": t("m_length_to") }),
        check(s.required, "required"), check(s.unique, "unique"), check(s.personal, "personal"), input((s.values || []).join(", "), "allowed_values"), input(s.description, "description", { class: "" })));
      Object.entries(e.fields).forEach(([f, s]) => addField(f, s));
      if (!body.children.length) addField("", { type: "text", length: 100 });
      const access = Object.fromEntries(["create", "read", "update", "delete"].map((o) => [o, input(((e.access || {})[o] || []).join(", "), o)]));
      const card = h("fieldset", { class: "card", testid: "entity" }, h("div", { class: "two" }, field(label("entity"), title), field(label("description"), words)),
        grid([label("name"), label("type"), t("m_length_to"), label("required"), label("unique"), label("personal"), label("allowed_values"), label("description")], body, "entity-fields"),
        h("div", { class: "row" }, button(t("m_add_field"), "entity-add-field", () => addField("", { type: "text", length: 100 }), "small"), h("button", { type: "button", class: "btn small danger", onclick: () => card.remove() }, label("remove"))),
        h("p", { class: "muted small" }, t("m_access")), h("div", { class: "two" }, Object.entries(access).map(([o, el]) => field(`${o[0].toUpperCase()}: ${label("roles")}`, el))));
      card.read = () => {
        const fields = {}, renamed = {};
        for (const tr of body.children) {
          const f = get(tr, "name").value.trim(), type = get(tr, "type").value, size = get(tr, "size").value.trim(), values = list(get(tr, "allowed_values").value), old = tr.kept;
          if (!f) continue;
          const s = old.spec.type === type ? { ...old.spec } : {};
          Object.assign(s, { type }); ["required", "unique", "personal"].forEach((k) => { if (get(tr, k).checked) s[k] = true; else delete s[k]; });
          delete s.length; delete s.to; delete s.values; delete s.description;
          if (type === "reference") s.to = size; else if (type === "text" && size) s.length = Number(size);
          if (values.length) s.values = type === "integer" ? values.map(Number) : values;
          if (get(tr, "description").value.trim()) s.description = get(tr, "description").value.trim();
          if (old.name && old.name !== f) { renamed[old.name] = f; const kept = ((before[name] || before[e.was] || {}).fields || {}); if (kept[old.name]) s.was = old.name; }
          fields[f] = s;
        }
        const now = title.value.trim(), out = { ...e, fields }, groups = (g) => (g || []).map((x) => x.map((f) => renamed[f] || f)).filter((x) => x.every((f) => f in fields));
        delete out.description; if (words.value.trim()) out.description = words.value.trim();
        if (e.unique) out.unique = groups(e.unique); if (e.indexes) out.indexes = groups(e.indexes);
        out.access = Object.fromEntries(Object.entries(access).map(([o, el]) => [o, list(el.value)]));
        if (name && now !== name && before[name]) out.was = name;
        return [now, out, name];
      };
      cards.append(card);
    };
    Object.entries(m.entities || {}).forEach(([n, e]) => addEntity(n, e));
    if (!cards.children.length) addEntity("", { fields: {} });
    const read = () => {
      const all = [...cards.children].map((c) => c.read()).filter(([n]) => n), names = Object.fromEntries(all.filter(([n, , o]) => o && o !== n).map(([n, , o]) => [o, n]));
      all.forEach(([, e]) => Object.values(e.fields).forEach((s) => { if (names[s.to]) s.to = names[s.to]; }));
      return { ...m, entities: Object.fromEntries(all) };
    };
    return { el: h("div", {}, cards, button(t("m_add_entity"), "add-entity", () => addEntity("", { fields: {} }), "small")), read };
  }

  /* ``renamed(kind, old, now)`` is told about a new name of a state or transition; inside the workflow it is followed here. */
  function flowRows(f, renamed = () => {}) {
    const states = h("tbody"), moves = h("tbody"), first = input(f.initial || "", "state", { testid: "flow-initial" });
    const follow = (tr, kind) => { tr.now = tr.kept.name; get(tr, "name").addEventListener("change", (e) => {
      const old = tr.now, now = e.target.value.trim(), swap = (x) => { x.value = list(x.value).map((v) => (v === old ? now : v)).join(", "); };
      if (!now || now === old) return;
      tr.now = now; if (!old) return;
      if (kind === "state") { swap(first); [...moves.children].forEach((m) => ["from", "to", "rejected_to"].forEach((k) => swap(get(m, k)))); }
      else { [...moves.children].forEach((m) => { if (m.kept.spec.not_by) m.kept.spec = { ...m.kept.spec, not_by: m.kept.spec.not_by.map((v) => (v === old ? now : v)) }; });
        [...states.children].forEach((x) => { const timeout = x.kept.spec.timeout; if (timeout && timeout.transition === old) x.kept.spec = { ...x.kept.spec, timeout: { ...timeout, transition: now } }; }); }
      renamed(kind, old, now);
    }); return tr; };
    const addState = (n, s) => states.append(follow(row({ name: n, spec: s }, input(n, "name"), check(s.final, "final"), input(s.description, "description", { class: "" })), "state"));
    const stepText = (a) => (a ? a.steps.map((s) => (s.count > 1 ? `${s.count} ${s.role}` : s.role)).join(", ") : "");
    const addMove = (n, x) => moves.append(follow(row({ name: n, spec: x }, input(n, "name"), input((x.from || []).join(", "), "from"), input(x.to, "to"), input((x.roles || []).join(", "), "roles"), input(stepText(x.approvals), "approvals"),
      input((x.approvals || {}).reject_to, "rejected_to"), check(x.comment, "comment")), "transition"));
    Object.entries(f.states || {}).forEach(([n, s]) => addState(n, s)); Object.entries(f.transitions || {}).forEach(([n, x]) => addMove(n, x));
    if (!states.children.length) addState("", {}); if (!moves.children.length) addMove("", {});
    const read = () => {
      const out = { ...f, initial: first.value.trim(), states: {}, transitions: {} };
      for (const tr of states.children) { const n = get(tr, "name").value.trim(); if (!n) continue; const s = { ...tr.kept.spec }; delete s.final; delete s.description; if (get(tr, "final").checked) s.final = true; if (get(tr, "description").value.trim()) s.description = get(tr, "description").value.trim(); out.states[n] = s; }
      for (const tr of moves.children) {
        const n = get(tr, "name").value.trim(), old = tr.kept.spec; if (!n) continue;
        const x = { ...old, from: list(get(tr, "from").value), to: get(tr, "to").value.trim(), roles: list(get(tr, "roles").value) }, steps = get(tr, "approvals").value;
        delete x.comment; if (get(tr, "comment").checked) x.comment = true;
        if (!steps.trim()) delete x.approvals; else {
          x.approvals = { ...(old.approvals || {}) }; delete x.approvals.reject_to;
          if (steps.trim() !== stepText(old.approvals)) x.approvals.steps = list(steps).map((s) => { const m = /^([0-9]+) +(.+)$/.exec(s); return m ? { role: m[2], count: Number(m[1]) } : { role: s }; });
          if (get(tr, "rejected_to").value.trim()) x.approvals.reject_to = get(tr, "rejected_to").value.trim();
        }
        out.transitions[n] = x;
      }
      return out;
    };
    return { el: h("div", {}, field(t("m_start_state"), first), h("h4", {}, t("m_states_hint")), grid([label("name"), label("final"), label("description")], states, "flow-states"), button(t("m_add_state"), "add-state", () => addState("", {}), "small"),
      h("h4", {}, t("m_matrix")), h("p", { class: "muted small" }, t("m_steps_hint")), grid([label("name"), label("from"), label("to"), label("roles"), label("approvals"), label("rejected_to"), label("comment")], moves, "flow-transitions"),
      button(t("m_add_transition"), "add-transition", () => addMove("", {}), "small")), read };
  }

  // ---------------- documents ----------------
  const section = (title, open, ...kids) => h("details", { class: "card", open }, h("summary", {}, title), kids);
  const plainTable = (cols, rows, testid) => h("div", { class: "table-wrap" }, h("table", { testid }, h("thead", {}, h("tr", {}, cols.map((c) => h("th", {}, label(c))))),
    h("tbody", {}, rows.map((r) => h("tr", {}, cols.map((c) => h("td", { dir: "auto" }, r[c] === true ? "✓" : r[c] === false ? "" : Array.isArray(r[c]) ? r[c].join(", ") : r[c] ?? "")))))));
  const wrongList = (items) => h("div", { class: "notice", testid: "model-problems" }, h("b", {}, t("m_problems")), h("ul", {}, items.map((p) => h("li", { dir: "ltr" }, p))));

  function documents(kind, body, d) {
    if (d.problems.length) return [wrongList(d.problems)];
    if (kind === "data_model") return [
      h("p", { class: "notice", testid: "model-proof", "data-ok": String(d.proof.ok) }, d.proof.ok ? `${t("m_proof_ok")} (${d.proof.engine}, ${num(d.proof.attempts)} ${t("m_attempts")})` : [t("m_proof_bad"), h("ul", {}, d.proof.problems.map((p) => h("li", { dir: "ltr" }, p)))]),
      section(t("m_drawing"), true, modelDrawing(body)), section(t("m_dictionary"), true, plainTable(["entity", "field", "type", "required", "rules", "personal", "description"], d.dictionary, "model-dictionary")),
      d.access.roles.length ? section(t("m_access"), false, plainTable(["roles", ...d.access.entities], Object.entries(d.access.rows).map(([roles, r]) => ({ roles, ...r })))) : null,
      section(t("m_validation"), false, plainTable(["entity", "field", "check", "refuse"], d.validation)), d.advice.length ? section(`${t("m_advice")} (${num(d.advice.length)})`, false, plainTable(["where", "advice"], d.advice)) : null];
    return [section(t("m_drawing"), true, flowDrawing(body)), section(t("m_matrix"), true, plainTable(["from", "transition", "to", "roles", "condition", "approvals", "rejected_to", "notify"], d.matrix, "flow-matrix")),
      d.never.length ? h("p", { class: "notice" }, `${t("m_never")}: ${d.never.join(", ")}`) : null,
      section(`${t("m_tests")}: ${num(d.permitted)} ${t("m_permitted")}, ${num(d.refused)} ${t("m_refused")}`, false, h("div", { class: "table-wrap" }, h("table", { testid: "flow-cases" }, h("tbody", {}, d.cases.map((c) => h("tr", {}, h("td", { dir: "ltr" }, c.name.replace(/: [^:]*$/, "")), h("td", { dir: "ltr" }, c.expected.split(" |")[0].replaceAll("_", " "))))))))];
  }

  function trial(m, d) {
    const person = h("input", { value: "ali", testid: "step-person" }), roles = h("input", { value: "", testid: "step-roles", class: "ltr", list: "flow-roles" }), action = select([...Object.keys(m.body.transitions), "approve", "reject", "delegate", "withdraw"], null, { testid: "step-action" });
    const comment = h("input", {}), to = h("input", {}), hours = h("input", { type: "number", min: "0", value: "0" }), values = {}, now = h("div", { "aria-live": "polite", testid: "step-answer" });
    Object.entries(m.body.inputs || {}).forEach(([n, s]) => { values[n] = h("input", { type: { date: "date", datetime: "datetime-local" }[s.type] || "text", testid: `step-${n}` }); });
    let record = null;
    const send = async (body) => {
      const r = await api("POST", `/api/models/${m.id}/step`, { record, actor: person.value.trim(), roles: list(roles.value), ...body });
      record = r.record;
      const p = record.pending;
      now.replaceChildren(r.refused ? h("p", { class: "notice", testid: "step-refused" }, r.reason) : "", h("p", {}, `${t("m_state")}: `, h("b", { testid: "step-state", dir: "ltr" }, record.state), p ? ` · ${t("m_waits")}: ${p.steps.filter((s) => s.given.length < s.need).map((s) => `${s.role} ${s.given.length}/${s.need}`).join(", ")}` : ""),
        h("details", {}, h("summary", {}, t("m_history")), plainTable(["at", "actor", "action", "from", "to", "comment"], record.history.map((e) => ({ ...e, at: e.at.replace("T", " "), action: label(e.action) })))));
    };
    const form = h("form", { onsubmit: (e) => { e.preventDefault(); guarded(async () => { await send({ action: action.value, comment: comment.value, to: to.value.trim(), hours: Number(hours.value) || 0, data: Object.fromEntries(Object.entries(values).map(([n, x]) => [n, x.value])) }); hours.value = "0"; }); } },
      h("datalist", { id: "flow-roles" }, d.roles.map((r) => h("option", { value: r }))),
      h("div", { class: "two" }, field(t("m_person"), person), field(t("m_roles"), roles), field(t("m_action"), action), field(label("comment"), comment), field(t("m_to"), to), field(t("m_hours"), hours), Object.entries(values).map(([n, x]) => field(n, x))),
      h("div", { class: "row" }, h("button", { class: "btn primary", testid: "step-do" }, t("m_do")), button(t("m_restart"), "step-restart", () => guarded(async () => { record = null; await send({}); }))));
    guarded(() => send({}));
    return h("div", { class: "card", testid: "flow-trial" }, h("h3", {}, t("m_try")), form, now);
  }

  // ---------------- pages ----------------
  async function edit(kind, pid, m, done, approved) {
    const base = approved ? (await api("GET", `/api/models/${approved.id}`)).body : null;
    const isData = kind === "data_model", body = m ? m.body : isData ? { entities: {} } : { initial: "", states: {}, transitions: {} };
    const key = h("input", { value: m ? m.item_key : isData ? "main" : "", readonly: Boolean(m) || isData, required: true, pattern: "[A-Za-z0-9][A-Za-z0-9_.\\-]*", class: "ltr", testid: "model-key" });
    const name = h("input", { value: m ? m.name : "", required: true, testid: "model-name" }), json = h("textarea", { rows: 24, class: "ltr", spellcheck: "false", "aria-label": "JSON", testid: "model-json" });
    const place = h("div"), answer = h("div", { "aria-live": "polite" });
    let rows = null;
    const parsed = () => { try { const x = JSON.parse(json.value); if (!x || typeof x !== "object" || (isData ? !x.entities : !x.states || !x.transitions)) throw new Error(isData ? "entities?" : "states? transitions?"); return x; } catch (e) { throw new Error(`JSON: ${e.message}`); } };
    const asRows = (b) => { rows = (isData ? modelRows : flowRows)(b, base); place.replaceChildren(button(t("e_advanced"), "model-advanced", () => asJson(rows.read()), "small"), rows.el); };
    const asJson = (b) => { rows = null; json.value = JSON.stringify(b, null, 2); place.replaceChildren(button(t("e_simple"), "model-simple", () => guarded(async () => asRows(parsed())), "small"), json); };
    const read = () => { const b = rows ? rows.read() : parsed(); return isData ? b : { ...b, entity: b.entity || key.value.trim() }; };
    try { asRows(body); } catch { asJson(body); }
    const el = dialog(t(m ? "m_edit" : isData ? "m_new_data_model" : "m_new_workflow"), h("form", { testid: "model-form", onsubmit: (e) => { e.preventDefault(); guarded(async () => {
      const r = await api("POST", `/api/projects/${pid}/models`, { kind, key: key.value.trim(), name: name.value.trim(), source: m ? m.source : "", body: read() }); el.close(); done(r.id);
    }); } }, m && m.status === "approved" ? h("p", { class: "notice" }, t("e_new_version")) : null, h("div", { class: "two" }, isData ? null : field(t("m_key"), key), field(label("name"), name)), place,
    h("div", { class: "row end" }, button(t("m_check"), "model-check", () => guarded(async () => { const b = read(), d = await api("POST", "/api/models/check", { kind, body: b }); answer.replaceChildren(...documents(kind, b, d).filter(Boolean)); })), h("button", { class: "btn primary", testid: "model-save" }, t("e_save"))), answer), "model-dialog");
    el.classList.add("wide");
  }

  const page = (kind) => (el) => projectPicker(el, async function draw(pid, body, chosen) {
    const { versions, may_decide: decides } = await api("GET", `/api/projects/${pid}/models/${kind}`);
    const again = (id) => draw(pid, body, typeof id === "number" ? id : undefined), isData = kind === "data_model";
    const create = can("project.write") && !(isData && versions.length) ? button(t(isData ? "m_new_data_model" : "m_new_workflow"), "model-new", () => edit(kind, pid, null, again), "primary") : null;
    const propose = can("task.create") ? button(t("m_propose"), "model-propose", () => guarded(async () => { const r = await api("POST", `/api/projects/${pid}/models/${kind}/propose`); toast(`${t("m_proposing")} #${r.task_id}`); })) : null;
    if (!versions.length) { body.replaceChildren(h("div", { class: "card" }, empty(t("m_none"), create, propose))); return; }
    const m = await api("GET", `/api/models/${chosen || versions[0].id}`), d = m.documents, good = !d.problems.length;
    const decide = (status, comment = "") => guarded(async () => { await api("POST", `/api/models/${m.id}/status`, { status, comment }); await again(m.id); });
    const actions = [can("project.write") && m.status !== "rejected" ? button(t("m_edit"), "model-edit", () => guarded(() => edit(kind, pid, m, again, versions.find((v) => v.item_key === m.item_key && v.status === "approved")))) : null,
      decides && m.status === "draft" ? button(t("approve"), "model-approve", () => decide("approved"), "primary") : null,
      can("project.write") && m.status === "draft" ? button(t("reject"), "model-reject", async () => { const why = await ask(t("e_reject_reason")); if (why) await decide("rejected", why); }, "danger") : null,
      can("project.write") && m.status === "rejected" ? button(t("reopen"), "model-reopen", () => decide("draft")) : null, decides && m.status === "approved" ? button(t("retire"), "model-retire", () => decide("retired"), "danger") : null];
    let output = null;
    if (good && isData) {
      const dialect = h("select", { testid: "script-dialect", "aria-label": t("m_database") }, d.dialects.map((x) => h("option", { value: x.id }, x.executed ? x.name : `${x.name} (${t("m_not_run")})`)));
      const older = versions.filter((v) => v.item_key === m.item_key && v.version < m.version && v.status !== "rejected"), from = h("select", { testid: "script-from", "aria-label": t("m_from_version") }, h("option", { value: "" }, t("m_new_db")), older.map((v) => h("option", { value: v.id }, `${t("m_from_version")} ${v.version}`)));
      output = h("div", { class: "card two" }, field(t("m_database"), dialect), field(t("m_from_version"), from), button(t("m_script"), "script-download", () => guarded(() => downloadZip(`/api/models/${m.id}/script?dialect=${dialect.value}${from.value ? `&before=${from.value}` : ""}`, `${m.item_key}_v${m.version}_${dialect.value}.zip`))));
    } else if (good && m.status === "approved") {
      const language = h("select", { testid: "flow-language" }, [["java", "Java"], ["javascript", "JavaScript"], ["python", "Python"]].map(([v, n]) => h("option", { value: v }, n)));
      output = h("div", { class: "card two" }, field(label("language"), language), button(t("m_code"), "flow-code", () => guarded(() => downloadZip(`/api/models/${m.id}/code?language=${language.value}`, `workflow_${m.item_key}_${language.value}.zip`))));
    }
    const pick = h("select", { testid: "model-version", onchange: (e) => guarded(() => again(Number(e.target.value))) }, versions.map((v) => h("option", { value: v.id, selected: v.id === m.id }, `${isData ? "" : `${v.item_key} · `}${v.name} · ${label("version")} ${v.version} · ${label(v.status)}`)));
    body.replaceChildren(h("div", { class: "card" }, field(t("m_versions"), pick), h("div", { class: "row" }, pill(m.status), m.decided_by ? h("span", { class: "muted small" }, `${m.decided_by} · ${fmt(m.decided_at)}${m.decision_comment ? ` · ${m.decision_comment}` : ""}`) : null, actions, create)),
      ...[output, ...documents(kind, m.body, d), good && !isData ? trial(m, d) : null].filter(Boolean));
  });
  window.AAI.models = { modelDrawing, flowDrawing, flowRows, section, plainTable };
  PAGES.datamodel = page("data_model");
  PAGES.flows = page("workflow");
})();
