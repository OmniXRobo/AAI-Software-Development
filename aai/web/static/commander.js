/* AAI Commander: the conversation, what the agents do, the project instructions and the state of the project on one screen; the
   falcon in the bar of every page; and the services behind it for the administrator. Everything shown comes from the server. */
(() => {
  "use strict";
  const A = window.AAI, { S, $, h, t, label, fmt, num, size, ago, api, toast, guarded, dialog, confirmed, icon, pill, empty, markdown, can, localGet, localSet } = A;
  const STATES = ["idle", "listening", "processing", "speaking", "working", "waiting", "error"];
  const arabic = (s) => (String(s).match(/[\u0600-\u06ff]/g) || []).length > (String(s).match(/[a-z]/gi) || []).length;
  const dirOf = (s) => (arabic(s) ? "rtl" : "ltr");

  // ------------------------------------------------------------------ the falcon and its states
  function falcon(testid, cls) {
    const word = h("span", { class: "sr-only", testid: `${testid}-word` });
    const el = h("span", { class: `falcon ${cls || ""}`, testid, "data-state": "idle" }, h("i", { class: "falcon-ring", "aria-hidden": "true" }), h("img", { src: "/static/falcon.svg", alt: "" }), h("i", { class: "falcon-dot", "aria-hidden": "true" }), word);
    el.show = (state) => { const s = STATES.includes(state) ? state : "idle"; if (el.dataset.state !== s) { el.dataset.state = s; } word.textContent = `${t("commander")}: ${t(`cm_${s}`)}`; el.title = word.textContent; };
    return el;
  }
  const local = { state: "", server: "idle" };  // what this page does (listening, speaking) comes before what the server does
  const shown = () => local.state || local.server;
  const watchers = new Set();
  function setState(part, value) { local[part] = value; watchers.forEach((w) => (w.isConnected ? w.show(shown()) : watchers.delete(w))); }
  const watched = (el) => { watchers.add(el); el.show(shown()); return el; };

  const bar = h("button", { class: "btn ghost square falcon-button", id: "commander-button", testid: "commander-button", type: "button", onclick: () => { location.hash = "#/commander"; } });
  const barFalcon = falcon("commander-bar-state");
  bar.append(watched(barFalcon));
  $("go-button").before(bar);
  async function look() {
    if (!S.user || document.hidden || S.ended || !can("project.read")) return;
    try { const s = await api("GET", "/api/commander/state"); watchers.add(barFalcon); setState("server", s.state); } catch { /* the page says it when the server is away */ }
  }
  setInterval(look, 5000);
  window.addEventListener("hashchange", () => setTimeout(look, 300));

  // ------------------------------------------------------------------ spoken answers
  const voice = { audio: null, run: 0, id: null };
  function stopSpeaking() {
    voice.run++; voice.id = null;
    if (voice.audio) { voice.audio.pause(); voice.audio = null; }
    if ("speechSynthesis" in window) speechSynthesis.cancel();
    if (local.state === "speaking") setState("state", "");
    document.querySelectorAll("[data-speaking]").forEach((x) => x.removeAttribute("data-speaking"));
  }
  window.addEventListener("hashchange", stopSpeaking);
  const spoken = (text) => String(text).replace(/```[\s\S]*?```/g, " ").replace(/[*_`#>|]/g, " ").replace(/https?:\/\/\S+/g, " ").replace(/[ \t]+/g, " ").trim();
  function pieces(text) {  // whole sentences, short enough for every engine
    const out = []; let cur = "";
    for (const s of spoken(text).split(/(?<=[.!?؟:;])\s+|\n+/)) { if (cur && cur.length + s.length > 600) { out.push(cur); cur = ""; } cur += (cur ? " " : "") + s.slice(0, 1400); }
    return cur ? [...out, cur] : out;
  }
  async function speak(text, id, prefs, node) {
    stopSpeaking();
    const run = ++voice.run, lang = arabic(text) ? "ar" : "en";
    voice.id = id; setState("state", "speaking");
    if (node) node.dataset.speaking = "1";
    const mine = () => run === voice.run;
    try {
      for (const part of pieces(text)) {
        if (!mine()) return;
        const r = await fetch("/api/voice/speak", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRF-Token": S.csrf }, body: JSON.stringify({ text: part, language: lang, voice_id: prefs[`voice_${lang}`] || null }) });
        if (!mine()) return;
        if (!r.ok) { if (await browserVoice(part, lang, mine)) continue; throw new Error(t("cm_no_voice")); }
        const url = URL.createObjectURL(await r.blob()), a = new Audio(url);
        a.playbackRate = Number(prefs.rate) || 1; voice.audio = a;
        await new Promise((done, fail) => { a.onended = a.onpause = done; a.onerror = () => fail(new Error(t("cm_no_voice"))); a.play().catch(fail); }).finally(() => URL.revokeObjectURL(url));
      }
    } catch (e) { if (mine() && e.name !== "NotAllowedError") toast(e.message, true); } finally { if (mine()) stopSpeaking(); }
  }
  function browserVoice(text, lang, mine) {  // only voices that are on this device
    if (!("speechSynthesis" in window)) return Promise.resolve(false);
    const v = speechSynthesis.getVoices().find((x) => x.localService && x.lang.toLowerCase().startsWith(lang));
    if (!v) return Promise.resolve(false);
    return new Promise((done) => { const u = new SpeechSynthesisUtterance(text); u.voice = v; u.lang = v.lang; u.onend = () => done(true); u.onerror = () => done(!mine()); speechSynthesis.speak(u); });
  }

  // ------------------------------------------------------------------ the page
  A.PAGES.commander = async (page, arg) => {
    const [d, projects] = await Promise.all([api("GET", "/api/commander"), api("GET", "/api/projects")]);
    let talks = d.conversations, cid = Number(arg) || Number(localGet("aai.commander", 0)), talk = null;
    if (!talks.some((x) => x.id === cid)) cid = talks.length ? talks[0].id : 0;
    const prefs = d.speech || {}, seen = new Map();
    let last = 0, since = "", live = false, draft = false, orders = [], aloud = localGet("aai.commander.aloud", prefs.speak_replies ? "1" : "") === "1", bySpeech = false, files = [];
    const left = () => !page.isConnected;

    // ---- conversation
    const log = h("div", { class: "cm-log", testid: "cm-log", role: "log", "aria-live": "polite", tabindex: "0", "aria-label": t("cm_talks") });
    const head = watched(falcon("cm-state", "big"));
    const stateWord = h("span", { class: "cm-state-word", testid: "cm-state-word" }); head.words = stateWord;
    const show0 = head.show; head.show = (s) => { show0(s); stateWord.textContent = t(`cm_${STATES.includes(s) ? s : "idle"}`); }; head.show(shown());
    const talkSel = h("select", { testid: "cm-talks", "aria-label": t("cm_talks"), onchange: () => openTalk(Number(talkSel.value)) });
    const projSel = h("select", { testid: "cm-project", "aria-label": t("cm_project"), onchange: () => guarded(async () => { await ensure(); await api("PATCH", `/api/commander/conversations/${cid}`, { project_id: Number(projSel.value) }); await openTalk(cid); }) });
    const modeSel = h("select", { testid: "cm-mode", "aria-label": t("cm_mode"), onchange: () => guarded(async () => {
      const want = modeSel.value;
      if (want === "full_auto" && !(await confirmed(t("cm_full_sure"), t("cm_full_yes")))) { modeSel.value = talk ? talk.mode : "assisted"; return; }
      try { await ensure(); await api("PATCH", `/api/commander/conversations/${cid}`, { mode: want }); } catch (e) { modeSel.value = talk ? talk.mode : "assisted"; throw e; }
      await poll();
    }) }, ["assisted", ...(d.can.full_auto ? ["full_auto"] : [])].map((m) => h("option", { value: m }, t(`cm_${m}`))));
    const aloudBox = h("input", { type: "checkbox", testid: "cm-aloud", checked: aloud, onchange: () => { aloud = aloudBox.checked; localSet("aai.commander.aloud", aloud ? "1" : ""); if (!aloud) stopSpeaking(); } });
    const stopBtn = h("button", { class: "btn small cm-stop", type: "button", testid: "cm-stop-speaking", onclick: stopSpeaking }, "■ ", t("cm_stop_speaking"));
    const text = h("textarea", { rows: 2, dir: "auto", testid: "cm-text", placeholder: t("cm_placeholder"), "aria-label": t("cm_placeholder"), oninput: grow,
      onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); } } });
    function grow() { text.style.height = "auto"; text.style.height = `${Math.min(text.scrollHeight + 2, Math.round(innerHeight * 0.4))}px`; if (!text.value) { bySpeech = false; hint.hidden = true; } }
    const hint = h("p", { class: "cm-hint small", testid: "cm-review-hint", hidden: true }, icon("check"), " ", t("cm_review"));
    const voiceBox = A.voiceInput(text, { dictationOnly: true, language: localGet("aai.voice.lang", "auto"), onState: (s) => setState("state", s === "idle" ? "" : s), onDictated: (said) => { if (said) { bySpeech = true; hint.hidden = false; } grow(); } });
    const chips = h("div", { class: "cm-files", testid: "cm-files" });
    const drawFiles = () => chips.replaceChildren(...files.map((x) => h("span", { class: "cm-chip", title: x.note || `${num(x.characters)} ${t("cm_files_read")}` }, x.name, " ", h("small", { class: "muted" }, size(x.size)),
      h("button", { class: "btn ghost small", type: "button", "aria-label": t("cm_remove_file"), onclick: () => { files = files.filter((y) => y !== x); drawFiles(); } }, icon("close")))));
    const pick = h("input", { type: "file", multiple: true, hidden: true, testid: "cm-file-input", "aria-label": t("cm_attach"), onchange: () => guarded(async () => {
      await ensure();
      for (const x of pick.files) { files.push(await api("POST", `/api/commander/conversations/${cid}/files?name=${encodeURIComponent(x.name)}`, new Blob([x]))); drawFiles(); }
      pick.value = "";
    }) });
    const sendBtn = h("button", { class: "btn primary", type: "button", testid: "cm-send", onclick: () => send() }, t("cm_send"));

    async function ensure() {
      if (cid) return;
      const c = await api("POST", "/api/commander/conversations", { project_id: Number(projSel.value) || null, mode: modeSel.value || "assisted" });
      cid = c.id; localSet("aai.commander", cid); talk = c; live = true;  // its first answer is new, however fast it comes
    }
    async function send(words) {
      const value = words || text.value;
      if (!value.trim() && !files.length) return;
      await guarded(async () => {
        sendBtn.disabled = true;
        try {
          stopSpeaking();
          await ensure();
          await api("POST", `/api/commander/conversations/${cid}/messages`, { text: value, via: bySpeech && !words ? "voice" : "text", files: files.map((x) => x.id) });
          if (!words) { text.value = ""; grow(); voiceBox.querySelector(".vd-review").replaceChildren(); voiceBox.querySelector("[data-testid=voice-status]").textContent = ""; } files = []; drawFiles(); hint.hidden = true;  // only now: what was not sent stays
          await poll(); log.scrollTop = log.scrollHeight;
        } finally { sendBtn.disabled = false; }
      });
    }
    const welcome = () => h("div", { class: "cm-welcome", testid: "cm-welcome" }, h("h2", {}, t("cm_welcome")), h("p", { class: "muted" }, t("cm_welcome_text")),
      h("div", { class: "cm-examples" }, [1, 2, 3, 4].map((n) => h("button", { class: "btn", type: "button", testid: `cm-example-${n}`, onclick: () => { text.value = t(`cm_ex${n}`); grow(); text.focus(); } }, t(`cm_ex${n}`)))));

    function card(m) {
      const o = orders.find((x) => x.id === m.data.order), box = h("div", { class: `cm-card${m.data.danger ? " danger" : ""}`, testid: `cm-order-${m.data.order}`, "data-status": o ? o.status : "" });
      box.append(h("ol", {}, (m.data.steps || []).map((s) => h("li", {}, h("span", { dir: "auto" }, s)))));
      if (o && o.status === "waiting_confirmation") {
        const go = (yes) => guarded(async () => { await api("POST", `/api/commander/orders/${o.id}/decision`, { accept: yes }); await poll(); });
        box.append(o.writing ? h("p", { class: "muted small", testid: "cm-writing" }, t("cm_writing")) : "", h("div", { class: "row" }, h("button", { class: "btn primary", type: "button", testid: "cm-confirm", onclick: () => go(true) }, t(m.data.start ? "cm_start" : "cm_confirm")),
          h("button", { class: "btn", type: "button", testid: "cm-decline", onclick: () => go(false) }, t("cm_not_now"))));
      } else if (o) box.append(h("p", { class: "muted small" }, t(o.status === "cancelled" ? "cm_declined" : "cm_confirmed")));
      return box;
    }
    function bubble(m) {
      const mine = m.author === "user", body = mine ? h("div", { class: "cm-said", dir: dirOf(m.text) }, m.text.length > 1500 ? A.longText(m.text) : m.text) : markdown(m.text);
      const el = h("article", { class: `cm-msg ${mine ? "mine" : "theirs"}${m.data.problem ? " problem" : ""}`, testid: `cm-message-${m.id}`, "data-author": m.author }, body,
        m.attachments.length ? h("div", { class: "cm-files" }, m.attachments.map((a) => h("span", { class: "cm-chip" }, a.name, " ", h("small", { class: "muted" }, size(a.size))))) : null,
        m.data.card ? card(m) : null,
        h("footer", { class: "muted small" }, mine ? t("cm_you") : t("commander"), " · ", h("time", { datetime: m.created_at }, fmt(m.created_at)), m.via === "voice" ? ` · ${t("cm_spoken")}` : "",
          mine ? null : h("button", { class: "btn ghost small", type: "button", testid: `cm-speak-${m.id}`, onclick: () => speak(m.text, m.id, prefs, el) }, "▶ ", t("cm_speak"))));
      return el;
    }
    const typing = h("div", { class: "cm-typing", testid: "cm-typing", role: "status" }, h("i"), h("i"), h("i"), h("span", { class: "sr-only" }, t("cm_processing")));

    let polling = false;
    async function poll() {
      if (!cid || polling || left()) return;
      polling = true;
      const asked = cid;
      try {
        const x = await api("GET", `/api/commander/conversations/${cid}?after=${last}&since=${encodeURIComponent(since)}`);
        if (left() || asked !== cid) return;
        const moved = JSON.stringify(x.orders) !== JSON.stringify(orders), before = talk;
        talk = x.conversation; draft = x.draft; orders = x.orders;
        const atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 80, fresh = x.messages.filter((m) => !seen.has(m.id));
        for (const m of x.messages) {
          const el = bubble(m), old = seen.get(m.id);
          if (old) { if (JSON.stringify(old.m) !== JSON.stringify(m)) { old.el.replaceWith(el); seen.set(m.id, { m, el }); } } else { log.append(el); seen.set(m.id, { m, el }); }
          last = Math.max(last, m.id); if (m.updated_at > since) since = m.updated_at;
        }
        if (moved) for (const [id, v] of seen) if (v.m.data.card) { const el = bubble(v.m); v.el.replaceWith(el); seen.set(id, { m: v.m, el }); }
        const open = [...seen.values()].some((v) => v.m.author === "user" && ["queued", "processing"].includes(v.m.status));
        if (open) { log.append(typing); } else typing.remove();
        setState("server", open ? "processing" : orders.some((o) => o.status === "waiting_confirmation") ? "waiting" : orders.some((o) => ["running", "working"].includes(o.status)) ? "working" : orders.length && orders.at(-1).status === "attention" ? "error" : "idle");
        log.querySelector(".cm-welcome")?.remove();
        if (!seen.size) log.append(welcome());
        if (fresh.length && (atEnd || !live)) log.scrollTop = log.scrollHeight;
        const say = fresh.filter((m) => m.author === "commander");
        if (live && aloud && say.length && !local.state) speak(say.map((m) => m.text).join("\n"), say.at(-1).id, prefs, seen.get(say.at(-1).id).el);
        live = true;
        if (!before || before.project_id !== talk.project_id || fresh.some((m) => m.data.brief || m.data.order)) { controls(); await side(true); }
      } finally { polling = false; }
    }
    function controls() {
      const list = talk && !talks.some((x) => x.id === cid) ? [talk, ...talks] : talks;
      talkSel.replaceChildren(...(cid ? [] : [h("option", { value: "0" }, t("cm_new"))]), ...list.map((x) => h("option", { value: x.id }, `${(x.id === cid && talk ? talk.title : x.title) || t("cm_new")} · ${ago(x.updated_at)}`)));
      talkSel.value = String(cid || 0);
      if (talk && talk.project_id && !projects.some((p) => p.id === talk.project_id)) api("GET", `/api/projects/${talk.project_id}`).then((p) => { projects.unshift(p); controls(); }).catch(() => {});
      projSel.replaceChildren(h("option", { value: "0" }, t("cm_no_project")), ...projects.map((p) => h("option", { value: p.id }, p.name)));
      projSel.value = String((talk && talk.project_id) || 0);
      if (talk) modeSel.value = talk.mode;
    }
    async function openTalk(id) {
      stopSpeaking(); cid = id; localSet("aai.commander", id); last = 0; since = ""; live = false; talk = null; orders = []; seen.clear(); log.replaceChildren(); editing = false;
      if (id) { await poll(); } else { log.append(welcome()); draft = false; setState("server", "idle"); controls(); await side(true); }
    }
    const fresh = h("button", { class: "btn", type: "button", testid: "cm-new", onclick: () => guarded(() => openTalk(0)) }, t("cm_new"));
    const drop = h("button", { class: "btn ghost square", type: "button", testid: "cm-archive", "aria-label": t("cm_archive"), title: t("cm_archive"), onclick: () => guarded(async () => {
      if (!cid || !(await confirmed(t("cm_archive_sure"), t("cm_archive")))) return;
      await api("PATCH", `/api/commander/conversations/${cid}`, { archived: true }); talks = talks.filter((x) => x.id !== cid); talk = null; await openTalk(talks.length ? talks[0].id : 0);
    }) }, icon("close"));

    // ---- the project beside it
    const strip = h("div", { class: "cm-strip", testid: "cm-status" }), pane = h("div", { class: "cm-pane", testid: "cm-pane", role: "tabpanel", id: "cm-pane" });
    const TABS = ["agents", "phases", "brief", "talk"]; let tab = localGet("aai.commander.tab", "agents"), editing = false, signature = "", status = null;
    if (!TABS.includes(tab)) tab = "agents";
    const tabRow = h("div", { class: "tabs", role: "tablist" }, TABS.map((k) => h("button", { type: "button", role: "tab", testid: `cm-tab-${k}`, id: `cm-tab-${k}`, "aria-controls": "cm-pane", onclick: () => guarded(() => openTab(k)),
      onkeydown: (e) => { const step = { ArrowRight: S.lang === "ar" ? -1 : 1, ArrowLeft: S.lang === "ar" ? 1 : -1 }[e.key]; if (!step) return; e.preventDefault(); const to = TABS[(TABS.indexOf(k) + step + TABS.length) % TABS.length]; openTab(to); $(`cm-tab-${to}`).focus(); } }, t(`cm_tab_${k}`))));
    async function openTab(k) { if (editing && !(await confirmed(t("cm_cancel"), t("yes_continue")))) return; editing = false; tab = k; localSet("aai.commander.tab", k); await side(true); }
    const pid = () => (talk && talk.project_id) || 0;
    const fact = (name, value, extra, testid) => h("div", { class: "cm-fact", testid }, h("span", { class: "muted small" }, name), h("b", { dir: "auto" }, value), extra ? h("span", { class: "small muted" }, extra) : null);
    const outcome = (x) => (x ? h("span", { class: `pill ${x === "passed" || x === "succeeded" ? "ok" : x === "failed" || x === "rejected" ? "danger" : ""}` }, x === "passed" ? t("cm_passed") : x === "unproven" ? t("cm_unproven") : label(x)) : t("cm_none"));
    function drawStrip(s) {
      if (!s) return strip.replaceChildren(h("p", { class: "muted" }, t("cm_pick")));
      const c = s.tasks, r = s.releases[0], ring = h("progress", { max: 100, value: s.percent, "aria-label": t("cm_done"), testid: "cm-progress" });
      strip.replaceChildren(
        h("div", { class: "cm-fact wide" }, h("span", { class: "muted small" }, h("a", { href: `#/projects/${s.project.id}` }, s.project.name)), h("b", { testid: "cm-phase" }, s.phase ? `${S.lang === "ar" ? s.phase.title_ar : s.phase.title}: ${t(`cm_state_${s.phase.state}`)}` : t("cm_no_delivery")),
          h("div", { class: "cm-progress" }, ring, h("span", { testid: "cm-percent" }, `${num(s.percent)}% ${s.percent_of === "tasks" ? t("cm_of_tasks") : t("cm_done")}`))),
        h("div", { class: "cm-fact", testid: "cm-task-counts" }, h("span", { class: "muted small" }, t("cm_tasks")), h("span", { class: "cm-counts" }, [["completed", c.completed], ["pending", c.pending], ["failed", c.failed], ["blocked", c.blocked]].map(([k, n]) => h("span", { class: n && (k === "failed" || k === "blocked") ? "bad" : "", testid: `cm-count-${k}` }, h("b", {}, num(n)), ` ${t(`cm_${k}`)}`)))),
        fact(t("cm_build"), outcome(s.build && s.build.state), s.build && ago(s.build.at), "cm-build"), fact(t("cm_tests"), outcome(s.tests && s.tests.state), s.tests && s.tests.evidence, "cm-tests"),
        fact(t("cm_deploy"), r ? outcome(r.status) : t("cm_none"), r && `${label(r.environment)} ${r.status === "succeeded" ? r.health : ""}`, "cm-deploy"),
        s.deploy_hold ? h("div", { class: "cm-note wide", testid: "cm-hold" }, icon("alert"), " ", t("cm_hold"), " ", d.can.control ? h("button", { class: "btn small", type: "button", onclick: () => guarded(async () => { await api("POST", `/api/projects/${s.project.id}/commander/deploy-hold`, { on: false }); await side(true); }) }, t("cm_hold_end")) : null) : "",
        ...s.waiting.slice(0, 4).map((w) => h("div", { class: "cm-note wide", testid: "cm-waiting" }, icon("alert"), ` ${t("cm_waits_for")}: `, h("a", { href: w.kind === "approval" ? `#/approvals/${w.id}` : `#/pipeline/${w.id}`, dir: "auto" }, w.title), h("span", { class: "muted small" }, ` ${w.who.map((x) => label(x)).join(", ")}`))));
      return null;
    }
    const doing = (x) => (x ? [x.doing === "tool" ? x.tool : x.phase || label(x.doing), x.target].filter(Boolean).join(" · ") : "");
    function agentCard(a) {
      const active = ["running", "pause_requested", "cancel_requested"].includes(a.status);
      return h("details", { class: "cm-agent", "data-status": a.status, testid: `cm-agent-${a.agent}`, open: openOnes.has(a.agent), ontoggle: (e) => { if (e.target.open) openOnes.add(a.agent); else openOnes.delete(a.agent); } },
        h("summary", {}, h("span", { class: `cm-led${active ? " on" : ""}`, "aria-hidden": "true" }), h("span", { class: "cm-who" }, h("b", {}, S.lang === "ar" && window.LABEL_AR[a.agent] ? window.LABEL_AR[a.agent] : a.name), h("span", { class: "muted small", dir: "auto" }, active ? doing(a.doing) || a.task : a.task)), a.check === "unproven" ? h("span", { class: "pill" }, t("cm_unproven")) : a.check === "failed" ? pill("failed") : pill(a.status)),
        h("dl", { class: "cm-facts" }, [[t("cm_tasks"), h("a", { href: `#/workflow/${a.task_id}`, dir: "auto" }, `#${a.task_id} ${a.task}`)], [label("role"), label(a.role)], [t("cm_started"), a.started_at ? fmt(a.started_at) : "—"], [t("cm_last"), ago(a.last_activity)], [t("cm_attempt"), num(a.attempt)],
          [t("cm_deliveries"), `${num(a.completed)} ${t("cm_completed")}, ${num(a.failed)} ${t("cm_failed")}, ${num(a.open)} ${t("cm_pending")}`], a.blocker ? [t("cm_blocker"), h("span", { class: "error", dir: "auto" }, a.blocker)] : null, a.summary ? [t("cm_result"), h("span", { dir: "auto" }, a.summary)] : null,
          a.message ? [t("cm_latest_message"), h("span", { dir: "auto" }, a.message.body.replace(/^#+ .*$/gm, "").replace(/\s+/g, " ").trim().replace(/^(.{240}).+$/, "$1…"))] : null].filter(Boolean).flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])),
        h("a", { class: "btn small", href: `#/workflow/${a.task_id}` }, t("cm_open_task")));
    }
    const openOnes = new Set();
    const drawAgents = (s) => pane.replaceChildren(s && s.agents.length ? h("div", { class: "cm-agents", testid: "cm-agents" }, s.agents.map(agentCard)) : empty(t(s ? "cm_no_agents" : "cm_pick")));
    const drawPhases = (s) => pane.replaceChildren(s ? h("ol", { class: "cm-phases", testid: "cm-phases" }, s.phases.map((p) => h("li", { class: `is-${p.state}`, testid: `cm-phase-${p.key}`, "data-state": p.state }, h("details", { open: openOnes.has(`p:${p.key}`), ontoggle: (e) => { if (e.target.open) openOnes.add(`p:${p.key}`); else openOnes.delete(`p:${p.key}`); } },
      h("summary", {}, h("b", {}, S.lang === "ar" ? p.title_ar : p.title), h("span", { class: "muted small" }, t(`cm_state_${p.state}`))),
      h("ul", { class: "plain" }, p.steps.map((x) => h("li", {}, pill(x.status), " ", x.task_id ? h("a", { href: `#/workflow/${x.task_id}`, dir: "auto" }, x.title) : h("span", { dir: "auto" }, A.tr(x.title)), x.finished_at || x.started_at ? h("span", { class: "muted small" }, ` ${fmt(x.finished_at || x.started_at)}`) : "", x.message ? h("p", { class: "small muted", dir: "auto" }, x.message) : ""))))))) : empty(t("cm_pick")));

    async function drawBrief() {
      const base = draft ? `/api/commander/conversations/${cid}/instructions` : pid() ? `/api/projects/${pid()}/commander/instructions` : "";
      const x = base ? await api("GET", base) : { brief: null, versions: [] }, b = x.brief;
      if (left() || tab !== "brief" || editing) return;
      if (!b) { pane.replaceChildren(empty(t("cm_no_brief"))); return; }
      const name = (k) => { const s = d.sections.find((y) => y.key === k); return S.lang === "ar" ? s.title_ar : s.title; };
      const shown = (s, line) => S.lang === "ar" && s.standard && line === s.standard ? s.standard_ar : line;  // AAI's own lines; the words of the person are never translated
      const edit = d.can.task ? h("button", { class: "btn small", type: "button", testid: "cm-brief-edit", onclick: () => { editing = true; form(); } }, t("cm_edit")) : null;
      const filled = d.sections.filter((s) => b.body[s.key].length), blank = d.sections.filter((s) => !b.body[s.key].length);
      pane.replaceChildren(h("div", { class: "cm-brief", testid: "cm-brief" }, h("div", { class: "card-head" }, h("span", {}, h("b", { testid: "cm-brief-version" }, `${t("cm_version")} ${num(b.version)}`), " ", pill(b.status), h("span", { class: "muted small" },  " ", h("bdi", {}, b.changed_by), " · ", h("bdi", {}, fmt(b.created_at)))), edit),
        filled.map((s) => h("section", { testid: `cm-section-${s.key}` }, h("h4", {}, name(s.key)), h("ul", {}, b.body[s.key].slice(0, 200).map((line) => h("li", {}, h("bdi", {}, shown(s, line)))), b.body[s.key].length > 200 ? h("li", { class: "muted" }, `+ ${num(b.body[s.key].length - 200)}`) : null))),
        blank.length ? h("p", { class: "muted small", testid: "cm-brief-blank" }, `${t("cm_empty_section")}: ${blank.map((s) => name(s.key)).join(", ")}`) : null,
        h("details", { testid: "cm-brief-history" }, h("summary", {}, t("cm_history")), h("ul", { class: "plain cm-history" }, x.versions.map((v) => h("li", {}, h("b", {}, `${t("cm_version")} ${num(v.version)}`), h("span", { class: "muted small" },  " ", h("bdi", {}, v.changed_by), " · ", h("bdi", {}, fmt(v.created_at))), v.reason ? h("p", { class: "small", dir: "auto" }, v.reason) : "",
          v.changes.slice(0, 30).map((c) => h("div", { class: "small", dir: "auto" }, h("span", { class: "muted" }, `${name(c.section)}, ${t(`cm_${c.op}`)}: `), c.old ? h("del", {}, c.old) : "", " ", c.text ? h("ins", {}, c.text) : ""))))))));
      function form() {
        const areas = d.sections.map((s) => [s.key, h("textarea", { rows: Math.min(12, Math.max(2, b.body[s.key].length + 1)), dir: "auto", testid: `cm-edit-${s.key}` }, b.body[s.key].join("\n"))]);
        const done = () => { editing = false; signature = ""; return side(true); };
        pane.replaceChildren(h("div", { class: "cm-brief", testid: "cm-brief-form" }, h("p", { class: "muted small" }, t("cm_lines")), areas.map(([k, el]) => h("label", {}, h("span", {}, name(k)), el)),
          h("div", { class: "row cm-sticky" }, h("button", { class: "btn primary", type: "button", testid: "cm-brief-save", onclick: () => guarded(async () => {
            await api("PUT", base, { version: b.version, body: Object.fromEntries(areas.map(([k, el]) => [k, el.value.split("\n").map((y) => y.trim()).filter(Boolean)])) }); toast(t("cm_saved")); await done(); }) }, t("cm_save")),
          h("button", { class: "btn", type: "button", onclick: () => guarded(done) }, t("cm_cancel")))));
      }
    }
    async function drawTalk() {
      const rows = pid() ? await api("GET", `/api/projects/${pid()}/commander/messages?limit=200`) : [];
      if (left() || tab !== "talk") return;
      pane.replaceChildren(rows.length ? h("ol", { class: "cm-notes plain", testid: "cm-notes" }, rows.reverse().map((n) => h("li", { class: n.sender === "commander" ? "from-us" : "" }, h("div", { class: "small" }, h("b", {}, n.sender_name === "commander" ? t("commander") : n.sender_name), " → ", n.recipient_name === "commander" ? t("commander") : n.recipient_name, " ", pill(n.kind), h("span", { class: "muted" }, ` ${fmt(n.created_at)}`),
        n.task_id ? h("a", { href: `#/workflow/${n.task_id}` }, ` #${n.task_id}`) : ""), A.longText(n.body)))) : empty(t("cm_no_messages")));
    }
    let drawing = false;
    async function side(force) {
      if (left() || drawing) return;
      drawing = true;
      try {
        tabRow.querySelectorAll("[role=tab]").forEach((b) => { const on = b.id === `cm-tab-${tab}`; b.setAttribute("aria-selected", String(on)); b.tabIndex = on ? 0 : -1; if (on) pane.setAttribute("aria-labelledby", b.id); });
        status = pid() && !draft ? await api("GET", `/api/projects/${pid()}/commander/status`) : null;
        if (left()) return;
        const now = JSON.stringify([status, tab, draft, S.lang, orders.map((o) => o.updated_at)]);
        if (!force && now === signature) return;
        signature = now; drawStrip(status);
        if (editing) return;
        const top = pane.scrollTop;
        if (tab === "agents") drawAgents(status); else if (tab === "phases") drawPhases(status); else if (tab === "brief") await drawBrief(); else await drawTalk();
        pane.scrollTop = top;
      } finally { drawing = false; }
    }

    page.append(h("div", { class: "cm", testid: "commander-page" },
      h("section", { class: "cm-main card" }, h("header", { class: "cm-head" }, head, h("div", { class: "cm-title" }, h("h2", {}, t("commander")), stateWord), h("div", { class: "cm-tools" }, talkSel, fresh, drop)),
        h("div", { class: "cm-choice" }, h("label", { class: "inline" }, h("span", {}, t("cm_project")), projSel), h("label", { class: "inline" }, h("span", {}, t("cm_mode")), modeSel), h("label", { class: "check" }, h("span", {}, t("cm_aloud")), aloudBox)),
        log, h("div", { class: "cm-compose" }, hint, chips, text, h("div", { class: "cm-actions" }, voiceBox, h("button", { class: "btn", type: "button", testid: "cm-attach", onclick: () => pick.click() }, t("cm_attach")), pick, stopBtn, h("span", { class: "spacer" }), sendBtn))),
      h("aside", { class: "cm-side card" }, strip, tabRow, pane)));
    controls();
    await openTalk(cid);
    A.every(1500, poll); A.every(4000, () => side(false));
  };

  // ------------------------------------------------------------------ services (administrator)
  A.PAGES["commander-services"] = async (page) => {
    const d = await api("GET", "/api/commander/providers"), o = d.online;
    const again = () => A.route();
    const ready = (ok) => h("span", { class: `pill ${ok ? "ok" : "danger"}` }, t(ok ? "cs_ready" : "cs_not_ready"));
    const tester = (what) => { const out = h("span", { class: "small", testid: `cs-${what}-result`, dir: "auto" }); return [h("button", { class: "btn small", type: "button", testid: `cs-test-${what}`, onclick: () => guarded(async () => { out.textContent = "…"; const r = await api("POST", `/api/commander/providers/${what}/test`, {}); out.className = `small ${r.ok ? "" : "error"}`; out.textContent = `${r.text} (${num(r.ms)} ms)`; }) }, t("cs_test")), out]; };
    const save = (testid, body) => h("button", { class: "btn primary", type: "button", testid, onclick: () => guarded(async () => { await api("PATCH", "/api/commander/providers", body()); toast(t("saved")); again(); }) }, t("save"));
    const pickOne = (testid, options, value) => { const el = h("select", { testid }, options.map(([v, x]) => h("option", { value: v }, x))); el.value = value ?? ""; return el; };
    const field = (name, el, cls) => h("label", { class: cls || "" }, h("span", {}, name), el);
    const models = d.llm.endpoints.flatMap((e) => e.models.map((m) => [m, `${m} (${e.local ? "" : `${t("cs_sent_out")}, `}${e.host})`]));
    const route = pickOne("cs-route", [["", t("cs_default")], ...models], d.llm.route[0] || "");
    const stt = d.stt.engines, lang = pickOne("cs-language", [["auto", t("cs_auto")], ["en", "English"], ["ar", "العربية"]], d.stt.language || "auto");
    const sttModel = pickOne("cs-stt-model", [["", t("cs_first")], ...[...new Set(stt.filter((e) => e.id !== "online").flatMap((e) => e.models || []))].map((m) => [m, m])], d.stt.model || "");
    const voices = (l) => [["", t("cs_first")], ...d.tts.voices.filter((v) => v.lang === l).map((v) => [v.id, `${v.name}${v.gender ? ` (${label(v.gender)})` : ""}${v.id.startsWith("online:") ? `, ${t("cs_sent_out")}` : ""}`])];
    const set = d.tts.settings, en = pickOne("cs-voice-en", voices("en"), set.voice_en), ar = pickOne("cs-voice-ar", voices("ar"), set.voice_ar), rate = h("input", { type: "number", min: "0.5", max: "2", step: "0.1", value: set.rate, testid: "cs-rate" }), read = h("input", { type: "checkbox", checked: set.speak_replies, testid: "cs-read" });
    const on = h("input", { type: "checkbox", checked: o.enabled, testid: "cs-online" }), url = h("input", { type: "url", value: o.base_url || "", placeholder: "https://", dir: "ltr", testid: "cs-url" }), key = h("input", { type: "password", autocomplete: "off", testid: "cs-key" }), ok = h("input", { type: "checkbox", testid: "cs-approve" });
    const om = h("input", { value: o.stt_model, dir: "ltr" }), ot = h("input", { value: o.tts_model, dir: "ltr" }), oe = h("input", { value: o.voice_en, dir: "ltr" }), oa = h("input", { value: o.voice_ar, dir: "ltr" });
    const calls = d.llm.usage.reduce((n, u) => n + (u.calls || 0), 0);
    page.append(h("p", { class: "muted" }, t("cs_intro")), h("div", { class: "grid wide", testid: "commander-services" },
      h("div", { class: "card", testid: "cs-llm" }, h("div", { class: "card-head" }, h("h3", {}, t("cs_llm")), ready(d.llm.ready)), h("ul", { class: "plain" }, d.llm.endpoints.map((e) => h("li", {}, ready(e.connected), ` ${e.id} `, h("span", { class: "muted small", dir: "ltr" }, e.host), e.error ? h("p", { class: "small error", dir: "auto" }, e.error) : ""))),
        field(t("cs_route"), route), h("div", { class: "row" }, save("cs-save-llm", () => ({ route: route.value ? [route.value] : [] })), tester("llm")), h("p", { class: "muted small" }, h("a", { href: "#/llm" }, t("cs_manage")))),
      h("div", { class: "card", testid: "cs-stt" }, h("div", { class: "card-head" }, h("h3", {}, t("cs_stt")), ready(d.stt.ready)), h("ul", { class: "plain" }, stt.map((e) => h("li", {}, e.id === "online" && !o.enabled ? h("span", { class: "pill" }, t("cs_off")) : ready(e.available), ` ${e.id === "online" ? t("cs_online") : label(e.id)} `, e.available || (e.id === "online" && !o.enabled) ? "" : h("span", { class: "muted small", dir: "auto" }, e.reason)))),
        h("div", { class: "fields" }, field(t("cs_language"), lang), field(t("cs_model"), sttModel)), h("div", { class: "row" }, save("cs-save-stt", () => ({ recognition: { language: lang.value, model: sttModel.value || null } })), tester("stt")), h("p", { class: "muted small" }, `${t("cs_engine_files")} `, h("code", { dir: "ltr" }, d.stt.models_dir))),
      h("div", { class: "card", testid: "cs-tts" }, h("div", { class: "card-head" }, h("h3", {}, t("cs_tts")), ready(d.tts.available)), d.tts.available ? "" : h("p", { class: "small error", dir: "auto" }, d.tts.reason), h("div", { class: "fields" }, field(t("cs_voice_en"), en), field(t("cs_voice_ar"), ar), field(t("cs_rate"), rate)), h("label", { class: "check" }, h("span", {}, t("cs_read")), read),
        h("div", { class: "row" }, save("cs-save-tts", () => ({ speech: { voice_en: en.value, voice_ar: ar.value, rate: Number(rate.value) || 1, speak_replies: read.checked } })), tester("tts")), h("p", { class: "muted small" }, `${t("cs_voice_files")} `, h("code", { dir: "ltr" }, d.tts.models_dir || ""))),
      h("div", { class: "card", testid: "cs-online-card" }, h("div", { class: "card-head" }, h("h3", {}, t("cs_online")), o.enabled ? ready(o.ready) : h("span", { class: "pill" }, t("cs_off"))), o.enabled && !o.ready ? h("p", { class: "small error" }, o.reason) : "", h("label", { class: "check" }, h("span", {}, t("cs_enabled")), on), field(t("cs_url"), url), field(t("cs_key"), key), h("p", { class: "muted small", testid: "cs-key-state" }, `${t(o.key_set ? "cs_key_set" : "cs_key_none")} ${t("cs_key_note")}`),
        h("div", { class: "fields" }, field(t("cs_stt_model"), om), field(t("cs_tts_model"), ot), field(t("cs_voice_en"), oe), field(t("cs_voice_ar"), oa)), h("label", { class: "check" }, h("span", {}, t("cs_approve")), ok),
        save("cs-save-online", () => ({ online: { enabled: on.checked, base_url: url.value.trim(), stt_model: om.value.trim(), tts_model: ot.value.trim(), voice_en: oe.value.trim(), voice_ar: oa.value.trim(), approve_host: ok.checked, ...(key.value ? { api_key: key.value } : {}) } }))),
      h("div", { class: "card", testid: "cs-usage" }, h("h3", {}, t("cs_usage")), h("p", {}, `${t("cs_llm")}: ${num(calls)} ${t("cs_calls")}`), h("p", {}, `${t("cs_stt")}: ${num(d.usage.recordings)} ${t("cs_recordings")}, ${t("cs_sent_out")} ${num(d.usage.online_recordings)}`), h("p", {}, `${t("cs_tts")}: ${t("cs_sent_out")} ${num(d.usage.online_answers)} ${t("cs_answers")}`),
        d.errors.length || d.stt.failures.length ? h("details", {}, h("summary", {}, t("cs_errors")), h("pre", { class: "small" }, [...d.errors, ...d.stt.failures.map((x) => `${x.engine}: ${x.error}`)].join("\n"))) : "")));
  };
})();
