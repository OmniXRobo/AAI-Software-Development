/* One's own account (password, second factor), roles of the organization, and stand-ins for approvals. */
(() => {
  "use strict";
  const { S, $, h, api, t, label, fmt, guarded, dialog, confirmed, toast, can, route } = window.AAI;

  Object.assign(window.I18N.en, {
    ac_account: "My account", ac_code: "Code of your authenticator app", ac_factor: "Second factor", ac_on: "Switch on", ac_off: "Switch off the second factor",
    ac_is_on: "The second factor is on. AAI asks for the code at every sign-in.", ac_is_off: "The second factor is off. With it, a stolen password alone is not enough.",
    ac_needed: "Your role needs a second factor before you can work.", ac_step1: "Enter your password.", ac_begin: "Show the key",
    ac_step2: "Add an account in your authenticator app and choose to enter a key by hand. Name: AAI. Kind: time-based.", ac_step3: "Enter the six digits that the app shows now.",
    ac_recovery: "Recovery codes", ac_recovery_note: "Each code works once if you lose your phone. They are shown only now. Print them or keep them in a safe place.", ac_kept: "I have kept them",
    ac_off_code: "Code of the app or a recovery code", ac_reset_question: "Switch off the second factor of {u}? The person can then sign in with the password alone.",
    ac_own_roles: "Roles of your organization", ac_own_note: "The built-in roles cannot be changed. A role of your own can have every permission except the ones that only the administrator has.",
    ac_new_role: "New role", ac_role_name: "Name (small letters, digits, _)", ac_permissions: "May do", ac_stages: "May approve or confirm",
    ac_delete_role: "Delete the role {r}?", ac_stand_ins: "Stand-ins", ac_stand_note: "When you are away, another person can decide your approvals. The record names both of you. Rules, data models and workflows are decided on their own pages and are not handed over.",
    ac_new_stand_in: "Name a stand-in", ac_person: "Person", ac_from: "From", ac_until: "Until the end of", ac_all_stages: "Choose nothing to hand over all of them.", ac_end: "End it", ac_reason: "Reason",
    ac_nobody: "Nobody else may decide approvals.",
  });
  Object.assign(window.I18N.ar, {
    ac_account: "حسابي", ac_code: "رمز تطبيق المصادقة", ac_factor: "العامل الثاني", ac_on: "تشغيل", ac_off: "إيقاف العامل الثاني",
    ac_is_on: "العامل الثاني يعمل. يطلب AAI الرمز عند كل تسجيل دخول.", ac_is_off: "العامل الثاني متوقف. بوجوده لا تكفي كلمة مرور مسروقة وحدها.",
    ac_needed: "يحتاج دورك إلى عامل ثانٍ قبل أن تتمكن من العمل.", ac_step1: "أدخل كلمة المرور.", ac_begin: "إظهار المفتاح",
    ac_step2: "أضف حساباً في تطبيق المصادقة واختر إدخال المفتاح يدوياً. الاسم: AAI. النوع: حسب الوقت.", ac_step3: "أدخل الأرقام الستة التي يعرضها التطبيق الآن.",
    ac_recovery: "رموز الاسترداد", ac_recovery_note: "يعمل كل رمز مرة واحدة إذا فقدت هاتفك. تظهر الآن فقط، فاطبعها أو احفظها في مكان آمن.", ac_kept: "حفظتها",
    ac_off_code: "رمز التطبيق أو رمز استرداد", ac_reset_question: "إيقاف العامل الثاني للمستخدم {u}؟ سيتمكن بعدها من الدخول بكلمة المرور وحدها.",
    ac_own_roles: "أدوار مؤسستك", ac_own_note: "لا يمكن تغيير الأدوار المدمجة. يمكن لدورك الخاص أن يملك كل الصلاحيات عدا ما يخص المدير وحده.",
    ac_new_role: "دور جديد", ac_role_name: "الاسم (أحرف لاتينية صغيرة وأرقام و_)", ac_permissions: "يستطيع", ac_stages: "يعتمد أو يؤكد",
    ac_delete_role: "حذف الدور {r}؟", ac_stand_ins: "النواب", ac_stand_note: "عند غيابك يمكن لشخص آخر أن يقرر موافقاتك، ويذكر السجل اسميكما. أما القواعد ونماذج البيانات ومسارات العمل فتُقرَّر في صفحاتها ولا تُفوَّض.",
    ac_new_stand_in: "تعيين نائب", ac_person: "الشخص", ac_from: "من", ac_until: "حتى نهاية يوم", ac_all_stages: "لا تختر شيئاً لتفويضها كلها.", ac_end: "إنهاء", ac_reason: "السبب",
    ac_nobody: "لا يوجد شخص آخر يستطيع تقرير الموافقات.",
  });
  Object.assign(window.LABEL_EN, { second_factor: "Second factor", on_behalf_of: "In place of", principal: "Decides for", stand_in: "Stand-in", starts_at: "From", ends_at: "Until", stages: "Stages" });
  Object.assign(window.LABEL_AR, { second_factor: "العامل الثاني", on_behalf_of: "نيابةً عن", principal: "يقرر عن", stand_in: "النائب", starts_at: "من", ends_at: "حتى", stages: "المراحل" });

  const input = (text, testid, attrs = {}) => { const el = h("input", { testid, ...attrs }); return { el, row: h("label", {}, h("span", {}, text), el) }; };
  const button = (text, testid, fn, kind = "") => h("button", { class: `btn ${kind}`, type: "button", testid, onclick: () => guarded(fn) }, text);
  const picks = (title, values, chosen, testid) => h("fieldset", { class: "picks", testid }, h("legend", {}, title),
    values.map(([v, text]) => h("label", { class: "check" }, h("input", { type: "checkbox", value: v, checked: chosen.includes(v) }), h("span", {}, text))));
  const picked = (box) => [...box.querySelectorAll("input:checked")].map((x) => x.value);

  // ---- second factor: password, key, first code, recovery codes
  function setUp(box, done) {
    const pw = input(t("current_password"), "factor-password", { type: "password", autocomplete: "current-password" });
    box.replaceChildren(h("p", {}, t("ac_step1")), pw.row, button(t("ac_begin"), "factor-begin", async () => {
      const { key, uri } = await api("POST", "/api/auth/second-factor", { password: pw.el.value });
      const code = input(t("ac_code"), "factor-code", { inputmode: "numeric", autocomplete: "one-time-code", dir: "ltr", maxlength: 7 });
      box.replaceChildren(h("p", {}, t("ac_step2")), h("p", {}, h("code", { testid: "factor-key", dir: "ltr" }, key.match(/.{1,4}/g).join(" "))),
        h("details", {}, h("summary", {}, "otpauth"), h("code", { dir: "ltr" }, uri)), h("p", {}, t("ac_step3")), code.row,
        button(t("ac_on"), "factor-confirm", async () => {
          const { recovery_codes: codes } = await api("POST", "/api/auth/second-factor/confirm", { code: code.el.value });
          box.replaceChildren(h("h4", {}, t("ac_recovery")), h("p", {}, t("ac_recovery_note")), h("pre", { testid: "factor-recovery", dir: "ltr" }, codes.join("\n")), button(t("ac_kept"), "factor-done", done, "primary"));
        }, "primary"));
      code.el.focus();
    }, "primary"));
  }

  async function open() {
    const me = await api("GET", "/api/auth/me");
    const cur = input(t("current_password"), "account-current", { type: "password", autocomplete: "current-password" }), next = input(t("new_password"), "account-new", { type: "password", autocomplete: "new-password" });
    const factor = h("div", {}), again = () => { box.close(); return open(); };
    if (me.second_factor) {
      const pw = input(t("current_password"), "factor-password", { type: "password", autocomplete: "current-password" }), code = input(t("ac_off_code"), "factor-code", { dir: "ltr", autocomplete: "one-time-code" });
      factor.append(h("p", { class: "all-good" }, t("ac_is_on")), h("details", {}, h("summary", {}, t("ac_off")), pw.row, code.row,
        button(t("ac_off"), "factor-off", async () => { await api("DELETE", "/api/auth/second-factor", { password: pw.el.value, code: code.el.value }); toast(t("saved")); await again(); }, "danger")));
    } else factor.append(h("p", {}, t("ac_is_off")), button(t("ac_on"), "factor-start", () => setUp(factor, again)));
    const box = dialog(t("ac_account"), [h("p", { class: "muted" }, `${me.user.username} · ${me.user.roles.map(label).join(", ")}`), h("h4", {}, t("ac_factor")), factor,
      h("h4", {}, t("new_password_title")), cur.row, next.row, button(t("save"), "account-password", async () => {
        await api("POST", "/api/auth/password", { current_password: cur.el.value, new_password: next.el.value }); box.close(); window.AAI.session.leave(); }),
      await window.AAI.session.list()], "account-dialog");
  }

  /* The role asks for it: nothing else can be done before. */
  function required() {
    const box = h("div", {});
    $("page").replaceChildren(h("div", { class: "card", testid: "factor-required" }, h("h3", {}, t("ac_factor")), h("p", { class: "notice" }, t("ac_needed")), box));
    setUp(box, async () => location.reload());
  }

  // ---- roles of the organization
  function ownRoles(d) {
    const stages = [...new Set([...Object.keys(d.stage_approvers), ...Object.keys(d.confirmers)])].sort();
    const edit = (r) => {
      const name = input(t("ac_role_name"), "role-name", { value: r ? r.name : "", disabled: Boolean(r), dir: "ltr" });
      const may = picks(t("ac_permissions"), Object.keys(d.permissions).filter((p) => !d.reserved.includes(p)).map((p) => [p, S.lang === "ar" ? p : d.permissions[p]]), r ? r.permissions : ["dashboard.view", "project.read"], "role-permissions");
      const approve = picks(t("ac_stages"), stages.map((s) => [s, label(s)]), r ? r.stages : [], "role-stages");
      const box = dialog(r ? label(r.name) : t("ac_new_role"), [name.row, h("div", { class: "two" }, may, approve), h("div", { class: "row end" }, button(t("save"), "role-save", async () => {
        await api("PUT", `/api/roles/${encodeURIComponent(name.el.value.trim())}`, { permissions: picked(may), stages: picked(approve) }); box.close(); toast(t("saved")); route(); }, "primary"))], "role-dialog");
    };
    return h("div", { class: "card", testid: "own-roles" }, h("div", { class: "card-head" }, h("h3", {}, t("ac_own_roles")), h("span", { class: "spacer" }), button(t("ac_new_role"), "role-new", () => edit(null), "primary")),
      h("p", { class: "muted small" }, t("ac_own_note")), d.own_roles.map((r) => h("div", { class: "row", testid: `own-role-${r.name}` }, h("b", {}, label(r.name)), h("span", { class: "muted small" }, [...r.permissions, ...r.stages.map(label)].join(", ")), h("span", { class: "spacer" }),
        button(label("edit"), `role-edit-${r.name}`, () => edit(r), "small"), button(t("delete"), `role-delete-${r.name}`, async () => {
          if (!await confirmed(t("ac_delete_role").replace("{r}", () => label(r.name)), t("delete"))) return; await api("DELETE", `/api/roles/${r.name}`); route(); }, "small danger"))));
  }

  // ---- stand-ins
  async function standIns() {
    if (!can("approval.decide")) return "";
    const d = await api("GET", "/api/stand-ins");
    if (!d.stand_ins.length && !d.stages.length) return "";
    const day = (n) => { const x = new Date(); x.setDate(x.getDate() + n); return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`; };
    const add = () => {
      if (!d.people.length) throw new Error(t("ac_nobody"));
      const who = h("select", { testid: "stand-in-person" }, d.people.map((p) => h("option", { value: p }, p)));
      const from = input(t("ac_from"), "stand-in-from", { type: "date", value: day(0) }), until = input(t("ac_until"), "stand-in-until", { type: "date", value: day(7) }), why = input(t("ac_reason"), "stand-in-reason", { maxlength: 500 });
      const which = picks(label("stages"), d.stages.map((s) => [s, label(s)]), [], "stand-in-stages");
      const box = dialog(t("ac_new_stand_in"), [h("label", {}, h("span", {}, t("ac_person")), who), h("div", { class: "two" }, from.row, until.row), which, h("p", { class: "muted small" }, t("ac_all_stages")), why.row,
        h("div", { class: "row end" }, button(t("save"), "stand-in-save", async () => {
          if (!from.el.value || !until.el.value) { (from.el.value ? until : from).el.focus(); return; }
          await api("POST", "/api/stand-ins", { stand_in: who.value, starts_at: new Date(`${from.el.value}T00:00:00`).toISOString(), ends_at: new Date(`${until.el.value}T23:59:59`).toISOString(), stages: picked(which), reason: why.el.value });
          box.close(); toast(t("saved")); route(); }, "primary"))], "stand-in-dialog");
    };
    return h("details", { class: "card", testid: "stand-ins", open: d.stand_ins.length > 0 }, h("summary", {}, `${t("ac_stand_ins")} (${d.stand_ins.length})`), h("p", { class: "muted small" }, t("ac_stand_note")),
      d.stages.length ? button(t("ac_new_stand_in"), "stand-in-new", async () => add()) : null,
      d.stand_ins.length ? h("div", { class: "table-wrap" }, h("table", { testid: "stand-in-table" }, h("thead", {}, h("tr", {}, ["principal", "stand_in", "starts_at", "ends_at", "stages", "reason", ""].map((c) => h("th", {}, c ? label(c) : "")))),
        h("tbody", {}, d.stand_ins.map((x) => h("tr", {}, h("td", {}, x.principal), h("td", {}, x.stand_in), h("td", {}, fmt(x.starts_at)), h("td", {}, fmt(x.ends_at)), h("td", {}, x.stages.map(label).join(", ")), h("td", { dir: "auto" }, x.reason),
          h("td", {}, button(t("ac_end"), `stand-in-end-${x.id}`, async () => { await api("DELETE", `/api/stand-ins/${x.id}`); route(); }, "small"))))))) : null);
  }

  window.AAI.account = { open, required, ownRoles, standIns };
})();
