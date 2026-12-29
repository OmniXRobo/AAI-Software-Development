/* Development Workspace: file explorer, code editor (editor.js), search (text, files, symbols), dependencies,
   agent chat (one agent or a group, voice or text, confirmed orchestrator plans), change review against checkpoints
   (side by side, accept / reject / accept selected blocks / revert), terminal, task checklist and execution logs.
   All text is inserted with textContent. */
(() => {
  "use strict";
  const { h, api, t, tr, label, confirmed, rowOpens, show, readable, empty, pill, fmt, toast, guarded, projectPicker, voiceInput, can, every, PAGES, taskForm, dialog, byActivity, useProject, liveBox, runPanel, workspacePanels, icon, num, codeEditor, formatCode, canFormat, squeezed } = window.AAI;

  Object.assign(window.I18N.en, {
    ws_files: "Files", ws_search: "Search", ws_text: "Text", ws_filenames: "File names", ws_symbols: "Symbols",
    ws_save: "Save", ws_saved: "Saved; checkpoint", ws_outline: "Outline", ws_deps: "Dependencies", ws_imports: "Imports",
    ws_imported_by: "Imported by", ws_not_indexed: "This file is not in the project index yet.", ws_index: "Index project now", ws_indexed: "Project indexed",
    ws_chat: "Agent chat", ws_new_conv: "New conversation", ws_to: "To", ws_send: "Send", ws_everyone: "All agents in this conversation",
    ws_confirm: "Confirm plan", ws_decline: "Decline", ws_changes: "Changes", ws_terminal: "Terminal", ws_tasks: "Tasks",
    ws_logs: "Execution log", ws_context: "Project context", ws_checkpoint: "Compare with checkpoint", ws_accept_all: "Accept all",
    ws_reject: "Reject file", ws_reject_all: "Reject all", ws_apply_sel: "Keep selected blocks", ws_revert: "Revert workspace to checkpoint",
    ws_new_cp: "New checkpoint", ws_run: "Run", ws_busy: "An agent task is running in this project; editing is paused until it finishes or is paused:",
    ws_no_changes: "No changes since this checkpoint.", ws_open: "Open a file from the list.", ws_participants: "Agents",
    ws_pause: "Pause agents and edit", ws_resume: "Resume the agents", ws_paused: "The agents of this project are paused. Edit the code, then resume them.", ws_paused_by: "Paused by", ws_stopping: "The agents stop now. You can save in a moment.",
    ws_resumed: "The agents continue. They read your changes first.", ws_new_file: "New file", ws_new_path: "Path of the new file, for example src/main/java/app/Order.java", ws_create: "Create", ws_delete_file: "Delete file",
    ws_delete_sure: "Delete {file}? A checkpoint is made first, so it can be brought back.", ws_deleted: "Deleted; checkpoint", ws_by_hand: "Changed by hand by {by}. Agents and AAI do not overwrite it without reading it.",
    ws_hand_back: "Let AAI manage this file again", ws_handed_back: "AAI manages this file again", ws_read_only: "This file is not UTF-8 text. It is shown only, because saving would damage it.",
    ws_conflict: "Your text was not saved", ws_conflict_text: "Somebody changed this file after you opened it. Your text is still in the editor.", ws_mine: "Save my text over it", ws_theirs: "Open the new version (my text is lost)", ws_keep_editing: "Keep editing",
    ws_assistant: "Assistant", ws_agents: "Agents", ws_structure: "Structure", ws_close_tab: "Close", ws_close_question: "{file} has changes that are not saved. Close it and lose them?", ws_open_files: "Open files", ws_not_saved: "not saved", ws_output: "Panels",
    ws_line: "Line", ws_mark: "Stop here when debugging", ws_choose: "Choose a project to open its files, or see below what is going on in all of them.", ws_open_project: "Open the workspace",
    ws_format: "Format", ws_format_hint: "Put the code in order (Shift+Alt+F)", ws_formatted: "The code is in order. Save to keep it.", ws_in_order: "The code was in order already.", ws_find: "Find", ws_find_hint: "Find and replace in this file (Ctrl+F)",
    ws_shown_formatted: "The lines of this file are squeezed together, so it is shown in order. The file itself changes only when you save.", ws_as_stored: "Show it as it is stored",
    ws_do: "What to do", ws_do_code: "Fix or change code", ws_do_talk: "Talk to the agents", ws_ask_code: "For example: the total is wrong when there is a discount, fix it", ws_ask_agent: "For example: Development Agent, what are you working on?",
    ws_sees: "The assistant sees", ws_sees_nothing: "Open a file, so that the assistant knows what you mean.", ws_sees_lines: "lines {a} to {b}", ws_sees_run: "the last failed run",
    ws_code_start: "Write what is wrong or what you want. The assistant shows its change first; the file changes only when you accept it.", ws_phase_reading: "Reads the files", ws_phase_thinking: "The local model thinks", ws_phase_checking: "Compiles the change in a copy", ws_phase_correcting: "Corrects its change",
    ws_accept: "Accept the change", ws_refuse: "Refuse", ws_undo: "Take it back", ws_stop: "Stop", ws_check_passed: "Compiled in a copy of the project without errors.", ws_check_failed: "In a copy of the project this does not compile", ws_check_none: "The change was not compiled.", ws_new: "new file",
    ws_applied: "Accepted and saved", ws_declined: "Refused; nothing was changed", ws_undone: "Taken back", ws_hand_over: "Give this to the development agent", ws_handed_over: "The development agent got the task", ws_by_model: "Model", ws_reload_lost: "These open files have text that is not saved. Save or close them first",
  });
  Object.assign(window.I18N.ar, {
    ws_files: "الملفات", ws_search: "بحث", ws_text: "نص", ws_filenames: "أسماء الملفات", ws_symbols: "الرموز",
    ws_save: "حفظ", ws_saved: "تم الحفظ؛ نقطة استعادة", ws_outline: "المخطط", ws_deps: "الاعتماديات", ws_imports: "يستورد",
    ws_imported_by: "مستورد من", ws_not_indexed: "هذا الملف غير موجود في فهرس المشروع بعد.", ws_index: "فهرسة المشروع الآن", ws_indexed: "تمت فهرسة المشروع",
    ws_chat: "محادثة الوكلاء", ws_new_conv: "محادثة جديدة", ws_to: "إلى", ws_send: "إرسال", ws_everyone: "جميع الوكلاء في المحادثة",
    ws_confirm: "تأكيد الخطة", ws_decline: "رفض", ws_changes: "التغييرات", ws_terminal: "الطرفية", ws_tasks: "المهام",
    ws_logs: "سجل التنفيذ", ws_context: "سياق المشروع", ws_checkpoint: "مقارنة مع نقطة الاستعادة", ws_accept_all: "قبول الكل",
    ws_reject: "رفض الملف", ws_reject_all: "رفض الكل", ws_apply_sel: "إبقاء الأجزاء المحددة", ws_revert: "إرجاع مساحة العمل إلى نقطة الاستعادة",
    ws_new_cp: "نقطة استعادة جديدة", ws_run: "تشغيل", ws_busy: "توجد مهمة وكيل قيد التشغيل؛ التعديل متوقف حتى تنتهي أو يتم إيقافها:",
    ws_no_changes: "لا توجد تغييرات منذ نقطة الاستعادة.", ws_open: "افتح ملفاً من القائمة.", ws_participants: "الوكلاء",
    ws_pause: "إيقاف الوكلاء مؤقتاً والتعديل", ws_resume: "استئناف عمل الوكلاء", ws_paused: "وكلاء هذا المشروع متوقفون مؤقتاً. عدّل الكود ثم استأنف عملهم.", ws_paused_by: "أوقفهم", ws_stopping: "يتوقف الوكلاء الآن. يمكنك الحفظ بعد لحظات.",
    ws_resumed: "يواصل الوكلاء العمل، وسيقرؤون تعديلاتك أولاً.", ws_new_file: "ملف جديد", ws_new_path: "مسار الملف الجديد، مثل src/main/java/app/Order.java", ws_create: "إنشاء", ws_delete_file: "حذف الملف",
    ws_delete_sure: "هل تريد حذف {file}؟ تُنشأ نقطة استعادة أولاً، لذا يمكن استرجاعه.", ws_deleted: "تم الحذف؛ نقطة الاستعادة", ws_by_hand: "عدّله {by} يدوياً. لا يستبدله الوكلاء ولا النظام دون قراءته.",
    ws_hand_back: "السماح للنظام بإدارة هذا الملف من جديد", ws_handed_back: "يدير النظام هذا الملف من جديد", ws_read_only: "هذا الملف ليس نصاً بترميز UTF-8. يُعرض فقط لأن حفظه سيتلفه.",
    ws_conflict: "لم يُحفظ النص", ws_conflict_text: "غيّر شخص ما هذا الملف بعد فتحه. ما زال نصك في المحرر.", ws_mine: "حفظ نصي بدلاً منه", ws_theirs: "فتح النسخة الجديدة (سيُفقد نصي)", ws_keep_editing: "متابعة التعديل",
    ws_assistant: "المساعد", ws_agents: "الوكلاء", ws_structure: "البنية", ws_close_tab: "إغلاق", ws_close_question: "في {file} تغييرات غير محفوظة. هل تريد إغلاقه وفقدانها؟", ws_open_files: "الملفات المفتوحة", ws_not_saved: "غير محفوظ", ws_output: "اللوحات",
    ws_line: "السطر", ws_mark: "التوقف هنا عند تتبع الأخطاء", ws_choose: "اختر مشروعاً لفتح ملفاته، أو تابع أدناه ما يجري في جميع المشاريع.", ws_open_project: "فتح مساحة العمل",
    ws_format: "تنسيق", ws_format_hint: "ترتيب الكود (Shift+Alt+F)", ws_formatted: "تم ترتيب الكود. احفظه للإبقاء عليه.", ws_in_order: "الكود مرتب بالفعل.", ws_find: "بحث", ws_find_hint: "البحث والاستبدال في هذا الملف (Ctrl+F)",
    ws_shown_formatted: "أسطر هذا الملف مضغوطة معاً، لذلك يُعرض مرتباً. لا يتغير الملف نفسه إلا عند الحفظ.", ws_as_stored: "عرضه كما هو مخزن",
    ws_do: "المطلوب", ws_do_code: "إصلاح الكود أو تغييره", ws_do_talk: "التحدث إلى الوكلاء", ws_ask_code: "مثال: المجموع خاطئ عند وجود خصم، أصلحه", ws_ask_agent: "مثال: وكيل التطوير، على ماذا تعمل الآن؟",
    ws_sees: "يرى المساعد", ws_sees_nothing: "افتح ملفاً ليعرف المساعد ما تقصده.", ws_sees_lines: "الأسطر {a} إلى {b}", ws_sees_run: "آخر تشغيل فاشل",
    ws_code_start: "اكتب ما هو الخطأ أو ما تريده. يعرض المساعد تغييره أولاً، ولا يتغير الملف إلا عند قبولك.", ws_phase_reading: "يقرأ الملفات", ws_phase_thinking: "النموذج المحلي يفكر", ws_phase_checking: "يجمّع التغيير في نسخة", ws_phase_correcting: "يصحح تغييره",
    ws_accept: "قبول التغيير", ws_refuse: "رفض", ws_undo: "التراجع عنه", ws_stop: "إيقاف", ws_check_passed: "تم تجميعه في نسخة من المشروع دون أخطاء.", ws_check_failed: "لا يمكن تجميعه في نسخة من المشروع", ws_check_none: "لم يتم تجميع التغيير.", ws_new: "ملف جديد",
    ws_applied: "تم القبول والحفظ", ws_declined: "تم الرفض ولم يتغير شيء", ws_undone: "تم التراجع", ws_hand_over: "إسناده إلى وكيل التطوير", ws_handed_over: "استلم وكيل التطوير المهمة", ws_by_model: "النموذج", ws_reload_lost: "في هذه الملفات المفتوحة نص غير محفوظ. احفظها أو أغلقها أولاً",
  });

  // links that act as buttons (the CSP blocks javascript: URLs)
  const A = (attrs, ...kids) => h("a", { ...attrs, href: "#", role: "button", onclick: (e) => { e.preventDefault(); attrs.onclick(e); } }, ...kids);
  // ---------------- page ----------------
  /* The open files of each project, with text that is not saved. They stay when the person visits another page. */
  const kept = new Map();
  window.addEventListener("beforeunload", (e) => { if ([...kept.values()].some((files) => [...files.values()].some(dirty))) e.preventDefault(); });
  const dirty = (f) => Boolean(f && f.ed && !f.ed.readOnly && f.ed.text !== f.saved);
  /* All projects: what goes on in each of them. The editor works on one project. */
  async function overview(body, projects) {
    const live = liveBox(null);
    body.append(h("p", { class: "muted" }, t("ws_choose")), live.el, h("div", { class: "ws-cards" }, byActivity(projects).map((p) => h("div", { class: "card", testid: `ws-project-${p.id}` }, h("h3", { dir: "auto" }, p.name),
      h("p", { class: "muted small" }, `${label("open_tasks")}: ${p.open_tasks || 0}`),
      h("button", { class: "btn", testid: `ws-choose-${p.id}`, onclick: () => { useProject(p.id); window.AAI.route(); } }, t("ws_open_project"))))));
    await live.update();
  }
  PAGES.workspace = (page) => projectPicker(page, async (pid, body) => {
    const write = can("project.write"), control = write && can("task.control"), chatOk = can("task.create");
    const S = { at: null, conv: null, cp: null, task: null, paths: [], stand: null, get file() { return this.at && this.at.path; }, get ed() { return this.at && this.at.ed; } };
    const owner = `${window.AAI.S.user.username}:${pid}`, before = kept.get(owner), files = new Map();  // path -> { path, info, sha, saved, ed }
    const marks = new Map(), live = liveBox(pid, { quiet: true });
    const busy = h("div", { class: "ws-busy", testid: "ws-busy", role: "status" });
    const progress = window.AAI.developmentProgress.panel("/api/projects/"+pid+"/development-progress");
    const closed = new Set();
    let treeSignature = "", activeTab = "", logTask = null, lastLogId = 0, logBox = null;
    const tree = h("div", { class: "ws-tree", testid: "ws-tree" });
    const results = h("div", { class: "ws-results", testid: "ws-results" });
    const q = h("input", { placeholder: t("ws_search"), testid: "ws-q" });
    const mode = h("select", { testid: "ws-mode" }, [["text", t("ws_text")], ["files", t("ws_filenames")], ["symbols", t("ws_symbols")]].map(([v, l]) => h("option", { value: v }, l)));
    const edTabs = h("div", { class: "ed-tabs", role: "tablist", "aria-label": t("ws_open_files"), testid: "ws-open-files" }), edHead = h("div", { class: "row ws-edhead" });
    const edBox = h("div", { class: "ws-edbox", testid: "ws-editor-box" }, h("p", { class: "empty" }, t("ws_open")));
    const side = h("div", { class: "ws-side", testid: "ws-outline" });

    let busySig = "";
    function drawBusy(d) {
      const sig = JSON.stringify([d.busy_task, d.hold]);
      if (sig === busySig) return;
      busySig = sig;
      const turn = (what) => guarded(async () => { await api("POST", `/api/projects/${pid}/ws/${what}`); if (what === "release") toast(t("ws_resumed")); await Promise.all([loadTree(), live.update(true)]); });
      const text = d.hold ? `${t("ws_paused")} ${t("ws_paused_by")}: ${d.hold.by}.${d.busy_task ? ` ${t("ws_stopping")}` : ""}` : d.busy_task ? `${t("ws_busy")} #${d.busy_task}` : "";
      busy.replaceChildren(h("div", { class: text ? "notice row" : "row end" }, text ? h("span", { dir: "auto" }, text) : null,
        control ? h("button", { class: `btn small${d.hold || d.busy_task ? " primary" : ""}`, testid: d.hold ? "ws-resume" : "ws-pause", onclick: () => turn(d.hold ? "release" : "hold") }, t(d.hold ? "ws_resume" : "ws_pause")) : null));
    }
    async function loadTree() {
      const d = await api("GET", `/api/projects/${pid}/ws/tree`);
      S.paths = d.files.map((f) => f.path); S.byHand = d.by_hand;
      drawBusy(d);
      // Hide only internal design cache entries, not approved mocks or source.
      const files_ = d.files.filter(f=>!f.path.startsWith("docs/aai/.design_cache_v20/"));
      const signature = JSON.stringify([files_.map(f=>[f.path,f.size]), Object.keys(d.by_hand)]);
      if (signature === treeSignature) return d;
      const first = !treeSignature;
      treeSignature=signature;
      if (first && files_.length > 150) files_.forEach((f) => { const parts = f.path.split("/"); if (parts.length > 2) closed.add(parts.slice(0, 2).join("/")); if (["docs", "node_modules"].includes(parts[0])) closed.add(parts[0]); });
      const scroll=tree.scrollTop;
      drawTree(files_);
      tree.scrollTop=scroll;
      // An agent changed the open file: show the new text, unless the person has text there that is not saved.
      const here = S.at, now = here && d.files.find((f) => f.path === here.path);
      if (here && now && now.size !== here.info.size && !dirty(here)) { const top = here.ed ? here.ed.top : 0; await openFile(here.path); if (S.ed) S.ed.top = top; }
      return d;
    }
    /* Folders open and close; the ones with the open file are always open. */
    function drawTree(list) {
      const root = { dirs: new Map(), files: [] };
      for (const f of list) {
        let at = root;
        for (const part of f.path.split("/").slice(0, -1)) { if (!at.dirs.has(part)) at.dirs.set(part, { dirs: new Map(), files: [] }); at = at.dirs.get(part); }
        at.files.push(f);
      }
      const indent = (depth) => `padding-inline-start:${0.4 + depth * 0.8}rem`;
      const rows = (node, path, depth) => [
        ...[...node.dirs].map(([name, child]) => {
          // Folders that only hold one folder are one line, as in other editors.
          let full = path + name, inner = child, words = name;
          while (!inner.files.length && inner.dirs.size === 1) { const [[next, deeper]] = inner.dirs; full += `/${next}`; words += `/${next}`; inner = deeper; }
          const box = h("div", { role: "group", hidden: closed.has(full) }, rows(inner, `${full}/`, depth + 1));
          const head = h("button", { type: "button", class: "ws-dir", style: indent(depth), dir: "ltr", testid: `ws-dir-${full}`, "aria-expanded": String(!closed.has(full)), title: full, onclick: () => {
            box.hidden = !box.hidden; if (box.hidden) closed.add(full); else closed.delete(full); head.setAttribute("aria-expanded", String(!box.hidden)); } }, icon("chevron", "turn"), h("span", {}, words));
          return [head, box];
        }),
        ...node.files.map((f) => A({ class: `ws-file${S.file === f.path ? " active" : ""}`, style: indent(depth + 1), dir: "ltr", title: f.path, testid: `ws-file-${f.path}`, onclick: () => guarded(() => openFile(f.path)) },
          f.path.split("/").at(-1), S.byHand[f.path] ? h("span", { class: "ws-hand", title: t("ws_by_hand").replace("{by}", () => S.byHand[f.path].by) }, " ✎") : null))].flat();
      tree.replaceChildren(...rows(root, "", 0));
    }
    const marksOf = (path) => { if (!marks.has(path)) marks.set(path, new Set()); return marks.get(path); };
    /* Saves the text of an open file. The server says so when somebody changed the file in the meantime. */
    async function save(file = S.at, over) {
      const text = file.ed.text, path = file.path;
      let r;
      try { r = await api("PUT", `/api/projects/${pid}/ws/file`, { path, content: text, ...(over ? {} : { base_sha: file.sha }) }); } catch (e) {
        if (e.status !== 409) throw e;
        const box = dialog(t("ws_conflict"), [h("p", { dir: "auto" }, `${path}: ${t("ws_conflict_text")}`), h("div", { class: "row end" },
          h("button", { class: "btn", testid: "ws-keep-editing", onclick: () => box.close() }, t("ws_keep_editing")),
          h("button", { class: "btn", testid: "ws-theirs", onclick: () => guarded(async () => { box.close(); file.saved = file.ed.text; await openFile(path); }) }, t("ws_theirs")),
          h("button", { class: "btn danger", testid: "ws-mine", onclick: () => guarded(async () => { box.close(); await save(file, true); }) }, t("ws_mine")))], "ws-conflict");
        return false;
      }
      file.saved = text; file.sha = r.sha; file.neat = false; file.stored = null; file.info.size = new Blob([text]).size; toast(`${t("ws_saved")} #${r.checkpoint}`);
      await Promise.all([loadCps(), loadTree()]); drawHead(); drawTabs();
      return true;
    }
    function drawTabs() {
      edTabs.replaceChildren(...[...files.values()].map((f) => {
        const name = f.path.split("/").at(-1), twin = [...files.keys()].some((p) => p !== f.path && p.endsWith(`/${name}`)), on = f === S.at;
        return h("div", { class: `ed-tab${on ? " on" : ""}${dirty(f) ? " dirty" : ""}` },
          h("button", { type: "button", role: "tab", "aria-selected": String(on), title: f.path, dir: "ltr", testid: `ws-open-${f.path}`, onclick: () => guarded(() => openFile(f.path)), onauxclick: (e) => { if (e.button === 1) guarded(() => closeFile(f)); } }, twin ? f.path.split("/").slice(-2).join("/") : name,
            dirty(f) ? h("span", { class: "sr-only" }, ` (${t("ws_not_saved")})`) : null),
          h("button", { type: "button", class: "ed-close", "aria-label": `${t("ws_close_tab")} ${f.path}`, testid: `ws-close-${f.path}`, onclick: () => guarded(() => closeFile(f)) }, icon("close")));
      }));
      edTabs.hidden = !files.size;
      const on = edTabs.querySelector(".on"); if (on) on.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
    function showNothing() { S.at = null; edHead.replaceChildren(); side.replaceChildren(h("p", { class: "empty" }, t("ws_open"))); edBox.replaceChildren(h("p", { class: "empty" }, t("ws_open"))); drawTabs(); markTree(); drawSees(); }
    const markTree = () => tree.querySelectorAll(".ws-file").forEach((a) => a.classList.toggle("active", a.dataset.testid === `ws-file-${S.file}`));
    async function closeFile(f, gone) {
      if (!gone && dirty(f) && !await confirmed(t("ws_close_question").replace("{file}", () => f.path), t("ws_discard"))) return;
      const order = [...files.values()], next = order[order.indexOf(f) + 1] || order[order.indexOf(f) - 1];
      files.delete(f.path);
      if (f !== S.at) return drawTabs();
      if (next) { S.at = null; await openFile(next.path); } else showNothing();
    }
    function drawHead() {
      const d = S.at.info, hand = (S.byHand || {})[S.file];
      edHead.replaceChildren(h("span", { class: "ws-where" }, h("bdi", { testid: "ws-path", dir: "ltr" }, S.file), h("span", { class: "muted small" }, ` ${d.language || ""} · ${num(d.size)} B`)),
        h("span", { class: "row" }, S.ed ? h("button", { class: "btn small", testid: "ws-find", title: t("ws_find_hint"), onclick: () => S.ed.find() }, t("ws_find")) : null,
          write && d.editable && canFormat(S.file, d.language) ? h("button", { class: "btn small", testid: "ws-format", title: t("ws_format_hint"), onclick: () => guarded(format) }, t("ws_format")) : null,
          write && d.editable ? h("button", { class: "btn small primary", testid: "ws-save", title: "Ctrl+S", onclick: () => guarded(() => save()) }, t("ws_save")) : null,
          write ? h("button", { class: "btn small danger", testid: "ws-delete", onclick: () => guarded(remove) }, t("ws_delete_file")) : null),
        hand ? h("div", { class: "ws-note small", testid: "ws-by-hand" }, h("span", { dir: "auto" }, `✎ ${t("ws_by_hand").replace("{by}", () => hand.by)}`), " ",
          write ? h("button", { class: "btn small", testid: "ws-hand-back", onclick: () => guarded(async () => { await api("POST", `/api/projects/${pid}/ws/hand-back?path=${encodeURIComponent(S.file)}`); toast(t("ws_handed_back")); await loadTree(); drawHead(); }) }, t("ws_hand_back")) : null) : "",
        S.at.neat ? h("p", { class: "ws-note muted small", testid: "ws-shown-formatted" }, t("ws_shown_formatted"), " ", h("button", { class: "rn-link", type: "button", testid: "ws-as-stored", onclick: () => { const f = S.at; f.neat = false; f.saved = f.stored; f.ed.replace(f.stored); f.keep = true; drawHead(); drawTabs(); } }, t("ws_as_stored"))) : "",
        !d.binary && !d.editable ? h("p", { class: "ws-note muted small" }, t("ws_read_only")) : "");
    }
    async function format() {
      const f = S.at, before_ = f.ed.text, neat = await formatCode(f.info.language, before_).catch((e) => { if (e.line && S.at === f) f.ed.goto(e.line); throw e; });
      if (S.at !== f || f.ed.text !== before_) return;  // the person went on typing
      f.ed.replace(neat); toast(t(neat === before_ ? "ws_in_order" : "ws_formatted"));
    }
    async function remove() {
      const file = S.at, path = file.path;
      if (!await confirmed(t("ws_delete_sure").replace("{file}", () => path), t("ws_delete_file"))) return;
      const r = await api("DELETE", `/api/projects/${pid}/ws/file?path=${encodeURIComponent(path)}`);
      toast(`${t("ws_deleted")} #${r.checkpoint}`);
      marks.delete(path); await closeFile(file, true);
      await Promise.all([loadCps(), loadTree()]);
    }
    function newFile() {
      const path = h("input", { testid: "ws-new-path", dir: "ltr", required: true, value: S.file && S.file.includes("/") ? S.file.slice(0, S.file.lastIndexOf("/") + 1) : "" });
      const box = dialog(t("ws_new_file"), h("form", { class: "form", onsubmit: (e) => { e.preventDefault(); guarded(async () => {
        const name = path.value.trim();
        const r = await api("PUT", `/api/projects/${pid}/ws/file`, { path: name, content: "", new: true });
        box.close(); await loadTree(); await openFile(r.path); }); } }, h("label", {}, h("span", {}, t("ws_new_path")), path), h("div", { class: "row end" }, h("button", { class: "btn primary", testid: "ws-new-create" }, t("ws_create")))), "ws-new-file");
    }
    /* Shows a file in its own tab. Text that is not saved stays; a file without such text is read again when it changed.
       quiet: shown for the debugger. */
    async function openFile(path, line, quiet) {
      let f = files.get(path);
      if (f && f === S.at && f.ed && (quiet || dirty(f))) { if (line) f.ed.goto(line); return; }
      if (!f || !f.ed || !dirty(f)) {
        const d = await api("GET", `/api/projects/${pid}/ws/file?path=${encodeURIComponent(path)}`);
        if (!f || f.sha !== d.sha || d.binary) { f = f || { path }; Object.assign(f, { info: d, sha: d.sha, ed: null, neat: false }); if (!d.binary) await edit(f, d.content, d.content); }
        f.info = d; files.set(path, f);
      }
      S.at = f;
      path.split("/").slice(0, -1).reduce((at, part) => { const full = at ? `${at}/${part}` : part; if (closed.delete(full)) treeSignature = ""; return full; }, "");
      if (!treeSignature) await loadTree();
      drawTabs(); drawHead();
      edBox.replaceChildren(f.ed ? f.ed.el : h("p", { class: "empty" }, tr("Binary file")));
      if (f.ed) { f.ed.lines(); f.ed.stand(S.stand && S.stand.file === path ? S.stand.line : 0); if (line) f.ed.goto(line); }
      files.last = path;
      markTree(); drawSees();
      const deps = await api("GET", `/api/projects/${pid}/ws/deps?path=${encodeURIComponent(path)}`);
      if (S.at !== f) return;
      side.replaceChildren(h("h4", {}, t("ws_outline")),
        outlineView(f.info, deps), h("h4", {}, t("ws_deps")), depsView(deps));
    }
    const outlineView = (d, deps) => ((d.outline || []).length ? h("ul", { class: "ws-list" }, d.outline.map((s) => h("li", {}, A({ onclick: () => S.ed && S.ed.goto(s.line) }, `${s.kind} ${s.name}`), h("span", { class: "muted small" }, ` :${s.line}`)))) : h("p", { class: "muted small" }, deps.indexed ? "—" : t("ws_not_indexed")));
    /* A squeezed file is shown in order; what is stored stays until the person saves. */
    async function edit(f, text, saved) {
      const d = f.info;
      text = text.replace(/\r\n?/g, "\n"); saved = saved.replace(/\r\n?/g, "\n");
      if (!f.keep && write && d.editable && text === saved && canFormat(f.path, d.language) && squeezed(text, d.language)) {
        const neat = await formatCode(d.language, text).catch(() => null);
        if (neat && neat !== text) { f.neat = true; f.stored = text; text = saved = neat; }
      }
      f.ed = codeEditor({ text, lang: d.language, readOnly: !write || !d.editable, marks: () => marksOf(f.path), onMark: ["python", "java", "csharp", "vb", "php"].includes(d.language) ? (n) => guarded(() => run.mark(f.path, n)) : null });
      f.saved = saved;
      let was = dirty(f);
      f.ed.onChange(() => { if (dirty(f) !== was) { was = !was; drawTabs(); } drawSees(); });
      f.ed.view.dom.addEventListener("mouseup", () => setTimeout(drawSees)); f.ed.view.dom.addEventListener("keyup", () => drawSees());
      f.ed.onKey((e) => {
        const press = (id) => { e.preventDefault(); const b = edHead.querySelector(`[data-testid=${id}]`); if (b) b.click(); };
        if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "s") press("ws-save");
        else if (e.shiftKey && e.altKey && e.code === "KeyF") press("ws-format");
      });
      f.ed.problems((S.problems || []).filter((p) => p.file === f.path));
    }
    function depsView(d) {
      if (!d.indexed) return h("div", {}, h("p", { class: "muted small" }, t("ws_not_indexed")),
        can("knowledge.index") ? h("button", { class: "btn small", testid: "ws-index", onclick: () => guarded(async () => {
          await api("POST", `/api/projects/${pid}/index`); toast(t("ws_indexed")); if (S.file) await openFile(S.file); }) }, t("ws_index")) : null);
      const link = (p) => A({ onclick: () => guarded(() => openFile(p)) }, p);
      return h("div", { class: "ws-deps", testid: "ws-deps" },
        h("div", { class: "muted small" }, t("ws_imports")),
        h("ul", { class: "ws-list" }, d.imports.map((i) => h("li", {}, i.ref, i.files.length ? [" → ", ...i.files.map(link)] : h("span", { class: "muted small" }, " (external)")))),
        h("div", { class: "muted small" }, t("ws_imported_by")),
        h("ul", { class: "ws-list" }, d.imported_by.map((p) => h("li", {}, link(p)))));
    }
    const doSearch = () => guarded(async () => {
      if (!q.value.trim()) { results.replaceChildren(); return; }
      const r = await api("GET", `/api/projects/${pid}/ws/search?kind=${mode.value}&q=${encodeURIComponent(q.value)}`);
      results.replaceChildren(...(r.length ? r.slice(0, 200).map((x) => A({ class: "ws-hit",
        onclick: () => guarded(() => openFile(x.path, x.line)) }, h("b", {}, x.name ? `${x.kind} ${x.name}` : x.path),
        x.line ? h("span", { class: "muted small" }, ` ${x.name ? x.path + ":" : ":"}${x.line} `) : null, x.text ? h("code", {}, x.text) : null)) : [h("p", { class: "empty" }, t("no_data"))]));
    });
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") doSearch(); });

    // ---------------- chat ----------------
    const ids = await api("GET", "/api/agents/identities");
    const nameOf = Object.fromEntries(ids.map((i) => [i.agent_id, i.display_name]));
    const convSel = h("select", { testid: "ws-conv" });
    const target = h("select", { testid: "ws-target" });
    const chatLog = h("div", { class: "chat-log", testid: "ws-chat-log" });
    const msg = h("textarea", { rows: 2, testid: "ws-msg", placeholder: t("ws_ask_code"), "aria-label": t("ws_assistant") });
    const partSel = h("select", { multiple: true, size: 5, testid: "ws-participants" }, ids.map((i) => h("option", { value: i.agent_id }, `${i.display_name} (${i.agent_id})`)));
    async function loadConvs(select) {
      const cs = await api("GET", `/api/projects/${pid}/ws/conversations`);
      convSel.replaceChildren(...cs.map((c) => h("option", { value: c.id }, `${c.title} (${c.participants.map((p) => nameOf[p] || p).join(", ")})`)));
      if (select) convSel.value = select;
      convSel.parentElement.hidden = !cs.length;
      if (cs.length) await loadConv(Number(convSel.value));
      else {  // no conversation yet: pick any agent; the first message starts a conversation with it
        S.conv = null;
        target.replaceChildren(...ids.map((i) => h("option", { value: i.agent_id }, i.display_name)));
        chatLog.replaceChildren(h("p", { class: "empty" }, t("ws_code_start")));
      }
    }
    // ---- the assistant that changes code
    const doing = h("select", { testid: "ws-do", "aria-label": t("ws_do") }, h("option", { value: "code" }, t("ws_do_code")), h("option", { value: "talk" }, t("ws_do_talk")));
    const sees = h("div", { class: "ws-sees small muted", testid: "ws-sees" }), talkRow = h("div", { class: "row" }, h("span", {}, t("ws_to")), target);
    const withRun = h("input", { type: "checkbox", checked: true, testid: "ws-with-run" });
    let seen = "";
    function drawSees() {
      const sel = S.ed && S.ed.selection(), failed = run.failed(), sig = JSON.stringify([S.file, sel && [sel.from, sel.to], failed, doing.value]);
      if (sig === seen) return;
      seen = sig;
      const code = doing.value === "code";
      talkRow.hidden = code; sees.hidden = !code; msg.placeholder = t(code ? "ws_ask_code" : "ws_ask_agent");
      sees.replaceChildren(...(S.file ? [h("span", {}, `${t("ws_sees")}: `), h("bdi", { dir: "ltr" }, S.file.split("/").at(-1)), sel ? h("span", {}, ` · ${t("ws_sees_lines").replace("{a}", () => num(sel.from)).replace("{b}", () => num(sel.to))}`) : ""] : [t("ws_sees_nothing")]),
        failed ? h("label", { class: "inline" }, withRun, ` ${t("ws_sees_run")}`) : "");
    }
    doing.addEventListener("change", drawSees);
    const diffView = (text) => h("pre", { class: "ws-term ws-patch ws-change", dir: "ltr", tabindex: "0" }, text.split("\n").filter((l) => !/^(---|\+\+\+) /.test(l)).map((l) => h("div", { class: l.startsWith("+") ? "d-add" : l.startsWith("-") ? "d-del" : l.startsWith("@@") ? "d-at" : null }, l || " ")));
    async function settle(c) {  // after files changed: show the new text
      drawConv(c); await Promise.all([loadCps(), loadTree()]);
      const here = S.file;
      for (const f of [...files.values()]) if (!dirty(f)) f.sha = "";
      if (here) await openFile(here);
      drawTabs(); guarded(more.problems);
    }
    function proposal(m) {
      const p = m.plan, act = (path, body) => guarded(async () => {
        const open = p.files.map((f) => f.path).filter((x) => dirty(files.get(x)));
        if (open.length && (path === "/undo" || body.accept)) throw new Error(`${t("ws_reload_lost")}: ${open.join(", ")}`);
        const c = await api("POST", `/api/ws/messages/${m.id}/code${path}`, body); if (path || body.accept) await settle(c); else drawConv(c); });
      if (m.status === "working") return h("div", { class: "row", testid: "ws-working" }, h("span", { class: "pill s-running" }, t(`ws_phase_${p.phase || "thinking"}`)), chatOk ? h("button", { class: "btn small", testid: "ws-code-stop", onclick: () => guarded(async () => { await api("POST", `/api/ws/messages/${m.id}/code/stop`); }) }, t("ws_stop")) : null);
      const check = p.check, human = [...S.conv.messages].reverse().find((x) => x.id < m.id && x.author_type === "human");
      return h("div", { class: "ws-proposal" },
        p.files.map((f) => h("details", { open: p.files.length < 3 && m.status === "proposed" }, h("summary", {}, h("button", { class: "rn-link", type: "button", dir: "ltr", onclick: (e) => { e.preventDefault(); if (!f.is_new || m.status === "applied") guarded(() => openFile(f.path)); } }, f.path), f.is_new ? ` (${t("ws_new")})` : ""), diffView(f.diff))),
        check && p.files.length ? h("p", { class: `small ${check.state === "passed" ? "ws-good" : check.state === "failed" ? "error" : "muted"}`, testid: "ws-check", dir: "auto" }, t(`ws_check_${check.state}`), check.error ? `: ${check.error}` : "") : null,
        m.status === "proposed" && write ? h("div", { class: "row" }, h("button", { class: "btn small primary", testid: `ws-code-yes-${m.id}`, onclick: () => act("", { accept: true }) }, t("ws_accept")), h("button", { class: "btn small", testid: `ws-code-no-${m.id}`, onclick: () => act("", { accept: false }) }, t("ws_refuse"))) : null,
        ["applied", "declined", "undone"].includes(m.status) ? h("div", { class: "row small" }, h("b", { testid: "ws-code-state" }, t(`ws_${m.status}`)), m.status === "applied" && write ? h("button", { class: "btn small", testid: `ws-code-undo-${m.id}`, onclick: () => act("/undo", {}) }, t("ws_undo")) : null) : null,
        chatOk && human && ["failed", "declined", "undone"].includes(m.status) ? h("button", { class: "btn small", testid: `ws-hand-over-${m.id}`, onclick: () => guarded(async () => {
          const task = await api("POST", "/api/tasks", { project_id: pid, agent_id: "autonomous_coding", title: human.text.split("\n")[0].slice(0, 200), instructions: `A developer asked for this in the workspace${human.evidence.length ? `, with the file ${human.evidence[0]} open` : ""}:\n${human.text}\n\nFind the cause, change the code and check it. Do not weaken or remove tests.` });
          toast(`${t("ws_handed_over")}: #${task.id}`); }) }, t("ws_hand_over")) : null,
        p.model ? h("div", { class: "muted small", dir: "auto" }, `${t("ws_by_model")}: ${p.model}`) : null);
    }
    async function askCode(text, job) {
      for (const f of files.values()) if (dirty(f) && !await save(f)) return;
      if (!S.conv) await loadConvs((await api("POST", `/api/projects/${pid}/ws/conversations`, { title: t("ws_do_code"), participants: ["autonomous_coding"] })).id);
      drawConv(await api("POST", `/api/ws/conversations/${S.conv.id}/code`, { text, path: S.file || "", selection: S.ed && S.ed.selection(), job: job ?? null }));
      showRight("chat");
    }
    every(1500, async () => {
      if (!chatLog.isConnected || !S.conv || !S.conv.messages.some((m) => m.status === "working")) return;
      const id = S.conv.id, c = await api("GET", `/api/ws/conversations/${id}`);
      if (S.conv.id === id) drawConv(c);
    });
    let drawn = "";
    function drawConv(c) {
      S.conv = c;
      const sig = JSON.stringify([c.id, c.messages.map((m) => [m.id, m.status, m.plan && m.plan.phase])]);
      if (sig === drawn && chatLog.childElementCount) return;
      drawn = sig;
      const chosen = target.value;
      target.replaceChildren(h("option", { value: "all" }, t("ws_everyone")), ...c.participants.map((p) => h("option", { value: p }, nameOf[p] || p)));
      chatLog.replaceChildren(...c.messages.map((m) => h("div", { class: `chat-msg ${m.author_type === "human" ? "user" : "bot"}`, testid: `ws-msg-${m.id}` },
        h("div", { class: "small" }, h("b", {}, m.author_name), m.author_type === "agent" ? h("span", { class: "su-ai" }, tr("AI")) : null,
          h("span", { class: "muted" }, ` ${m.target && m.target !== "code" && m.author_type === "human" ? "→ " + (nameOf[m.target] || m.target) + " · " : ""}${fmt(m.ts)}`)),
        m.text ? h("div", { dir: "auto" }, m.text) : null,
        m.plan && m.plan.kind === "code" ? proposal(m) : m.evidence.length ? h("div", { class: "muted small" }, m.evidence.join(" · ")) : null,
        m.plan && m.plan.kind === "code" ? null : m.status === "proposed" && chatOk ? h("div", { class: "row" },
          h("button", { class: "btn small primary", testid: `ws-plan-yes-${m.id}`, onclick: () => guarded(async () => { drawConv(await api("POST", `/api/ws/messages/${m.id}/plan`, { accept: true })); }) }, t("ws_confirm")),
          h("button", { class: "btn small", testid: `ws-plan-no-${m.id}`, onclick: () => guarded(async () => { drawConv(await api("POST", `/api/ws/messages/${m.id}/plan`, { accept: false })); }) }, t("ws_decline"))) :
          m.plan ? h("div", { class: "muted small" }, pill(m.status), ` ${m.plan.planner}`) : null)));
      if ([...target.options].some((o) => o.value === chosen)) target.value = chosen;
      chatLog.scrollTop = chatLog.scrollHeight;
    }
    async function loadConv(id) { drawConv(await api("GET", `/api/ws/conversations/${id}`)); }
    convSel.addEventListener("change", () => guarded(() => loadConv(Number(convSel.value))));
    const send = () => guarded(async () => {
      if (!msg.value.trim()) return;
      if (doing.value === "code") { const failed = run.failed(); await askCode(msg.value.trim(), failed && withRun.checked ? failed : null); msg.value = ""; return; }
      if (!S.conv) {
        const who = target.value;
        const nc = await api("POST", `/api/projects/${pid}/ws/conversations`, { title: nameOf[who] || who, participants: [who] });
        await loadConvs(nc.id); target.value = who;
      }
      const c = await api("POST", `/api/ws/conversations/${S.conv.id}/messages`, { text: msg.value, target: target.value });
      msg.value = ""; drawConv(c);
    });
    msg.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send(); });
    const chat = h("div", { class: "ws-chat", testid: "ws-chat" }, h("div", { class: "row" }, convSel),
      chatLog, chatOk ? [doing, talkRow, sees, voiceInput(msg, { project_id: pid, get: () => (S.conv ? { bind_type: "workspace_chat", bind_id: S.conv.id, agent_id: target.value !== "all" ? target.value : null } : { agent_id: target.value !== "all" ? target.value : null }) }), msg,
        h("button", { class: "btn primary", testid: "ws-send", onclick: send }, t("ws_send")),
        h("details", {}, h("summary", { testid: "ws-new-conv" }, t("ws_new_conv")), h("label", {}, h("span", {}, t("ws_participants")), partSel),
          h("button", { class: "btn small", testid: "ws-conv-create", onclick: () => guarded(async () => {
            const participants = [...partSel.selectedOptions].map((o) => o.value);
            const c = await api("POST", `/api/projects/${pid}/ws/conversations`, { title: participants.map((p) => nameOf[p] || p).join(", ") || "Conversation", participants });
            await loadConvs(c.id); }) }, t("ws_new_conv")))] : null);

    // ---------------- bottom panel: changes / terminal / tasks / logs / context ----------------
    const tabs = h("div", { class: "tabs ws-tabs", role: "tablist", "aria-label": t("ws_output") });
    const panel = h("div", { class: "ws-panel", testid: "ws-panel" });
    const cpSel = h("select", { testid: "ws-cp" });
    async function loadCps(select) {
      const cps = await api("GET", `/api/projects/${pid}/ws/checkpoints`);
      cpSel.replaceChildren(...cps.map((c) => h("option", { value: c.id }, `#${c.id} ${c.label} · ${fmt(c.created_at)}`)));
      if (select) cpSel.value = select;
      return cps;
    }
    async function changesTab() {
      const cps = await loadCps(S.cp);
      if (activeTab !== "changes") return;  // the person chose another tab in the meantime
      if (!cps.length) return panel.replaceChildren(h("p", { class: "empty" }, t("no_data")));
      const cid = Number(cpSel.value); S.cp = cid;
      const d = await api("GET", `/api/ws/checkpoints/${cid}/changes`);
      if (activeTab !== "changes") return;
      const diffBox = h("div", { testid: "ws-diff" });
      const review = (body) => guarded(async () => { const r = await api("POST", `/api/ws/checkpoints/${cid}/review`, body); toast(JSON.stringify(r).slice(0, 200)); await loadTree(); await changesTab(); if (S.file) await openFile(S.file).catch(() => {}); });
      const showDiff = (path) => guarded(async () => {
        const fd = await api("GET", `/api/ws/checkpoints/${cid}/diff?path=${encodeURIComponent(path)}`);
        if (fd.binary) return diffBox.replaceChildren(h("p", {}, `${path}: binary (${fd.old_size} → ${fd.new_size} bytes)`));
        const boxes = [];
        diffBox.replaceChildren(h("h4", {}, path), h("div", { class: "ws-sbs" },
          h("div", { class: "muted small" }, "checkpoint"), h("div", { class: "muted small" }, "now"),
          ...fd.hunks.flatMap((hk) => {
            const cb = h("input", { type: "checkbox", checked: true, testid: `ws-hunk-${hk.id}` }); cb.dataset.id = hk.id; boxes.push(cb);
            return [h("div", { class: "ws-hunk-head" }, h("label", { class: "inline" }, cb, ` block ${hk.id + 1} · ${hk.tag} · line ${hk.old_start} → ${hk.new_start}`)),
              h("pre", { class: "ws-old" }, hk.old.join("") || " "), h("pre", { class: "ws-new" }, hk.new.join("") || " ")];
          })),
          write ? h("div", { class: "row" },
            h("button", { class: "btn small primary", testid: "ws-apply-selected", onclick: () => review({ action: "select", paths: [path], keep: boxes.filter((b) => b.checked).map((b) => Number(b.dataset.id)) }) }, t("ws_apply_sel")),
            h("button", { class: "btn small", testid: "ws-reject-file", onclick: () => review({ action: "reject", paths: [path] }) }, t("ws_reject"))) : null);
      });
      panel.replaceChildren(h("div", { class: "row" }, h("span", {}, t("ws_checkpoint")), cpSel,
        write ? [h("button", { class: "btn small", testid: "ws-accept-all", onclick: () => review({ action: "accept" }) }, t("ws_accept_all")),
          h("button", { class: "btn small", testid: "ws-reject-all", onclick: () => review({ action: "reject", paths: d.changes.map((c) => c.path) }) }, t("ws_reject_all")),
          h("button", { class: "btn small danger", testid: "ws-revert", onclick: () => review({ action: "revert" }) }, t("ws_revert")),
          h("button", { class: "btn small", testid: "ws-new-cp", onclick: () => guarded(async () => { const r = await api("POST", `/api/projects/${pid}/ws/checkpoints`, { note: "Manual checkpoint" }); S.cp = r.id; await changesTab(); }) }, t("ws_new_cp"))] : null),
        d.changes.length ? h("ul", { class: "ws-list", testid: "ws-changes" }, d.changes.map((c) => h("li", {}, pill(c.status), " ",
          A({ testid: `ws-change-${c.path}`, onclick: () => showDiff(c.path) }, c.path)))) : h("p", { class: "empty" }, t("ws_no_changes")),
        diffBox);
    }
    cpSel.addEventListener("change", () => { S.cp = Number(cpSel.value); guarded(changesTab); });
    function terminalTab() {
      const cmd = h("input", { testid: "ws-cmd", placeholder: "python -m pytest -q" });
      const out = h("pre", { class: "ws-term", testid: "ws-term-out" });
      const run = () => guarded(async () => {
        const argv = (cmd.value.match(/"[^"]*"|'[^']*'|\S+/g) || []).map((a) => a.replace(/^["']|["']$/g, ""));
        out.textContent = `$ ${cmd.value}\n…`;
        const r = await api("POST", `/api/projects/${pid}/ws/run`, { argv });
        out.textContent = `$ ${cmd.value}\n${r.output}\n(${r.duration_ms} ms)`; out.classList.toggle("bad", !r.ok);
      });
      cmd.addEventListener("keydown", (e) => { if (e.key === "Enter") run(); });
      panel.replaceChildren(h("p", { class: "muted small" }, tr("Build, test and debug commands from the allowed list run in the project workspace (no shell).")),
        h("div", { class: "row" }, cmd, h("button", { class: "btn", testid: "ws-run", onclick: run }, t("ws_run"))), out);
    }
    async function tasksTab() {
      const rows = await api("GET", `/api/tasks?project_id=${pid}`), form = can("task.create") ? await taskForm(pid) : "";
      if (activeTab !== "tasks") return;
      panel.replaceChildren(h("ul", { class: "ws-check", testid: "ws-tasks" }, rows.map((r) => h("li", {},
        h("span", { class: `ws-tick s-${r.status}` }, r.status === "succeeded" ? "☑" : "☐"), ` #${r.id} ${r.title} `, h("span", { class: "muted small" }, nameOf[r.agent_id] || r.agent_id), " ", pill(r.status),
        " ", A({ onclick: () => { S.task = r.id; show("logs"); } }, t("ws_logs")),
        " ", A({ onclick: () => guarded(async () => { const c = await api("GET", `/api/tasks/${r.id}/checkpoint`); if (!c.checkpoint_id) throw new Error("No checkpoint for this task"); S.cp = c.checkpoint_id; show("changes"); }) }, t("ws_changes"))))),
        form);
    }
    async function logsTab() {
      if (!S.task) { panel.replaceChildren(h("p", { class: "empty" }, t("no_data"))); return; }
      if(logTask!==S.task || !logBox || !logBox.isConnected){
        logTask=S.task;lastLogId=0;
        logBox=h("div",{class:"ws-log",testid:"ws-log"});
        panel.replaceChildren(h("h4",{}, "#"+S.task+" · "+(document.documentElement.lang==="ar"?"الأحدث أولاً":"Newest first")),logBox);
      }
      const box=logBox, task=S.task;
      const ev=await api("GET","/api/tasks/"+task+"/events?after="+lastLogId);
      if(box!==logBox || task!==S.task || activeTab!=="logs")return;
      for(const e of ev){
        if(e.id<=lastLogId)continue;
        lastLogId=e.id;
        box.prepend(h("div",{class:"ws-ev k-"+e.kind},
          h("span",{class:"muted small"},fmt(e.ts)+" "),h("b",{},e.kind)," ",
          h("code",{},e.kind==="observation" ? e.data.tool+": "+(e.data.output||"").slice(0,1500) : JSON.stringify(e.data).slice(0,1500))));
      }
    }
    async function contextTab() {
      const [p, tr] = await Promise.all([api("GET", `/api/projects/${pid}`), api("GET", `/api/projects/${pid}/ws/tree`)]);
      if (activeTab !== "context") return;
      const docs = tr.files.filter((f) => f.path.startsWith("docs/"));
      panel.replaceChildren(h("p", {}, h("b", {}, p.name), ` · ${p.scenario} · ${p.automation_mode}`), p.description ? h("p", { dir: "auto" }, p.description) : null,
        p.knowledge ? h("p", { class: "muted" }, `Index: ${p.knowledge.files} files, ${p.knowledge.lines} lines, ${p.knowledge.symbols} symbols`) : null,
        h("h4", {}, tr("Requirements, stories, tests and decisions (traceability documents)")),
        docs.length ? h("ul", { class: "ws-list" }, docs.map((f) => h("li", {}, A({ onclick: () => guarded(() => openFile(f.path)) }, f.path)))) : h("p", { class: "empty" }, t("no_data")));
    }
    const run = runPanel({ pid, marks, files: () => S.paths, current: () => S.file, open: openFile, alive: () => live.el.isConnected, ask: chatOk ? askCode : null, changed: () => drawSees(),
      save: async () => { for (const f of files.values()) if (dirty(f) && !await save(f)) throw new Error(t("ws_conflict")); },
      marked: (file) => { const f = files.get(file); if (f && f.ed) f.ed.lines(); },
      now: (file, line) => { S.stand = file ? { file, line } : null; if (S.ed) S.ed.stand(file === S.file ? line : 0); } });
    const runTab = async () => { panel.replaceChildren(run.el); await run.load(); };
    const count = h("span", { class: "tab-count", hidden: true });
    const more = workspacePanels({ pid, open: openFile, count: (n) => { count.hidden = !n; count.textContent = num(n); }, found: (rows) => { S.problems = rows; for (const f of files.values()) if (f.ed) f.ed.problems(rows.filter((p) => p.file === f.path)); }, again: () => show(activeTab) });
    const draw = (key) => async () => { const parts = await more[key](); if (activeTab === key) panel.replaceChildren(...parts); };
    const TABS = { run: ["rn_tab", runTab], problems: ["wp_problems", draw("problems")], terminal: ["ws_terminal", terminalTab], changes: ["ws_changes", changesTab], git: ["wp_git", draw("git")],
      tasks: ["ws_tasks", tasksTab], trace: ["wp_trace", draw("trace")], logs: ["ws_logs", logsTab], context: ["ws_context", contextTab] };
    /* A row of tabs: arrow keys move, the chosen one is marked for screen readers. */
    const tabRow = (row, choose) => row.addEventListener("keydown", (e) => {
      const all = [...row.querySelectorAll("[role=tab]")], at = all.indexOf(document.activeElement), by = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (at < 0 || !by) return;
      const next = all[(at + (document.documentElement.dir === "rtl" ? -by : by) + all.length) % all.length]; next.focus(); choose(next.dataset.k);
    });
    const mark = (row, key) => row.querySelectorAll("[role=tab]").forEach((b) => { b.setAttribute("aria-selected", String(b.dataset.k === key)); b.tabIndex = b.dataset.k === key ? 0 : -1; });
    function show(key) { activeTab = key; mark(tabs, key); return guarded(TABS[key][1]); }
    tabs.append(...Object.entries(TABS).map(([k, [word]]) => h("button", { type: "button", role: "tab", "data-k": k, testid: `ws-tab-${k}`, onclick: () => show(k) }, t(word), k === "problems" ? count : null)));
    tabRow(tabs, show);

    // ---------------- right side: assistant, agents, structure of the open file ----------------
    const RIGHT = { chat: ["ws_assistant", chat], agents: ["ws_agents", h("div", { class: "ws-agents" }, live.el, progress.el)], structure: ["ws_structure", side] };
    const rightTabs = h("div", { class: "tabs", role: "tablist", "aria-label": t("ws_assistant") }), rightBox = h("div", { class: "ws-right-body" }, Object.values(RIGHT).map(([, el]) => el));
    const showRight = (key) => { mark(rightTabs, key); Object.entries(RIGHT).forEach(([k, [, el]]) => { el.hidden = k !== key; }); };
    rightTabs.append(...Object.entries(RIGHT).map(([k, [word]]) => h("button", { type: "button", role: "tab", "data-k": k, testid: `ws-side-${k}`, onclick: () => showRight(k) }, t(word))));
    tabRow(rightTabs, showRight); showRight("chat");

    body.replaceChildren(busy, h("div", { class: "ide" },
      h("section", { class: "ws-left", "aria-label": t("ws_files") }, h("div", { class: "ide-head" }, h("h3", {}, t("ws_files")), write ? h("button", { class: "btn small", testid: "ws-new-file-button", onclick: newFile }, t("ws_new_file")) : null), h("div", { class: "row ws-find" }, q, mode), results, tree),
      h("section", { class: "ws-center", "aria-label": t("code") }, edTabs, edHead, edBox),
      h("section", { class: "ws-bottom", "aria-label": t("ws_output") }, tabs, panel),
      h("section", { class: "ws-right", "aria-label": t("ws_assistant") }, rightTabs, rightBox)));
    drawTabs();
    // Files that were open before the person went to another page come back, with the text that was not saved.
    for (const f of before ? before.values() : []) { const x = { path: f.path, info: f.info, sha: f.sha, ed: null }; files.set(f.path, x); if (f.ed) { x.keep = true; await edit(x, f.ed.text, f.saved); Object.assign(x, { neat: f.neat, stored: f.stored, keep: f.keep }); } }
    kept.set(owner, files);
    await Promise.all([loadTree(), progress.update(), live.update()]);
    await loadConvs();
    if (files.size) await guarded(() => openFile((before.last && files.has(before.last) ? before.last : [...files.keys()][0]))); else showNothing();
    if (!activeTab) show("run");
    guarded(more.problems);
    every(5000, async () => {
      if (!progress.el.isConnected) return;
      await progress.update();
      if(activeTab==="logs")await logsTab();
    });
    every(5000, async () => { if (live.el.isConnected) await loadTree(); });
  }, null, { all: overview });
})();
