/* Share with Claude: a copy of one project in the owner's private GitHub repository, or as one file.
   Data: /api/projects/{id}/share. The key goes to the server once and is never sent back. */
(() => {
  "use strict";
  const { S, h, api, t, tr, fmt, num, size, toast, guarded, confirmed, empty, pill, PAGES, projectScope } = window.AAI;

  Object.assign(window.I18N.en, {
    share: "Share with Claude", sh_intro: "Claude can read the history and the application of one project, so that you do not need to send screenshots. AAI sends a copy to a private GitHub repository of yours and keeps it up to date. Nobody can reach this computer through it, and nothing that is written there comes back into AAI.",
    sh_pick: "Choose one project above. Only that project is shared.", sh_on: "Sharing is on", sh_off: "Sharing is off", sh_sending: "Sending now…", sh_repo: "Private GitHub repository (owner/name)", sh_key: "Key from GitHub", sh_key_kept: "Leave empty to keep the stored key",
    sh_every: "Send changes every", sh_minutes: "{n} minutes", sh_start: "Switch on sharing", sh_save: "Save changes", sh_stop: "Switch off sharing", sh_now: "Send now",
    sh_ask: "Send a copy of the project \"{project}\" to {repo}, now and after every change, until you switch it off?", sh_ask_stop: "Switch off sharing? AAI sends nothing more and forgets the key. The copy on GitHub stays until you delete the repository there.",
    sh_steps: "Prepare GitHub (once)", sh_step1: "Open github.com/new. Name the repository, for example aai-history, choose Private, and create it.",
    sh_step2: "Open github.com/settings/personal-access-tokens/new. Under \"Repository access\" choose \"Only select repositories\" and pick that repository. Under \"Permissions\" add \"Contents\" with \"Read and write\". Create the key and copy it.",
    sh_step3: "Write the repository and paste the key here, then switch on sharing. The key is stored with the other passwords of this computer.", sh_open: "Open",
    sh_what: "What is sent", sh_look: "Count what would be sent", sh_file: "Save as one file", sh_file_note: "Without internet: save the same content as one ZIP file. You can also open it to see exactly what is sent.",
    sh_content: "Delivery steps, tasks and what happened in them, errors, times, approvals, decisions, rules, defects, conversations with agents, documents, screens and generated code.",
    sh_never: "Never sent: other projects, users, connections, database contents, Excel, Word, PDF and CSV files, and files for keys and passwords.",
    sh_check: "Passwords and keys that AAI recognises are replaced. A password that somebody wrote in an ordinary sentence may not be recognised, so look at the file once before you switch sharing on.",
    sh_tasks: "Tasks", sh_documents: "Documents and screens", sh_code: "Other files of the application", sh_size: "Size", sh_left: "Left out", sh_last_ok: "Last successful check", sh_last_sent: "Last change sent", sh_files: "{n} files", sh_waiting: "{n} pictures follow with the next sends", sh_problem: "The last send did not work", sh_folder: "Folder",
  });
  Object.assign(window.I18N.ar, {
    share: "المشاركة مع Claude", sh_intro: "يستطيع Claude قراءة سجل مشروع واحد وتطبيقه، فلا تحتاج إلى إرسال لقطات شاشة. يرسل AAI نسخة إلى مستودع GitHub خاص بك ويبقيها محدّثة. لا يمكن لأحد الوصول إلى هذا الحاسوب من خلالها، ولا يعود أي شيء مكتوب هناك إلى AAI.",
    sh_pick: "اختر مشروعًا واحدًا في الأعلى. يُشارَك هذا المشروع فقط.", sh_on: "المشاركة مفعّلة", sh_off: "المشاركة متوقفة", sh_sending: "جارٍ الإرسال…", sh_repo: "مستودع GitHub الخاص (المالك/الاسم)", sh_key: "المفتاح من GitHub", sh_key_kept: "اتركه فارغًا للإبقاء على المفتاح المحفوظ",
    sh_every: "إرسال التغييرات كل", sh_minutes: "{n} دقيقة", sh_start: "تفعيل المشاركة", sh_save: "حفظ التغييرات", sh_stop: "إيقاف المشاركة", sh_now: "إرسال الآن",
    sh_ask: "هل تريد إرسال نسخة من المشروع «{project}» إلى {repo} الآن وبعد كل تغيير حتى توقف المشاركة؟", sh_ask_stop: "هل تريد إيقاف المشاركة؟ لن يرسل AAI شيئًا بعد ذلك وسيحذف المفتاح. تبقى النسخة على GitHub حتى تحذف المستودع هناك.",
    sh_steps: "إعداد GitHub (مرة واحدة)", sh_step1: "افتح github.com/new. اكتب اسمًا للمستودع، مثل aai-history، واختر Private ثم أنشئه.",
    sh_step2: "افتح github.com/settings/personal-access-tokens/new. ضمن \"Repository access\" اختر \"Only select repositories\" وحدد ذلك المستودع. ضمن \"Permissions\" أضف \"Contents\" مع \"Read and write\". أنشئ المفتاح وانسخه.",
    sh_step3: "اكتب اسم المستودع والصق المفتاح هنا ثم فعّل المشاركة. يُحفظ المفتاح مع كلمات المرور الأخرى على هذا الحاسوب.", sh_open: "فتح",
    sh_what: "ما الذي يُرسَل", sh_look: "حساب ما سيُرسَل", sh_file: "حفظ كملف واحد", sh_file_note: "دون إنترنت: احفظ المحتوى نفسه في ملف ZIP واحد. يمكنك أيضًا فتحه لترى ما يُرسَل بالضبط.",
    sh_content: "خطوات التسليم والمهام وما حدث فيها والأخطاء والأوقات والموافقات والقرارات والقواعد والعيوب والمحادثات مع الوكلاء والمستندات والشاشات والشيفرة المولّدة.",
    sh_never: "لا يُرسَل أبدًا: المشاريع الأخرى والمستخدمون والاتصالات ومحتويات قواعد البيانات وملفات Excel وWord وPDF وCSV وملفات المفاتيح وكلمات المرور.",
    sh_check: "تُستبدل كلمات المرور والمفاتيح التي يتعرف عليها AAI. قد لا يتعرف على كلمة مرور كُتبت داخل جملة عادية، لذلك راجع الملف مرة قبل تفعيل المشاركة.",
    sh_tasks: "المهام", sh_documents: "المستندات والشاشات", sh_code: "ملفات التطبيق الأخرى", sh_size: "الحجم", sh_left: "مستبعد", sh_last_ok: "آخر فحص ناجح", sh_last_sent: "آخر تغيير أُرسل", sh_files: "{n} ملف", sh_waiting: "تُرسَل {n} صورة في المرات التالية", sh_problem: "لم ينجح الإرسال الأخير", sh_folder: "المجلد",
  });
  Object.assign(window.TEXT_AR, {
    "holds keys or passwords": "يحتوي على مفاتيح أو كلمات مرور", "is a link": "رابط إلى ملف آخر", "can hold data of real people": "قد يحتوي على بيانات أشخاص حقيقيين", "is an image outside AAI's documents": "صورة خارج مستندات AAI",
    "is too large": "كبير جدًا", "could not be read": "تعذرت قراءته", "is empty": "فارغ", "is not text": "ليس نصًا", "the copy is full": "النسخة ممتلئة",
  });
  const field = (text, el) => h("label", {}, h("span", {}, text), el);
  const line = (name, value) => h("div", {}, h("dt", {}, name), h("dd", { dir: "auto" }, value));
  const link = (url) => h("a", { class: "btn small", href: url, target: "_blank", rel: "noopener noreferrer" }, t("sh_open"));

  async function sharePage(pid, page, projects) {
    if (!pid) { page.append(h("div", { class: "card" }, empty(t("sh_pick")))); return; }
    const url = `/api/projects/${pid}/share`, project = projects.find((p) => p.id === pid);
    const state = h("div", { class: "card", testid: "share-state" }), counted = h("div", { testid: "share-preview", role: "status" });
    const repo = h("input", { testid: "share-repo", dir: "ltr", placeholder: "my-company/aai-history", maxlength: 200, autocomplete: "off" });
    const key = h("input", { type: "password", testid: "share-key", dir: "ltr", maxlength: 300, autocomplete: "new-password" });
    const every = h("select", { testid: "share-minutes" });
    const start = h("button", { class: "btn primary", testid: "share-start", onclick: () => guarded(async () => {
      if (!repo.value.trim()) { repo.focus(); return; }
      if (!await confirmed(t("sh_ask").replace("{project}", () => project.name).replace("{repo}", () => repo.value.trim()), t("sh_start"))) return;
      const d = await api("POST", url, { repository: repo.value, key: key.value || null, minutes: Number(every.value) });
      key.value = ""; draw(d); toast(t("sh_on")); }) });
    let last = "";
    function draw(d) {
      const now = JSON.stringify([d, S.lang]);
      if (now === last) return;
      last = now;
      start.textContent = t(d.enabled ? "sh_save" : "sh_start");
      key.placeholder = d.enabled ? t("sh_key_kept") : "github_pat_…";
      state.replaceChildren(h("div", { class: "card-head" }, h("h3", {}, t(d.enabled ? "sh_on" : "sh_off")), d.enabled ? pill(d.last_error ? "failed" : d.sending || !d.last_ok_at ? "running" : "active") : ""),
        d.enabled && d.last_error ? h("div", { class: "notice bad", testid: "share-error" }, h("strong", {}, t("sh_problem")), h("p", { dir: "auto" }, tr(d.last_error))) : "",
        d.sending ? h("p", {}, t("sh_sending")) : "",
        d.repository ? h("dl", { class: "readable" }, line(t("sh_repo"), h("span", { dir: "ltr" }, d.repository)), line(t("sh_folder"), h("span", { dir: "ltr" }, d.folder)),
          d.last_ok_at ? line(t("sh_last_ok"), fmt(d.last_ok_at)) : "", d.last_sent_at ? line(t("sh_last_sent"), `${fmt(d.last_sent_at)} · ${t("sh_files").replace("{n}", num(d.last_changed))}`) : "",
          d.waiting ? line("", t("sh_waiting").replace("{n}", num(d.waiting))) : "") : "",
        d.enabled ? h("div", { class: "row" }, h("button", { class: "btn", testid: "share-send", disabled: d.sending, onclick: () => guarded(async () => draw(await api("POST", `${url}/send`))) }, t("sh_now")),
          h("button", { class: "btn danger", testid: "share-stop", onclick: () => guarded(async () => { if (await confirmed(t("sh_ask_stop"), t("sh_stop"))) draw(await api("POST", `${url}/stop`)); }) }, t("sh_stop"))) : "");
    }
    const first = await api("GET", url);
    every.append(...first.intervals.map((n) => h("option", { value: n }, t("sh_minutes").replace("{n}", num(n)))));
    every.value = String(first.minutes || 10);
    repo.value = first.repository || "";
    draw(first);
    const look = () => guarded(async () => {
      const p = await api("GET", `${url}/preview`);
      counted.replaceChildren(h("dl", { class: "readable" }, line(t("sh_tasks"), num(p.tasks)), line(t("sh_documents"), num(p.documents)), line(t("sh_code"), num(p.code)), line(t("sh_size"), size(p.bytes)),
        p.left_out.length ? line(t("sh_left"), h("ul", {}, p.left_out.map((x) => h("li", {}, `${tr(x.why)}: ${num(x.files)}`)))) : ""));
    });
    const save = () => guarded(async () => {
      const r = await fetch(`${url}/file`, { credentials: "same-origin" });
      if (!r.ok) throw new Error((await r.json()).detail || `HTTP ${r.status}`);
      const at = URL.createObjectURL(await r.blob());
      h("a", { href: at, download: `aai-project-${pid}-for-claude.zip` }).click();
      setTimeout(() => URL.revokeObjectURL(at), 10000);
    });
    page.append(h("div", { class: "card" }, h("p", {}, t("sh_intro"))), state,
      h("div", { class: "card" }, h("h3", {}, t("sh_steps")), h("ol", {}, h("li", {}, t("sh_step1"), " ", link("https://github.com/new")), h("li", {}, t("sh_step2"), " ", link("https://github.com/settings/personal-access-tokens/new")), h("li", {}, t("sh_step3"))),
        h("div", { class: "fields" }, field(t("sh_repo"), repo), field(t("sh_key"), key), field(t("sh_every"), every)), h("div", { class: "row" }, start)),
      h("div", { class: "card" }, h("h3", {}, t("sh_what")), h("p", {}, t("sh_content")), h("p", {}, t("sh_never")), h("div", { class: "notice" }, t("sh_check")),
        h("div", { class: "row" }, h("button", { class: "btn", testid: "share-look", onclick: look }, t("sh_look")), h("button", { class: "btn", testid: "share-file", onclick: save }, t("sh_file"))),
        h("p", { class: "muted small" }, t("sh_file_note")), counted));
    S.timers.push(setInterval(async () => { try { const d = await api("GET", url); if (state.isConnected) draw(d); } catch { /* the next one */ } }, 4000));
  }
  PAGES.share = (page) => projectScope(page, sharePage);
})();
