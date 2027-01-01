/* Help and Learning Centre: manuals, training videos and documents of AAI and the projects. F1 opens the manual at the page
   the person is on, F2 the training videos. */
(() => {
  "use strict";
  const A = window.AAI, { S, h, t, fmt, num, size, api, toast, guarded, dialog, empty, can } = A;
  const LANGS = { en: "English", ar: "العربية" };
  const here = () => (location.hash.replace(/^#\//, "") || "dashboard").split("/")[0];
  const moduleName = (m) => (m ? (window.I18N.en[m] ? t(m) : m) : "");
  const length = (s) => (s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")} ${t("lb_minutes")}` : "");
  const url = (x, page) => `/api/library/${x.id}/file${page ? `#page=${page}` : ""}`;

  function play(x) {
    const video = h("video", { controls: true, preload: "metadata", testid: "lb-player", class: "lb-player", src: url(x) }, x.subtitles ? h("track", { kind: "subtitles", srclang: x.language, label: LANGS[x.language], src: `/api/library/${x.id}/subtitles` }) : null);
    const box = dialog(x.title, [video, x.description ? h("p", { dir: "auto" }, x.description) : ""], "lb-video-dialog");
    box.classList.add("lb-wide");
    box.addEventListener("close", () => { video.pause(); video.removeAttribute("src"); video.load(); });
    video.play().catch(() => {});
  }
  async function read(x) {
    const r = await fetch(url(x), { credentials: "same-origin" });
    if (!r.ok) throw new Error(t("lb_none"));
    const text = await r.text();
    dialog(x.title, h("div", { testid: "lb-document" }, x.file.endsWith(".md") ? A.markdown(text) : h("pre", { dir: "auto" }, text)), "lb-document-dialog").classList.add("lb-wide");
  }
  const openItem = (x) => (x.kind === "video" ? play(x) : x.kind === "document" && !x.file.endsWith(".pdf") ? guarded(() => read(x)) : window.open(url(x, x.pages && x.pages[here()]), "_blank", "noopener"));

  function card(x) {
    return h("article", { class: "lb-item card", testid: `lb-item-${x.id}`, "data-kind": x.kind, "data-language": x.language },
      h("div", { class: "lb-sign", "aria-hidden": "true" }, x.kind === "video" ? "▶" : x.kind === "manual" ? "PDF" : "TXT"),
      h("div", { class: "lb-body" }, h("h4", { dir: "auto" }, x.title), x.description ? h("p", { class: "small", dir: "auto" }, x.description) : "",
        h("p", { class: "muted small" }, [t(`lb_k_${x.kind}`), LANGS[x.language], length(x.duration), x.version ? `${t("cm_version")} ${x.version}` : "", fmt(x.made_at), x.project || t("lb_aai"), moduleName(x.module), size(x.size)].filter(Boolean).join(" · ")),
        h("div", { class: "row" }, h("button", { class: "btn small primary", type: "button", testid: `lb-open-${x.id}`, onclick: () => openItem(x) }, t(x.kind === "video" ? "lb_play" : "lb_open")),
          x.download ? h("a", { class: "btn small", href: `/api/library/${x.id}/file?download=true`, testid: `lb-download-${x.id}` }, t("lb_download")) : "")));
  }
  const first = (items) => [...items].sort((a, b) => (b.language === S.lang) - (a.language === S.lang) || (b.module === here()) - (a.module === here()));

  async function manualHere() {
    const key = here(), { items } = await api("GET", "/api/library"), pdfs = first(items.filter((x) => x.kind === "manual"));
    const withPage = (x) => x.module === key || (x.pages && x.pages[key]);
    const project = S.project && ["projects", "pipeline"].includes(key) ? pdfs.find((x) => x.project_id === Number(S.project)) : null;
    return project || pdfs.find((x) => x.language === S.lang && withPage(x)) || pdfs.find(withPage) || pdfs.find((x) => x.source === "aai") || pdfs[0];
  }
  function openManual() {
    const tab = window.open("", "_blank");  // at once, or the browser takes it for an advertisement
    guarded(async () => {
      try {
        const x = await manualHere();
        if (!x) { if (tab) tab.close(); toast(t("lb_no_manual"), true); location.hash = "#/library"; return; }
        if (tab) { tab.opener = null; tab.location.replace(url(x, x.pages && x.pages[here()])); } else location.assign(url(x, x.pages && x.pages[here()]));
      } catch (e) { if (tab) tab.close(); throw e; }
    });
  }
  async function openVideos() {
    if (document.querySelector("[data-testid=lb-videos-dialog]")) return;
    const { items } = await api("GET", "/api/library"), videos = first(items.filter((x) => x.kind === "video"));
    const box = dialog(t("lb_videos"), videos.length ? h("div", { class: "lb-list" }, videos.map(card)) : empty(t("lb_empty"), h("a", { class: "btn", href: "#/library", onclick: () => box.close() }, t("library"))), "lb-videos-dialog");
    box.classList.add("lb-wide");
  }
  document.addEventListener("keydown", (e) => {
    if (!S.user || e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey || !can("dashboard.view")) return;
    if (e.key === "F1") { e.preventDefault(); if (!e.repeat) openManual(); }
    if (e.key === "F2") { e.preventDefault(); if (!e.repeat) guarded(openVideos); }
  });
  window.addEventListener("help", (e) => e.preventDefault());

  A.PAGES.library = async (page) => {
    const d = await api("GET", "/api/library"), filter = { kind: "", language: "", words: "" };
    const list = h("div", { class: "lb-list", testid: "lb-list" });
    const draw = () => {
      const words = filter.words.toLowerCase().split(/\s+/).filter(Boolean);
      const rows = first(d.items).filter((x) => (!filter.kind || x.kind === filter.kind) && (!filter.language || x.language === filter.language) && words.every((w) => `${x.title} ${x.description} ${x.project || ""} ${moduleName(x.module)}`.toLowerCase().includes(w)));
      list.replaceChildren(...(rows.length ? rows.map(card) : [empty(t(d.items.length ? "lb_none" : "lb_empty"))]));
      kinds.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.kind === filter.kind)));
    };
    const kinds = h("div", { class: "row lb-kinds", role: "group" }, ["", "manual", "video", "document"].map((k) => h("button", { class: "btn small", type: "button", "data-kind": k, testid: `lb-kind-${k || "all"}`, onclick: () => { filter.kind = k; draw(); } }, t(k ? `lb_${k}` : "lb_all"))));
    const lang = h("select", { testid: "lb-language", "aria-label": t("lb_language"), onchange: () => { filter.language = lang.value; draw(); } }, h("option", { value: "" }, t("lb_all")), Object.entries(LANGS).map(([k, n]) => h("option", { value: k }, n)));
    page.append(h("div", { class: "card lb-top", testid: "library-page" }, h("p", {}, t("lb_intro")), h("p", { class: "muted small" }, h("kbd", {}, "F1"), ` ${t("lb_f1")}   `, h("kbd", {}, "F2"), ` ${t("lb_f2")}`),
      h("div", { class: "row" }, kinds, lang, h("input", { type: "search", testid: "lb-search", placeholder: t("lb_search"), oninput: (e) => { filter.words = e.target.value; draw(); } }))), list);
    if (d.can_manage) {
      const file = h("input", { type: "file", accept: ".pdf,.mp4,.webm,.md,.txt", testid: "lb-file" }), title = h("input", { testid: "lb-title" }), about = h("input", { testid: "lb-description" }), language = h("select", { testid: "lb-up-language" }, Object.entries(LANGS).map(([k, n]) => h("option", { value: k }, n))), module = h("input", {}), version = h("input", {}), may = h("input", { type: "checkbox", checked: true });
      language.value = S.lang;
      const f = (name, el) => h("label", {}, h("span", {}, name), el);
      page.append(h("div", { class: "split" }, h("div", { class: "card", testid: "lb-upload" }, h("h3", {}, t("lb_upload")), h("div", { class: "fields" }, f(t("lb_file"), file), f(t("lb_title"), title), f(t("lb_description"), about), f(t("lb_language"), language), f(t("lb_module"), module), f(t("cm_version"), version)), h("label", { class: "check" }, h("span", {}, t("lb_may_download")), may),
        h("button", { class: "btn primary", type: "button", testid: "lb-upload-button", onclick: () => guarded(async () => {
          const x = file.files[0]; if (!x) { file.focus(); return; }
          const q = new URLSearchParams({ name: x.name, title: title.value, description: about.value, language: language.value, module: module.value, version: version.value, download: String(may.checked) });
          await api("POST", `/api/library/files?${q}`, x); toast(t("lb_added")); A.route(); }) }, t("lb_upload"))),
        h("div", { class: "card", testid: "lb-storage" }, h("h3", {}, t("lb_storage")), h("p", {}, t("lb_folder"), ": ", h("code", { dir: "ltr", testid: "lb-folder" }, d.folder)), h("p", {}, t("lb_shipped"), ": ", h("code", { dir: "ltr" }, d.shipped)), h("p", {}, t("lb_project_files")),
          h("button", { class: "btn", type: "button", testid: "lb-scan", onclick: () => guarded(async () => { const r = await api("POST", "/api/library/scan", {}); toast(`${num(r.items)} ${t("lb_scanned")}`); A.route(); }) }, t("lb_scan")))));
    }
    draw();
  };
})();
