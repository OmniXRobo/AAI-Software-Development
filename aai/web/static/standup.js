/* AI Stand-Up Meetings, Blocker Management, Agent Identity Manager and Notifications.
   Uses the helpers app.js exposes on window.AAI. DOM is built with textContent only (no innerHTML with data).
   Spoken replies use the Windows voices installed on the PC through the browser's speech engine; only voices that
   report localService (offline) are used, and the page says so when no offline voice exists for a language. */
(() => {
  "use strict";
  const A = window.AAI;
  const { h, api, t, tr, label, confirmed, ask, rowOpens, show, readable, empty, pill, fmt, toast, guarded, table, projectPicker, voiceInput, can, every, route, PAGES } = A;

  Object.assign(window.I18N.en, {
    g_meetings: "Meetings & Team", standup: "AI Stand-Up Meetings", blockers: "Blocker Management",
    identities: "Agent Identity Manager", notifications: "Notifications",
    su_new: "Prepare a meeting", su_kind: "Meeting type", su_lang: "Meeting language", su_prepare: "Prepare meeting",
    su_async: "Produce asynchronous report", su_history: "Meeting history", su_sprints: "Sprints", su_new_sprint: "New sprint",
    su_schedules: "Stand-up schedule", su_time: "Time (HH:MM)", su_tz: "Time zone", su_days: "Working days (0=Mon ... 6=Sun)",
    su_add_schedule: "Add schedule", su_open_items: "Open action items", su_start: "Start meeting", su_next: "Next turn",
    su_skip: "Skip", su_pause: "Pause", su_resume: "Resume", su_end: "End meeting", su_transcript: "Transcript",
    su_scrum: "AI Scrum Master", su_ask: "Ask", su_ask_target: "Ask", su_all: "All agents", su_question: "Ask a follow-up question",
    su_instruct: "Give an instruction", su_action: "Instruction", su_run: "Apply", su_items: "Action items",
    su_minutes: "Minutes", su_approve: "Approve minutes", su_publish: "Publish action items to TFS", su_memory: "Changes since the previous stand-up",
    su_baseline: "First stand-up of this project: no previous meeting to compare with.", su_speak: "Read replies aloud",
    su_voice_none: "No offline voice installed for this language on this PC", su_voice_using: "Offline voice",
    su_evidence: "Where this comes from", su_details: "Details for the team", su_tell: "Say what is needed. AAI carries it out.", su_task: "Work item", su_no_tasks: "There is no work item for this now.", su_day_note: "The daily meeting is about yesterday and today: what was done, what is being done now, which problems there were, and what help is needed from people.",
    su_m_done: "Finished since the last meeting", su_m_new: "New problems", su_m_solved: "Problems that were solved", su_m_wait: "Still waiting for", su_m_again: "Open for three meetings or longer", su_nothing: "Nothing",
    su_st_speaking: "Speaking", su_st_facilitating: "Leads the meeting", su_st_waiting: "Waits for help", su_st_running: "Working", su_st_completed: "Finished work", su_st_queued: "Starts next", su_st_idle: "Nothing to do", su_st_muted: "Muted",
    su_a_prioritize: "Do a work item earlier or later", su_a_retry: "Try a work item again", su_a_pause: "Pause a work item", su_a_resume: "Continue a paused work item", su_a_remind: "Remind a person", su_a_action_item: "Note something to do", su_a_assign: "Give an agent new work", su_a_change_request: "Ask for a change",
    su_f_priority: "How urgent (1 = first, 9 = last)", su_f_recipient_type: "Remind a", su_f_recipient: "Who", su_f_text: "What", su_f_owner_type: "Who does it: a", su_f_owner: "Name", su_f_due_date: "Until", su_f_related: "About work item (optional)", su_f_agent_id: "Agent", su_f_title: "Short title", su_f_instructions: "What to do", su_f_pipeline_id: "Delivery", su_f_description: "What should change",
    su_select: "Speak next", su_mute: "Mute", su_unmute: "Unmute", su_ai: "AI", su_elapsed: "Elapsed",
    su_facts_note: "Agents report only what the execution history records. Each statement lists its evidence.",
    su_remaining: "items left", su_show: "Show", bl_sync: "Refresh from live state", bl_chain: "Dependency chain",
    bl_new: "Record a blocker", bl_resolve: "Resolve", bl_evidence: "How was it resolved?", bl_root: "Root blocker",
    id_example: "Apply the example team (Adam, Sarah, Alex...)", id_edit: "Edit identity", id_reset: "Reset",
    id_note: "Every identity is shown as an AI agent. The internal agent id, tools and permissions do not change here.",
    nt_read: "Mark read",
  });
  Object.assign(window.I18N.ar, {
    g_meetings: "الاجتماعات والفريق", standup: "اجتماعات الوقوف بالذكاء الاصطناعي", blockers: "إدارة العوائق",
    identities: "إدارة هويات الوكلاء", notifications: "الإشعارات",
    su_new: "تحضير اجتماع", su_kind: "نوع الاجتماع", su_lang: "لغة الاجتماع", su_prepare: "تحضير الاجتماع",
    su_async: "إنشاء تقرير غير متزامن", su_history: "سجل الاجتماعات", su_sprints: "السبرنتات", su_new_sprint: "سبرنت جديد",
    su_schedules: "جدول الاجتماع اليومي", su_time: "الوقت (HH:MM)", su_tz: "المنطقة الزمنية", su_days: "أيام العمل (0=الاثنين ... 6=الأحد)",
    su_add_schedule: "إضافة جدول", su_open_items: "بنود العمل المفتوحة", su_start: "بدء الاجتماع", su_next: "الدور التالي",
    su_skip: "تخطي", su_pause: "إيقاف مؤقت", su_resume: "استئناف", su_end: "إنهاء الاجتماع", su_transcript: "النص",
    su_scrum: "مدير سكرم بالذكاء الاصطناعي", su_ask: "اسأل", su_ask_target: "اسأل", su_all: "جميع الوكلاء", su_question: "اطرح سؤال متابعة",
    su_instruct: "إعطاء تعليمات", su_action: "التعليمات", su_run: "تنفيذ", su_items: "بنود العمل",
    su_minutes: "المحضر", su_approve: "اعتماد المحضر", su_publish: "نشر بنود العمل في TFS", su_memory: "التغييرات منذ الاجتماع السابق",
    su_baseline: "أول اجتماع لهذا المشروع: لا يوجد اجتماع سابق للمقارنة.", su_speak: "قراءة الردود بصوت مسموع",
    su_voice_none: "لا يوجد صوت غير متصل مثبت لهذه اللغة على هذا الجهاز", su_voice_using: "الصوت المحلي",
    su_evidence: "مصدر هذه المعلومة", su_details: "تفاصيل للفريق", su_tell: "اذكر المطلوب وسينفذه النظام.", su_task: "بند العمل", su_no_tasks: "لا يوجد بند عمل مناسب الآن.", su_day_note: "يتناول الاجتماع اليومي أمس واليوم: ما تم إنجازه، وما يجري الآن، والمشكلات، والمساعدة المطلوبة من الأشخاص.",
    su_m_done: "ما تم إنجازه منذ الاجتماع السابق", su_m_new: "مشكلات جديدة", su_m_solved: "مشكلات تم حلها", su_m_wait: "ما زال ينتظر", su_m_again: "مفتوحة منذ ثلاثة اجتماعات أو أكثر", su_nothing: "لا شيء",
    su_st_speaking: "يتحدث", su_st_facilitating: "يدير الاجتماع", su_st_waiting: "ينتظر المساعدة", su_st_running: "يعمل", su_st_completed: "أنجز عمله", su_st_queued: "يبدأ لاحقاً", su_st_idle: "لا عمل لديه", su_st_muted: "مكتوم",
    su_a_prioritize: "تقديم بند عمل أو تأخيره", su_a_retry: "إعادة محاولة بند عمل", su_a_pause: "إيقاف بند عمل مؤقتاً", su_a_resume: "متابعة بند عمل متوقف", su_a_remind: "تذكير شخص", su_a_action_item: "تدوين أمر مطلوب", su_a_assign: "إسناد عمل جديد إلى وكيل", su_a_change_request: "طلب تغيير",
    su_f_priority: "الأولوية (1 = أولاً، 9 = أخيراً)", su_f_recipient_type: "تذكير", su_f_recipient: "من", su_f_text: "ماذا", su_f_owner_type: "المنفذ", su_f_owner: "الاسم", su_f_due_date: "حتى", su_f_related: "بخصوص بند العمل (اختياري)", su_f_agent_id: "الوكيل", su_f_title: "عنوان قصير", su_f_instructions: "المطلوب", su_f_pipeline_id: "مسار التسليم", su_f_description: "ما الذي يجب تغييره",
    su_select: "يتحدث التالي", su_mute: "كتم", su_unmute: "إلغاء الكتم", su_ai: "ذكاء اصطناعي", su_elapsed: "المدة",
    su_facts_note: "يعرض الوكلاء فقط ما يسجله سجل التنفيذ، ويذكر كل بيان دليله.",
    su_remaining: "بنود متبقية", su_show: "عرض", bl_sync: "تحديث من الحالة الفعلية", bl_chain: "سلسلة الاعتماد",
    bl_new: "تسجيل عائق", bl_resolve: "حل", bl_evidence: "كيف تم الحل؟", bl_root: "العائق الجذري",
    id_example: "تطبيق فريق المثال (آدم، سارة، أليكس...)", id_edit: "تعديل الهوية", id_reset: "إعادة تعيين",
    id_note: "تظهر كل هوية كوكيل ذكاء اصطناعي. لا يتغير معرف الوكيل الداخلي أو أدواته أو صلاحياته هنا.",
    nt_read: "تمت القراءة",
  });

  const ICON = { users: "\u{1F465}", clipboard: "\u{1F4CB}", network: "\u{1F310}", code: "\u{1F4BB}", database: "\u{1F5C4}",
    checklist: "✅", plug: "\u{1F50C}", shield: "\u{1F6E1}", chart: "\u{1F4CA}", palette: "\u{1F3A8}", rocket: "\u{1F680}",
    book: "\u{1F4D8}", headset: "\u{1F3A7}", cpu: "\u{1F9E0}", gauge: "\u{1F4C8}", map: "\u{1F5FA}", flag: "\u{1F3C1}", bot: "\u{1F916}", "": "\u{1F916}" };
  const avatar = (c) => c.avatar ? h("img", { class: "su-avatar", src: c.avatar, alt: "" }) : h("span", { class: "su-avatar", "aria-hidden": "true" }, ICON[c.icon] || ICON.bot);

  // ---------------- offline text-to-speech ----------------
  const MALE = /david|mark|guy|naayf|hamed|james|george|richard|ravi|shakir/i;
  const FEMALE = /zira|hazel|susan|hoda|salma|aria|jenny|heera|linda|catherine/i;
  function offlineVoice(lang, gender) {
    if (!("speechSynthesis" in window)) return null;
    const voices = speechSynthesis.getVoices().filter((v) => v.localService && v.lang.toLowerCase().startsWith(lang));
    if (!voices.length) return null;
    const rx = gender === "female" ? FEMALE : gender === "male" ? MALE : null;
    return (rx && voices.find((v) => rx.test(v.name))) || voices[0];
  }
  // Server voices (Piper, bundled engine) first; installed Windows voices as a fallback.
  let ttsP = null;
  const ttsStatus = () => (ttsP = ttsP || api("GET", "/api/voice/tts").catch(() => ({ available: false, languages: [], voices: [] })));
  const queue = [];
  let playing = false;
  async function playNext() {
    if (playing || !queue.length) return;
    playing = true;
    const job = queue.shift();
    const done = () => { playing = false; playNext(); };
    try {
      const r = await fetch("/api/voice/speak", { method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": A.S.csrf }, body: JSON.stringify(job) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).message || `HTTP ${r.status}`);
      const url = URL.createObjectURL(await r.blob());
      const audio = new Audio(url);
      audio.onended = audio.onerror = () => { URL.revokeObjectURL(url); done(); };
      await audio.play();
    } catch (e) { toast(e.message, true); done(); }
  }
  async function speak(text, lang, ident) {
    const st = await ttsStatus();
    if (st.available && st.languages.includes(lang)) {
      queue.push({ text: text.slice(0, 1500), language: lang, agent_id: ident ? ident.agent_id : null });
      playNext();
      return true;
    }
    const v = offlineVoice(lang, ident && ident.gender);
    if (!v) return false;
    const u = new SpeechSynthesisUtterance(text);
    u.voice = v; u.lang = v.lang; u.rate = (ident && ident.speaking_rate) || 1;
    speechSynthesis.speak(u);
    return true;
  }
  async function voiceLabel(lang) {
    const st = await ttsStatus();
    const sv = st.available && st.voices.filter((v) => v.lang === lang);
    if (sv && sv.length) return `${t("su_voice_using")}: ${sv.map((v) => `${v.name}${v.gender ? " (" + v.gender + ")" : ""}`).join(", ")}`;
    const v = offlineVoice(lang);
    return v ? `${t("su_voice_using")}: ${v.name} (Windows)` : t("su_voice_none");
  }

  // ---------------- stand-up overview ----------------
  PAGES.standup = async (page, arg) => {
    if (arg) return A.projectScope(page, (pid, body) => meetingRoom(body, Number(arg)), { wanted: (await api("GET", `/api/meetings/${Number(arg)}`)).project_id });
    return projectPicker(page, async (pid, body) => {
      const d = await api("GET", `/api/projects/${pid}/standup`);
      const run = can("standup.run");
      const parts = [];
      if (run) {
        const kind = h("select", { testid: "su-kind" }, Object.entries(d.kinds).map(([k, v]) => h("option", { value: k }, v)));
        const lang = h("select", { testid: "su-lang" }, [["en", "English"], ["ar", "العربية"], ["bilingual", "English + العربية"]].map(([k, v]) => h("option", { value: k }, v)));
        parts.push(h("div", { class: "card", testid: "su-new" }, h("h3", {}, t("su_new")),
          d.active_sprint ? h("p", { class: "muted" }, `${d.active_sprint.name}: ${d.active_sprint.start_date} → ${d.active_sprint.end_date}`) : null,
          h("p", { class: "muted" }, t("su_day_note")),
          h("div", { class: "two" }, h("label", {}, h("span", {}, t("su_kind")), kind), h("label", {}, h("span", {}, t("su_lang")), lang)),
          h("div", { class: "row" },
            h("button", { class: "btn primary", testid: "su-prepare", onclick: () => guarded(async () => {
              const m = await api("POST", `/api/projects/${pid}/standup/meetings`, { kind: kind.value, language: lang.value });
              location.hash = `#/standup/${m.id}`; }) }, t("su_prepare")),
            h("button", { class: "btn", testid: "su-async", onclick: () => guarded(async () => {
              const m = await api("POST", `/api/projects/${pid}/standup/async-report`, { language: lang.value });
              location.hash = `#/standup/${m.id}`; }) }, t("su_async")))));
      }
      parts.push(h("div", { class: "card", testid: "su-history" }, h("h3", {}, t("su_history")),
        table(["id", "kind", "title", "status", "language", "organizer", "created_at", "minutes_status"],
          d.meetings.map((m) => ({ ...m, created_at: fmt(m.created_at) })), (m) => { location.hash = `#/standup/${m.id}`; }, "su-history-table")));
      parts.push(h("div", { class: "card", testid: "su-items" }, h("h3", {}, t("su_open_items")),
        itemsTable(d.action_items, run)));
      if (run) {
        const sn = h("input", { placeholder: "Sprint 12", testid: "sprint-name" }), sg = h("input", { placeholder: label("goal"), testid: "sprint-goal" });
        const s1 = h("input", { type: "date", testid: "sprint-start" }), s2 = h("input", { type: "date", testid: "sprint-end" });
        parts.push(h("div", { class: "card", testid: "su-sprints" }, h("h3", {}, t("su_sprints")),
          table(["id", "name", "goal", "start_date", "end_date", "status"], d.sprints),
          h("div", { class: "two" }, [["name", sn], ["goal", sg], ["start_date", s1], ["end_date", s2]].map(([k, el]) => h("label", {}, h("span", {}, label(k)), el))),
          h("button", { class: "btn", testid: "sprint-create", onclick: () => guarded(async () => {
            await api("POST", `/api/projects/${pid}/sprints`, { name: sn.value, goal: sg.value, start_date: s1.value, end_date: s2.value }); route(); }) }, t("su_new_sprint"))));
        const tm = h("input", { value: "09:00", testid: "sched-time" }), tz = h("input", { value: "Asia/Dubai", testid: "sched-tz" });
        const days = h("input", { value: "0,1,2,3,6", testid: "sched-days" });
        parts.push(h("div", { class: "card", testid: "su-schedules" }, h("h3", {}, t("su_schedules")),
          table(["id", "time_of_day", "timezone", "weekdays", "language", "recipients", "next_run_at", "auto_report"],
            d.schedules.map((s) => ({ ...s, next_run_at: fmt(s.next_run_at) }))),
          h("div", { class: "two" }, h("label", {}, h("span", {}, t("su_time")), tm), h("label", {}, h("span", {}, t("su_tz")), tz)),
          h("label", {}, h("span", {}, t("su_days")), days),
          h("button", { class: "btn", testid: "sched-create", onclick: () => guarded(async () => {
            await api("POST", `/api/projects/${pid}/standup/schedules`, { time_of_day: tm.value, timezone: tz.value,
              weekdays: days.value.split(",").map((x) => Number(x.trim())).filter((x) => !Number.isNaN(x)) }); route(); }) }, t("su_add_schedule"))));
      }
      body.replaceChildren(...parts);
    });
  };

  function itemsTable(items, run) {
    if (!items.length) return h("p", { class: "empty" }, t("no_data"));
    return h("div", { class: "table-wrap" }, h("table", { testid: "su-items-table" },
      h("thead", {}, h("tr", {}, ["id", "text", "owner", "due_date", "status", "related", "tfs_id", ""].map((c) => h("th", {}, label(c))))),
      h("tbody", {}, items.map((i) => h("tr", {}, h("td", {}, i.id), h("td", { dir: "auto" }, i.text), h("td", {}, `${i.owner_type}: ${i.owner}`),
        h("td", {}, i.due_date || ""), h("td", {}, pill(i.status)), h("td", {}, i.related || ""), h("td", {}, i.tfs_id ? `#${i.tfs_id}` : ""),
        h("td", {}, run && i.status === "open" ? h("button", { class: "btn small", testid: `item-done-${i.id}`, onclick: () => guarded(async () => {
          await api("POST", `/api/action-items/${i.id}/status`, { status: "done" }); route(); }) }, t("dp_done")) : ""))))));
  }

  // ---------------- meeting room (matches the stand-up mockup) ----------------
  async function meetingRoom(page, mid) {
    let m = await api("GET", `/api/meetings/${mid}`);
    const run = can("standup.run");
    const ids = Object.fromEntries((await api("GET", "/api/agents/identities")).map((i) => [i.agent_id, i]));
    let spoken = m.turns.length ? m.turns[m.turns.length - 1].id : 0;
    const speakBox = h("input", { type: "checkbox", testid: "su-speak" });
    const showLang = h("select", { testid: "su-show-lang" }, (m.language === "bilingual" ? ["en", "ar"] : [m.language]).map((l) => h("option", { value: l }, l === "ar" ? "العربية" : "English")));
    const voiceNote = h("span", { class: "muted small", testid: "su-voice-note" });
    const header = h("div", { class: "su-header", testid: "su-header" });
    const grid = h("div", { class: "su-grid", testid: "su-cards" });
    const log = h("div", { class: "su-log", testid: "su-transcript", "aria-live": "polite" });
    const controls = h("div", { class: "row su-controls", testid: "su-controls" });
    const items = h("div");
    const memory = h("div", { class: "card", testid: "su-memory" });

    const updateVoiceNote = () => { voiceLabel(showLang.value).then((x) => { voiceNote.textContent = x; }); };
    if ("speechSynthesis" in window) speechSynthesis.onvoiceschanged = updateVoiceNote;
    showLang.addEventListener("change", () => { updateVoiceNote(); draw(m); });

    const ctl = (op, body) => guarded(async () => { m = await api("POST", `/api/meetings/${mid}/control/${op}`, body); draw(m); });
    function draw(mv) {
      const elapsed = mv.started_at ? Math.max(0, Math.round(((mv.ended_at ? new Date(mv.ended_at) : new Date()) - new Date(mv.started_at)) / 1000) - mv.paused_seconds) : 0;
      header.replaceChildren(h("div", {}, h("div", { class: "su-title" }, mv.title),
        h("div", { class: "su-sub" }, `${mv.kind_label}${mv.sprint ? " · " + mv.sprint.name : ""} · ${mv.period_start ? fmt(mv.period_start) : t("su_baseline")} → ${fmt(mv.period_end)}`)),
        h("div", { class: "su-head-right" }, pill(mv.status), h("span", {}, `${t("su_elapsed")} ${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")}`),
          h("span", {}, `${mv.remaining} ${t("su_remaining")}`)));
      grid.replaceChildren(...mv.cards.map((c) => h("div", { class: `su-card st-${c.status}`, testid: `su-card-${c.agent_id}` },
        avatar(c), h("div", { class: "su-name" }, c.name, h("span", { class: "su-ai" }, t("su_ai"))), h("div", { class: "su-role" }, c.role),
        h("div", { class: "su-status" }, h("span", { class: "dot" }), t(`su_st_${c.status}`)), c.detail ? h("div", { class: "su-detail" }, c.detail) : null,
        run && mv.status === "live" && c.agent_id !== "scrum_master" ? h("div", { class: "row" },
          h("button", { class: "btn small", testid: `su-select-${c.agent_id}`, onclick: () => ctl("select", { agent_id: c.agent_id }) }, t("su_select")),
          h("button", { class: "btn small", testid: `su-mute-${c.agent_id}`, onclick: () => ctl(mv.muted.includes(c.agent_id) ? "unmute" : "mute", { agent_id: c.agent_id }) },
            mv.muted.includes(c.agent_id) ? t("su_unmute") : t("su_mute"))) : null)));
      const lang = showLang.value, shown = new Set([...log.querySelectorAll("details[open]")].map((x) => x.dataset.turn));
      log.replaceChildren(...mv.turns.filter((x) => x.language === lang || x.speaker_type !== "agent").map((x) =>
        h("div", { class: `su-turn ${x.speaker_type}`, testid: `su-turn-${x.id}` },
          h("div", { class: "su-turn-head" }, h("b", {}, x.speaker_name), x.speaker_type === "agent" ? h("span", { class: "su-ai" }, t("su_ai")) : null,
            h("span", { class: "muted small" }, ` ${x.topic_label || x.topic} · ${fmt(x.ts)}`)),
          h("div", { dir: "auto" }, x.text),
          x.evidence.length ? h("details", { class: "muted small", "data-turn": x.id, open: shown.has(String(x.id)) }, h("summary", {}, t("su_evidence")), x.evidence.join(" · ")) : null)));
      log.scrollTop = log.scrollHeight;
      if (A.voice && A.voice.meetingActive(mid)) A.voice.meetingSpeak(mid, spoken);  // voice meeting: each agent's own server voice
      else if (speakBox.checked) {
        for (const x of mv.turns.filter((y) => y.id > spoken && y.speaker_type === "agent" && y.language === lang)) speak(x.text, lang, ids[x.speaker_id]);
      }
      spoken = mv.turns.length ? mv.turns[mv.turns.length - 1].id : spoken;
      const btn = (op, key, primary) => h("button", { class: `btn${primary ? " primary" : ""}`, testid: `su-${op}`, onclick: () => ctl(op) }, t(key));
      controls.replaceChildren(
        ...(run ? (mv.status === "ready" ? [btn("start", "su_start", true)] :
          mv.status === "live" ? [btn("next", "su_next", true), btn("skip", "su_skip"), btn("pause", "su_pause"), btn("end", "su_end")] :
          mv.status === "paused" ? [btn("resume", "su_resume", true), btn("end", "su_end")] : []) : []),
        h("label", { class: "inline" }, speakBox, " ", t("su_speak")), showLang, voiceNote);
      items.replaceChildren(itemsTable(mv.action_items, run));
      paneBox.classList.toggle("hidden", !["live", "paused"].includes(mv.status));
      minutesCard(mv);
    }

    // ask / instruct
    const target = h("select", { testid: "su-ask-target" }, h("option", { value: "all" }, t("su_all")),
      m.cards.filter((c) => c.agent_id !== "scrum_master").map((c) => h("option", { value: c.agent_id }, c.name)));
    const q = h("textarea", { rows: 2, placeholder: t("su_question"), testid: "su-question" });
    const ACTIONS = { prioritize: ["task_id", "priority"], retry: ["task_id"], pause: ["task_id"], resume: ["task_id"],
      remind: ["recipient_type", "recipient", "text"], action_item: ["text", "owner_type", "owner", "due_date", "related"],
      assign: ["agent_id", "title", "instructions", "priority"], change_request: ["pipeline_id", "title", "description"] };
    const action = h("select", { testid: "su-action" }, Object.keys(ACTIONS).map((k) => h("option", { value: k }, t(`su_a_${k}`))));
    const fields = h("div", { class: "two" });
    const inputs = {};
    // Work is chosen by its name. Each instruction offers the work it can be used for.
    const FITS = { prioritize: ["queued", "paused", "waiting_approval", "blocked"], retry: ["failed", "blocked", "cancelled"], pause: ["running", "queued"], resume: ["paused"] };
    const tasks = run ? await api("GET", `/api/tasks?project_id=${m.project_id}&view=list`) : [], pipes = run ? await api("GET", `/api/pipelines?project_id=${m.project_id}`) : [];
    const pick = (k, rows) => h("select", { testid: `su-arg-${k}` }, rows.map(([v, name]) => h("option", { value: v }, name)));
    const drawFields = () => {
      const fits = tasks.filter((x) => (FITS[action.value] || []).includes(x.status));
      const input = (k) => {
        if (k === "task_id") return pick(k, fits.map((x) => [x.id, `#${x.id} ${x.title}`]));
        if (k === "pipeline_id") return pick(k, pipes.map((x) => [x.id, x.title]));
        if (k === "agent_id") return pick(k, Object.values(ids).map((i) => [i.agent_id, `${i.display_name} (${i.role_title})`]));
        if (k === "owner_type") return pick(k, ["user", "role", "agent"].map((o) => [o, label(o)]));
        if (k === "recipient_type") return pick(k, ["role", "user"].map((o) => [o, label(o)]));
        if (k === "instructions" || k === "description") return h("textarea", { rows: 2, testid: `su-arg-${k}` });
        return h("input", { testid: `su-arg-${k}`, ...(k === "priority" ? { type: "number", min: 1, max: 9, value: action.value === "prioritize" ? 1 : 5 } : { type: k === "due_date" ? "date" : "text" }) });
      };
      fields.replaceChildren(...ACTIONS[action.value].map((k) => { inputs[k] = input(k); return h("label", {}, h("span", {}, t(k === "task_id" ? "su_task" : `su_f_${k}`)), inputs[k]); }),
        ACTIONS[action.value].includes("task_id") && !fits.length ? h("p", { class: "muted small" }, t("su_no_tasks")) : "");
    };
    action.addEventListener("change", drawFields); drawFields();
    const pane = [];
    const paneBox = h("div");
    if (run) pane.push(h("div", { class: "card", testid: "su-ask" }, h("h3", {}, t("su_question")), h("div", { class: "row" }, h("span", {}, t("su_ask_target")), target),
      voiceInput(q, { bind_type: "meeting", bind_id: mid, project_id: m.project_id, mode: "meeting", language: m.language === "bilingual" ? null : m.language, get: () => ({ after_turn: spoken, language: showLang.value }) }), q, h("button", { class: "btn primary", testid: "su-ask-send", onclick: () => guarded(async () => {
        if (!q.value.trim()) return;
        m = await api("POST", `/api/meetings/${mid}/ask`, { question: q.value, target: target.value }); q.value = ""; draw(m); }) }, t("su_ask"))),
    h("div", { class: "card", testid: "su-instruct" }, h("h3", {}, t("su_instruct")), h("p", { class: "muted small" }, t("su_tell")), h("label", {}, h("span", {}, t("su_action")), action), fields,
      h("button", { class: "btn", testid: "su-instruct-send", onclick: () => guarded(async () => {
        const args = {};
        for (const [k, el] of Object.entries(inputs)) if (ACTIONS[action.value].includes(k) && el.value !== "") args[k] = /^(task_id|priority|pipeline_id)$/.test(k) ? Number(el.value) : el.value;
        const r = await api("POST", `/api/meetings/${mid}/instruct`, { action: action.value, args });
        toast(r.result); m = r.meeting; draw(m); }) }, t("su_run"))));

    const minutes = h("div", { class: "card", testid: "su-minutes" });
    function minutesCard(mv) {
      minutes.classList.toggle("hidden", !["ended", "reported"].includes(mv.status));
      if (!["ended", "reported"].includes(mv.status)) { minutes.replaceChildren(); return; }
      const dl = (fmtx, lang) => h("a", { class: "btn small", href: `/api/meetings/${mid}/minutes.${fmtx}?lang=${lang}`, testid: `su-dl-${fmtx}-${lang}` }, `${fmtx.toUpperCase()} ${lang}`);
      minutes.replaceChildren(h("h3", {}, t("su_minutes"), " ", pill(mv.minutes_status)),
        h("div", { class: "row" }, dl("html", "en"), dl("html", "ar"), dl("html", "bilingual"), dl("pdf", "en"), dl("pdf", "ar"), dl("csv", "en")),
        run ? h("div", { class: "row" },
          mv.minutes_status === "draft" ? h("button", { class: "btn", testid: "su-approve", onclick: () => guarded(async () => {
            await api("POST", `/api/meetings/${mid}/minutes/approve`); m = await api("GET", `/api/meetings/${mid}`); draw(m); }) }, t("su_approve")) : null,
          mv.minutes_status === "approved" ? h("button", { class: "btn", testid: "su-publish", onclick: () => guarded(async () => {
            const r = await api("POST", `/api/meetings/${mid}/publish-tfs`);
            toast(r.results.map((x) => `#${x.id}: ${x.result}${x.tfs_id ? " (TFS " + x.tfs_id + ")" : ""}`).join("; ") || t("no_data"));
            m = await api("GET", `/api/meetings/${mid}`); draw(m); }) }, t("su_publish")) : null) : null);
    }

    const cmp = await api("GET", `/api/meetings/${mid}/compare`);
    const said = (key, rows) => h("li", {}, h("b", {}, `${t(key)}: `), rows.length ? rows.map((x, i) => [i ? "; " : "", h("span", { dir: "auto" }, x)]) : t("su_nothing"));
    memory.append(h("details", {}, h("summary", {}, t("su_memory")), cmp.baseline ? h("p", { class: "muted" }, t("su_baseline")) : h("ul", {},
      said("su_m_done", cmp.completed_since.map((c) => c.title)), said("su_m_new", cmp.new_blockers.map((x) => x.description)),
      said("su_m_solved", cmp.resolved_blockers.map((x) => x.description)), said("su_m_wait", cmp.still_waiting.map((w) => `${(ids[w.agent_id] || {}).display_name || label(w.agent_id)}: ${w.description}`)),
      cmp.repeated_blockers.length ? said("su_m_again", cmp.repeated_blockers.map((x) => x.description)) : null)));

    page.append(h("div", { class: "su-room", testid: "su-room" }, header, grid,
      h("div", { class: "su-main" }, h("div", { class: "card su-transcript-card" },
        h("h3", {}, `${(m.cards.find((c) => c.agent_id === "scrum_master") || {}).name || "Scrum Master"} — ${t("su_scrum")}`), log, controls), paneBox),
      minutes, h("div", { class: "card" }, h("h3", {}, t("su_items")), items), memory,
      h("p", { class: "muted small" }, t("su_facts_note"))));
    paneBox.append(...pane);
    updateVoiceNote();
    draw(m);
    every(5000, async () => { if (["live", "paused", "ready"].includes(m.status)) { m = await api("GET", `/api/meetings/${mid}`); draw(m); } });
  }

  // ---------------- blockers ----------------
  PAGES.blockers = (page) => projectPicker(page, async (pid, body) => {
    const list = await api("GET", `/api/projects/${pid}/blockers?sync=true`);
    const resolved = await api("GET", `/api/projects/${pid}/blockers?status=resolved`);
    const run = can("standup.run");
    const chainBox = h("div", { testid: "bl-chain" });
    const rows = list.map((b) => h("tr", {}, h("td", {}, b.id), h("td", { dir: "auto" }, b.description), h("td", {}, b.agent_name || ""),
      h("td", {}, `${b.waiting_on_type}: ${b.waiting_on_name || b.waiting_on}`), h("td", {}, b.required_action), h("td", {}, pill(b.severity)),
      h("td", {}, `${b.waiting_hours} h`), h("td", {}, b.escalation_level),
      h("td", {}, h("button", { class: "btn small", testid: `bl-chain-${b.id}`, onclick: () => guarded(async () => {
        const c = await api("GET", `/api/blockers/${b.id}/chain`);
        chainBox.replaceChildren(h("div", { class: "card" }, h("h3", {}, t("bl_chain")),
          h("ol", {}, c.path.map((p) => h("li", {}, `#${p.id} ${p.agent_name || ""}: ${p.description}`))),
          h("p", {}, h("b", {}, `${t("bl_root")}: `), `${c.root.description} → ${c.root.required_action}`),
          c.cycle ? h("p", { class: "notice" }, tr("Circular dependency detected")) : null)); }) }, t("bl_chain")),
        run && b.manual ? h("button", { class: "btn small", testid: `bl-resolve-${b.id}`, onclick: () => guarded(async () => {
          const note = await ask(t("bl_evidence")); if (!note) return;
          await api("POST", `/api/blockers/${b.id}/resolve`, { note }); route(); }) }, t("bl_resolve")) : null)));
    const parts = [h("div", { class: "card", testid: "bl-open" }, h("h3", {}, t("blockers")),
      rows.length ? h("div", { class: "table-wrap" }, h("table", { testid: "bl-table" },
        h("thead", {}, h("tr", {}, ["id", "blocker", "agent", "waiting on", "required action", "severity", "waiting", "escalation", ""].map((c) => h("th", {}, label(c))))),
        h("tbody", {}, rows))) : h("p", { class: "empty" }, t("no_data"))), chainBox];
    if (run) {
      const desc = h("input", { testid: "bl-desc" }), wt = h("select", { testid: "bl-wtype" }, ["role", "user", "agent", "external", "infrastructure"].map((x) => h("option", { value: x }, label(x))));
      const wo = h("input", { testid: "bl-won" }), sev = h("select", { testid: "bl-sev" }, ["low", "medium", "high", "critical"].map((x) => h("option", { value: x }, label(x))));
      const ra = h("input", { testid: "bl-action" });
      parts.push(h("div", { class: "card", testid: "bl-new" }, h("h3", {}, t("bl_new")),
        h("div", { class: "two" }, h("label", {}, h("span", {}, label("description")), desc), h("label", {}, h("span", {}, label("waiting on type")), wt),
          h("label", {}, h("span", {}, label("waiting on")), wo), h("label", {}, h("span", {}, label("severity")), sev), h("label", {}, h("span", {}, label("required action")), ra)),
        h("button", { class: "btn", testid: "bl-create", onclick: () => guarded(async () => {
          await api("POST", `/api/projects/${pid}/blockers`, { description: desc.value, waiting_on_type: wt.value, waiting_on: wo.value, severity: sev.value, required_action: ra.value }); route(); }) }, t("bl_new"))));
    }
    parts.push(h("div", { class: "card" }, h("h3", {}, tr("Resolved")), table(["id", "description", "resolved_at", "resolution_evidence"], resolved.slice(0, 50))));
    body.replaceChildren(...parts);
  });

  // ---------------- agent identities ----------------
  PAGES.identities = async (page) => {
    const list = await api("GET", "/api/agents/identities");
    const tts = await ttsStatus();
    const manage = can("agents.manage");
    const editor = h("div", { testid: "id-editor" });
    const edit = (a) => {
      const f = {};
      const field = (k, el) => { f[k] = el; return h("label", {}, h("span", {}, label(k)), el); };
      const opt = (vals, cur) => vals.map((v) => h("option", { value: v, selected: v === cur }, label(v) || "—"));
      const file = h("input", { type: "file", accept: "image/png,image/jpeg", testid: "id-avatar" });
      let avatarData = a.avatar;
      file.addEventListener("change", () => { const r = new FileReader(); r.onload = () => { avatarData = r.result; }; if (file.files[0]) r.readAsDataURL(file.files[0]); });
      editor.replaceChildren(h("div", { class: "card", testid: `id-edit-${a.agent_id}` }, h("h3", {}, `${t("id_edit")}: ${a.agent_id}`),
        h("p", { class: "muted" }, t("id_note")),
        h("div", { class: "two" }, field("display_name", h("input", { value: a.display_name, testid: "id-name" })),
          field("role_title", h("input", { value: a.role_title, testid: "id-role" })), field("department", h("input", { value: a.department })),
          field("specialization", h("input", { value: a.specialization })),
          field("icon", h("select", { testid: "id-icon" }, opt(Object.keys(ICON), a.icon))), field("gender", h("select", {}, opt(["", "male", "female"], a.gender))),
          field("voice_id", h("select", { testid: "id-voice" }, opt(["", ...tts.voices.map((v) => v.id)], a.voice_id || ""))),
          field("language", h("select", {}, opt(["auto", "en", "ar"], a.language))), field("speaking_rate", h("input", { type: "number", step: "0.1", min: "0.5", max: "2", value: a.speaking_rate })),
          field("speaking_style", h("input", { value: a.speaking_style })), field("preferences", h("input", { value: a.preferences }))),
        h("label", {}, h("span", {}, tr("Picture (PNG or JPEG)")), file),
        h("div", { class: "row" }, h("button", { class: "btn primary", testid: "id-save", onclick: () => guarded(async () => {
          const patch = Object.fromEntries(Object.entries(f).map(([k, el]) => [k, k === "speaking_rate" ? Number(el.value) : el.value]));
          patch.avatar = avatarData || null;
          await api("PATCH", `/api/agents/identities/${a.agent_id}`, patch); toast(t("save")); route(); }) }, t("save")),
          h("button", { class: "btn", onclick: () => guarded(async () => { await api("POST", `/api/agents/identities/${a.agent_id}/reset`); route(); }) }, t("id_reset")),
          h("button", { class: "btn", testid: "id-voice-test", onclick: () => {
            const lang = a.language === "ar" ? "ar" : "en";
            speak(lang === "ar" ? `مرحباً، أنا ${a.display_name}` : `Hello, I am ${a.display_name}, ${a.role_title}.`, lang, a)
              .then((ok) => { if (!ok) toast(t("su_voice_none"), true); }); } }, `▶ ${label("voice")}`))));
    };
    page.append(h("div", { class: "card", testid: "id-list" }, h("p", { class: "muted" }, t("id_note")),
      manage ? h("div", { class: "row" }, h("button", { class: "btn", testid: "id-example", onclick: () => guarded(async () => {
        const r = await api("POST", "/api/agents/identities-example-team"); toast(`${r.applied.length}`); route(); }) }, t("id_example"))) : null,
      h("div", { class: "su-grid" }, list.map((a) => h("div", { class: `su-card${manage ? " clickable" : ""}`, testid: `id-card-${a.agent_id}`, ...(manage ? { ...rowOpens(() => { edit(a); editor.scrollIntoView({ block: "nearest" }); }), class: "su-card clickable", role: "button" } : {}) },
        avatar(a), h("div", { class: "su-name" }, a.display_name, h("span", { class: "su-ai" }, t("su_ai"))),
        h("div", { class: "su-role" }, a.role_title), h("div", { class: "muted small" }, a.agent_id))))), editor);
  };

  // ---------------- notifications ----------------
  PAGES.notifications = (page) => A.projectScope(page, notifications, { first: A.ALL_PROJECTS });
  async function notifications(pid, page) {
    const list = await api("GET", `/api/notifications${pid ? `?project_id=${pid}` : ""}`);
    page.append(h("div", { class: "card", testid: "nt-list" }, list.length ? h("div", { class: "table-wrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ["", "kind", "title", "body", "created_at", ""].map((c) => h("th", {}, label(c))))),
      h("tbody", {}, list.map((n) => h("tr", { class: n.read ? "muted" : "" }, h("td", {}, n.read ? "" : "●"), h("td", {}, n.kind),
        h("td", {}, n.link ? h("a", { href: n.link }, n.title) : n.title), h("td", { dir: "auto" }, n.body), h("td", {}, fmt(n.created_at)),
        h("td", {}, n.read ? "" : h("button", { class: "btn small", testid: `nt-read-${n.id}`, onclick: () => guarded(async () => {
          await api("POST", `/api/notifications/${n.id}/read`); route(); }) }, t("nt_read")))))))) : h("p", { class: "empty" }, t("no_data"))));
  }
})();
