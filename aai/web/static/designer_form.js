/* The form designer: a library of components, the form and the list of one table, the properties of what is chosen, and a live preview
   that runs the real user interface of the application with sample data. Every component keeps its name (table.field) for its whole
   life; that name is also its column in the database. */
(() => {
  "use strict";
  const { S, h, api, t, label, num, toast, guarded, dialog, confirmed, empty } = window.AAI;
  const { field, list, button } = window.AAI.engineering;
  const { section } = window.AAI.models;
  const D = window.AAI.designer, { line, pick, tick, act, put, part, said, words } = D;
  const { NUMBERS, ent, entFacts, facts, entName, fieldName, tidy, item, drop, move, mover, tile, edit, fieldPanel, tablePick, chosenTable, conditions, withInherited } = D.form;

  Object.assign(window.I18N.en, {
    f_library: "Components", f_library_note: "Drag one onto the form, or click it to add it at the end.", f_basic: "Text and numbers", f_choice: "Choices", f_links: "From other tables", f_parts: "Parts of the page", f_preview: "Try it", f_layout: "Arrangement", f_page: "One page", f_tabs: "Tabs", f_steps: "Step by step",
    f_width: "Width", f_width_1: "One column", f_width_2: "Two columns", f_width_3: "Full width", f_grip: "Drag to change the width, or press Shift with an arrow key", f_copy: "Copy", f_paste: "Paste", f_double: "Duplicate", f_group: "Put into a new section", f_off: "Take off the form", f_chosen: "{n} chosen", f_many: "Hold Ctrl and click to choose several.",
    f_note: "Text above the fields (English)", f_note_ar: "Text above the fields (Arabic)", f_fold: "Starts closed", f_copied: "Copied: {n}. Paste it here or into another table.", f_no_table: "The table that {n} chooses from is not in this application.", f_structure: "Structure and connections", f_column: "Column", f_filled: "Filled from", f_shown_when: "Shown when", f_hint_struct: "Problem",
    f_new: "New component", f_values: "Values to choose from (comma)", f_name: "Name in the database", f_added_lines: "The table {n} was added. Its lines appear below each record.", f_added_files: "Files can now be attached to each record.", f_need_table: "First add another table to choose from.", f_nothing_here: "Nothing is on this form yet.",
    f_device: "Size", f_desktop: "Computer", f_tablet: "Tablet", f_phone: "Telephone", f_language: "Language", f_theme: "Appearance", f_light: "Light", f_dark: "Dark", f_premium: "Premium", f_back: "Back", f_again: "Start again", f_new_record: "Form", f_open_list: "List", f_open_home: "First page", f_frame: "Live preview of the application",
    f_try_note: "This is the user interface that AAI generates, with sample data that is kept only here. Business rules, chains of approvals and files work in the finished application.", f_try_wrong: "The preview needs a blueprint without mistakes:", f_loading: "The preview is being prepared…",
    c_text: "Text", c_area: "Long text", c_email: "E-mail", c_phone: "Telephone", c_url: "Web address", c_integer: "Whole number", c_decimal: "Decimal number", c_money: "Amount of money", c_percent: "Percent", c_date: "Date", c_datetime: "Date and time", c_time: "Time",
    c_dropdown: "List that opens", c_radio: "One choice, all visible", c_buttons: "Buttons side by side", c_switch: "Switch", c_checkbox: "Tick box", c_lookup: "Choice from a table", c_lines: "Table with lines", c_files: "Files", c_section: "Section", c_fold: "Section that opens",
  });
  Object.assign(window.I18N.ar, {
    f_library: "العناصر", f_library_note: "اسحب عنصراً إلى النموذج، أو انقر عليه لإضافته في النهاية.", f_basic: "نصوص وأرقام", f_choice: "اختيارات", f_links: "من جداول أخرى", f_parts: "أجزاء الصفحة", f_preview: "تجربة", f_layout: "الترتيب", f_page: "صفحة واحدة", f_tabs: "علامات تبويب", f_steps: "خطوة بخطوة",
    f_width: "العرض", f_width_1: "عمود واحد", f_width_2: "عمودان", f_width_3: "العرض الكامل", f_grip: "اسحب لتغيير العرض، أو اضغط Shift مع سهم", f_copy: "نسخ", f_paste: "لصق", f_double: "تكرار", f_group: "وضع في قسم جديد", f_off: "إزالة من النموذج", f_chosen: "تم اختيار {n}", f_many: "اضغط Ctrl مع النقر لاختيار عدة حقول.",
    f_note: "نص فوق الحقول (بالإنجليزية)", f_note_ar: "نص فوق الحقول (بالعربية)", f_fold: "يبدأ مغلقاً", f_copied: "تم نسخ {n}. الصقه هنا أو في جدول آخر.", f_no_table: "الجدول الذي يختار منه {n} غير موجود في هذا التطبيق.", f_structure: "البنية والارتباطات", f_column: "العمود", f_filled: "مصدر القيمة", f_shown_when: "يظهر عندما", f_hint_struct: "مشكلة",
    f_new: "عنصر جديد", f_values: "القيم المتاحة (بفاصلة)", f_name: "الاسم في قاعدة البيانات", f_added_lines: "أُضيف الجدول {n}، وتظهر أسطره أسفل كل سجل.", f_added_files: "يمكن الآن إرفاق ملفات بكل سجل.", f_need_table: "أضف أولاً جدولاً آخر للاختيار منه.", f_nothing_here: "لا يوجد شيء في هذا النموذج بعد.",
    f_device: "الحجم", f_desktop: "حاسوب", f_tablet: "جهاز لوحي", f_phone: "هاتف", f_language: "اللغة", f_theme: "المظهر", f_light: "فاتح", f_dark: "داكن", f_premium: "مميز", f_back: "رجوع", f_again: "البدء من جديد", f_new_record: "النموذج", f_open_list: "القائمة", f_open_home: "الصفحة الأولى", f_frame: "معاينة حية للتطبيق",
    f_try_note: "هذه واجهة المستخدم التي يولّدها AAI، مع بيانات توضيحية محفوظة هنا فقط. تعمل قواعد العمل وسلاسل الموافقات والملفات في التطبيق المكتمل.", f_try_wrong: "تحتاج المعاينة إلى مخطط دون أخطاء:", f_loading: "يجري تجهيز المعاينة…",
    c_text: "نص", c_area: "نص طويل", c_email: "بريد إلكتروني", c_phone: "هاتف", c_url: "عنوان ويب", c_integer: "رقم صحيح", c_decimal: "رقم عشري", c_money: "مبلغ مالي", c_percent: "نسبة مئوية", c_date: "تاريخ", c_datetime: "تاريخ ووقت", c_time: "وقت",
    c_dropdown: "قائمة منسدلة", c_radio: "اختيار واحد مع عرض الكل", c_buttons: "أزرار متجاورة", c_switch: "مفتاح تشغيل", c_checkbox: "مربع اختيار", c_lookup: "اختيار من جدول", c_lines: "جدول بأسطر", c_files: "ملفات", c_section: "قسم", c_fold: "قسم يُفتح",
  });

  const fill = (key, n) => t(key).replace("{n}", () => n);
  const text = (length) => ({ type: "text", length }), amount = { type: "decimal", precision: 14, scale: 2 };
  /* What the library offers: the column and how the form shows it. Parts of the page have no column. */
  const LIBRARY = {
    f_basic: { text: [text(100)], area: [text(1000), { format: "multiline" }], email: [text(120), { format: "email" }], phone: [text(30), { format: "phone" }], url: [text(250), { format: "url" }], integer: [{ type: "integer" }], decimal: [amount], money: [amount, { format: "currency" }], percent: [{ type: "decimal", precision: 6, scale: 2, min: 0, max: 100 }, { format: "percent" }],
      date: [{ type: "date" }], datetime: [{ type: "datetime" }], time: [text(5), { widget: "time" }] },
    f_choice: { dropdown: [text(40)], radio: [text(40), { widget: "radio" }], buttons: [text(40), { widget: "buttons" }], switch: [{ type: "boolean" }, { widget: "switch" }], checkbox: [{ type: "boolean" }, { widget: "checkbox" }] },
    f_links: { lookup: [{ type: "reference" }], lines: null, files: null },
    f_parts: { section: null, fold: null },
  };
  const KINDS = Object.assign({}, ...Object.values(LIBRARY));
  const free = (taken, wish) => { const base = wish.slice(0, 27); let n = base, i = 2; while (taken.includes(n)) n = `${base}_${i++}`; return n; };
  const slug = (v) => { const x = v.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "_").replace(/^[^a-z]+|_+$/g, "").slice(0, 30); return x; };
  let clipboard = null; // copied components; they stay while the page is open, also for another table

  /* Asks for the words of a new component. The name of its column follows the English word until somebody writes another one. */
  function compose(d, n, kind) {
    return new Promise((done) => {
      let answer = null, own = false;
      const tables = Object.keys(d.body.data_model.entities), others = tables.filter((e) => e !== n), taken = kind === "lines" ? tables : Object.keys(ent(d, n).fields), choice = ["dropdown", "radio", "buttons"].includes(kind);
      if (kind === "lookup" && !others.length) { toast(t("f_need_table"), true); done(null); return; }
      const en = h("input", { required: true, dir: "ltr", maxlength: 80, testid: "ds-new-label", oninput: () => { if (!own) name.value = slug(en.value); } }), ar = h("input", { dir: "rtl", lang: "ar", maxlength: 80, testid: "ds-new-label-ar" });
      const name = h("input", { class: "ltr", required: true, pattern: "[a-z][a-z0-9_]{0,29}", autocomplete: "off", testid: "ds-new-name", oninput: () => { own = true; } });
      const values = choice ? h("input", { required: true, dir: "ltr", placeholder: "new, open, closed", testid: "ds-new-values" }) : null, to = kind === "lookup" ? h("select", { testid: "ds-new-to" }, others.map((e) => h("option", { value: e }, entName(d, e)))) : null, must = h("input", { type: "checkbox", testid: "ds-new-required" });
      const el = dialog(`${t("f_new")}: ${t(`c_${kind}`)}`, h("form", { onsubmit: (e) => { e.preventDefault(); const v = name.value.trim(); if (taken.includes(v)) { toast(t("ds_taken").replace("{n}", v), true); return; } answer = { name: v, label: en.value.trim(), label_ar: ar.value.trim(), values: values ? list(values.value) : null, to: to ? to.value : null, required: must.checked }; el.close(); } },
        field(t("d_label"), en), field(t("d_label_ar"), ar), values ? field(t("f_values"), values) : null, to ? field(t("d_links"), to) : null, field(t("f_name"), name), kind === "lines" ? null : h("label", { class: "check" }, must, h("span", {}, t("d_required"))),
        h("div", { class: "row end" }, h("button", { class: "btn", type: "button", onclick: () => el.close() }, t("keep")), h("button", { class: "btn primary", type: "submit", testid: "ds-new-ok" }, t("d_add_field")))), "ds-new-dialog");
      el.addEventListener("close", () => done(answer)); en.focus();
    });
  }

  // ---------------- the page ----------------
  function screens(d, box) {
    const n = chosenTable(d);
    if (!n) { box.append(h("div", { class: "card" }, empty())); return; }
    const view = d.sel.view || "form";
    const views = h("div", { class: "row" }, ["form", "list", "preview", ...(d.readonly || !D.improve ? [] : ["improve"])].map((v) => h("button", { type: "button", class: `btn small${v === view ? " primary" : ""}`, "aria-pressed": String(v === view), testid: `ds-view-${v}`, onclick: () => { d.sel = { entity: n, role: d.sel.role, view: v, show: d.sel.show }; d.draw(); } }, t({ form: "d_form", list: "d_list", preview: "f_preview", improve: "i_improve" }[v]))));
    const as = field(t("d_view_as"), h("select", { testid: "ds-as", onchange: (e) => { d.sel.role = e.target.value; d.draw(); } }, h("option", { value: "" }, t("d_everyone")), d.body.roles.map((r) => h("option", { value: r.key, selected: r.key === d.sel.role }, said(r, r.key)))));
    if (view === "preview") { tryOut(d, n, box, [tablePick(d), as], views); return; }
    if (view === "improve") { D.improve(d, n, box, tablePick(d), views); return; }

    const all = Object.keys(ent(d, n).fields), screen = () => (d.body.screens || {})[n] || {};
    const sections = () => (screen().sections || []).length ? screen().sections : [{ title: "", fields: all, columns: 2, whole: true }];
    const own = () => { const s = part(d, "screens", n); if (!(s.sections || []).length) s.sections = [{ title: entFacts(d, n).label || words(n), ...(entFacts(d, n).label_ar ? { title_ar: entFacts(d, n).label_ar } : {}), fields: Object.keys(ent(d, n).fields), columns: 2 }]; return s.sections; };
    const columns = () => screen().columns && screen().columns.length ? screen().columns : all.filter((f) => facts(d, n, f).format !== "multiline").slice(0, 7);
    const rights = d.sel.role ? withInherited(d, d.sel.role) : null, open = (names) => !rights || !names || !names.length || names.some((r) => rights.has(r));
    const zones = sections().map((s, i) => ({ group: "place", at: i, get: () => sections()[i].fields, set: (a) => { own()[i].fields = a; } }));
    const placed = () => new Set(sections().flatMap((s) => s.fields));
    const palette = view === "form" ? { group: "place", get: () => all.filter((f) => !placed().has(f)), set: () => {} } : { group: "place", get: () => all.filter((f) => !columns().includes(f)), set: () => {} };
    const listZone = { group: "place", get: () => [...columns()], set: (a) => put(part(d, "screens", n), "columns", a) };
    const chosen = () => [...new Set([...(d.sel.many || []), ...(d.sel.field ? [d.sel.field] : [])])].filter((f) => ent(d, n).fields[f]);
    const choose = (f, e) => { const more = e && (e.ctrlKey || e.metaKey || e.shiftKey), now = chosen();
      if (!more) d.sel.many = []; else if (now.includes(f)) { d.sel.many = now.filter((x) => x !== f); d.sel.field = d.sel.many.at(-1) || null; d.sel.section = null; d.draw(); return; } else d.sel.many = now;
      d.sel.field = f; d.sel.section = null; d.draw(); };

    // ---- the library ----
    async function add(kind, zone, at) {
      if (kind === "section" || kind === "fold") {
        const i = zone && zone.at !== undefined ? zone.at + 1 : sections().length; d.sel.section = i; d.sel.field = null;
        d.change(() => own().splice(i, 0, { title: t("d_section"), fields: [], columns: 2, ...(kind === "fold" ? { fold: true } : {}) })); return;
      }
      if (kind === "files") { d.change(() => { part(d, "entities", n).attachments = true; }); toast(t("f_added_files")); return; }
      const got = await compose(d, n, kind);
      if (!got) return;
      const words_ = { label: got.label, ...(got.label_ar ? { label_ar: got.label_ar } : {}) };
      if (kind === "lines") {
        d.change(() => {
          const e = d.body.data_model.entities;
          e[got.name] = { fields: { [n]: { type: "reference", to: n, required: true, on_delete: "cascade" }, item: { ...text(160), required: true } }, access: structuredClone(e[n].access || {}) };
          part(d, "entities")[got.name] = { ...words_, title: ["item"] }; Object.assign(part(d, "fields", got.name), { [n]: { label: entFacts(d, n).label || words(n), ...(entFacts(d, n).label_ar ? { label_ar: entFacts(d, n).label_ar } : {}) }, item: { label: "Item", label_ar: "البند" } });
          part(d, "screens")[got.name] = { hidden: true }; const m = (d.body.modules || []).find((x) => x.entities.includes(n)); if (m) m.entities.push(got.name);
        });
        toast(fill("f_added_lines", got.label)); return;
      }
      const [spec, shown = {}] = KINDS[kind];
      d.sel.field = got.name; d.sel.many = []; d.sel.section = null;
      d.change(() => {
        if (view === "form") own(); // the arrangement so far is written down before the field exists, so that it appears once
        ent(d, n).fields[got.name] = { ...spec, ...(got.values ? { length: Math.max(20, ...got.values.map((v) => v.length)), values: got.values } : {}), ...(got.to ? { to: got.to } : {}), ...(got.required ? { required: true } : {}) };
        part(d, "fields", n)[got.name] = { ...words_, ...shown };
        if (view === "list") { const c = columns().filter((f) => f !== got.name); c.splice(at ?? c.length, 0, got.name); listZone.set(c); if ((screen().sections || []).length) own().at(-1).fields.push(got.name); return; }
        const s = own()[zone && zone.at !== undefined ? zone.at : d.sel.at && own()[d.sel.at] ? d.sel.at : own().length - 1]; s.fields.splice(at ?? s.fields.length, 0, got.name);
      });
    }
    const library = Object.entries(LIBRARY).map(([group, kinds]) => { const names = Object.keys(kinds), zone = { group: "place", get: () => names, set: () => {}, make: (i, to, at) => guarded(() => add(names[i], to, at)) };
      return h("details", { class: "ds-library", open: true }, h("summary", {}, t(group)), h("div", { class: "ds-kinds" }, names.map((k, i) => item(d, zone, i, h("button", { type: "button", class: "ds-kind", testid: `ds-lib-${k}`, onclick: () => guarded(() => add(k)) }, t(`c_${k}`)))))); });

    // ---- what the toolbar does with the chosen fields ----
    const copyOf = (names) => names.map((f) => ({ name: f, spec: structuredClone(ent(d, n).fields[f]), facts: structuredClone(facts(d, n, f)) }));
    function paste(items, after) {
      const lost = items.find((x) => x.spec.type === "reference" && !ent(d, x.spec.to)), kept = items.filter((x) => x !== lost && !(x.spec.type === "reference" && !ent(d, x.spec.to)));
      if (lost) toast(fill("f_no_table", lost.name), true);
      if (!kept.length) return;
      d.change(() => {
        const sect = own(), names = Object.fromEntries(kept.map((x) => [x.name, ""])), here = ent(d, n).fields;
        for (const x of kept) { names[x.name] = free(Object.keys(here), x.name); here[names[x.name]] = null; }
        // Conditions, lists and sums follow copies that were pasted together; whatever they name must be in this table.
        const to = (f) => names[f] || f, have = (f) => Boolean(names[f] || here[f]);
        for (const x of kept) {
          const spec = structuredClone(x.spec), y = structuredClone(x.facts); delete spec.was;
          if (y.show_if) put(y, "show_if", y.show_if.filter((c) => have(c.field)).map((c) => ({ ...c, field: to(c.field) })));
          if (y.filter_by) { y.filter_by = Object.fromEntries(Object.entries(y.filter_by).filter(([p]) => have(p)).map(([p, l]) => [to(p), l])); if (!Object.keys(y.filter_by).length) delete y.filter_by; }
          if (y.compute) { if (y.compute.fields.every(have)) y.compute.fields = y.compute.fields.map(to); else delete y.compute; }
          delete y.rollup; for (const k of ["read_roles", "write_roles"]) if (y[k]) y[k] = y[k].filter((r) => r === "*" || d.body.roles.some((z) => z.key === r));
          here[names[x.name]] = spec; part(d, "fields", n)[names[x.name]] = y;
        }
        const s = sect.find((z) => z.fields.includes(after)) || sect[d.sel.at] || sect.at(-1), at = s.fields.indexOf(after); s.fields.splice(at < 0 ? s.fields.length : at + 1, 0, ...Object.values(names));
        d.sel.many = Object.values(names); d.sel.field = d.sel.many.at(-1); d.sel.section = null;
      });
    }
    const jobs = {
      copy: () => { clipboard = copyOf(chosen()); toast(fill("f_copied", clipboard.map((x) => x.name).join(", "))); d.draw(); },
      paste: () => { if (clipboard) paste(clipboard, d.sel.field); },
      double: () => { const names = chosen(); if (names.length) paste(copyOf(names), names.at(-1)); },
      group: () => { const names = chosen(); d.change(() => { const all_ = own(), i = all_.findIndex((s) => s.fields.includes(names[0])); all_.forEach((s) => { s.fields = s.fields.filter((f) => !names.includes(f)); }); all_.splice(i + 1, 0, { title: t("d_section"), fields: names, columns: 2 }); d.sel.section = i + 1; d.sel.field = null; d.sel.many = []; }); },
      off: () => { const names = chosen(); d.change(() => { own().forEach((s) => { s.fields = s.fields.filter((f) => !names.includes(f)); }); }); },
      remove: async () => { const names = chosen(); if (!names.length || !(await confirmed(`${t("d_remove")}: ${names.map((f) => fieldName(d, n, f)).join(", ")}?`, t("d_remove")))) return; d.sel.field = null; d.sel.many = []; for (const f of names) await edit(d, "field", f, null, n); },
    };
    const resize = (f, width) => { const s = sections().find((x) => x.fields.includes(f)), w = Math.max(1, Math.min(width, (s && s.columns) || 2)); if (w !== (facts(d, n, f).width || 1)) d.change(() => { put(part(d, "fields", n, f), "width", w > 1 ? w : ""); tidy(d, n, f); }); };
    const grip = (f) => (d.readonly ? null : h("span", { class: "ds-grip", title: t("f_grip"), "aria-hidden": "true", testid: `ds-grip-${f}`, onclick: (e) => e.stopPropagation(), onpointerdown: (e) => {
      e.preventDefault(); e.stopPropagation();
      const cell = e.target.closest(".ds-cell"), box_ = cell.parentElement.getBoundingClientRect(), at = cell.getBoundingClientRect(), cols = Number(cell.parentElement.dataset.columns), rtl = getComputedStyle(cell).direction === "rtl";
      cell.draggable = false; e.target.setPointerCapture(e.pointerId); cell.classList.add("sizing");
      const width = (x) => Math.max(1, Math.min(cols, Math.round((rtl ? at.right - x : x - at.left) / (box_.width / cols))));
      e.target.onpointermove = (m) => { cell.classList.remove("w1", "w2", "w3"); cell.classList.add(`w${width(m.clientX)}`); };
      e.target.onpointerup = (u) => { cell.classList.remove("sizing"); cell.draggable = true; const w = width(u.clientX); if (w === (facts(d, n, f).width || 1)) d.draw(); else resize(f, w); };
    } }));

    // ---- the form and the list ----
    const mock = (f) => { const s = ent(d, n).fields[f], x = facts(d, n, f), w = x.widget, off = x.compute || x.rollup || x.read_only || !open(x.write_roles), shown = S.lang === "ar" ? x.hint_ar || x.hint : x.hint;
      const values = s.type === "boolean" ? [label("yes"), label("no")] : (s.values || []).map((v) => ((x.values || {})[v] ? said(x.values[v], v) : words(v)));
      if (["radio", "buttons"].includes(w)) return h("span", { class: `ds-options ${w}` }, values.slice(0, 5).map((v) => h("span", {}, v)));
      if (["switch", "checkbox"].includes(w)) return h("span", { class: `ds-${w}` });
      return h("span", { class: `ds-mock ${s.type}${x.format === "multiline" ? " tall" : ""}${values.length || s.type === "reference" ? " choice" : ""}${off ? " off" : ""}` }, x.compute || x.rollup ? "—" : shown || (values.length ? values[0] : s.type === "reference" ? `${entName(d, s.to)}…` : w === "time" ? "09:30" : "")); };
    const wrongAt = (f) => (d.checked || []).filter((p) => p.includes(`fields.${n}.${f}.`) || p.includes(`fields.${n}.${f}:`) || p.includes(`${n}.${f}:`) || p.includes(`data_model.entities.${n}.fields.${f}`));
    const when = (all_) => (all_ || []).map((c) => `${fieldName(d, n, c.field)} ${label(c.op)} ${c.value === undefined ? "" : [c.value].flat().join(", ")}`.trim()).join("; ");
    const canvas = h("div", { onkeydown: (e) => {
      if (d.readonly || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
      const key = e.key.toLowerCase(), ctrl = e.ctrlKey || e.metaKey, f = d.sel.field, does = (job) => { e.preventDefault(); e.stopPropagation(); guarded(job); }, focused = (e.target.dataset.testid || "").replace(/^ds-(cell|column)-/, "");
      if (ctrl && key === "z") does(() => d.back(d.undo, d.redo)); else if (ctrl && key === "y") does(() => d.back(d.redo, d.undo));
      else if (view !== "form") return;
      else if (ctrl && key === "v" && clipboard) does(jobs.paste);
      else if (e.shiftKey && ["arrowleft", "arrowright"].includes(key) && ent(d, n).fields[focused]) does(() => resize(focused, (facts(d, n, focused).width || 1) + ((key === "arrowright") === (S.lang !== "ar") ? 1 : -1)));
      else if (!f) return;
      else if (ctrl && key === "c" && !String(getSelection())) does(jobs.copy); else if (ctrl && key === "d") does(jobs.double); else if (key === "delete") does(jobs.remove);
    } }), panel = h("aside", { class: "card ds-panel" });
    const order = { group: "section", get: () => own(), set: (a) => { part(d, "screens", n).sections = a; } };
    const layout = screen().layout || "page";
    d.paint = () => {
      const now = chosen(), notes = (f) => { const s = ent(d, n).fields[f], x = facts(d, n, f); return [...Object.keys(x.filter_by || {}).map((p) => `↳ ${fieldName(d, n, p)}`), x.show_if ? `${t("f_shown_when")}: ${when(x.show_if)}` : "", x.compute ? t("d_calc_tag") : "", x.rollup ? t("d_total_tag") : "", x.read_roles ? t("d_locked_tag") : "", s.personal ? label("personal") : ""].filter(Boolean).join(" · "); };
      const one = (zone, f, i, cols) => { const x = facts(d, n, f), wide = x.format === "multiline", bad = wrongAt(f); return item(d, zone, i, tile(`ds-cell w${Math.min(cols, x.width || 1)}${wide ? " wide" : ""}${open(x.read_roles) ? "" : " unseen"}${bad.length ? " bad" : ""}`, now.includes(f), (e) => choose(f, e), `ds-cell-${f}`,
        h("span", { class: "ds-cell-name" }, fieldName(d, n, f), ent(d, n).fields[f].required ? h("b", { class: "error" }, " *") : null), mock(f), h("span", { class: "muted small" }, notes(f)), bad.length ? h("span", { class: "error small", dir: "ltr" }, bad[0]) : null, wide || cols < 2 ? null : grip(f))); };
      const form = sections().map((s, i) => { const cols = s.columns || 2, el = h("section", { class: `ds-section${d.sel.section === i ? " on" : ""}`, testid: `ds-section-${i}`, "aria-label": said(s, entName(d, n)) },
        h("div", { class: "ds-section-head" }, h("button", { type: "button", class: "btn ghost small", "data-handle": "own", testid: `ds-section-open-${i}`, onclick: () => { d.sel.section = i; d.sel.at = i; d.sel.field = null; d.sel.many = []; if (s.whole && !d.readonly) d.change(own); else d.draw(); } }, `${layout === "steps" ? `${num(i + 1)}. ` : ""}${said(s, entName(d, n)) || t("d_section")}`), s.fold ? h("span", { class: "muted small" }, t("f_fold")) : null, s.show_if ? h("span", { class: "muted small" }, `${t("f_shown_when")}: ${when(s.show_if)}`) : null),
        s.note || s.note_ar ? h("p", { class: "muted small", dir: "auto" }, (S.lang === "ar" && s.note_ar) || s.note) : null,
        drop(d, zones[i], h("div", { class: `ds-grid c${cols}`, "data-columns": cols, testid: `ds-zone-${i}` }, s.fields.map((f, k) => one(zones[i], f, k, cols)), s.fields.length ? null : h("p", { class: "muted small ds-hint" }, t("d_empty_zone")))));
      return s.whole ? el : item(d, order, i, el); });
      const table = drop(d, listZone, h("div", { class: "ds-columns", testid: "ds-columns" }, columns().map((f, i) => item(d, listZone, i, tile(`ds-column${open(facts(d, n, f).read_roles) ? "" : " unseen"}`, d.sel.field === f, () => choose(f), `ds-column-${f}`, h("b", {}, fieldName(d, n, f)), h("span", { class: "ds-line" }), h("span", { class: "ds-line" }), h("span", { class: "ds-line" }))))));
      const tool = (key, name, on, kind = "small") => { const b = button(t(name), `ds-do-${key}`, () => guarded(jobs[key]), kind); b.disabled = !on; return b; };
      const tools = d.readonly || view !== "form" ? null : h("div", { class: "row ds-tools", role: "toolbar", "aria-label": t("actions") }, tool("double", "f_double", now.length), tool("copy", "f_copy", now.length), tool("paste", "f_paste", clipboard), tool("group", "f_group", now.length), tool("off", "f_off", now.length), tool("remove", "d_remove", now.length, "small danger"), h("span", { class: "muted small", role: "status", testid: "ds-chosen" }, now.length > 1 ? fill("f_chosen", num(now.length)) : t("f_many")));
      const from = (f) => { const s = ent(d, n).fields[f], x = facts(d, n, f); return x.compute ? `${label(x.compute.op)}: ${x.compute.fields.map((y) => fieldName(d, n, y)).join(", ")}` : x.rollup ? `${t("d_total_of")} ${entName(d, x.rollup.entity)}` : s.type === "reference" ? `${entName(d, s.to)}${Object.keys(x.filter_by || {}).map((p) => ` ← ${fieldName(d, n, p)}`).join("")}` : (s.values || []).join(", "); };
      const kept = canvas.querySelector("details.ds-structure"), structure = view === "form" ? section(t("f_structure"), kept ? kept.open : false, h("div", { class: "table-wrap" }, h("table", { testid: "ds-structure", "data-enhanced": "1" }, h("thead", {}, h("tr", {}, [t("d_section"), label("field"), t("f_column"), t("d_type"), t("f_filled"), t("f_shown_when"), t("f_hint_struct")].map((x) => h("th", {}, x)))),
        h("tbody", {}, sections().flatMap((s) => s.fields.map((f) => h("tr", {}, h("td", {}, said(s, entName(d, n))), h("td", {}, h("button", { type: "button", class: "btn ghost small", onclick: () => choose(f) }, fieldName(d, n, f))), h("td", {}, h("code", { dir: "ltr" }, `${n}.${f}`)), h("td", {}, label(ent(d, n).fields[f].type)), h("td", { dir: "auto" }, from(f)), h("td", { dir: "auto" }, when(facts(d, n, f).show_if)), h("td", { class: "error", dir: "ltr" }, wrongAt(f).join(" "))))))))) : null;
      if (structure) structure.classList.add("ds-structure");
      canvas.replaceChildren(h("div", { class: "card ds-canvas", testid: "ds-canvas" }, tools, view === "form" ? [drop(d, order, h("div", { testid: "ds-sections" }, form)), act(d, t("d_add_section"), "ds-add-section", () => add("section"))] : table), ...(structure ? [structure] : []));
    };
    d.paint();

    // ---- the properties ----
    if (d.sel.field && ent(d, n).fields[d.sel.field]) {
      const f = d.sel.field, at = sections().findIndex((s) => s.fields.includes(f)), zone = view === "form" ? zones[at] : listZone, i = zone ? zone.get().indexOf(f) : -1, cols = at >= 0 ? sections()[at].columns || 2 : 1;
      panel.append(view === "form" ? pick(d, t("d_place"), [["", t("d_not_placed")], ...sections().map((s, k) => [String(k), said(s, entName(d, n)) || `${t("d_section")} ${k + 1}`])], at < 0 ? "" : String(at), (v) => { own().forEach((s) => { s.fields = s.fields.filter((y) => y !== f); }); if (v !== "") own()[Number(v)].fields.push(f); }, { testid: "ds-place" })
        : tick(d, t("d_list"), i >= 0, (on) => listZone.set(on ? [...columns(), f] : columns().filter((y) => y !== f)), "ds-in-list"), i >= 0 ? mover(d, zone, i) : "",
      view === "form" && cols > 1 && facts(d, n, f).format !== "multiline" ? pick(d, t("f_width"), Array.from({ length: cols }, (_, k) => [String(k + 1), t(k && k + 1 === cols ? "f_width_3" : `f_width_${k + 1}`)]), String(Math.min(cols, facts(d, n, f).width || 1)), (v) => { put(part(d, "fields", n, f), "width", v === "1" ? "" : Number(v)); tidy(d, n, f); }, { testid: "ds-width" }) : "", fieldPanel(d, n, f));
    } else if (view === "form" && d.sel.section !== null && d.sel.section !== undefined && sections()[d.sel.section] && !sections()[d.sel.section].whole) {
      const i = d.sel.section, s = sections()[i];
      panel.append(h("div", { class: "ds-props", testid: "ds-section-panel" }, h("h4", {}, t("d_section")), line(d, t("d_label"), s.title, (v) => { own()[i].title = v; }, { testid: "ds-section-title", dir: "ltr" }), line(d, t("d_label_ar"), s.title_ar, (v) => put(own()[i], "title_ar", v), { dir: "rtl", lang: "ar" }),
        pick(d, t("d_columns"), ["1", "2", "3"].map((v) => [v, num(v)]), String(s.columns || 2), (v) => { own()[i].columns = Number(v); }, { testid: "ds-section-columns" }), line(d, t("f_note"), s.note, (v) => put(own()[i], "note", v), { testid: "ds-section-note", dir: "ltr", maxlength: 400 }), line(d, t("f_note_ar"), s.note_ar, (v) => put(own()[i], "note_ar", v), { dir: "rtl", lang: "ar", maxlength: 400 }),
        layout === "page" ? tick(d, t("f_fold"), s.fold, (v) => put(own()[i], "fold", v), "ds-section-fold") : null, conditions(d, n, s.show_if || [], (a) => put(own()[i], "show_if", a), { title: t("d_show_if"), state: false, testid: "ds-section-show-if" }), mover(d, order, i),
        act(d, t("d_remove"), "ds-section-remove", () => { d.sel.section = null; d.change(() => { own().splice(i, 1); }); }, "small danger")));
    } else {
      panel.append(h("p", { class: "muted" }, t("d_nothing")), view === "form" ? pick(d, t("f_layout"), ["page", "tabs", "steps"].map((v) => [v, t(`f_${v}`)]), layout, (v) => put(part(d, "screens", n), "layout", v === "page" ? "" : v), { testid: "ds-layout" }) : "",
        pick(d, t("d_sort"), [["", "–"], ...all.map((f) => [f, fieldName(d, n, f)])], screen().sort, (v) => put(part(d, "screens", n), "sort", v), { testid: "ds-sort" }), tick(d, t("d_descending"), screen().descending, (v) => put(part(d, "screens", n), "descending", v)), tick(d, t("d_hidden"), screen().hidden, (v) => put(part(d, "screens", n), "hidden", v)));
    }
    const rest = palette.get(), side = drop(d, palette, h("div", { class: "ds-rows", testid: "ds-palette" }, rest.map((f, i) => item(d, palette, i, tile("ds-row", d.sel.field === f, () => choose(f), `ds-rest-${f}`, h("b", {}, fieldName(d, n, f)), h("span", { class: "muted small" }, label(ent(d, n).fields[f].type))))), rest.length ? null : h("p", { class: "muted small ds-hint" }, "—")));
    box.append(views, h("div", { class: "ds" }, h("aside", { class: "card ds-side" }, tablePick(d), as, h("h4", {}, t(view === "form" ? "d_not_placed" : "d_not_shown")), side, d.readonly ? null : [h("h4", {}, t("f_library")), h("p", { class: "muted small" }, t("f_library_note")), library], h("p", { class: "muted small" }, t("d_drag"))), canvas, panel));
  }

  // ---------------- the live preview ----------------
  /* A closed frame with the application of ``body``. It has no connection: everything it shows is handed to it here. */
  function frame(d, body, { path = "/", role = "", language = S.lang, theme = "", onPath, onChoice, testid = "ds-frame" }) {
    const el = h("iframe", { class: "ds-frame", sandbox: "allow-scripts allow-forms", title: t("f_frame"), testid }), place = h("div", { class: "ds-stage" }, h("p", { class: "muted", role: "status" }, t("f_loading")));
    api("POST", `/api/projects/${d.pid}/blueprint/draft`, { body }).then((got) => {
      if (got.problems.length) { place.replaceChildren(h("div", { class: "notice", testid: `${testid}-problems` }, h("b", {}, t("f_try_wrong")), h("ul", {}, got.problems.map((p) => h("li", { dir: "ltr" }, p))))); return; }
      const hear = (e) => {
        if (!el.isConnected) { window.removeEventListener("message", hear); return; }
        if (e.source !== el.contentWindow || !e.data) return;
        const m = e.data;
        if (m.preview === "waiting") el.contentWindow.postMessage({ preview: "draft", app: got.app, screens: got.screens, look: got.look, css: got.css, path, role, language, theme: theme || got.look.theme }, "*");
        else if (m.preview === "ready") el.dataset.ready = "1"; else if (m.preview === "failed") toast(String(m.message).slice(0, 300), true);
        else if (m.preview === "path" && onPath) onPath(String(m.path)); else if (m.preview === "choice" && onChoice) onChoice(String(m.key), String(m.value));
      };
      window.addEventListener("message", hear); el.src = "/designer-preview/index.html"; place.replaceChildren(el);
    }).catch((e) => place.replaceChildren(h("p", { class: "notice bad" }, e.message)));
    return { el, place };
  }
  function tryOut(d, n, box, side, views) {
    const show = d.sel.show = { device: "desktop", language: S.lang, theme: "", path: "", ...(d.sel.show || {}) }, start = `/e/${n}/new`;
    if (!show.path || show.table !== n) Object.assign(show, { path: start, table: n });
    const live = frame(d, d.body, { path: show.path, role: d.sel.role || "", language: show.language, theme: show.theme, onPath: (p) => { show.path = p; }, onChoice: (k, v) => { if (k === "language" || k === "theme") { show[k] = v; const s = box.querySelector(`[data-testid=ds-try-${k}]`); if (s) s.value = v; } } });
    live.place.classList.add(show.device);
    const choose = (key, name, options) => field(t(name), h("select", { testid: `ds-try-${key}`, onchange: (e) => { show[key] = e.target.value; d.draw(); } }, options.map(([v, x]) => h("option", { value: v, selected: v === show[key] }, x))));
    const open = (name, path) => button(t(name), `ds-open-${name.slice(2)}`, () => { show.path = path; d.draw(); }, "small");
    box.append(views, h("div", { class: "card ds-try" }, h("div", { class: "fields" }, side, choose("device", "f_device", ["desktop", "tablet", "phone"].map((v) => [v, t(`f_${v}`)])), choose("language", "f_language", [["en", "English"], ["ar", "العربية"]].filter(([k]) => ((d.body.localization || {}).languages || ["en"]).includes(k))), choose("theme", "f_theme", [["", "–"], ...["light", "dark", "premium"].map((v) => [v, t(`f_${v}`)])])),
      h("div", { class: "row" }, open("f_new_record", start), open("f_open_list", `/e/${n}`), open("f_open_home", "/"), button(t("f_back"), "ds-try-back", () => { if (live.el.contentWindow) live.el.contentWindow.postMessage({ preview: "back" }, "*"); }, "small"), button(t("f_again"), "ds-try-again", () => { show.path = start; d.draw(); }, "small")), h("p", { class: "muted small" }, t("f_try_note"))), live.place);
  }

  D.tabs.screens[1] = screens;
  D.frame = frame;
})();
