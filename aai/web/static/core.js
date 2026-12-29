/* Shared parts of the AAI screens: building elements, server calls, words, tables, dialogs and messages.
   Plain JavaScript, no external libraries or CDN (offline). All DOM is built with createElement/textContent, never
   innerHTML with data (XSS-safe). Every interactive element has a stable data-testid for Playwright. */
(() => {
  "use strict";
  const S = { user: null, csrf: "", perms: new Set(), lang: localGet("aai.lang", "en"), timers: [], ended: false, onSignedOut: () => {} };

  function localGet(k, d) { try { return localStorage.getItem(k) || d; } catch { return d; } }
  function localSet(k, v) { try { localStorage.setItem(k, v); } catch { /* ignore */ } }
  const $ = (id) => document.getElementById(id);
  const can = (p) => S.perms.has("*") || S.perms.has(p);

  // ---------------- words ----------------
  const t = (k) => (window.I18N[S.lang] && window.I18N[S.lang][k]) || window.I18N.en[k] || k;
  const tr = (text) => (S.lang === "ar" && window.TEXT_AR[text]) || text;
  /* The name of a code the server sends (a column, a status, a choice). */
  function label(code) {
    const key = String(code ?? "");
    if (!key) return "";
    if (S.lang === "ar" && window.LABEL_AR[key]) return window.LABEL_AR[key];
    if (window.LABEL_EN[key] && S.lang !== "ar") return window.LABEL_EN[key];
    if (window.I18N[S.lang][key]) return window.I18N[S.lang][key];
    if (window.LABEL_EN[key]) return window.LABEL_EN[key];
    if (!/^[a-z][a-z0-9_ ]*$/.test(key)) return key;
    const words = key.replace(/_(at|id)$/, "").replaceAll("_", " ");
    return words[0].toUpperCase() + words.slice(1);
  }
  const agentName = (a) => (S.lang === "ar" && window.LABEL_AR[a.id]) || a.name;
  const locale = () => (S.lang === "ar" ? "ar-AE" : "en-GB");
  const fmt = (ts) => { if (!ts) return ""; const d = new Date(ts); return Number.isNaN(d.getTime()) ? String(ts) : d.toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" }); };
  const num = (n) => Number(n).toLocaleString(locale(), { maximumFractionDigits: 2 });
  const size = (bytes) => (bytes >= 1048576 ? `${num(Math.round(bytes / 104857.6) / 10)} MB` : `${num(Math.ceil((bytes || 0) / 1024))} KB`);
  function ago(ts) {
    const s = (Date.now() - new Date(ts).getTime()) / 1000;
    if (!ts || Number.isNaN(s)) return "";
    const rel = new Intl.RelativeTimeFormat(locale(), { numeric: "auto" });
    for (const [unit, n] of [["day", 86400], ["hour", 3600], ["minute", 60]]) if (Math.abs(s) >= n) return rel.format(-Math.round(s / n), unit);
    return rel.format(0, "minute");
  }

  // ---------------- elements ----------------
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "testid") el.dataset.testid = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else if (k === "style") el.style.cssText = v; // the page's security policy refuses style attributes
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }
  const ICONS = {
    overview: "M3 13h8V3H3zM13 21h8V11h-8zM3 21h8v-6H3zM13 3v6h8V3z", build: "M8 6l-6 6 6 6M16 6l6 6-6 6M14 4l-4 16",
    design: "M4 20l4-1L20 7l-3-3L5 16zM14 6l4 4", quality: "M9 12l2 2 4-5M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
    connect: "M9 15l6-6M8 9l-3 3a4 4 0 006 6l3-3M16 15l3-3a4 4 0 00-6-6l-3 3", meet: "M4 5h16v11H9l-5 4z",
    ai: "M7 7h10v10H7zM10 2v3M14 2v3M10 19v3M14 19v3M2 10h3M2 14h3M19 10h3M19 14h3", admin: "M12 9a3 3 0 100 6 3 3 0 000-6zM12 2v4M12 18v4M2 12h4M18 12h4M5 5l3 3M16 16l3 3M19 5l-3 3M8 16l-3 3",
    team: "M9 11a3.5 3.5 0 100-7 3.5 3.5 0 000 7zM2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6M16 4.5a3.5 3.5 0 010 6.4M18 14.4c2.2.8 3.5 2.8 3.5 5.6",
    chevron: "M9 6l6 6-6 6", search: "M11 4a7 7 0 100 14 7 7 0 000-14zM16 16l5 5", close: "M6 6l12 12M18 6L6 18", check: "M5 13l4 4L19 7",
    theme: "M12 3a9 9 0 100 18zM12 3a9 9 0 010 18", alert: "M12 4l9 16H3zM12 10v4M12 17v.5", empty: "M4 13l3-8h10l3 8v6H4zM4 13h5l1 2h4l1-2h5",
  };
  function icon(name, cls) {
    const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg"), path = document.createElementNS(ns, "path");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("class", `icon ${cls || ""}`);
    path.setAttribute("d", ICONS[name]); svg.append(path);
    return svg;
  }
  const pill = (status) => h("span", { class: `pill s-${String(status).replace(/[^\w-]/g, "_")}`, "data-status": status }, label(status));
  const skeleton = () => h("div", { class: "skeleton", testid: "loading", role: "status" }, h("span", { class: "sr-only" }, t("loading")),
    h("div", { class: "sk sk-row" }), h("div", { class: "sk sk-block" }), h("div", { class: "sk sk-block" }));
  const empty = (text, ...actions) => h("div", { class: "empty" }, icon("empty"), h("p", {}, text || t("no_data")), actions);

  // ---------------- server ----------------
  async function api(method, path, body) {
    const opts = { method, headers: {}, credentials: "same-origin" };
    if (body instanceof Blob) { opts.headers["Content-Type"] = body.type || "application/octet-stream"; opts.body = body; }
    else if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    if (method !== "GET") opts.headers["X-CSRF-Token"] = S.csrf;
    if (S.ended && !path.startsWith("/api/auth/") && path !== "/api/health") throw new Error(t("signin")); // the sign-in window is open
    let r;
    try { r = await fetch(path, opts); } catch { throw Object.assign(new Error(t("server_unreachable")), { offline: true }); }
    let data = null;
    try { data = await r.json(); } catch { data = null; }
    if (r.status === 401 && path !== "/api/auth/login") { S.onSignedOut(); throw new Error(t("signin")); }
    if (!r.ok) {
      const detail = data && (data.detail || data.message);
      throw Object.assign(new Error(Array.isArray(detail) ? detail.map((d) => `${label((d.loc || []).at(-1))}: ${d.msg}`).join("; ") : detail || `HTTP ${r.status}`), { status: r.status, secondFactor: Boolean(data && data.second_factor) });
    }
    return data;
  }

  // ---------------- messages and dialogs ----------------
  /* A short message in the corner. Errors stay until they are closed, so they can be read. */
  function toast(msg, isError) {
    const box = $("toast");
    if ([...box.children].some((x) => x.dataset.msg === String(msg))) return;
    const item = h("div", { class: `toast${isError ? " bad" : ""}`, "data-msg": msg, testid: isError ? "toast-error" : "toast" }, icon(isError ? "alert" : "check"),
      h("span", { dir: "auto" }, msg), h("button", { class: "btn ghost small", "aria-label": t("close_message"), onclick: () => item.remove() }, icon("close")));
    box.append(item);
    while (box.children.length > 4) box.firstChild.remove();
    setTimeout(() => item.remove(), isError ? 20000 : 4000);
  }
  /* Runs an action. The button that started it is off until the answer is there, so nothing is sent twice. */
  async function guarded(fn) {
    const ev = window.event, btn = ev && ev.type === "click" && ev.currentTarget instanceof HTMLButtonElement ? ev.currentTarget
      : ev && ev.type === "submit" ? ev.submitter : null;
    const off = btn && !btn.disabled;
    if (off) { btn.disabled = true; btn.setAttribute("aria-busy", "true"); }
    try { await fn(); return true; } catch (e) { toast(e.message, true); return false; } finally { if (off) { btn.disabled = false; btn.removeAttribute("aria-busy"); } }
  }
  function dialog(title, content, testid) {
    const id = `dlg-${Math.random().toString(36).slice(2)}`;
    const el = h("dialog", { class: "dialog", "aria-labelledby": id, testid },
      h("div", { class: "dialog-head" }, h("h3", { id }, title), h("button", { class: "btn ghost small", "aria-label": t("close"), testid: "dialog-close", onclick: () => el.close() }, icon("close"))),
      h("div", { class: "dialog-body" }, content));
    el.addEventListener("close", () => el.remove());
    document.body.append(el);
    el.showModal();
    return el;
  }
  /* Asks before something that cannot be taken back. Gives true only when the person agrees. */
  function confirmed(question, action) {
    return new Promise((done) => {
      let yes = false;
      const el = dialog(t("please_confirm"), [h("p", { dir: "auto" }, question), h("div", { class: "row end" },
        h("button", { class: "btn", testid: "confirm-no", onclick: () => el.close() }, t("keep")),
        h("button", { class: "btn danger", testid: "confirm-yes", onclick: () => { yes = true; el.close(); } }, action || t("yes_continue")))], "confirm-dialog");
      el.addEventListener("close", () => done(yes));
    });
  }
  /* Asks for one line of text. Gives null when the person goes back. */
  function ask(question) {
    return new Promise((done) => {
      let answer = null;
      const text = h("textarea", { rows: 3, "aria-label": question, testid: "ask-text", required: true });
      const el = dialog(t("please_confirm"), h("form", { onsubmit: (e) => { e.preventDefault(); answer = text.value.trim(); if (answer) el.close(); } }, h("label", {}, h("span", {}, question), text),
        h("div", { class: "row end" }, h("button", { class: "btn", type: "button", onclick: () => el.close() }, t("keep")), h("button", { class: "btn primary", type: "submit", testid: "ask-ok" }, t("yes_continue")))), "ask-dialog");
      el.addEventListener("close", () => done(answer));
      text.focus();
    });
  }

  // ---------------- values and tables ----------------
  const CODES = new Set(["status", "severity", "priority", "scenario", "automation_mode", "kind", "stage", "role", "environment", "mode", "decision", "risk",
    "purpose", "category", "language", "last_status", "result", "verdict", "actor_type", "agent_id", "agent", "model_purpose", "type", "frequency", "format", "profile", "engine"]);
  const PILLS = new Set(["status", "severity", "decision", "verdict", "last_status"]);
  const PLAIN_NUMBERS = /(^id|_id|^pid|port|version|cycle|year)$/;
  /* One value for people: dates, yes/no, codes, numbers and lists in words. Never raw JSON. */
  function show(v, key) {
    if (v === null || v === undefined || v === "") return "";
    if (v instanceof Node) return v;
    if (typeof v === "boolean") return label(v ? "yes" : "no");
    if (Array.isArray(v)) return v.every((x) => typeof x !== "object" || x === null) ? v.map((x) => show(x, key)).join(", ") : readable(v);
    if (typeof v === "object") return Object.values(v).some((x) => x && typeof x === "object") ? readable(v)
      : Object.entries(v).map(([k, x]) => `${label(k)}: ${show(x, k)}`).join(" · ");
    if (PILLS.has(key)) return pill(v);
    if (typeof v === "number") return PLAIN_NUMBERS.test(key || "") ? String(v) : num(v);
    if (/^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(v)) return h("time", { datetime: v, title: v }, fmt(v));
    if (v[0] === "{" || v[0] === "[") { try { return show(JSON.parse(v), key); } catch { /* ordinary text */ } }
    if (CODES.has(key) && /^[a-z][a-z0-9_]*$/.test(v)) return label(v);
    return String(v);
  }
  /* A record or document as headings, lines and lists instead of JSON. */
  function readable(v, depth) {
    const level = depth || 0;
    if (Array.isArray(v)) return h("ul", { class: "readable" }, v.map((x) => h("li", {}, x && typeof x === "object" ? readable(x, level + 1) : show(x))));
    if (v && typeof v === "object") return h("dl", { class: "readable" }, Object.entries(v).filter(([, x]) => x !== null && x !== "" && !(Array.isArray(x) && !x.length))
      .map(([k, x]) => h("div", { class: x && typeof x === "object" ? "deep" : "" }, h("dt", {}, label(k)), h("dd", { dir: "auto" }, x && typeof x === "object" ? readable(x, level + 1) : show(x, k)))));
    return h("span", { dir: "auto" }, show(v));
  }
  // ---------------- formatted text ----------------
  /* Words of a person or an agent that are written in markdown: **bold**, *slanted*, `code`, ~~crossed out~~ and links. */
  const INLINE = /\\([\\`*_~[\]#|])|(`+)(.+?)\2(?!`)|\*\*(?=\S)(.+?)\*\*(?!\*)|(?<!\w)__(?=\S)(.+?)__(?!\w)|\*(?=[^\s*])([^*]*[^\s*])\*(?!\*)|(?<!\w)_(?=[^\s_])([^_]*[^\s_])_(?!\w)|~~(?=\S)(.+?)~~|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g;
  function inline(text) {
    const out = [];
    let at = 0;
    for (const m of text.matchAll(INLINE)) {
      if (m.index > at) out.push(text.slice(at, m.index));
      at = m.index + m[0].length;
      if (m[1]) out.push(m[1]);
      else if (m[3]) out.push(h("code", { dir: "ltr" }, m[3].trim()));
      else if (m[4] || m[5]) out.push(h("strong", {}, inline(m[4] || m[5])));
      else if (m[6] || m[7]) out.push(h("em", {}, inline(m[6] || m[7])));
      else if (m[8]) out.push(h("del", {}, inline(m[8])));
      else out.push(h("a", { href: m[10], target: "_blank", rel: "noopener noreferrer" }, m[9]));
    }
    if (at < text.length) out.push(text.slice(at));
    return out;
  }
  const RULE = /^ {0,3}([-*_])(?:\s*\1){2,}\s*$/, HEADING = /^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$/, FENCE = /^\s*(```+|~~~+)\s*([\w+#.-]*)/, ITEM = /^(\s*)([-*+•]|\d{1,4}[.)])\s+(.*)$/, SPLIT = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
  const width = (s) => s.replace(/\t/g, "    ").length;
  const cells = (line) => line.trim().replace(/^\||(?<!\\)\|$/g, "").split(/(?<!\\)\|/).map((x) => x.trim());
  function blocks(lines) {
    const out = [];
    let i = 0;
    const tableAt = (n) => n + 1 < lines.length && lines[n].includes("|") && lines[n + 1].includes("|") && SPLIT.test(lines[n + 1]);
    const starts = (n) => RULE.test(lines[n]) || HEADING.test(lines[n]) || FENCE.test(lines[n]) || ITEM.test(lines[n]) || /^\s*>/.test(lines[n]) || tableAt(n);
    while (i < lines.length) {
      const line = lines[i], head = line.match(HEADING), fence = line.match(FENCE), item = line.match(ITEM);
      if (!line.trim()) i += 1;
      else if (fence) {
        const code = [];
        for (i += 1; i < lines.length && !lines[i].trim().startsWith(fence[1]); i += 1) code.push(lines[i]);
        i += 1;
        out.push(h("pre", { dir: "ltr" }, h("code", {}, code.join("\n"))));
      } else if (RULE.test(line)) { out.push(h("hr")); i += 1; }
      else if (head) { out.push(h(`h${Math.min(6, head[1].length + 3)}`, { class: `md-h${head[1].length}` }, inline(head[2]))); i += 1; }
      else if (tableAt(i)) {
        const names = cells(line), side = cells(lines[i + 1]).map((x) => (/^:-+:$/.test(x) ? "md-center" : /^-+:$/.test(x) ? "md-end" : null)), rows = [];
        for (i += 2; i < lines.length && lines[i].includes("|") && lines[i].trim(); i += 1) rows.push(cells(lines[i]));
        out.push(h("div", { class: "table-wrap" }, h("table", { "data-enhanced": "1" }, h("thead", {}, h("tr", {}, names.map((x, n) => h("th", { class: side[n] }, inline(x))))),
          h("tbody", {}, rows.map((r) => h("tr", {}, names.map((_, n) => h("td", { class: side[n] }, inline(r[n] || "")))))))));
      } else if (/^\s*>/.test(line)) {
        const quote = [];
        for (; i < lines.length && /^\s*>/.test(lines[i]); i += 1) quote.push(lines[i].replace(/^\s*> ?/, ""));
        out.push(h("blockquote", {}, blocks(quote)));
      } else if (item) {
        // one list: items on this depth; everything that stands further in belongs to the item before it
        const depth = width(item[1]), numbered = /\d/.test(item[2]), list = h(numbered ? "ol" : "ul", { start: numbered && parseInt(item[2], 10) !== 1 ? parseInt(item[2], 10) : null });
        while (i < lines.length) {
          const m = lines[i].match(ITEM);
          if (!m || width(m[1]) > depth + 1 || width(m[1]) < depth || /\d/.test(m[2]) !== numbered || RULE.test(lines[i])) break;
          const inner = [], task = m[3].match(/^\[([ xX])\]\s+(.*)$/);
          for (i += 1; i < lines.length; i += 1) {
            const next = lines.slice(i).find((x) => x.trim()), deeper = next !== undefined && width(next.match(/^\s*/)[0]) > depth + 1;
            if (lines[i].trim() ? !deeper && (starts(i) || !lines[i - 1].trim()) : !deeper) break;
            inner.push(lines[i]);
          }
          const own = inner.findIndex((x, n) => !x.trim() || ITEM.test(x) || FENCE.test(x) || (x.includes("|") && SPLIT.test(inner[n + 1] || ""))), more = own < 0 ? inner : inner.slice(0, own), cut = Math.min(...inner.filter((x) => x.trim()).map((x) => x.match(/^\s*/)[0].length), 99);
          list.append(h("li", { class: task ? "md-task" : null }, task ? h("span", { class: `md-box${task[1] === " " ? "" : " on"}`, role: "img", "aria-label": label(task[1] === " " ? "no" : "yes") }) : null,
            inline(task ? task[2] : m[3]), more.map((x) => [h("br"), inline(x.trim())]), own < 0 ? null : blocks(inner.slice(own).map((x) => x.slice(cut)))));
          let after = i;
          while (after < lines.length && !lines[after].trim()) after += 1;
          const again = after > i && after < lines.length && lines[after].match(ITEM);
          if (again && width(again[1]) >= depth && width(again[1]) <= depth + 1 && /\d/.test(again[2]) === numbered && !RULE.test(lines[after])) i = after;
        }
        out.push(list);
      } else {
        const text = [line];
        for (i += 1; i < lines.length && lines[i].trim() && !starts(i); i += 1) text.push(lines[i]);
        out.push(h("p", { dir: "auto" }, text.map((x, n) => [n ? h("br") : null, inline(x.trim())])));
      }
    }
    return out;
  }
  /* Markdown as headings, lists, tables and code. Everything becomes text nodes, so nothing in it can run.
     The direction follows the language of the text, not the one of the page. */
  const markdown = (text, attrs) => h("div", { dir: (String(text ?? "").match(/[\u0600-\u06ff]/g) || []).length > (String(text ?? "").match(/[a-z]/gi) || []).length ? "rtl" : "ltr", ...attrs, class: `md ${(attrs && attrs.class) || ""}`.trim() }, blocks(String(text ?? "").replace(/\r\n?/g, "\n").split("\n")));
  /* The same for a description on a page: a long one starts folded and can be opened and copied. */
  function longText(text, testid) {
    const words = String(text ?? ""), body = markdown(words, { testid });
    if (words.length < 900 && words.split("\n").length < 14) return body;
    const more = h("button", { class: "btn small", type: "button", "aria-expanded": "false", testid: testid ? `${testid}-more` : null, onclick: () => {
      const open = body.classList.toggle("folded") === false;
      more.textContent = t(open ? "show_less" : "show_all"); more.setAttribute("aria-expanded", String(open));
      if (!open) body.scrollIntoView({ block: "nearest" }); } }, t("show_all"));
    body.classList.add("folded");
    return h("div", { class: "long-text" }, body, h("div", { class: "row" }, more, h("button", { class: "btn small", type: "button", testid: testid ? `${testid}-copy` : null,
      onclick: () => guarded(async () => { await navigator.clipboard.writeText(words); toast(t("text_copied")); }) }, t("copy_text"))));
  }
  /* A document of a project: markdown is shown formatted, everything else as it is. */
  const documentText = (path, content) => (/\.(md|markdown)$/i.test(path || "") ? markdown(content, { class: "md-doc" }) : h("pre", { class: "log" }, content));

  /* Opens a row with the mouse, Enter or the space bar. */
  function rowOpens(onOpen) {
    return onOpen ? { class: "clickable", tabindex: "0", onclick: (e) => { if (!e.target.closest("a,button,input,select")) onOpen(); },
      onkeydown: (e) => { if (e.target === e.currentTarget && ["Enter", " "].includes(e.key)) { e.preventDefault(); onOpen(); } } } : {};
  }
  const BLANK = new Set([null, undefined, "", "—"]);
  /* A column of numbers stands at the end of its cells, heading and values alike. A column that mixes both starts like words. */
  const numeric = (rows, c) => !PLAIN_NUMBERS.test(c) && rows.some((r) => r[c] === "—" || !BLANK.has(r[c])) && rows.every((r) => BLANK.has(r[c]) || typeof r[c] === "number" || (typeof r[c] === "string" && /^-?[\d.,]+ ?%$/.test(r[c])));
  function cell(v, key, isNumber) {
    const shown = show(v, key);
    const long = typeof shown === "string" && shown.length > 160;
    return h("td", { class: isNumber ? "num" : null, dir: typeof v === "string" ? "auto" : null, "data-sort": typeof v === "number" || (typeof v === "string" && /^\d{4}-\d\d-\d\dT/.test(v)) ? v : null },
      long ? h("div", { class: "clamp", title: shown }, shown) : shown);
  }
  function table(cols, rows, onClick, testid) {
    if (!rows || !rows.length) return empty();
    const nums = new Set(cols.filter((c) => numeric(rows, c)));
    return h("div", { class: "table-wrap" }, h("table", { testid },
      h("thead", {}, h("tr", {}, cols.map((c) => h("th", { class: nums.has(c) ? "num" : null }, label(c))))),
      h("tbody", {}, rows.map((r, i) => h("tr", { ...rowOpens(onClick && (() => onClick(r))), testid: testid ? `${testid}-row-${i}` : null }, cols.map((c) => cell(r[c], c, nums.has(c))))))));
  }

  /* Search, sorting and pages for every table on a screen, also the ones a page builds itself. What the person chose is
     kept when the page draws the table again (live pages do that every few seconds). */
  const PAGE_ROWS = 25, SEARCH_FROM = 8, chosen = new Map();
  function enhance(tableEl) {
    const wrap = tableEl.closest(".table-wrap"), body = tableEl.tBodies[0], head = tableEl.tHead && tableEl.tHead.rows[0];
    if (!wrap || !body || !head || tableEl.dataset.enhanced) return;
    if (body.querySelector("[data-k]")) return; // rows that are edited are read from the page, so none may stand on another page
    tableEl.dataset.enhanced = "1";
    const rows = [...body.rows], heads = [...head.cells];
    const nth = [...document.querySelectorAll("#page table")].indexOf(tableEl);
    const key = `${location.hash}|${S.lang}|${tableEl.dataset.testid || nth}|${heads.map((x) => x.textContent).join("|")}`;
    const st = chosen.get(key) || { q: "", col: -1, dir: 1, page: 0 };
    chosen.set(key, st);
    wrap.tabIndex = 0; wrap.setAttribute("role", "region"); wrap.setAttribute("aria-label", tableEl.getAttribute("aria-label") || nearestHeading(wrap));
    const value = (row, i) => { const c = row.cells[i]; return c ? c.dataset.sort ?? c.textContent.trim() : ""; };
    const compare = (a, b) => (a !== "" && b !== "" && !Number.isNaN(Number(a)) && !Number.isNaN(Number(b)) ? Number(a) - Number(b) : String(a).localeCompare(String(b), locale(), { numeric: true }));
    const count = h("span", { class: "muted small", role: "status" });
    const prev = h("button", { class: "btn small", onclick: () => { st.page -= 1; draw(); } }, t("previous"));
    const next = h("button", { class: "btn small", onclick: () => { st.page += 1; draw(); } }, t("next"));
    const pager = h("div", { class: "table-foot" }, count, h("span", { class: "spacer" }), prev, next);
    const none = h("tr", { class: "no-match" }, h("td", { colspan: heads.length }, t("no_match")));
    const draw = () => {
      let list = rows;
      if (st.q) { const words = st.q.toLowerCase().split(/\s+/); list = rows.filter((r) => { const x = r.textContent.toLowerCase(); return words.every((w) => x.includes(w)); }); }
      if (st.col >= 0) list = [...list].sort((a, b) => st.dir * compare(value(a, st.col), value(b, st.col)));
      const pages = Math.max(1, Math.ceil(list.length / PAGE_ROWS));
      st.page = Math.min(Math.max(0, st.page), pages - 1);
      const part = list.slice(st.page * PAGE_ROWS, (st.page + 1) * PAGE_ROWS);
      body.replaceChildren(...(part.length ? part : [none]));
      count.textContent = list.length ? t("rows_shown").replace("{a}", num(st.page * PAGE_ROWS + 1)).replace("{b}", num(st.page * PAGE_ROWS + part.length)).replace("{n}", num(list.length)) : "";
      prev.disabled = st.page === 0; next.disabled = st.page >= pages - 1;
      prev.hidden = next.hidden = pages === 1;
      heads.forEach((c, i) => { if (c.querySelector(".sort")) c.setAttribute("aria-sort", i !== st.col ? "none" : st.dir > 0 ? "ascending" : "descending"); });
    };
    if (rows.length > 1) heads.forEach((c, i) => {
      const text = c.textContent.trim();
      if (!text) { c.append(h("span", { class: "sr-only" }, t("actions"))); return; }
      c.replaceChildren(h("button", { class: "sort", type: "button", onclick: () => { st.dir = st.col === i ? -st.dir : 1; st.col = i; st.page = 0; draw(); } }, text));
    });
    if (rows.length >= SEARCH_FROM) {
      const q = h("input", { type: "search", value: st.q, placeholder: t("search_table"), "aria-label": t("search_table"), testid: tableEl.dataset.testid ? `${tableEl.dataset.testid}-search` : null,
        oninput: () => { st.q = q.value.trim(); st.page = 0; draw(); } });
      wrap.before(h("div", { class: "table-tools" }, q));
      wrap.after(pager);
    }
    draw();
  }
  function nearestHeading(el) {
    const box = el.closest(".card"), head = box && box.querySelector("h2,h3,h4");
    return head ? head.textContent : $("page-title").textContent;
  }
  /* Whatever a page adds gets its tables finished and its controls named for screen readers. */
  function finish(root) {
    if (!(root instanceof Element)) return;
    (root.matches("table") ? [root] : root.querySelectorAll("table")).forEach(enhance);
    root.querySelectorAll("input,select,textarea").forEach((el) => {
      if (el.type === "hidden" || el.closest("label") || el.getAttribute("aria-label") || el.getAttribute("aria-labelledby") || (el.id && document.querySelector(`label[for="${el.id}"]`))) return;
      const before = el.previousElementSibling;
      el.setAttribute("aria-label", el.placeholder || el.title || (before && before.matches("span,b,strong") && before.textContent.trim()) || nearestHeading(el));
    });
    root.querySelectorAll("pre,.md-doc,.ws-tree,.ws-side,.su-log,.vc-log,.chat-log,.ws-log,.dp-plan ul").forEach((el) => { if (!el.hasAttribute("tabindex") && !el.matches(".ed pre")) el.tabIndex = 0; });
  }
  new MutationObserver((changes) => { for (const c of changes) c.addedNodes.forEach(finish); }).observe(document.body, { childList: true, subtree: true });

  window.AAI = { S, $, h, t, tr, label, agentName, fmt, num, size, ago, api, toast, guarded, dialog, confirmed, ask, icon, pill, skeleton, empty, show, readable, markdown, longText, documentText, rowOpens, table, can, localGet, localSet };
})();
