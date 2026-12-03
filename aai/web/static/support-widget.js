/* AAI support assistant widget for delivered applications.
 *
 * Embed in the delivered application's pages:
 *   <script src="https://AAI-SERVER:8790/static/support-widget.js" data-aai-channel="CHANNEL-TOKEN"
 *           data-title="Help" data-lang="en" defer></script>
 * The application's Content-Security-Policy must allow script-src and connect-src to the AAI server.
 * All text is inserted with textContent (never as HTML), inside a shadow root so the page's styles are untouched.
 */
(function () {
  "use strict";
  var script = document.currentScript;
  if (!script || !script.dataset.aaiChannel) return;
  var server = new URL(script.src).origin;
  var token = script.dataset.aaiChannel;
  var ar = (script.dataset.lang || document.documentElement.lang || "").slice(0, 2) === "ar";
  var T = ar ? {
    open: "مساعدة", title: script.dataset.title || "المساعدة", placeholder: "اكتب سؤالك...", send: "إرسال",
    ticket: "التواصل مع فريق الدعم", ticketPrompt: "صف المشكلة وطريقة التواصل معك (اختياري)", sent: "تم إرسال طلبك إلى فريق الدعم. رقم التذكرة: ",
    sources: "المصادر: ", error: "تعذر الاتصال بخدمة المساعدة.", hello: "مرحباً، اسألني عن استخدام هذا التطبيق.", contact: "وسيلة التواصل (اختياري)"
  } : {
    open: "Help", title: script.dataset.title || "Help", placeholder: "Type your question...", send: "Send",
    ticket: "Contact the support team", ticketPrompt: "Describe the problem", sent: "Your request was sent to the support team. Ticket number: ",
    sources: "Sources: ", error: "The help service could not be reached.", hello: "Hello, ask me how to use this application.", contact: "How can we contact you? (optional)"
  };
  function store(k, v) { try { if (v === undefined) return localStorage.getItem("aai-support-" + k); localStorage.setItem("aai-support-" + k, v); } catch (e) { return null; } }
  var visitor = store("visitor");
  if (!visitor || !/^[A-Za-z0-9_-]{8,64}$/.test(visitor)) {
    var a = new Uint8Array(16); crypto.getRandomValues(a);
    visitor = Array.prototype.map.call(a, function (b) { return ("0" + b.toString(16)).slice(-2); }).join("");
    store("visitor", visitor);
  }
  var conversation = parseInt(store("conversation-" + token) || "0", 10) || null;

  var host = document.createElement("div");
  host.setAttribute("data-aai-support", "");
  document.body.appendChild(host);
  var root = host.attachShadow({ mode: "open" });
  var style = document.createElement("style");
  style.textContent = [
    ":host{all:initial}",
    ".btn{position:fixed;bottom:20px;" + (ar ? "left" : "right") + ":20px;z-index:2147483000;background:#0b3d91;color:#fff;border:0;border-radius:999px;padding:12px 18px;font:600 14px system-ui,'Segoe UI',sans-serif;cursor:pointer;box-shadow:0 4px 16px rgba(0,0,0,.2)}",
    ".panel{position:fixed;bottom:76px;" + (ar ? "left" : "right") + ":20px;z-index:2147483000;width:min(380px,calc(100vw - 32px));height:min(520px,calc(100vh - 100px));display:flex;flex-direction:column;background:#fff;color:#0f172a;border:1px solid #d9dee8;border-radius:12px;box-shadow:0 8px 32px rgba(0,0,0,.2);font:14px system-ui,'Segoe UI',sans-serif;direction:" + (ar ? "rtl" : "ltr") + "}",
    ".hidden{display:none}", "header{padding:12px 14px;font-weight:700;border-bottom:1px solid #e5e7eb}",
    ".log{flex:1;overflow:auto;padding:12px;display:flex;flex-direction:column;gap:8px}",
    ".m{padding:8px 10px;border-radius:10px;max-width:85%;white-space:pre-wrap;word-break:break-word}",
    ".u{align-self:flex-end;background:#0b3d91;color:#fff}", ".a{align-self:flex-start;background:#eef2f8}",
    ".src{font-size:12px;color:#5b6577;margin-top:4px}",
    "form{display:flex;gap:6px;padding:10px;border-top:1px solid #e5e7eb}",
    "input,textarea{flex:1;font:inherit;padding:8px;border:1px solid #d9dee8;border-radius:8px}",
    "button.s{background:#0b3d91;color:#fff;border:0;border-radius:8px;padding:8px 12px;font:inherit;cursor:pointer}",
    ".link{background:none;border:0;color:#0b3d91;text-decoration:underline;cursor:pointer;font:inherit;padding:0 12px 10px;text-align:start}",
    ".tk{display:flex;flex-direction:column;gap:6px;padding:0 10px 10px}",
    "@media (prefers-color-scheme: dark){.panel{background:#111a2c;color:#e5e9f2;border-color:#253250}.a{background:#17223a}input,textarea{background:#0b1220;color:#e5e9f2;border-color:#253250}}"
  ].join("\n");
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; }
  var btn = el("button", "btn", T.open);
  var panel = el("div", "panel hidden");
  panel.setAttribute("role", "dialog"); panel.setAttribute("aria-label", T.title);
  var log = el("div", "log"); log.setAttribute("aria-live", "polite");
  var form = el("form"); var input = el("input"); input.placeholder = T.placeholder; input.maxLength = 2000;
  var send = el("button", "s", T.send); send.type = "submit";
  form.append(input, send);
  var ticketLink = el("button", "link", T.ticket); ticketLink.type = "button";
  var tk = el("form", "tk hidden"); var tkText = el("textarea"); tkText.placeholder = T.ticketPrompt; tkText.maxLength = 4000;
  var tkContact = el("input"); tkContact.placeholder = T.contact; tkContact.maxLength = 200;
  var tkSend = el("button", "s", T.send); tkSend.type = "submit"; tk.append(tkText, tkContact, tkSend);
  panel.append(el("header", "", T.title), log, form, ticketLink, tk);
  root.append(style, btn, panel);
  function say(cls, text, sources) {
    var m = el("div", "m " + cls, text);
    if (sources && sources.length) m.appendChild(el("div", "src", T.sources + sources.map(function (s) { return "[" + s.n + "] " + s.heading; }).join("; ")));
    log.appendChild(m); log.scrollTop = log.scrollHeight;
  }
  say("a", T.hello);
  function post(action, payload) {
    payload.visitor = visitor;
    return fetch(server + "/api/public/support/" + encodeURIComponent(token) + "/" + action, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), credentials: "omit", mode: "cors"
    }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error(d.message || d.detail || T.error); return d; }); });
  }
  btn.addEventListener("click", function () { panel.classList.toggle("hidden"); if (!panel.classList.contains("hidden")) input.focus(); });
  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var q = input.value.trim(); if (!q) return;
    input.value = ""; say("u", q); send.disabled = true;
    post("ask", { question: q, conversation_id: conversation }).then(function (d) {
      conversation = d.conversation_id; store("conversation-" + token, String(conversation));
      say("a", d.answer, d.sources);
      if (!d.answered) tk.classList.remove("hidden");
    }).catch(function (e) { say("a", e.message || T.error); }).then(function () { send.disabled = false; });
  });
  ticketLink.addEventListener("click", function () { tk.classList.toggle("hidden"); tkText.focus(); });
  tk.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var s = tkText.value.trim(); if (!s) return;
    tkSend.disabled = true;
    post("ticket", { summary: s, contact: tkContact.value.trim() || null, conversation_id: conversation }).then(function (d) {
      say("a", T.sent + d.id); tkText.value = ""; tk.classList.add("hidden");
    }).catch(function (e) { say("a", e.message || T.error); }).then(function () { tkSend.disabled = false; });
  });
})();
