/* AAI Universal Voice: reusable browser components for both voice modes (no external libraries, offline).

   AAI.voiceInput(target, opts)  -> row with two buttons beside a prompt box:
     [mic]        Voice Dictation: speak -> text appears in the box -> review/edit -> submit yourself.
                  Long recordings are cut at natural pauses into pieces (about 20 s) that are transcribed one after
                  another, so memory stays small and nothing already recognised is lost if the page closes.
     [soundwave]  Real-Time Conversation: hands-free (automatic end-of-turn) or push-to-talk, spoken replies,
                  barge-in, spoken progress of real agent work, confirmations for actions.
   opts: { project_id, agent_id, bind_type: "assistant"|"command"|"workspace_chat"|"meeting", bind_id, mode }

   All audio processing for turn detection happens in this page; audio is sent only to the AAI server (same origin)
   and the server keeps no audio. The microphone is opened only after a click and closed when the session ends. */
(() => {
  "use strict";
  const A = window.AAI;
  const { h, api, t, tr, label, confirmed, rowOpens, show, readable, empty, toast, guarded, can } = A;

  Object.assign(window.I18N.en, {
    vd_dictate: "Dictate", vd_stop: "Stop", vd_cancel: "Cancel", vd_recording: "Recording", vd_paused_hint: "Pauses are fine; press Stop when you have finished.",
    vd_piece: "Transcribing piece", vd_done: "Dictation added. Please review and edit before submitting.", vd_nothing: "Nothing was understood. Please try again.", vd_cancelled: "Dictation cancelled.",
    vd_review: "Please check", vd_accept: "Use", vd_value: "check the value", vd_unavailable: "Voice is not available",
    vc_open: "Voice conversation", vc_title: "Voice conversation", vc_end: "End conversation", vc_mute: "Mute microphone", vc_unmute: "Unmute microphone", vc_pause: "Pause conversation", vc_resume: "Resume conversation", vc_paused: "Conversation paused: not listening and not speaking. Running tasks continue.",
    vc_stop_speaking: "Stop speaking", vc_handsfree: "Hands-free", vc_ptt: "Push to talk", vc_hold: "Hold to talk (or hold Space)",
    vc_text: "Type instead of speaking...", vc_send: "Send", vc_agent: "Agent", vc_project: "Project", vc_lang: "Language", vc_voice: "Voice",
    vc_updates: "Spoken progress", vc_volume: "Volume", vc_speed: "Speaking speed", vc_patience: "Pause tolerance", vc_confirm: "Confirm", vc_decline: "Do not do it",
    vc_you: "You", vc_ai: "AI", vc_local_voice: "Using an offline Windows voice for this language (no server voice installed)",
    vc_no_voice: "No offline voice for this language: replies are shown as text", vc_mic_lost: "Microphone disconnected. Reconnect it and press Unmute.",
    vc_auto: "Automatic", vc_off: "Off", vc_milestones: "Milestones", vc_detailed: "Detailed", vc_default_voice: "Agent's voice",
    vs_listening: "Listening", vs_understanding: "Understanding", vs_thinking: "Thinking", vs_executing: "Executing", vs_searching: "Searching",
    vs_waiting: "Waiting", vs_speaking: "Speaking", vs_completed: "Completed", vs_error: "Error", vs_idle: "Ready",
    vc_switch_text: "Switch to text chat", vc_transcript: "Live transcript", vc_bg: "Background tasks continue after the conversation ends.",
  });
  Object.assign(window.I18N.ar, {
    vd_dictate: "إملاء", vd_stop: "إيقاف", vd_cancel: "إلغاء", vd_recording: "جارٍ التسجيل", vd_paused_hint: "التوقف المؤقت مقبول؛ اضغط إيقاف عند الانتهاء.",
    vd_piece: "جارٍ تحويل الجزء", vd_done: "أضيف النص. يرجى مراجعته وتعديله قبل الإرسال.", vd_nothing: "لم يُفهم شيء. يرجى المحاولة مرة أخرى.", vd_cancelled: "أُلغي الإملاء.",
    vd_review: "يرجى التحقق", vd_accept: "استخدم", vd_value: "تحقق من القيمة", vd_unavailable: "الصوت غير متاح",
    vc_open: "محادثة صوتية", vc_title: "محادثة صوتية", vc_end: "إنهاء المحادثة", vc_mute: "كتم الميكروفون", vc_unmute: "تشغيل الميكروفون", vc_pause: "إيقاف المحادثة مؤقتاً", vc_resume: "استئناف المحادثة", vc_paused: "المحادثة متوقفة مؤقتاً: لا استماع ولا كلام. المهام الجارية مستمرة.",
    vc_stop_speaking: "أوقف الكلام", vc_handsfree: "بدون استخدام اليدين", vc_ptt: "اضغط للتحدث", vc_hold: "اضغط مطولاً للتحدث (أو مفتاح المسافة)",
    vc_text: "اكتب بدلاً من التحدث...", vc_send: "إرسال", vc_agent: "الوكيل", vc_project: "المشروع", vc_lang: "اللغة", vc_voice: "الصوت",
    vc_updates: "التحديثات المنطوقة", vc_volume: "مستوى الصوت", vc_speed: "سرعة الكلام", vc_patience: "تحمل التوقف", vc_confirm: "تأكيد", vc_decline: "لا تنفذ",
    vc_you: "أنت", vc_ai: "ذكاء اصطناعي", vc_local_voice: "يُستخدم صوت Windows محلي لهذه اللغة (لا يوجد صوت على الخادم)",
    vc_no_voice: "لا يوجد صوت محلي لهذه اللغة: تظهر الردود كنص", vc_mic_lost: "انقطع الميكروفون. أعد توصيله ثم اضغط تشغيل الميكروفون.",
    vc_auto: "تلقائي", vc_off: "إيقاف", vc_milestones: "المراحل الرئيسية", vc_detailed: "تفصيلي", vc_default_voice: "صوت الوكيل",
    vs_listening: "يستمع", vs_understanding: "يفهم", vs_thinking: "يفكر", vs_executing: "ينفذ", vs_searching: "يبحث",
    vs_waiting: "ينتظر", vs_speaking: "يتحدث", vs_completed: "اكتمل", vs_error: "خطأ", vs_idle: "جاهز",
    vc_switch_text: "التحويل إلى المحادثة النصية", vc_transcript: "النص المباشر", vc_bg: "تستمر المهام في الخلفية بعد انتهاء المحادثة.",
  });

  const store = { get: (k, d) => { try { return localStorage.getItem(k) || d; } catch { return d; } },
                  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* ignore */ } } };
  let cfgP = null;
  const config = () => (cfgP = cfgP || api("GET", "/api/voice/config").catch((e) => ({ error: e.message, stt_ready: [], voices: [], agents: [], config: {} })));
  const csrfHeaders = () => ({ "X-CSRF-Token": (A.S && A.S.csrf) || "" });

  // ------------------------------------------------------------------ audio helpers
  function encodeWav(chunks, inRate) {
    let len = 0; for (const c of chunks) len += c.length;
    const all = new Float32Array(len); let off = 0; for (const c of chunks) { all.set(c, off); off += c.length; }
    const ratio = inRate / 16000, outLen = Math.floor(all.length / ratio), pcm = new Int16Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const a = Math.floor(i * ratio), b = Math.min(all.length, Math.floor((i + 1) * ratio));
      let sum = 0; for (let j = a; j < b; j++) sum += all[j];
      const v = Math.max(-1, Math.min(1, sum / Math.max(1, b - a)));
      pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
    }
    const buf = new ArrayBuffer(44 + pcm.length * 2), dv = new DataView(buf);
    const str = (o, s) => { for (let i = 0; i < s.length; i++) dv.setUint8(o + i, s.charCodeAt(i)); };
    str(0, "RIFF"); dv.setUint32(4, 36 + pcm.length * 2, true); str(8, "WAVE"); str(12, "fmt ");
    dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true); dv.setUint32(24, 16000, true);
    dv.setUint32(28, 32000, true); dv.setUint16(32, 2, true); dv.setUint16(34, 16, true); str(36, "data");
    dv.setUint32(40, pcm.length * 2, true); new Int16Array(buf, 44).set(pcm);
    return new Blob([buf], { type: "audio/wav" });
  }
  const rmsDb = (x) => { let s = 0; for (let i = 0; i < x.length; i++) s += x[i] * x[i]; return 10 * Math.log10(s / Math.max(1, x.length) + 1e-12); };

  async function openMic(onFrame) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) throw new Error(t("voice_no_mic"));
    const dev = store.get("aai.voice.mic", "");
    const stream = await navigator.mediaDevices.getUserMedia({ audio: {
      deviceId: dev ? { exact: dev } : undefined, channelCount: 1,
      echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    const ctx = new AudioContext();
    const src = ctx.createMediaStreamSource(stream);
    const analyser = ctx.createAnalyser(); analyser.fftSize = 1024;
    const proc = ctx.createScriptProcessor(4096, 1, 1);
    proc.onaudioprocess = (ev) => onFrame(new Float32Array(ev.inputBuffer.getChannelData(0)));
    src.connect(analyser); src.connect(proc); proc.connect(ctx.destination);
    if (ctx.state === "suspended") { try { await ctx.resume(); } catch { /* resumes on the next click */ } }
    const mic = { stream, ctx, src, proc, analyser, rate: ctx.sampleRate, closed: false,
      close: async () => { if (mic.closed) return; mic.closed = true; proc.disconnect(); src.disconnect(); stream.getTracks().forEach((tr) => tr.stop()); try { await ctx.close(); } catch { /* closed */ } } };
    stream.getAudioTracks().forEach((tr) => tr.addEventListener("ended", () => mic.onEnded && mic.onEnded()));
    return mic;
  }

  function drawWave(canvas, analyser) {
    const g = canvas.getContext("2d"); const data = new Uint8Array(analyser.fftSize);
    const loop = () => {
      if (!canvas.isConnected || canvas.dataset.stop) return;
      analyser.getByteTimeDomainData(data);
      g.clearRect(0, 0, canvas.width, canvas.height);
      g.strokeStyle = getComputedStyle(canvas).color; g.lineWidth = 2; g.beginPath();
      for (let i = 0; i < data.length; i++) { const x = i / data.length * canvas.width, y = data[i] / 255 * canvas.height; i ? g.lineTo(x, y) : g.moveTo(x, y); }
      g.stroke(); requestAnimationFrame(loop);
    };
    loop();
  }
  const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

  // ------------------------------------------------------------------ dictation
  function dictation(target, opts, statusEl, langSel) {
    const panel = h("div", { class: "vd-panel hidden", testid: "vd-panel" });
    const dot = h("span", { class: "vd-dot", testid: "vd-recording-indicator" });
    const timeEl = h("span", { class: "vd-time", testid: "vd-duration" }, "0:00");
    const canvas = h("canvas", { class: "vd-wave", width: 360, height: 48, testid: "vd-waveform" });
    const info = h("span", { class: "muted small", testid: "vd-info" }, t("vd_paused_hint"));
    const stopBtn = h("button", { class: "btn danger small", type: "button", testid: "vd-stop" }, "⏹ " + t("vd_stop"));
    const cancelBtn = h("button", { class: "btn small", type: "button", testid: "vd-cancel" }, t("vd_cancel"));
    const review = h("div", { class: "vd-review", testid: "vd-review" });
    panel.append(h("div", { class: "row" }, dot, h("b", {}, t("vd_recording")), timeEl, canvas, stopBtn, cancelBtn), info);
    let rec = null;

    async function start() {
      const c = await config();
      if (!c.stt_ready || !c.stt_ready.length) throw new Error(`${t("vd_unavailable")}: ${(c.stt || []).map((s) => s.reason).join("; ") || c.error || ""}`);
      const s = await api("POST", "/api/voice/sessions", { mode: "dictation", language: langSel.value, project_id: opts.project_id || null });
      const cfg = s.config || {};
      const original = target.value, startPos = target.selectionStart != null && document.activeElement === target ? target.selectionEnd : original.length;
      const before = original.slice(0, startPos), after = original.slice(startPos);
      const sep = before && !/\s$/.test(before) ? (before.endsWith(".") ? " " : "\n") : "";
      rec = { s, cfg, chunks: [], samples: 0, silentMs: 0, seq: 0, uploads: Promise.resolve(), added: "", before: before + sep, after,
              original, started: Date.now(), errors: 0, cancelled: false };
      try { sessionStorage.setItem("aai.voice.dictation", s.token); } catch { /* ignore */ }
      const r0 = rec;
      rec.mic = await openMic((x) => {
        if (r0.cancelled || r0.mic.closed) return;
        r0.chunks.push(x); r0.samples += x.length;
        const quiet = rmsDb(x) < -50;
        r0.silentMs = quiet ? r0.silentMs + 1000 * x.length / r0.mic.rate : 0;
        const secs = r0.samples / r0.mic.rate;
        const target_ = cfg.dictation_chunk_seconds || 20;
        if ((secs >= target_ && r0.silentMs >= 300) || secs >= target_ + 10) cut(false);  // cut at a natural pause
      });
      rec.mic.onEnded = () => { info.textContent = t("vc_mic_lost"); stop(); };
      panel.classList.remove("hidden"); review.replaceChildren();
      drawWave(canvas, rec.mic.analyser);
      rec.timer = setInterval(() => {
        const secs = (Date.now() - r0.started) / 1000; timeEl.textContent = mmss(secs);
        if (secs > 60 * (cfg.max_dictation_minutes || 60)) stop();
      }, 500);
      statusEl.textContent = t("voice_listening");
      if (opts.onState) opts.onState("listening");
    }
    function cut(final, r) {
      r = r || rec; if (!r || !r.chunks.length) return r ? r.uploads : Promise.resolve();
      const blob = encodeWav(r.chunks, r.mic.rate); r.chunks = []; r.samples = 0; r.silentMs = 0;
      const seq = ++r.seq;
      r.uploads = r.uploads.then(async () => {
        if (r.cancelled) return;
        info.textContent = `${t("vd_piece")} ${seq}...`;
        let res = null;
        for (let attempt = 0; attempt < 2 && !res; attempt++) {
          try {
            const resp = await fetch(`/api/voice/sessions/${r.s.token}/chunk?seq=${seq}&language=${langSel.value}${final ? "&final=true" : ""}`,
              { method: "POST", body: blob, headers: { "Content-Type": "audio/wav", ...csrfHeaders() }, credentials: "same-origin" });
            const data = await resp.json().catch(() => ({}));
            if (!resp.ok) throw new Error(data.detail || data.message || `HTTP ${resp.status}`);
            res = data;
          } catch (e) { if (attempt) { r.errors++; info.textContent = e.message; } }
        }
        if (res && res.text && !r.cancelled) {
          r.added = r.added ? r.added + " " + res.text : res.text;
          target.value = r.before + r.added + r.after;
          target.dispatchEvent(new Event("input"));
          info.textContent = `${t("vd_piece")} ${seq}: ✓ (${res.engine || ""} ${res.compute_seconds || ""}s)`;
        } else if (res && res.skipped) info.textContent = t("vd_paused_hint");
      });
      return r.uploads;
    }
    async function stop() {
      const r = rec; if (!r) return; rec = null;
      clearInterval(r.timer); canvas.dataset.stop = "1";
      await r.mic.close();
      statusEl.textContent = t("voice_transcribing");
      if (opts.onState) opts.onState("processing");
      await cut(true, r);  // rec is already cleared, so pass the recording explicitly
      try { sessionStorage.removeItem("aai.voice.dictation"); } catch { /* ignore */ }
      fetch(`/api/voice/sessions/${r.s.token}`, { method: "DELETE", headers: csrfHeaders(), credentials: "same-origin" });
      panel.classList.add("hidden"); delete canvas.dataset.stop;
      statusEl.textContent = r.added ? t("vd_done") : t("vd_nothing");
      if (opts.onState) opts.onState("idle");
      target.focus();
      if (r.added) showReview(r.added);
      if (opts.onDictated) opts.onDictated(r.added);
      if (r.cfg.auto_submit_dictation && opts.onSubmit) opts.onSubmit();
    }
    async function cancel() {
      const r = rec; if (!r) return; rec = null; r.cancelled = true;
      clearInterval(r.timer); canvas.dataset.stop = "1"; await r.mic.close();
      target.value = r.original; target.dispatchEvent(new Event("input"));
      try { sessionStorage.removeItem("aai.voice.dictation"); } catch { /* ignore */ }
      fetch(`/api/voice/sessions/${r.s.token}`, { method: "DELETE", headers: csrfHeaders(), credentials: "same-origin" });
      panel.classList.add("hidden"); delete canvas.dataset.stop;
      statusEl.textContent = t("vd_cancelled");
      if (opts.onState) opts.onState("idle");
    }
    async function showReview(text) {
      const items = await api("POST", `/api/voice/review${opts.project_id ? "?project_id=" + opts.project_id : ""}`, { text }).catch(() => []);
      if (!items.length) return review.replaceChildren();
      review.replaceChildren(h("span", { class: "muted small" }, t("vd_review") + ": "), ...items.slice(0, 12).map((it, i) =>
        h("span", { class: `vd-chip ${it.type}`, testid: `vd-review-${i}`, title: it.reason }, `“${it.heard}”`,
          it.suggestion ? h("button", { class: "btn small", type: "button", testid: `vd-accept-${i}`, onclick: () => {
            const idx = target.value.indexOf(it.heard); if (idx >= 0) { target.value = target.value.slice(0, idx) + it.suggestion + target.value.slice(idx + it.heard.length); target.dispatchEvent(new Event("input")); }
            review.removeChild(review.children[i + 1] || review.lastChild); } }, `${t("vd_accept")} ${it.suggestion}`) : h("span", { class: "muted small" }, ` ${t("vd_value")}`))));
    }
    stopBtn.addEventListener("click", () => guarded(stop));
    cancelBtn.addEventListener("click", () => guarded(cancel));
    return { panel, review, toggle: () => guarded(() => (rec ? stop() : start())), active: () => !!rec };
  }

  // ------------------------------------------------------------------ conversation panel (one at a time)
  let conv = null;
  const STATES = ["idle", "listening", "understanding", "thinking", "executing", "searching", "waiting", "speaking", "completed", "error"];

  async function openConversation(opts) {
    if (conv) { conv.focus(); return conv; }
    const c = await config();
    const projects = await api("GET", "/api/projects").catch(() => []);
    const root = h("div", { class: "vc-panel", role: "dialog", "aria-label": t("vc_title"), testid: "vc-panel", dir: "auto" });
    const statePill = h("span", { class: "pill vc-state", testid: "vc-state", "data-state": "idle" }, t("vs_idle"));
    const level = h("canvas", { class: "vc-level", width: 120, height: 24, testid: "vc-level" });
    const log = h("div", { class: "vc-log", testid: "vc-transcript", "aria-live": "polite" });
    const pendingBox = h("div", { class: "vc-pending hidden", testid: "vc-pending" });
    const note = h("div", { class: "muted small", testid: "vc-note" });
    const sel = (testid, options, value) => { const s = h("select", { testid }, options.map(([v, l]) => h("option", { value: v }, l))); s.value = value; return s; };
    const projSel = sel("vc-project", [["", "-"], ...projects.map((p) => [String(p.id), p.name])], opts.project_id ? String(opts.project_id) : "");
    const agentSel = sel("vc-agent", [["", "AAI"], ...c.agents.map((a) => [a.agent_id, `${a.display_name} · ${a.role_title}`])], opts.agent_id || "");
    const langSel = sel("vc-language", [["auto", t("vc_auto")], ["en", "English"], ["ar", "العربية"]], opts.language || store.get("aai.voice.lang", "auto"));
    const voiceSel = sel("vc-voice", [["", t("vc_default_voice")], ...c.voices.map((v) => [v.id, `${v.id} (${v.lang}${v.gender ? ", " + v.gender : ""})`])], "");
    const updSel = sel("vc-updates", [["off", t("vc_off")], ["milestones", t("vc_milestones")], ["detailed", t("vc_detailed")]], (c.config && c.config.progress_updates) || "milestones");
    const vol = h("input", { type: "range", min: 0, max: 1, step: 0.05, value: store.get("aai.voice.volume", "1"), testid: "vc-volume" });
    const speed = h("input", { type: "range", min: 0.5, max: 2, step: 0.1, value: store.get("aai.voice.rate", "1"), testid: "vc-speed" });
    const patience = h("input", { type: "range", min: 0, max: 1, step: 0.1, value: store.get("aai.voice.patience", String((c.config.turn || {}).patience ?? 0.3)), testid: "vc-patience" });
    const modeSel = sel("vc-mode", [["handsfree", t("vc_handsfree")], ["ptt", t("vc_ptt")]], store.get("aai.voice.mode", "handsfree"));
    const muteBtn = h("button", { class: "btn small", type: "button", testid: "vc-mute" }, t("vc_mute"));
    const pauseBtn = h("button", { class: "btn small", type: "button", testid: "vc-pause" }, t("vc_pause"));
    const stopSpeakBtn = h("button", { class: "btn small", type: "button", testid: "vc-stop-speaking" }, "🔇 " + t("vc_stop_speaking"));
    const pttBtn = h("button", { class: "btn small vc-ptt hidden", type: "button", testid: "vc-ptt" }, "🎙 " + t("vc_hold"));
    const endBtn = h("button", { class: "btn danger small", type: "button", testid: "vc-end" }, t("vc_end"));
    const textIn = h("input", { placeholder: t("vc_text"), testid: "vc-text", dir: "auto" });
    const sendBtn = h("button", { class: "btn primary small", type: "button", testid: "vc-send" }, t("vc_send"));
    const field = (label, el) => h("label", { class: "vc-field" }, h("span", {}, label), el);
    root.append(
      h("div", { class: "vc-head" }, h("b", {}, "〰 " + t("vc_title")), statePill, level, h("span", { class: "spacer" }), endBtn),
      h("div", { class: "vc-controls row" }, muteBtn, stopSpeakBtn, pauseBtn, modeSel, pttBtn),
      log, pendingBox,
      h("div", { class: "row" }, textIn, sendBtn),
      h("details", { class: "vc-settings", testid: "vc-settings" }, h("summary", {}, "⚙"),
        h("div", { class: "vc-grid" }, field(t("vc_project"), projSel), field(t("vc_agent"), agentSel), field(t("vc_lang"), langSel),
          field(t("vc_voice"), voiceSel), field(t("vc_updates"), updSel), field(t("vc_volume"), vol), field(t("vc_speed"), speed),
          field(t("vc_patience"), patience))),
      note, h("div", { class: "muted small" }, t("vc_bg")));
    document.body.append(root);

    const st = { token: null, seq: 0, open: true, muted: false, gen: 0, audioQ: [], playing: null, speaking: false,
                 speech: false, speechMs: 0, silentMs: 0, buf: [], pre: [], floor: -60, ptt: false, lastSpokenTurn: opts.after_turn || 0, cfg: c.config, lat: {} };
    const addLine = (who, text, cls, extra) => { log.append(h("div", { class: `vc-line ${cls}`, testid: `vc-line-${cls}` }, h("b", {}, who + ": "), h("span", { dir: "auto" }, text), extra || null)); log.scrollTop = log.scrollHeight; };
    const setState = (s) => { statePill.dataset.state = s; statePill.textContent = t(`vs_${STATES.includes(s) ? s : "error"}`); };

    async function createSession() {
      const body = { mode: opts.mode || (opts.bind_type === "meeting" ? "meeting" : "conversation"), project_id: projSel.value ? Number(projSel.value) : null,
        agent_id: agentSel.value || null, language: langSel.value, bind_type: opts.bind_type || "assistant", bind_id: opts.bind_id || null,
        settings: { progress_updates: updSel.value, rate: Number(speed.value), voice_id: voiceSel.value || null } };
      const s = await api("POST", "/api/voice/sessions", body);
      st.token = s.token; st.seq = 0; st.cfg = s.config || st.cfg;
    }
    const patch = (body) => st.token && api("PATCH", `/api/voice/sessions/${st.token}`, body).catch((e) => toast(e.message, true));
    langSel.addEventListener("change", () => { store.set("aai.voice.lang", langSel.value); patch({ language: langSel.value }); });
    agentSel.addEventListener("change", () => patch({ agent_id: agentSel.value || "" }));
    voiceSel.addEventListener("change", () => patch({ voice_id: voiceSel.value || "" }));
    updSel.addEventListener("change", () => patch({ progress_updates: updSel.value }));
    speed.addEventListener("change", () => { store.set("aai.voice.rate", speed.value); patch({ rate: Number(speed.value) }); });
    vol.addEventListener("input", () => { store.set("aai.voice.volume", vol.value); if (st.playing) st.playing.volume = Number(vol.value); });
    patience.addEventListener("change", () => store.set("aai.voice.patience", patience.value));
    projSel.addEventListener("change", () => guarded(async () => { await closeSession(); await createSession(); addLine("AAI", `${t("vc_project")}: ${projSel.selectedOptions[0].textContent}`, "sys"); }));
    modeSel.addEventListener("change", () => { store.set("aai.voice.mode", modeSel.value); pttBtn.classList.toggle("hidden", modeSel.value !== "ptt"); });
    pttBtn.classList.toggle("hidden", modeSel.value !== "ptt");

    // ---- speaker output (sentence clips, one at a time; dropped on interruption)
    function stopAudio() {
      st.audioQ = []; if (st.playing) { st.playing.pause(); st.playing.src = ""; st.playing = null; }
      if ("speechSynthesis" in window) speechSynthesis.cancel();
      st.speaking = false;
    }
    async function playNext() {
      if (st.playing || !st.audioQ.length) { if (!st.playing && !st.audioQ.length) st.speaking = false; return; }
      const ev = st.audioQ.shift();
      if (ev.generation < st.gen) return playNext();
      try {
        const r = await fetch(`/api/voice/sessions/${st.token}/clips/${ev.clip}`, { credentials: "same-origin" });
        if (!r.ok) return playNext();
        const url = URL.createObjectURL(await r.blob());
        const audio = new Audio(url); audio.volume = Number(vol.value);
        const sink = store.get("aai.voice.speaker", "");
        if (sink && audio.setSinkId) { try { await audio.setSinkId(sink); } catch { /* default device */ } }
        if (ev.generation < st.gen) { URL.revokeObjectURL(url); return playNext(); }
        st.playing = audio; st.speaking = true;
        audio.onended = audio.onerror = () => { URL.revokeObjectURL(url); st.playing = null; playNext(); };
        await audio.play();
      } catch { st.playing = null; playNext(); }
    }
    function localSpeak(text, lang) {  // offline Windows voices only (localService), when the server has no voice
      if (!("speechSynthesis" in window)) return false;
      const v = speechSynthesis.getVoices().find((x) => x.localService && x.lang.toLowerCase().startsWith(lang));
      if (!v) return false;
      const u = new SpeechSynthesisUtterance(text); u.voice = v; u.lang = v.lang; u.rate = Number(speed.value); u.volume = Number(vol.value);
      st.speaking = true; u.onend = () => { st.speaking = false; }; speechSynthesis.speak(u); return true;
    }
    const serverVoiceFor = (lang) => (c.voices || []).some((v) => v.lang === lang);

    // ---- events from the orchestrator (long poll)
    async function pump() {
      while (st.open) {
        if (!st.token) { await new Promise((r) => setTimeout(r, 300)); continue; }
        let data;
        try {
          const r = await fetch(`/api/voice/sessions/${st.token}/events?after=${st.seq}&wait=15`, { credentials: "same-origin" });
          if (r.status === 404) { if (st.open) { note.textContent = "session ended"; } await new Promise((res) => setTimeout(res, 1000)); continue; }
          data = await r.json();
        } catch { await new Promise((res) => setTimeout(res, 1500)); continue; }
        for (const ev of data.events || []) {
          st.seq = Math.max(st.seq, ev.seq);
          if (ev.kind === "state") { if (!st.paused) setState(ev.state); }
          else if (ev.kind === "transcript") addLine(t("vc_you"), ev.text, "user", ev.source === "voice" ? h("span", { class: "muted small" }, ` (${ev.language})`) : null);
          else if (ev.kind === "say") {
            addLine(ev.speaker || t("vc_ai"), ev.text, ev.purpose === "progress" ? "progress" : "ai");
            if (!serverVoiceFor(ev.language) && ev.generation >= st.gen) { if (!localSpeak(ev.text, ev.language)) note.textContent = t("vc_no_voice"); else note.textContent = t("vc_local_voice"); }
          } else if (ev.kind === "audio") { if (ev.generation >= st.gen) { st.audioQ.push(ev); playNext(); } }
          else if (ev.kind === "interrupted") { st.gen = ev.generation; stopAudio(); }
          else if (ev.kind === "pending") showPending(ev.pending);
          else if (ev.kind === "tts_unavailable") note.textContent = `${t("vc_no_voice")} (${ev.message})`;
          else if (ev.kind === "error") addLine("⚠", ev.message, "err");
          else if (ev.kind === "facts") { /* shown as part of the spoken answer */ }
          else if (ev.kind === "latency") {
            if (ev.first_audio_seconds != null) st.lat.audio = ev.first_audio_seconds; else if (ev.llm_first_sentence_seconds != null) st.lat.llm = ev.llm_first_sentence_seconds;
            note.textContent = [st.lat.llm != null ? `LLM first sentence ${st.lat.llm}s` : "", st.lat.audio != null ? `first audio ready ${st.lat.audio}s after your turn (measured on the server)` : ""].filter(Boolean).join(" · ");
          }
          else if (ev.kind === "plan") addLine("AAI", JSON.stringify(ev.plan.summary || ev.plan).slice(0, 300), "sys");
        }
      }
    }
    function showPending(p) {
      pendingBox.classList.toggle("hidden", !p);
      if (!p) return pendingBox.replaceChildren();
      pendingBox.replaceChildren(h("span", {}, p.summary || p.type),
        h("button", { class: "btn primary small", type: "button", testid: "vc-confirm", onclick: () => guarded(() => api("POST", `/api/voice/sessions/${st.token}/confirm`, { accept: true })) }, t("vc_confirm")),
        h("button", { class: "btn small", type: "button", testid: "vc-decline", onclick: () => guarded(() => api("POST", `/api/voice/sessions/${st.token}/confirm`, { accept: false })) }, t("vc_decline")));
    }
    async function interrupt() {
      stopAudio();
      if (!st.token) return;
      const r = await api("POST", `/api/voice/sessions/${st.token}/interrupt`).catch(() => null);
      if (r) st.gen = r.generation;
    }

    // ---- microphone: VAD + end-of-turn in the page
    async function sendUtterance(frames, rate) {
      const blob = encodeWav(frames, rate);
      setState("understanding");
      const r = await fetch(`/api/voice/sessions/${st.token}/utterance?language=${langSel.value}`,
        { method: "POST", body: blob, headers: { "Content-Type": "audio/wav", ...csrfHeaders() }, credentials: "same-origin" });
      if (!r.ok) { const d = await r.json().catch(() => ({})); addLine("⚠", d.detail || d.message || `HTTP ${r.status}`, "err"); setState("listening"); }
    }
    function onFrame(x) {
      if (!st.mic || st.muted || !st.token) return;
      const ms = 1000 * x.length / st.mic.rate, db = rmsDb(x);
      if (modeSel.value === "ptt") {
        if (st.ptt) st.buf.push(x);
        return;
      }
      // adaptive noise floor: follows quiet frames quickly, loud frames slowly
      st.floor = db < st.floor ? st.floor * 0.7 + db * 0.3 : st.floor * 0.995 + db * 0.005;
      const playing = st.speaking || !!st.playing;
      const threshold = st.floor + (playing ? 22 : 12);  // stricter while the AI talks (echo-cancelled residue)
      const loud = db > Math.max(threshold, -55);
      const turn = st.cfg.turn || {};
      const needSilence = (turn.silence_ms || 1100) * (1 + 2 * Number(patience.value));
      if (!st.speech) {
        st.pre.push(x); if (st.pre.length > 4) st.pre.shift();  // ~350 ms pre-roll
        st.speechMs = loud ? st.speechMs + ms : 0;
        if (st.speechMs >= (playing ? 300 : 120)) {
          st.speech = true; st.buf = [...st.pre]; st.silentMs = 0; st.turnMs = 0;
          if (playing) interrupt();  // barge-in: stop speaking at once; the server ignores our own echo
          setState("listening");
        }
        return;
      }
      st.buf.push(x); st.turnMs += ms;
      st.silentMs = loud ? 0 : st.silentMs + ms;
      if (st.silentMs >= needSilence || st.turnMs >= 1000 * (turn.max_turn_seconds || 120)) {
        const frames = st.buf; st.buf = []; st.speech = false; st.speechMs = 0;
        if (st.turnMs - st.silentMs >= (turn.min_speech_ms || 350)) sendUtterance(frames, st.mic.rate).catch((e) => addLine("⚠", e.message, "err"));
      }
    }
    async function micOn() {
      st.mic = await openMic(onFrame);
      st.mic.onEnded = () => { note.textContent = t("vc_mic_lost"); st.muted = true; muteBtn.textContent = t("vc_unmute"); st.mic = null; };
      drawWave(level, st.mic.analyser);
    }
    muteBtn.addEventListener("click", () => guarded(async () => {
      st.muted = !st.muted;
      if (!st.muted && !st.mic) await micOn();
      if (st.mic) st.mic.stream.getAudioTracks().forEach((tr) => { tr.enabled = !st.muted && !st.paused; });
      muteBtn.textContent = st.muted ? t("vc_unmute") : t("vc_mute");
      st.speech = false; st.buf = [];
    }));
    stopSpeakBtn.addEventListener("click", () => guarded(interrupt));
    // Pause conversation: stop speaking and stop listening, keep the session and its context; tasks are untouched.
    pauseBtn.addEventListener("click", () => guarded(async () => {
      st.paused = !st.paused;
      if (st.paused) { await interrupt(); if (st.mic) st.mic.stream.getAudioTracks().forEach((tr) => { tr.enabled = false; }); setState("waiting"); note.textContent = t("vc_paused"); }
      else { if (!st.muted && st.mic) st.mic.stream.getAudioTracks().forEach((tr) => { tr.enabled = true; }); setState("listening"); note.textContent = ""; }
      st.speech = false; st.buf = [];
      pauseBtn.textContent = st.paused ? t("vc_resume") : t("vc_pause");
    }));
    const pttDown = () => { if (modeSel.value !== "ptt" || st.ptt) return; if (st.speaking || st.playing) interrupt(); st.ptt = true; st.buf = []; setState("listening"); pttBtn.classList.add("danger"); };
    const pttUp = () => { if (!st.ptt) return; st.ptt = false; pttBtn.classList.remove("danger"); const f = st.buf; st.buf = []; if (f.length) sendUtterance(f, st.mic.rate).catch((e) => addLine("⚠", e.message, "err")); };
    pttBtn.addEventListener("pointerdown", pttDown); pttBtn.addEventListener("pointerup", pttUp); pttBtn.addEventListener("pointerleave", pttUp);
    const keyDown = (e) => { if (e.code === "Space" && modeSel.value === "ptt" && document.activeElement !== textIn) { e.preventDefault(); pttDown(); } if (e.key === "Escape") interrupt(); };
    const keyUp = (e) => { if (e.code === "Space" && modeSel.value === "ptt") pttUp(); };
    document.addEventListener("keydown", keyDown); document.addEventListener("keyup", keyUp);
    const send = () => guarded(async () => { const v = textIn.value.trim(); if (!v) return; textIn.value = ""; if (st.speaking) await interrupt(); await api("POST", `/api/voice/sessions/${st.token}/text`, { text: v }); });
    sendBtn.addEventListener("click", send);
    textIn.addEventListener("keydown", (e) => { if (e.key === "Enter") send(); });

    async function closeSession() {
      if (!st.token) return;
      const tok = st.token; st.token = null;
      const r = await fetch(`/api/voice/sessions/${tok}`, { method: "DELETE", headers: csrfHeaders(), credentials: "same-origin" }).then((x) => x.json()).catch(() => ({}));
      if (r.background_tasks) toast(t("vc_bg"));
    }
    async function end() {
      st.open = false; stopAudio(); level.dataset.stop = "1";
      if (st.mic) await st.mic.close();  // microphone is released: no recording after the session ends
      document.removeEventListener("keydown", keyDown); document.removeEventListener("keyup", keyUp);
      await closeSession(); root.remove(); conv = null;
    }
    endBtn.addEventListener("click", () => guarded(end));

    conv = { focus: () => textIn.focus(), end, root, opts, st,
      meetingSpeak: (mid, after) => (opts.bind_type === "meeting" && Number(opts.bind_id) === Number(mid) && st.token
        ? api("POST", `/api/voice/sessions/${st.token}/meeting-speak`, { after_turn: after }).catch(() => null) : null) };
    try {
      await createSession();
      await micOn();
      setState("listening");
    } catch (e) { addLine("⚠", e.message, "err"); }
    pump();
    textIn.focus();
    return conv;
  }

  // ------------------------------------------------------------------ the two buttons
  function voiceInput(target, opts) {
    opts = opts || {};
    const status = h("span", { class: "muted small", testid: "voice-status" });
    const lang = h("select", { testid: "voice-language", class: "voice-lang", "aria-label": t("vc_lang") },
      ["auto", "en", "ar"].map((l) => h("option", { value: l }, t(`voice_lang_${l}`))));
    lang.value = opts.language || store.get("aai.voice.lang", "auto");
    lang.addEventListener("change", () => store.set("aai.voice.lang", lang.value));
    const d = dictation(target, opts, status, lang);
    const mic = h("button", { class: "btn vbtn", type: "button", testid: "voice-button", title: t("vd_dictate"), "aria-label": t("vd_dictate"), onclick: () => d.toggle() }, "🎤");
    const wave = h("button", { class: "btn vbtn", type: "button", testid: "voice-conversation-button", title: t("vc_open"), "aria-label": t("vc_open"),
      onclick: () => guarded(() => openConversation(opts.get ? { ...opts, ...opts.get() } : opts)) }, "〰");
    config().then((c) => {
      if (!c.stt_ready || !c.stt_ready.length) {
        mic.disabled = true; status.textContent = t("voice_unavailable"); status.title = (c.stt || []).map((s) => s.reason).join("; ") || c.error || "";
      } else status.textContent = "";
      if (!c.accepting) { mic.disabled = true; wave.disabled = true; status.textContent = t("vd_unavailable"); }
    });
    return h("div", { class: "voice", testid: "voice-input" }, h("div", { class: "row" }, mic, opts.dictationOnly ? null : wave, lang, status), d.panel, d.review);
  }


  // ------------------------------------------------------------------ Voice Command Center page
  Object.assign(window.I18N.en, {
    vp_service: "Voice service", vp_start: "Start", vp_stop: "Stop", vp_restart: "Restart (reload models)", vp_engines: "Speech recognition engines",
    vp_voices: "Voices", vp_preview: "Preview", vp_devices: "Microphone and speakers", vp_mic: "Microphone", vp_speaker: "Speaker",
    vp_test_mic: "Test microphone (records 3 s and plays it back)", vp_test_speaker: "Test speaker", vp_settings: "Voice settings",
    vp_terms: "Terminology dictionary", vp_term: "Term", vp_aliases: "Heard as (comma separated)", vp_spoken: "Pronounce as", vp_add: "Add",
    vp_recover: "Recover dictations", vp_bench: "Hardware benchmark", vp_run_bench: "Run benchmark on this server", vp_components: "Offline components",
    vp_import: "Import voice resource package (.zip)", vp_trouble: "Troubleshooting", vp_try: "Try both voice modes", vp_sessions: "Active sessions",
    vp_no_reports: "No benchmark has been run on this server yet.", vp_saved: "Settings saved", vp_hw: "Detected hardware",
  });
  Object.assign(window.I18N.ar, {
    vp_service: "خدمة الصوت", vp_start: "تشغيل", vp_stop: "إيقاف", vp_restart: "إعادة التشغيل (إعادة تحميل النماذج)", vp_engines: "محركات التعرف على الكلام",
    vp_voices: "الأصوات", vp_preview: "معاينة", vp_devices: "الميكروفون ومكبرات الصوت", vp_mic: "الميكروفون", vp_speaker: "مكبر الصوت",
    vp_test_mic: "اختبار الميكروفون (يسجل 3 ثوانٍ ثم يعيد تشغيلها)", vp_test_speaker: "اختبار مكبر الصوت", vp_settings: "إعدادات الصوت",
    vp_terms: "قاموس المصطلحات", vp_term: "المصطلح", vp_aliases: "يُسمع كـ (مفصولة بفواصل)", vp_spoken: "يُنطق كـ", vp_add: "إضافة",
    vp_recover: "استعادة الإملاءات", vp_bench: "قياس أداء العتاد", vp_run_bench: "تشغيل القياس على هذا الخادم", vp_components: "المكونات المحلية",
    vp_import: "استيراد حزمة موارد صوتية (.zip)", vp_trouble: "حل المشكلات", vp_try: "جرّب وضعي الصوت", vp_sessions: "الجلسات النشطة",
    vp_no_reports: "لم يُشغَّل أي قياس على هذا الخادم بعد.", vp_saved: "تم حفظ الإعدادات", vp_hw: "العتاد المكتشف",
  });

  A.PAGES.voice = async (page) => {
    cfgP = null;
    const [health, comps, bench, hw] = await Promise.all([api("GET", "/api/voice/health"), api("GET", "/api/voice/components"),
      api("GET", "/api/voice/benchmarks"), api("GET", "/api/voice/hardware")]);
    const card = (testid, title, ...kids) => h("div", { class: "card", testid }, h("h3", {}, title), ...kids);
    const tbl = (head, rows) => (!rows.length ? h("p", { class: "empty" }, t("no_data")) : h("div", { class: "table-wrap" }, h("table", {},
      h("thead", {}, h("tr", {}, head.map((x) => h("th", {}, label(x))))), h("tbody", {}, rows.map((r) => h("tr", {}, r.map((x) => h("td", {}, x ?? ""))))))));
    const svc = (op) => h("button", { class: "btn small", testid: `vp-service-${op}`, disabled: !can("system.control"), onclick: () => guarded(async () => { await api("POST", `/api/voice/service/${op}`); A.route(); }) }, t(`vp_${op}`));
    const box = h("textarea", { rows: 4, testid: "voice-test-text", dir: "auto" });
    const parts = [
      card("voice-page", t("vp_service"),
        h("p", {}, A.pill(health.accepting ? "succeeded" : "failed"), ` STT: ${health.stt_ready.join(", ") || "-"} · TTS: ${health.tts.available ? (health.tts.languages || []).join(", ") : health.tts.reason} · VAD: ${health.vad}`),
        h("p", { class: "muted small", testid: "vp-sessions" }, `${t("vp_sessions")}: dictation ${health.sessions.dictation}, conversation ${health.sessions.conversation}, meeting ${health.sessions.meeting} · queues STT ${health.queues.stt.running}/${health.queues.stt.slots} (+${health.queues.stt.waiting}), TTS ${health.queues.tts.running}/${health.queues.tts.slots} · watching tasks ${health.watching_tasks}`),
        h("div", { class: "row" }, svc("start"), svc("stop"), svc("restart")),
        health.recent_failures.length ? h("pre", { class: "small" }, health.recent_failures.map((f) => `${new Date(f.ts * 1000).toISOString()} ${f.engine}: ${f.error}`).join("\n")) : null),
      card("vp-try", t("vp_try"), voiceInput(box, { bind_type: "assistant" }), box),
      card("vp-engines", t("vp_engines"), tbl(["engine", "status", "models", "reason"], health.stt.map((s) => [s.id, s.available ? "ready" : "not ready", (s.models || []).join(", ") || "-", s.reason]))),
    ];
    // voices with preview
    const voicesTbl = tbl(["voice", "language", "gender", ""], health.voices.map((v) => [v.id, v.language, v.gender || "not declared",
      h("button", { class: "btn small", testid: `vp-preview-${v.id}`, onclick: () => guarded(() => preview({ voice_id: v.id, language: v.lang })) }, "▶ " + t("vp_preview"))]));
    parts.push(card("vp-voices", t("vp_voices"), voicesTbl));
    // devices
    const micSel = h("select", { testid: "vp-mic" }), spkSel = h("select", { testid: "vp-speaker" });
    const devInfo = h("span", { class: "muted small", testid: "vp-device-info" });
    async function listDevices() {
      if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) { devInfo.textContent = t("voice_no_mic"); return; }
      const ds = await navigator.mediaDevices.enumerateDevices();
      micSel.replaceChildren(h("option", { value: "" }, "default"), ...ds.filter((d) => d.kind === "audioinput").map((d, i) => h("option", { value: d.deviceId }, d.label || `microphone ${i + 1}`)));
      spkSel.replaceChildren(h("option", { value: "" }, "default"), ...ds.filter((d) => d.kind === "audiooutput").map((d, i) => h("option", { value: d.deviceId }, d.label || `speaker ${i + 1}`)));
      micSel.value = store.get("aai.voice.mic", ""); spkSel.value = store.get("aai.voice.speaker", "");
      if (!ds.some((d) => d.label)) devInfo.textContent = "Device names appear after the browser has been allowed to use the microphone once.";
    }
    micSel.addEventListener("change", () => store.set("aai.voice.mic", micSel.value));
    spkSel.addEventListener("change", () => store.set("aai.voice.speaker", spkSel.value));
    listDevices();
    const testMic = () => guarded(async () => {
      const frames = []; const mic = await openMic((x) => frames.push(x));
      devInfo.textContent = "recording 3 s..."; await new Promise((r) => setTimeout(r, 3000)); await mic.close();
      const blob = encodeWav(frames, mic.rate); const a = new Audio(URL.createObjectURL(blob));
      const sink = store.get("aai.voice.speaker", ""); if (sink && a.setSinkId) await a.setSinkId(sink).catch(() => null);
      devInfo.textContent = `recorded ${(blob.size / 32000).toFixed(1)} s, level ${Math.round(Math.max(...frames.map(rmsDb)))} dB, playing back`; a.play();
      listDevices();
    });
    parts.push(card("vp-devices", t("vp_devices"), h("div", { class: "two" }, h("label", {}, h("span", {}, t("vp_mic")), micSel), h("label", {}, h("span", {}, t("vp_speaker")), spkSel)),
      h("div", { class: "row" }, h("button", { class: "btn small", testid: "vp-test-mic", onclick: testMic }, "🎤 " + t("vp_test_mic")),
        h("button", { class: "btn small", testid: "vp-test-speaker", onclick: () => guarded(() => preview({ language: A.S.lang === "ar" ? "ar" : "en" })) }, "🔊 " + t("vp_test_speaker"))), devInfo));
    // settings
    if (can("settings.write")) {
      const c = (await config()).config || {};
      const turn = c.turn || {};
      const f = {
        silence_ms: h("input", { type: "number", min: 300, max: 5000, step: 100, value: turn.silence_ms, testid: "vp-silence" }),
        patience: h("input", { type: "number", min: 0, max: 1, step: 0.1, value: turn.patience, testid: "vp-patience" }),
        dictation_chunk_seconds: h("input", { type: "number", min: 5, max: 120, value: c.dictation_chunk_seconds, testid: "vp-chunk" }),
        max_dictation_minutes: h("input", { type: "number", min: 1, max: 240, value: c.max_dictation_minutes, testid: "vp-max-dictation" }),
        progress_updates: h("select", { testid: "vp-progress" }, ["off", "milestones", "detailed"].map((x) => h("option", { value: x }, t(`vc_${x}`)))),
        progress_min_interval_seconds: h("input", { type: "number", min: 3, max: 600, value: c.progress_min_interval_seconds, testid: "vp-progress-interval" }),
        transcript_retention_days: h("input", { type: "number", min: 0, max: 3650, value: c.transcript_retention_days, testid: "vp-retention" }),
        auto_submit_dictation: h("select", { testid: "vp-autosubmit" }, ["false", "true"].map((x) => h("option", { value: x }, A.label(x === "true" ? "yes" : "no")))),
      };
      f.progress_updates.value = c.progress_updates || "milestones"; f.auto_submit_dictation.value = String(!!c.auto_submit_dictation);
      parts.push(card("vp-settings", t("vp_settings"), h("div", { class: "two" }, ...Object.entries(f).map(([k, el]) => h("label", {}, h("span", {}, A.label(k)), el))),
        h("button", { class: "btn primary", testid: "vp-save", onclick: () => guarded(async () => {
          await api("PATCH", "/api/voice/settings", { turn: { silence_ms: Number(f.silence_ms.value), patience: Number(f.patience.value) },
            dictation_chunk_seconds: Number(f.dictation_chunk_seconds.value), max_dictation_minutes: Number(f.max_dictation_minutes.value),
            progress_updates: f.progress_updates.value, progress_min_interval_seconds: Number(f.progress_min_interval_seconds.value),
            transcript_retention_days: Number(f.transcript_retention_days.value), auto_submit_dictation: f.auto_submit_dictation.value === "true" });
          cfgP = null; toast(t("vp_saved")); }) }, t("save"))));
    }
    // terminology
    const terms = await api("GET", "/api/voice/terms");
    const term = h("input", { testid: "vp-term" }), aliases = h("input", { testid: "vp-aliases" }), spoken = h("input", { testid: "vp-spoken" });
    parts.push(card("vp-terms", t("vp_terms"),
      tbl(["term", "heard as", "pronounce as", ""], terms.map((x) => [x.term, (x.aliases || []).join(", "), x.spoken_as || "",
        x.builtin ? h("span", { class: "muted small" }, "built-in") : h("button", { class: "btn small", testid: `vp-term-del-${x.id}`, onclick: () => guarded(async () => { await api("DELETE", `/api/voice/terms/${x.id}`); A.route(); }) }, t("delete"))])),
      can("settings.write") ? h("div", { class: "row" }, h("label", {}, h("span", {}, t("vp_term")), term), h("label", {}, h("span", {}, t("vp_aliases")), aliases),
        h("label", {}, h("span", {}, t("vp_spoken")), spoken), h("button", { class: "btn", testid: "vp-term-add", onclick: () => guarded(async () => {
          await api("POST", "/api/voice/terms", { term: term.value, aliases: aliases.value.split(",").map((x) => x.trim()).filter(Boolean), spoken_as: spoken.value }); A.route(); }) }, t("vp_add"))) : null));
    // recover dictations
    const rec = await api("GET", "/api/voice/dictations/recover").catch(() => []);
    parts.push(card("vp-recover", t("vp_recover"), rec.length ? h("div", {}, rec.map((r, i) => h("div", { class: "vd-recover", testid: `vp-recover-${i}` },
      h("div", { class: "muted small" }, `${A.fmt(r.created_at)} · ${r.status}`), h("textarea", { rows: 3, readonly: true, dir: "auto" }, r.text),
      h("button", { class: "btn small", onclick: () => guarded(async () => { await navigator.clipboard.writeText(r.text); toast("copied"); }) }, "⧉")))) : h("p", { class: "muted" }, t("no_data"))));
    // benchmark + hardware
    const reportView = (r) => h("div", { class: "vp-report" }, h("p", {}, h("b", {}, r.generated_at), ` · ${r.hardware}`),
      tbl(["engine", "model", "lang", "synthetic", "recordings", "WER", "CER", "RTF", "load s", "peak RAM MB"],
        (r.stt || []).flatMap((s) => s.error ? [[s.engine, s.model, "error", "", "", "", "", "", "", s.error]] : summarise(s))),
      tbl(["voice", "lang", "gender", "load s", "first sentence s", "peak RAM MB"], (r.tts || []).map((x) => [x.voice, x.language, x.gender, x.load_seconds, x.first_sentence_seconds, x.peak_rss_mb])),
      r.concurrency && r.concurrency.length ? tbl(["engine", "model", "concurrent", "p50 s", "p95 s", "throughput"], r.concurrency.map((c) => [c.engine, c.model, c.concurrent_requests, c.latency_p50, c.latency_p95, c.throughput_audio_s_per_s])) : null,
      (r.notes || []).length ? h("ul", {}, r.notes.map((n) => h("li", { class: "muted small" }, n))) : null);
    function summarise(s) {
      const by = {};
      for (const c of s.cases || []) (by[`${c.language}|${c.synthetic}`] = by[`${c.language}|${c.synthetic}`] || []).push(c);
      return Object.entries(by).map(([k, cs]) => { const [lang, syn] = k.split("|"); const a = cs.reduce((x, c) => x + c.audio_seconds, 0), cmp = cs.reduce((x, c) => x + c.compute_seconds, 0);
        return [s.engine, s.model, lang, syn, cs.length, (cs.reduce((x, c) => x + c.wer, 0) / cs.length).toFixed(3), (cs.reduce((x, c) => x + c.cer, 0) / cs.length).toFixed(3), (cmp / a).toFixed(3), s.load_and_warmup_seconds, s.peak_rss_mb]; });
    }
    parts.push(card("vp-bench", t("vp_bench"), h("p", { class: "muted small", testid: "vp-hardware" }, `${t("vp_hw")}: ${hw.summary}`),
      can("system.control") ? h("button", { class: "btn", testid: "vp-run-bench", disabled: bench.running, onclick: () => guarded(async () => { const r = await api("POST", "/api/voice/benchmarks", {}); toast(r.audio_dir); }) }, t("vp_run_bench")) : null,
      bench.error ? h("p", { class: "error" }, bench.error) : null,
      bench.reports.length ? reportView(bench.reports[0]) : h("p", { class: "muted" }, t("vp_no_reports"))));
    // components + import
    const pkg = h("input", { type: "file", accept: ".zip", testid: "vp-package" });
    parts.push(card("vp-components", t("vp_components"), tbl(["component", "kind", "status", "version / size", "licence"], comps.components.map((x) => [x.name, x.kind, x.status,
      x.installed_version || (x.size_bytes ? `${(x.size_bytes / 1048576).toFixed(0)} MB` : ""), x.license || ""])),
      can("settings.write") ? h("div", { class: "row" }, h("label", {}, h("span", {}, t("vp_import")), pkg), h("button", { class: "btn", testid: "vp-import", onclick: () => guarded(async () => {
        if (!pkg.files[0]) return; const r = await fetch("/api/voice/packages", { method: "POST", body: pkg.files[0], headers: { "Content-Type": "application/zip", ...csrfHeaders() }, credentials: "same-origin" });
        const d = await r.json(); if (!r.ok) throw new Error(d.detail || d.message); toast(`${d.name} ${d.version}: ${d.installed.length} files`); A.route(); }) }, t("vp_add"))) : null));
    parts.push(card("vp-trouble", t("vp_trouble"), h("ul", {},
      ["Microphone access needs http://127.0.0.1 / localhost or HTTPS in Edge and Chrome; on another address the browser hides the microphone.",
       "If the browser shows 'blocked', click the lock icon in the address bar and allow the microphone for this site, then reload.",
       "No device names in the lists: allow the microphone once (Test microphone), then the names appear.",
       "Your own voice is cut off in conversation: increase Pause tolerance or Voice settings > silence_ms.",
       "The AI interrupts itself: use a headset, or switch to Push to talk; echo cancellation needs the browser's default audio processing.",
       "No Arabic female voice: none is installed (see Offline components). The browser can use an offline Windows Arabic voice if the speech pack is installed.",
       "Connection problems: the page keeps the session for 30 minutes of inactivity; transcripts of an interrupted dictation are under Recover dictations."].map((x) => h("li", {}, x)))));
    page.append(...parts);
  };
  async function preview(body) {
    const r = await fetch("/api/voice/preview", { method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json", ...csrfHeaders() }, credentials: "same-origin" });
    if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.detail || d.message || `HTTP ${r.status}`); }
    const a = new Audio(URL.createObjectURL(await r.blob()));
    const sink = store.get("aai.voice.speaker", ""); if (sink && a.setSinkId) await a.setSinkId(sink).catch(() => null);
    await a.play();
  }

  A.voiceInput = voiceInput;
  A.voice = { openConversation, encodeWav, openMic, config, reset: () => { cfgP = null; },
    meetingActive: (mid) => !!(conv && conv.opts.bind_type === "meeting" && Number(conv.opts.bind_id) === Number(mid)),
    meetingSpeak: (mid, after) => conv && conv.meetingSpeak(mid, after) };
})();
