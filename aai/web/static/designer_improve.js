/* What would make one form better: AAI looks at it, shows every proposal with the value before and after, and the real user interface
   before and after side by side. Only what a person accepts goes into the draft, as one step that Undo takes back. */
(() => {
  "use strict";
  const { S, h, api, t, num, toast, guarded, confirmed, label } = window.AAI;
  const { field, button } = window.AAI.engineering;
  const D = window.AAI.designer;
  const { entName, fieldName } = D.form;

  Object.assign(window.I18N.en, {
    i_improve: "Improve with AI", i_note: "AAI checks this form and proposes changes. Nothing changes until you accept it, and Undo takes it back.", i_model: "Also ask the local model for better names and explanations", i_again: "Check again", i_working: "AAI is looking at the form.", i_asking: "The local model is reading the form. This can take a minute.",
    i_checks: "What AAI looked at", i_good: "Good", i_could: "Could be better", i_look: "Changes of the appearance", i_look_note: "They change only what people see.", i_data: "Changes of what may be chosen or stored", i_data_note: "They change how the application works. AAI never takes them by itself: choose each one yourself.",
    i_nothing: "AAI has nothing to improve here.", i_by_check: "From a fixed check", i_by_model: "From the local model", i_none: "No local model is set up, so these are the fixed checks only.", i_failed: "The local model did not help this time: {n}", i_empty: "not set",
    i_all: "Choose all of the appearance", i_clear: "Choose none", i_accept: "Accept the chosen ones ({n})", i_reject: "Reject", i_accepted: "{n} changes are in the draft. Save it when you are content.", i_refused: "Not taken", i_ask: "These changes concern how the application works:", i_yes: "Yes, take them",
    i_before: "Before", i_after: "After, with the chosen changes", i_wrong: "First correct the mistakes that the check above names.",
  });
  Object.assign(window.I18N.ar, {
    i_improve: "تحسين بالذكاء الاصطناعي", i_note: "يفحص AAI هذا النموذج ويقترح تغييرات. لا يتغير شيء حتى تقبله، ويمكن التراجع عنه.", i_model: "اسأل النموذج المحلي أيضاً عن أسماء وشروح أفضل", i_again: "فحص من جديد", i_working: "يفحص AAI النموذج.", i_asking: "يقرأ النموذج المحلي هذه الشاشة، وقد يستغرق ذلك دقيقة.",
    i_checks: "ما فحصه AAI", i_good: "جيد", i_could: "يمكن تحسينه", i_look: "تغييرات في المظهر", i_look_note: "تغيّر ما يراه الناس فقط.", i_data: "تغييرات فيما يمكن اختياره أو تخزينه", i_data_note: "تغيّر طريقة عمل التطبيق. لا يأخذها AAI من تلقاء نفسه: اختر كل واحد منها بنفسك.",
    i_nothing: "لا يوجد ما يحسّنه AAI هنا.", i_by_check: "من فحص ثابت", i_by_model: "من النموذج المحلي", i_none: "لا يوجد نموذج محلي مُعد، لذا هذه نتائج الفحوص الثابتة فقط.", i_failed: "لم يساعد النموذج المحلي هذه المرة: {n}", i_empty: "غير محدد",
    i_all: "اختيار كل تغييرات المظهر", i_clear: "إلغاء الاختيار", i_accept: "قبول المختار ({n})", i_reject: "رفض", i_accepted: "أُضيف {n} من التغييرات إلى المسودة. احفظها عندما ترضى عنها.", i_refused: "لم يؤخذ", i_ask: "تتعلق هذه التغييرات بطريقة عمل التطبيق:", i_yes: "نعم، خذها",
    i_before: "قبل", i_after: "بعد، مع التغييرات المختارة", i_wrong: "صحّح أولاً الأخطاء التي يذكرها الفحص أعلاه.",
  });

  const fill = (key, n) => t(key).replace("{n}", () => n);
  const own = (c) => `${c.id} ${JSON.stringify(c.after)}`;

  function improve(d, n, box, tablePick, views) {
    const refused = d.refused = d.refused || new Set(), state = JSON.stringify(d.body);
    let now = d.review && d.review.table === n && d.review.state === state ? d.review : null;
    const place = h("div", { testid: "im-body" }), model = h("input", { type: "checkbox", testid: "im-model", checked: !!d.askModel, onchange: (e) => { d.askModel = e.target.checked; } });
    box.append(views, h("div", { class: "card" }, h("div", { class: "fields" }, tablePick), h("p", { class: "muted" }, t("i_note")), h("label", { class: "check" }, model, h("span", {}, t("i_model"))), button(t("i_again"), "im-again", () => look(), "small")), place);
    if (now) show(); else look(false);

    async function look(ask = model.checked) {
      place.replaceChildren(h("p", { class: "muted", role: "status", testid: "im-wait" }, t(ask ? "i_asking" : "i_working")));
      try {
        const got = await api("POST", `/api/projects/${d.pid}/blueprint/review`, { body: d.body, entity: n, model: ask });
        now = d.review = { table: n, state, ...got, chosen: new Set(got.changes.filter((c) => c.kind === "look").map((c) => c.id)) };
        if (place.isConnected) show();
      } catch (e) { place.replaceChildren(h("div", { class: "notice bad", testid: "im-problem" }, e.message)); }
    }

    /* A value as people read it: sections with their fields, fields by their names. */
    function value(c, v) {
      if (v === null || v === undefined || v === "") return h("i", { class: "muted" }, t("i_empty"));
      const key = c.path[c.path.length - 1], name = (f) => fieldName(d, n, f);
      if (key === "sections") return h("ul", {}, v.map((s) => h("li", {}, h("b", {}, (S.lang === "ar" && s.title_ar) || s.title || "–"), `: ${s.fields.map(name).join(", ")}`)));
      if (key === "columns") return v.map(name).join(", ");
      if (key === "filter_by") return Object.keys(v).map(name).join(", ");
      if (key === "choices") { const to = d.body.data_model.entities[n].fields[c.path[2]].to; return [...(v.where || []).map((w) => `${fieldName(d, to, w.field)} ${w.op} ${typeof w.value === "boolean" ? label(w.value ? "yes" : "no") : w.value}`), ...(v.sort ? [fieldName(d, to, v.sort)] : [])].join(", ") || "–"; }
      return typeof v === "string" ? (["format", "widget", "layout"].includes(key) ? label(v) : v) : JSON.stringify(v);
    }

    function show() {
      const open = now.changes.filter((c) => !refused.has(own(c))), chosen = () => open.filter((c) => now.chosen.has(c.id));
      const accept = h("button", { type: "button", class: "btn primary", testid: "im-accept", onclick: () => guarded(take) }), after = h("div", {}), before = h("div", {});
      const said = () => { const k = chosen().length; accept.textContent = fill("i_accept", num(k)); accept.disabled = !k; };
      const card = (c) => {
        const on = h("input", { type: "checkbox", id: `im-${c.id}`, testid: `im-pick-${c.id}`, checked: now.chosen.has(c.id), onchange: (e) => { if (e.target.checked) now.chosen.add(c.id); else now.chosen.delete(c.id); said(); draw(); } });
        const free = typeof c.after === "string" && /^(label|help|hint)(_ar)?$/.test(c.path[3] || "");
        return h("li", { class: "im-change", testid: `im-change-${c.id}` }, h("div", { class: "row" }, on, h("label", { for: `im-${c.id}` }, h("b", {}, S.lang === "ar" ? c.title_ar : c.title)), h("span", { class: "pill" }, t(c.source === "model" ? "i_by_model" : "i_by_check")), h("button", { type: "button", class: "btn small", testid: `im-reject-${c.id}`, onclick: () => { refused.add(own(c)); show(); } }, t("i_reject"))),
          h("div", { class: "im-values" }, h("div", {}, h("span", { class: "muted small" }, t("i_before")), h("div", { dir: "auto" }, value(c, c.before))),
            h("div", {}, h("span", { class: "muted small" }, t("b_after")), free ? h("input", { value: c.after, maxlength: 400, dir: "auto", "aria-label": S.lang === "ar" ? c.title_ar : c.title, testid: `im-text-${c.id}`, onchange: (e) => { const v = e.target.value.trim(); if (v) { c.after = v; draw(); } else e.target.value = c.after; } }) : h("div", { dir: "auto" }, value(c, c.after)))));
      };
      const group = (kind) => { const some = open.filter((c) => c.kind === kind); return some.length ? h("section", { class: "card", testid: `im-${kind}` }, h("h4", {}, t(`i_${kind}`)), h("p", { class: "muted small" }, t(`i_${kind}_note`)), h("ul", { class: "im-list" }, some.map(card))) : null; };
      const note = now.model.state === "none" ? t("i_none") : now.model.state === "failed" ? fill("i_failed", now.model.note) : "";
      const all = (list) => () => { now.chosen = new Set(list.map((c) => c.id)); show(); };
      place.replaceChildren(...[
        note ? h("p", { class: "notice", testid: "im-model-note" }, note) : null,
        h("details", { class: "card", open: !open.length }, h("summary", { testid: "im-checks" }, `${t("i_checks")}: ${num(now.checks.filter((c) => c.good).length)} / ${num(now.checks.length)}`), h("ul", { class: "im-checks" }, now.checks.map((c) => h("li", {}, h("span", { class: `pill ${c.good ? "ok" : "s-needs_attention"}` }, t(c.good ? "i_good" : "i_could")), " ", S.lang === "ar" ? c.title_ar : c.title)))),
        open.length ? h("div", { class: "row im-do" }, accept, button(t("i_all"), "im-all", all(open.filter((c) => c.kind === "look")), "small"), button(t("i_clear"), "im-none", all([]), "small")) : h("p", { class: "notice ok", testid: "im-nothing" }, t("i_nothing")),
        group("look"), group("data"),
        open.length ? h("div", { class: "im-both" }, h("section", {}, h("h4", {}, t("i_before")), before), h("section", {}, h("h4", {}, t("i_after")), after)) : null].filter(Boolean));
      said();
      if (open.length) { before.replaceChildren(D.frame(d, d.body, { path: `/e/${n}/new`, role: d.sel.role || "", testid: "im-frame-before" }).place); draw(); }

      function draw() {
        const turn = now.turn = (now.turn || 0) + 1;
        setTimeout(async () => {
          if (turn !== now.turn || !after.isConnected) return;
          try { const got = await api("POST", `/api/projects/${d.pid}/blueprint/accept`, { body: d.body, changes: chosen() }); if (turn === now.turn && after.isConnected) after.replaceChildren(D.frame(d, got.body, { path: `/e/${n}/new`, role: d.sel.role || "", testid: "im-frame-after" }).place); }
          catch (e) { after.replaceChildren(h("p", { class: "notice bad" }, e.message)); }
        }, 350);
      }

      async function take() {
        const list = chosen(), deep = list.filter((c) => c.kind === "data");
        if (deep.length && !(await confirmed(`${t("i_ask")}\n${deep.map((c) => (S.lang === "ar" ? c.title_ar : c.title)).join("\n")}`, t("i_yes")))) return;
        const got = await api("POST", `/api/projects/${d.pid}/blueprint/accept`, { body: d.body, changes: list });
        if (JSON.stringify(d.body) !== state) return; // the draft was changed meanwhile, and that change must not be lost
        if (got.refused.length) toast(`${t("i_refused")}: ${got.refused.map((x) => x.reason).join(" ")}`, true);
        const done = list.length - got.refused.length;
        if (done) { d.change(() => { d.body = got.body; }); toast(fill("i_accepted", num(done))); }
      }
    }
  }
  D.improve = improve;
})();
