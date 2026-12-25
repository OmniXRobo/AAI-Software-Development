/* Staying signed in: renews the session while the page is open, warns before it ends, and asks for the password on top of the
   page when it has ended, so that unsaved work stays where it is. */
(() => {
  "use strict";
  const { S, $, h, api, t, fmt, guarded, dialog, toast } = window.AAI;

  Object.assign(window.I18N.en, {
    ss_remember: "Stay signed in on this device ({n} days)", ss_title: "Sign in again", ss_ended: "Your session has ended. This page and what you typed are still here.",
    ss_continue: "Sign in and continue", ss_back: "Welcome back. If you had just pressed a button, press it again.", ss_other: "Sign in as another person", ss_sso_done: "I have signed in",
    ss_idle: "You will be signed out in {n} min, because nobody is using this page.", ss_soon: "Your session ends in {n} min. Sign in again before that to keep working.", ss_stay: "Stay signed in", ss_now: "Sign in now",
    ss_where: "Where you are signed in", ss_here: "this browser", ss_trusted: "stays signed in", ss_until: "until", ss_last: "Last used", ss_end: "Sign out there",
  });
  Object.assign(window.I18N.ar, {
    ss_remember: "البقاء مسجلاً على هذا الجهاز ({n} يوماً)", ss_title: "سجّل الدخول من جديد", ss_ended: "انتهت جلستك. هذه الصفحة وما كتبته فيها ما زالا هنا.",
    ss_continue: "تسجيل الدخول والمتابعة", ss_back: "أهلاً بعودتك. إذا كنت قد ضغطت زراً للتو فاضغطه مرة أخرى.", ss_other: "الدخول باسم شخص آخر", ss_sso_done: "سجّلت الدخول",
    ss_idle: "سيتم تسجيل خروجك بعد {n} دقيقة لعدم استخدام هذه الصفحة.", ss_soon: "تنتهي جلستك بعد {n} دقيقة. سجّل الدخول من جديد قبل ذلك لتواصل العمل.", ss_stay: "البقاء مسجلاً", ss_now: "تسجيل الدخول الآن",
    ss_where: "الأجهزة المسجل عليها", ss_here: "هذا المتصفح", ss_trusted: "يبقى مسجلاً", ss_until: "حتى", ss_last: "آخر استخدام", ss_end: "تسجيل الخروج هناك",
  });

  const WARN = 300; // seconds before the end
  let used = true, timer = null, bar = null, box = null, left = null;
  for (const e of ["pointerdown", "keydown", "wheel", "touchstart"]) window.addEventListener(e, () => { used = true; }, { passive: true, capture: true });

  function notice() {
    if (bar) { bar.remove(); bar = null; }
    if (!left || !S.user || S.ended || left.seconds > WARN) return;
    const n = Math.max(1, Math.ceil(left.seconds / 60)), idle = left.why === "idle";
    bar = h("div", { class: "session-bar", role: "alert", testid: "session-warning" }, h("span", {}, t(idle ? "ss_idle" : "ss_soon").replace("{n}", n)),
      h("button", { class: "btn small primary", testid: "session-stay", onclick: () => guarded(async () => { if (idle) { used = true; await beat(); } else ask(); }) }, t(idle ? "ss_stay" : "ss_now")));
    document.body.append(bar);
  }
  async function beat() {
    if (!S.user || S.ended) return;
    const active = used;
    used = false;
    try { left = (await api("GET", `/api/heartbeat${active ? "?active=true" : ""}`)).session; notice(); } catch { used = used || active; /* AAI may be restarting */ }
  }
  function start(me) {
    left = me.session; used = true; S.ended = false;
    clearInterval(timer);
    timer = setInterval(beat, 60000);
    notice();
  }
  function stop() { clearInterval(timer); timer = null; left = null; notice(); if (box) { box.remove(); box = null; } }
  /* The person signs out: nothing of the page stays. */
  function leave() { S.user = null; stop(); location.hash = ""; location.reload(); }

  /* The password on top of the page. The page below stays as it is. */
  function ask() {
    if (box) return;
    const user = S.user.username;
    S.ended = true; notice();
    const pw = h("input", { type: "password", autocomplete: "current-password", required: true, testid: "session-password" });
    const code = h("input", { autocomplete: "one-time-code", dir: "ltr", testid: "session-code" }), codeRow = h("label", { class: "hidden" }, h("span", {}, t("ac_code")), code);
    const error = h("p", { class: "error", role: "alert", testid: "session-error" });
    const done = (me) => {
      if (me.user.username !== user) { location.reload(); return; }
      S.csrf = me.csrf; S.perms = new Set(me.permissions); S.user = me.user;
      box.remove(); box = null; start(me); beat(); toast(t("ss_back"));
    };
    const sso = h("div", { class: "row hidden" }, h("a", { class: "btn", href: "/api/auth/sso/start", target: "_blank", rel: "noopener" }, t("sso")),
      h("button", { type: "button", class: "btn", onclick: () => api("GET", "/api/auth/me").then(done).catch((e) => { error.textContent = e.message; }) }, t("ss_sso_done")));
    const form = h("form", { onsubmit: (e) => { e.preventDefault(); guarded(async () => {
      error.textContent = "";
      try { done(await api("POST", "/api/auth/login", { username: user, password: pw.value, code: code.value, remember: Boolean(remembered) })); } catch (err) {
        if (err.secondFactor) { codeRow.classList.remove("hidden"); code.focus(); }
        error.textContent = err.message; code.value = "";
      }
    }); } }, h("p", {}, t("ss_ended")), h("p", {}, h("b", { dir: "ltr" }, user)), h("label", {}, h("span", {}, t("password")), pw), codeRow, error,
      h("div", { class: "row end" }, h("button", { type: "button", class: "btn ghost", testid: "session-other", onclick: leave }, t("ss_other")), h("button", { class: "btn primary", testid: "session-continue" }, t("ss_continue"))), sso);
    const remembered = left && left.remembered;
    box = h("dialog", { class: "dialog", testid: "session-dialog", "aria-label": t("ss_title"), oncancel: (e) => e.preventDefault() },
      h("div", { class: "dialog-head" }, h("h3", {}, t("ss_title"))), h("div", { class: "dialog-body" }, form));
    document.body.append(box); box.showModal(); pw.focus();
    api("GET", "/api/health").then((d) => sso.classList.toggle("hidden", !(d.sign_in && d.sign_in.sso))).catch(() => {});
  }

  const browser = (ua) => { const b = /Edg\//.test(ua) ? "Edge" : /Firefox\//.test(ua) ? "Firefox" : /Chrome\//.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : "";
    const os = /Windows/.test(ua) ? "Windows" : /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iOS" : /Mac OS/.test(ua) ? "macOS" : /Linux/.test(ua) ? "Linux" : ""; return [b, os].filter(Boolean).join(" · ") || (ua || "").slice(0, 40); };
  async function list() {
    const rows = await api("GET", "/api/auth/sessions");
    return h("div", { testid: "session-list" }, h("h4", {}, t("ss_where")), rows.map((r) => {
      const row = h("div", { class: "row", testid: "session-row" }, h("span", {}, h("b", { dir: "ltr" }, browser(r.device)), r.here ? ` (${t("ss_here")})` : "", h("br"),
        h("span", { class: "muted small" }, `${t("ss_last")} ${fmt(r.last_seen_at)}${r.remembered ? ` · ${t("ss_trusted")} ${t("ss_until")} ${fmt(r.expires_at)}` : ""}${r.address ? ` · ${r.address}` : ""}`)), h("span", { class: "spacer" }),
        r.here ? null : h("button", { class: "btn small", testid: "session-end", onclick: () => guarded(async () => { await api("DELETE", `/api/auth/sessions/${r.id}`); row.remove(); }) }, t("ss_end")));
      return row; }));
  }

  window.AAI.session = { start, stop, ask, leave, list };
})();
