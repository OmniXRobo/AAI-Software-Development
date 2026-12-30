/* Enterprise pages: source control (Git), CI/CD, application catalogue, knowledge graph and the delivery stage pages
   (requirements, reverse engineering, modernization, master data, architecture, UI/UX). Text uses textContent. */
(() => {
  "use strict";
  const { h, api, t, tr, label, agentName, dialog, confirmed, rowOpens, show, readable, documentText, empty, pill, fmt, guarded, table, can, toast, projectPicker, projectScope, ALL_PROJECTS, PAGES } = window.AAI;
  const SVG = "http://www.w3.org/2000/svg";

  Object.assign(window.I18N.en, {
    graph: "Knowledge Graph",
    sc_init: "Start version control (git init)", sc_no_git: "Git is not installed on the server.", sc_branch: "Branch", sc_branches: "Branches",
    sc_changes: "Uncommitted changes", sc_commit: "Commit", sc_message: "Commit message", sc_new_branch: "New branch", sc_switch: "Switch",
    sc_merge: "Merge", sc_source: "From branch", sc_target: "Into branch", sc_request: "Request review (approval)", sc_approval: "Approval number",
    sc_history: "History", sc_rollback: "Roll back", sc_diff: "Show changes", sc_push: "Push", sc_remotes: "Remotes",
    sc_policy: "Merging into a protected branch needs an approved review of the exact commit. Conflicts stop the merge and nothing is changed. Roll back creates a new commit that undoes one.",
    ci_servers: "Build servers", ci_trigger: "Start build", ci_targets: "Deployment targets", ci_none: "No CI server connection. Add one on the Integration page (Jenkins, TFS build or TeamCity).",
    ap_new: "Add application", ap_deps: "Dependencies", ap_add_dep: "Add dependency", ap_to: "Depends on", ap_kind: "Kind",
    ap_evidence: "Evidence (where it was confirmed)", ap_verified: "Verified by me", ap_measured: "Measured by AAI", ap_view: "Enterprise dependency view",
    ap_save: "Save", ap_not_recorded: "not recorded",
    kg_search: "Find (file, class, rule, screen, field)", kg_impact: "Impact analysis", kg_verified: "verified", kg_inferred: "inferred",
    kg_note: "Solid lines are verified from a record; dashed lines are inferred from names and imports. Click a node to centre on it.",
    st_docs: "Documents in the workspace", st_tasks: "Agent tasks", st_start: "Start a task", st_none: "No documents yet. Start one of the agents below to produce them.",
  });
  Object.assign(window.I18N.ar, {
    graph: "مخطط المعرفة",
    sc_init: "بدء التحكم بالإصدارات (git init)", sc_no_git: "Git غير مثبت على الخادم.", sc_branch: "الفرع", sc_branches: "الفروع",
    sc_changes: "تغييرات غير محفوظة", sc_commit: "حفظ (commit)", sc_message: "رسالة الحفظ", sc_new_branch: "فرع جديد", sc_switch: "تبديل",
    sc_merge: "دمج", sc_source: "من الفرع", sc_target: "إلى الفرع", sc_request: "طلب مراجعة (موافقة)", sc_approval: "رقم الموافقة",
    sc_history: "السجل", sc_rollback: "تراجع", sc_diff: "عرض التغييرات", sc_push: "دفع", sc_remotes: "المستودعات البعيدة",
    sc_policy: "الدمج في فرع محمي يحتاج مراجعة معتمدة لنفس الحفظ. التعارضات توقف الدمج دون أي تغيير. التراجع ينشئ حفظاً جديداً يلغي حفظاً سابقاً.",
    ci_servers: "خوادم البناء", ci_trigger: "بدء البناء", ci_targets: "بيئات النشر", ci_none: "لا يوجد اتصال بخادم بناء. أضفه من صفحة التكامل (Jenkins أو TFS أو TeamCity).",
    ap_new: "إضافة تطبيق", ap_deps: "الاعتماديات", ap_add_dep: "إضافة اعتمادية", ap_to: "يعتمد على", ap_kind: "النوع",
    ap_evidence: "الدليل (أين تم التأكد)", ap_verified: "تحققت منها بنفسي", ap_measured: "مقاس بواسطة AAI", ap_view: "عرض اعتماديات المؤسسة",
    ap_save: "حفظ", ap_not_recorded: "غير مسجل",
    kg_search: "بحث (ملف، صنف، قاعدة، شاشة، حقل)", kg_impact: "تحليل الأثر", kg_verified: "مؤكد", kg_inferred: "مستنتج",
    kg_note: "الخطوط المتصلة مؤكدة من سجل؛ المتقطعة مستنتجة من الأسماء والاستيراد. انقر على عقدة لتوسيطها.",
    st_docs: "المستندات في مساحة العمل", st_tasks: "مهام الوكلاء", st_start: "بدء مهمة", st_none: "لا توجد مستندات بعد. شغّل أحد الوكلاء أدناه لإنتاجها.",
  });
  const field = (label, el) => h("label", {}, h("span", {}, label), el);

  // ---------------- source control ----------------
  PAGES.sourcecontrol = (page) => projectPicker(page, async (pid, body) => {
    const load = async () => {
      const g = await api("GET", `/api/projects/${pid}/git`);
      if (!g.available) return body.replaceChildren(h("p", { class: "notice" }, t("sc_no_git"), " ", g.reason || ""));
      if (!g.repo) return body.replaceChildren(h("div", { class: "card" }, can("project.write")
        ? h("button", { class: "btn primary", testid: "git-init", onclick: () => guarded(async () => { await api("POST", `/api/projects/${pid}/git/init`); await load(); }) }, t("sc_init"))
        : h("p", { class: "empty" }, t("no_data"))));
      const post = (path, b) => guarded(async () => { const r = await api("POST", `/api/projects/${pid}/git/${path}`, b); if (r && r.merged === false) toast(`${r.message} ${r.conflicts.join(", ")}`, true); else if (r && r.approval_id) toast(`#${r.approval_id}`); await load(); });
      const names = g.branches.map((b) => b.name);
      const sel = (v) => { const s = h("select", {}, names.map((n) => h("option", { value: n }, label(n)))); if (v) s.value = v; return s; };
      const msg = h("input", { testid: "git-message", placeholder: t("sc_message") });
      const nb = h("input", { placeholder: "feature/..." });
      const src = sel(g.branch); const dst = sel(names.includes("main") ? "main" : names[0]); const appr = h("input", { type: "number", placeholder: t("sc_approval") });
      const diffBox = h("pre", { class: "log", dir: "ltr" });
      const w = can("project.write");
      body.replaceChildren(
        h("div", { class: "card" }, h("div", { class: "row" }, h("strong", {}, `${t("sc_branch")}: ${g.branch}`), h("span", { class: "muted", dir: "ltr" }, g.head)),
          h("h3", {}, t("sc_changes")), g.changes.length ? table(["code", "path"], g.changes) : h("p", { class: "empty" }, "—"),
          w ? h("div", { class: "row" }, msg, h("button", { class: "btn primary", testid: "git-commit", onclick: () => post("commit", { message: msg.value }) }, t("sc_commit")),
            h("button", { class: "btn", onclick: () => guarded(async () => { diffBox.textContent = (await api("GET", `/api/projects/${pid}/git/diff`)).diff || "—"; }) }, t("sc_diff"))) : null, diffBox),
        h("div", { class: "card" }, h("h3", {}, t("sc_branches")), table(["name", "sha", "current", "protected"], g.branches.map((b) => ({ ...b, current: b.current ? "✔" : "", protected: b.protected ? "🔒" : "" }))),
          w ? h("div", { class: "row" }, nb, h("button", { class: "btn", onclick: () => post("branch", { name: nb.value }) }, t("sc_new_branch")),
            (() => { const s = sel(g.branch); return [s, h("button", { class: "btn", onclick: () => post("switch", { name: s.value }) }, t("sc_switch"))]; })()) : null),
        w ? h("div", { class: "card" }, h("h3", {}, t("sc_merge")), h("p", { class: "muted" }, t("sc_policy")), h("div", { class: "grid-2" }, field(t("sc_source"), src), field(t("sc_target"), dst), field(t("sc_approval"), appr)),
          h("div", { class: "row" }, h("button", { class: "btn", onclick: () => post("merge-request", { source: src.value, target: dst.value }) }, t("sc_request")),
            h("button", { class: "btn primary", onclick: () => post("merge", { source: src.value, target: dst.value, approval_id: appr.value ? Number(appr.value) : null }) }, t("sc_merge")))) : null,
        h("div", { class: "card" }, h("h3", {}, t("sc_history")), h("div", { class: "table-wrap" }, h("table", {}, h("tbody", {}, g.log.map((c) => h("tr", {},
          h("td", { dir: "ltr" }, c.sha.slice(0, 10)), h("td", {}, c.subject), h("td", {}, c.author), h("td", {}, fmt(c.date)),
          h("td", {}, can("task.control") ? h("button", { class: "btn", onclick: () => post("revert", { sha: c.sha }) }, t("sc_rollback")) : null))))))),
        g.remotes.length ? h("div", { class: "card" }, h("h3", {}, t("sc_remotes")), table(["name", "url"], g.remotes),
          can("integrations.manage") ? (() => { const s = sel(g.branch); return h("div", { class: "row" }, s, h("button", { class: "btn", onclick: () => post("push", { remote: g.remotes[0].name, branch: s.value }) }, t("sc_push"))); })() : null) : null);
    };
    await load();
  });

  // ---------------- CI/CD ----------------
  PAGES.cicd = (page) => projectScope(page, cicd, { first: ALL_PROJECTS });
  async function cicd(pid, page) {
    const d = await api("GET", `/api/cicd${pid ? `?project_id=${pid}` : ""}`);
    if (!d.servers.length) page.append(h("p", { class: "notice" }, t("ci_none")));
    d.servers.forEach((s) => {
      const out = h("pre", { class: "log", dir: "ltr" });
      page.append(h("div", { class: "card", testid: `ci-${s.id}` }, h("h3", {}, `${s.name} (${s.type})`), h("p", { class: "muted", dir: "ltr" }, s.url),
        s.error ? h("p", { class: "notice" }, s.error) : table(["job", "last_build", "result", "status"], s.jobs || [], (j) => guarded(async () => {
          if (!j.last_build) return;
          const r = await api("GET", `/api/cicd/${s.id}/builds/${encodeURIComponent(j.job)}/${j.last_build}`);
          out.textContent = `${JSON.stringify(r.status)}\n\n${r.log}`;
        })),
        s.allow_trigger && can("task.control") ? h("div", { class: "row" }, (s.jobs || []).map((j) => h("button", { class: "btn", onclick: () => guarded(async () => {
          const r = await api("POST", `/api/cicd/${s.id}/trigger`, { job: j.job }); toast(`${j.job}: ${r.build ?? r.status ?? "queued"}`);
        }) }, `${t("ci_trigger")}: ${j.job}`))) : null, out));
    });
    page.append(h("div", { class: "card" }, h("h3", {}, t("ci_targets")), table(["name", "environment", "url"], d.targets)));
  }

  // ---------------- application catalogue ----------------
  PAGES.applications = async (page, arg) => {
    if (arg) return appDetail(page, Number(arg), await api("GET", "/api/applications"));
    return projectScope(page, applications, { first: ALL_PROJECTS });
  };
  async function applications(pid, page) {
    const d = await api("GET", `/api/applications${pid ? `?project_id=${pid}` : ""}`);
    page.append(h("div", { class: "card" }, h("h3", {}, t("ap_view")), depGraph(d.graph)),
      h("div", { class: "card" }, table(["name", "technology", "business_owner", "technical_owner", "modernization_status", "open_defects", "business_rules"],
        d.apps.map((a) => ({ id: a.id, name: a.name, ...a.data, open_defects: a.measured.open_defects ?? "—", business_rules: a.measured.business_rules ?? "—" })),
        (a) => { location.hash = `#/applications/${a.id}`; }, "apps-table")));
    if (can("project.write")) {
      const name = h("input", { testid: "app-name" });
      page.append(h("div", { class: "card" }, h("h3", {}, t("ap_new")), field(t("name"), name),
        h("button", { class: "btn primary", onclick: () => guarded(async () => { const a = await api("POST", "/api/applications", { name: name.value, data: {} }); location.hash = `#/applications/${a.id}`; }) }, t("ap_new"))));
    }
  }
  async function appDetail(page, id, d) {
    const a = await api("GET", `/api/applications/${id}`);
    const inputs = {};
    const form = h("div", { class: "grid-2" }, d.fields.map((k) => {
      const el = k === "modernization_status" ? h("select", {}, h("option", { value: "" }, "—"), d.modernization_statuses.map((m) => h("option", { value: m }, label(m))))
        : h(k === "description" || k.endsWith("requirements") ? "textarea" : "input", { rows: 2 });
      el.value = a.data[k] || ""; inputs[k] = el; return field(k.replaceAll("_", " "), el);
    }));
    const measured = h("ul", {}, Object.entries(a.measured).map(([k, v]) => h("li", {}, `${k.replaceAll("_", " ")}: `, v === null || v === undefined ? t("ap_not_recorded") : (typeof v === "object" ? JSON.stringify(v) : String(v)))));
    const others = d.apps.filter((x) => x.id !== id);
    const to = h("select", {}, others.map((x) => h("option", { value: x.id }, x.name)));
    const kind = h("select", {}, d.dependency_kinds.map((k) => h("option", { value: k }, label(k))));
    const desc = h("input", {}); const ev = h("input", {}); const ver = h("input", { type: "checkbox" });
    page.append(h("div", { class: "card" }, h("h2", {}, a.name), a.project_id ? h("a", { href: `#/projects/${a.project_id}` }, `${t("projects")} #${a.project_id}`) : null),
      h("div", { class: "card" }, form, can("project.write") ? h("button", { class: "btn primary", onclick: () => guarded(async () => {
        const data = {}; for (const [k, el] of Object.entries(inputs)) data[k] = el.value;
        await api("PATCH", `/api/applications/${id}`, { name: a.name, data }); toast(t("ap_save"));
      }) }, t("ap_save")) : null),
      h("div", { class: "card" }, h("h3", {}, t("ap_measured")), measured),
      h("div", { class: "card" }, h("h3", {}, t("ap_deps")), table(["from_name", "kind", "to_name", "description", "evidence", "verified"], a.dependencies.map((x) => ({ ...x, verified: x.verified ? t("kg_verified") : t("kg_inferred") }))),
        can("project.write") && others.length ? h("div", {}, h("div", { class: "grid-2" }, field(t("ap_to"), to), field(t("ap_kind"), kind), field(t("description") || "Description", desc), field(t("ap_evidence"), ev),
          h("label", { class: "row" }, ver, h("span", {}, t("ap_verified")))),
        h("button", { class: "btn", onclick: () => guarded(async () => {
          await api("POST", `/api/applications/${id}/dependencies`, { to_app: Number(to.value), kind: kind.value, description: desc.value, evidence: ev.value, verified: ver.checked });
          route();
        }) }, t("ap_add_dep"))) : null));
  }
  const route = () => window.AAI.route();

  function svgEl(tag, attrs, text) {
    const el = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    if (text !== undefined) el.textContent = text;
    return el;
  }
  const COLORS = { application: "#0b3d91", module: "#5b6675", file: "#2f6fb3", class: "#7b3fa0", function: "#8a6d00", business_rule: "#b35c00",
    screen: "#00796b", field: "#26a69a", task: "#555", defect: "#c62828", security_finding: "#e53935", requirement: "#1565c0", acceptance_criterion: "#42a5f5", test_case: "#2e7d32",
    approval: "#6d4c41", tfs_work_item: "#455a64" };
  function drawGraph(g, focus, onPick) {
    const W = 900, H = 560, cx = W / 2, cy = H / 2;
    const svg = svgEl("svg", { class: "map-box graph-box", role: "group", "aria-label": t("ds_map") });
    const pos = {};
    const center = focus && g.nodes.find((n) => n.id === focus);
    const ring = g.nodes.filter((n) => n !== center);
    if (center) pos[center.id] = [cx, cy];
    const rings = [ring.slice(0, 24), ring.slice(24, 72), ring.slice(72, 160)];
    rings.forEach((r, i) => r.forEach((n, j) => { const a = (2 * Math.PI * j) / r.length; const rad = 120 + i * 95; pos[n.id] = [cx + rad * Math.cos(a), cy + rad * Math.sin(a)]; }));
    const reach = 45 + (rings[2].length ? 310 : rings[1].length ? 215 : ring.length ? 120 : 0); // only as high as the drawing needs
    svg.setAttribute("viewBox", `0 ${cy - reach} ${W} ${2 * reach}`); svg.style.height = `${Math.min(2 * reach, 620)}px`;
    g.edges.forEach((e) => { if (!pos[e.from] || !pos[e.to]) return;
      const l = svgEl("line", { x1: pos[e.from][0], y1: pos[e.from][1], x2: pos[e.to][0], y2: pos[e.to][1], stroke: "currentColor", "stroke-opacity": e.verified ? 0.6 : 0.4, "stroke-width": e.verified ? 1.4 : 1, "stroke-dasharray": e.verified ? "" : "4 3" });
      l.append(svgEl("title", {}, `${e.rel} (${e.verified ? t("kg_verified") : t("kg_inferred")}): ${e.evidence}`)); svg.append(l); });
    g.nodes.forEach((n) => { if (!pos[n.id]) return;
      const grp = svgEl("g", { class: "kg-node", tabindex: "0", role: "button", "aria-label": `${label(n.kind)}: ${n.label}` });
      grp.addEventListener("keydown", (e) => { if (e.key === "Enter") onPick(n.id); });
      grp.append(svgEl("circle", { cx: pos[n.id][0], cy: pos[n.id][1], r: n === center ? 11 : 7, fill: COLORS[n.kind] || "#888" }));
      grp.append(svgEl("text", { x: pos[n.id][0] + 12, y: pos[n.id][1] + 4, "font-size": 13, fill: "currentColor" }, n.label.length > 32 ? n.label.slice(0, 30) + "…" : n.label));
      grp.append(svgEl("title", {}, `${n.kind}: ${n.label}`));
      grp.addEventListener("click", () => onPick(n.id)); svg.append(grp); });
    return svg;
  }
  function depGraph(g) {
    if (!g.nodes.length) return h("p", { class: "empty" }, t("no_data"));
    return drawGraph({ nodes: g.nodes.map((n) => ({ id: String(n.id), kind: "application", label: n.name })),
      edges: g.edges.map((e) => ({ from: String(e.from), to: String(e.to), rel: e.kind, verified: e.verified, evidence: e.description })) }, null, (id) => { location.hash = `#/applications/${id}`; });
  }

  // ---------------- knowledge graph ----------------
  PAGES.graph = (page) => projectPicker(page, async (pid, body) => {
    const q = h("input", { testid: "kg-search", placeholder: t("kg_search") });
    const view = h("div"); const side = h("div");
    const show = async (focus) => guarded(async () => {
      const g = await api("GET", `/api/projects/${pid}/graph${focus ? `?focus=${encodeURIComponent(focus)}&depth=1` : ""}`);
      view.replaceChildren(h("p", { class: "muted" }, `${g.counts.nodes} / ${g.counts.edges} · ${t("kg_verified")} ${g.counts.verified_edges} · ${t("kg_inferred")} ${g.counts.inferred_edges}`),
        g.nodes.length ? drawGraph(g, focus, show) : h("p", { class: "empty" }, t("no_data")));
      if (focus) {
        const imp = await api("GET", `/api/projects/${pid}/graph/impact?item=${encodeURIComponent(focus)}&depth=3`);
        side.replaceChildren(h("h3", {}, `${t("kg_impact")}: ${imp.focus.label}`), h("p", { class: "muted" }, Object.entries(imp.summary).map(([k, v]) => `${k}: ${v}`).join(" · ")),
          h("ul", { class: "facts" }, imp.affected.slice(0, 120).map((a) => h("li", {}, pill(a.verified ? "verified" : "estimate"), ` ${a.kind}: `,
            h("a", { href: "#/graph", onclick: (e) => { e.preventDefault(); show(a.id); } }, a.label), h("div", { class: "refs muted" }, a.via.join(" → "))))));
      } else side.replaceChildren();
    });
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") guarded(async () => { const hits = await api("GET", `/api/projects/${pid}/graph/find?q=${encodeURIComponent(q.value)}`); if (hits.length) show(hits[0].id); else toast(t("no_data"), true); }); });
    body.replaceChildren(h("div", { class: "card" }, q, h("p", { class: "muted" }, t("kg_note")), view), h("div", { class: "card" }, side));
    await show(null);
  });

  // ---------------- delivery stage pages ----------------
  const words = (key, values) => Object.entries(values).reduce((text, [k, v]) => text.replace(`{${k}}`, () => v), t(key));
  async function designStudio(pid) {
    const data = await api("GET", `/api/projects/${pid}/design-studio`);
    const frame = h("iframe", { sandbox: "allow-scripts", title: t("ds_preview"), testid: "studio-preview" });
    const compare = h("iframe", { sandbox: "", title: t("ds_comparison") });
    const compareBox = h("div", { class: "hidden" }, compare), status = h("p", { class: "muted", role: "status" });
    const url = (screen, rev = "") => `/api/projects/${pid}/design-studio/${screen.group}/${encodeURIComponent(screen.name)}?revision=${encodeURIComponent(rev)}`;
    const groupName = (g) => (g === "current" ? t("ds_original") : `${t("ds_draft")} #${g}`);
    const groups = [...new Set(data.screens.map((s) => s.group))];
    let selected = null, width = 1280, language = window.AAI.S.lang;
    // A screen is one page with both languages, or an English page and its Arabic page (name-ar). It is one screen in the list either way.
    const has = (g, n) => data.screens.find((s) => s.group === g && s.name === n);
    const plain = (s) => (s.name.endsWith("-ar") && has(s.group, s.name.slice(0, -3)) ? s.name.slice(0, -3) : s.name);
    const inLanguage = (s) => (language === "ar" && has(s.group, `${plain(s)}-ar`)) || has(s.group, plain(s));
    const listed = (g) => data.screens.filter((s) => s.group === g && plain(s) === s.name);

    // ---- the preview, its size and what it is compared with
    const sizes = h("div", { class: "seg", role: "group", "aria-label": t("ds_size") }, [["ds_desktop", 1280], ["ds_tablet", 768], ["ds_mobile", 390]].map(([name, w]) =>
      h("button", { type: "button", "aria-pressed": String(w === width), onclick: (e) => { width = w; [...sizes.children].forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget))); frame.style.width = w === 1280 ? "100%" : `${w}px`; } }, t(name))));
    const against = h("select", { "aria-label": t("ds_compare"), testid: "studio-compare", onchange: () => {
      const [kind, value] = [against.value.slice(0, 2), against.value.slice(2)];
      if (!against.value) { compareBox.classList.add("hidden"); compare.src = "about:blank"; return; }
      compare.src = kind === "r:" ? url(selected, value) : url(data.screens[Number(value)]); compareBox.classList.remove("hidden"); } });
    const open = (format) => { if (selected) window.open(`${url(selected)}&format=${format}&width=${width}`, "_blank", "noopener"); };
    const tongues = h("div", { class: "seg", role: "group", "aria-label": t("ds_language"), testid: "studio-language" }, [["en", "English"], ["ar", "العربية"]].map(([code, name]) =>
      h("button", { type: "button", lang: code, "data-code": code, onclick: () => { language = code; drawGallery(); if (selected) view(inLanguage(selected)); } }, name)));
    const tools = h("div", { class: "row" }, tongues, sizes, against,
      h("button", { class: "btn", onclick: () => (frame.requestFullscreen ? frame.requestFullscreen().catch(() => open("preview")) : open("preview")) }, t("ds_full")),
      h("button", { class: "btn", onclick: () => open("html") }, `${t("rp_download")} HTML`), h("button", { class: "btn", onclick: () => open("png") }, `${t("rp_download")} PNG`));
    const view = (screen) => {
      selected = screen;
      if (has(screen.group, `${plain(screen)}-ar`)) language = screen.name === plain(screen) ? "en" : "ar";
      tongues.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.code === language)));
      frame.src = `${url(screen)}&format=interactive&language=${language}`;
      status.textContent = `${groupName(screen.group)} · ${screen.name} · ${screen.quality.length ? screen.quality.join(" · ") : t("ds_structure_ok")}`;
      against.replaceChildren(h("option", { value: "" }, t("ds_no_compare")), ...screen.versions.map((v) => h("option", { value: `r:${v}` }, `${label("version")} ${v.slice(0, 12)}`)),
        ...data.screens.map((s, i) => (s === screen ? null : h("option", { value: `s:${i}` }, `${groupName(s.group)} · ${s.name}`))).filter(Boolean));
      against.value = ""; compareBox.classList.add("hidden");
      gallery.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.screen === plain(screen))));
    };
    const onPreviewMessage = (event) => {
      if (!document.contains(frame) && frame.dataset.shown) { window.removeEventListener("message", onPreviewMessage); return; }
      frame.dataset.shown = "1";
      if (event.source !== frame.contentWindow || event.origin !== "null" || !event.data || event.data.aaiPreview !== true || !selected) return;
      if (event.data.type === "language" && ["en", "ar"].includes(event.data.value)) { language = event.data.value; tongues.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.code === language))); }
      if (event.data.type === "navigate") {
        const next = has(selected.group, event.data.value);
        if (next) view(next); else toast(t("ds_no_screen"), true);
      }
    };
    window.addEventListener("message", onPreviewMessage);

    // ---- which version, and its screens
    const filter = h("input", { type: "search", placeholder: t("ds_find"), "aria-label": t("ds_find") });
    const group = h("select", { "aria-label": t("ds_version"), testid: "studio-version" }, groups.map((g) => h("option", { value: g }, groupName(g))));
    group.value = groups.filter((g) => g !== "current").sort((a, b) => Number(b) - Number(a))[0] || "current";
    const gallery = h("div", { class: "gallery" });
    const fit = new ResizeObserver((list) => list.forEach(({ target }) => { target.firstChild.style.transform = `scale(${target.clientWidth / 1280})`; }));
    const drawGallery = () => {
      fit.disconnect();
      gallery.replaceChildren(...listed(group.value).filter((s) => s.name.toLowerCase().includes(filter.value.toLowerCase())).map((s) => {
        const thumb = h("div", { class: "thumb" }, h("iframe", { sandbox: "", loading: "lazy", tabindex: "-1", "aria-hidden": "true", title: s.name, src: url(inLanguage(s)) }));
        fit.observe(thumb);
        return h("button", { type: "button", "data-screen": s.name, "aria-pressed": String(!!selected && s.group === selected.group && s.name === plain(selected)), onclick: () => { view(inLanguage(s)); tools.scrollIntoView({ block: "nearest" }); } }, thumb, s.name);
      }));
    };

    const pdf = h("button", { class: "btn", testid: "studio-pdf", onclick: () => guarded(async () => {
      pdf.disabled = true; pdf.textContent = t("ds_pdf_busy");
      try {
        const name = `design-${group.value}.pdf`, r = await fetch(`/api/projects/${pid}/design-studio/${group.value}.pdf`, { credentials: "same-origin" });
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
        const link = h("a", { href: URL.createObjectURL(await r.blob()), download: name }); link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 60000);
      } finally { pdf.disabled = false; pdf.textContent = t("ds_pdf"); } }) }, t("ds_pdf"));
    // ---- progress of the drafts and the design document
    const progress = h("div"), documentBox = h("div"), docStatus = h("p", { class: "muted" });
    const newest = (data.progress || [])[0];
    const drawProgress = () => progress.replaceChildren(...(data.progress || []).filter((p) => String(p.task_id) === group.value || ["queued", "running", "paused", "waiting_approval"].includes(p.status) || (p === newest && p.status === "failed")).map((p) =>
      h("div", { class: "notice" }, h("div", { class: "row" }, h("strong", {}, `${t("ds_draft")} #${p.task_id}`), pill((data.first || []).some((x) => x.task === p.task_id) ? "waiting" : p.status), `${p.completed} / ${p.total} ${t("ds_screens")}`),
        h("progress", { max: p.total || 1, value: p.completed, "aria-label": `${t("ds_draft")} #${p.task_id}` }),
        h("p", { class: "muted small" }, [p.design_mode ? `${label("mode")}: ${label(p.design_mode.mode)}` : null, p.design_screen_started && p.completed < p.total ? p.design_screen_started.screen : null,
          p.design_words && !p.completed ? words("ds_words", { n: p.design_words.done, all: p.design_words.total }) : null,
          !p.remaining_seconds_estimate ? null : words("ds_remaining", { n: Math.ceil(p.remaining_seconds_estimate / 60) })].filter(Boolean).join(" · ")),
        p.status === "failed" && p.design_incomplete ? h("p", { dir: "auto", testid: "studio-error" }, p.design_incomplete.error) : null,
        p.design_request ? wishes(p.design_request, p.status) : null)));
    const drawDocument = () => { documentBox.replaceChildren(); const d = (data.documents || []).find((x) => x.group === group.value); docStatus.textContent = t(d && d.valid ? "ds_doc_ok" : "ds_doc_missing"); };
    const docPanel = h("details", { class: "notice", ontoggle: () => { if (docPanel.open && !documentBox.firstChild) guarded(async () => { documentBox.replaceChildren(documentText("design.md", (await api("GET", `/api/projects/${pid}/design-document/${group.value}`)).content)); }); } },
      h("summary", {}, t("ds_document")), docStatus, h("p", {}, t("ds_not_approved")), documentBox);
    const create = can("task.create") ? h("button", { class: "btn primary", testid: "studio-redesign", disabled: !!data.active_design, onclick: () => guarded(async () => {
      const earlier = (data.progress || []).find((p) => String(p.task_id) === group.value && p.design_request);
      const wish = await askChanges(pid, selected && plain(selected), earlier && { ...earlier.design_request, group: earlier.task_id });
      if (!wish) return;
      const task = await api("POST", "/api/tasks", { project_id: pid, agent_id: "ui_ux_design", title: "Enterprise UI/UX redesign",
        instructions: wish.text ? `Changes requested by the person (screens: ${wish.screen || "all"}):\n${wish.text}\n[end of changes]\n\n${REDESIGN}` : REDESIGN });
      toast(`${t("ds_draft")} #${task.id}: ${label(task.status)}`); route(); }) }, t("ds_create")) : null;
    const count = h("span", { class: "muted", testid: "studio-count" });
    // ---- the decision about a finished draft
    const decision = h("div");
    const firstScreen = (first) => {
      if (!can("approval.decide")) return h("p", { class: "notice" }, t("da_not_you"));
      const text = h("textarea", { rows: 3, maxlength: 4000, dir: "auto", placeholder: t("dr_example"), "aria-label": t("dm_change"), testid: "first-changes" });
      const send = (changes) => guarded(async () => {
        await api("POST", `/api/projects/${pid}/design-studio/${first.task}/first-screen`, { changes });
        toast(t(changes ? "dm_changing" : "dm_going")); route(); });
      return h("div", { class: "notice", testid: "first-screen" }, h("p", {}, h("strong", {}, t("dm_title"))), h("p", {}, words("dm_ask", { screen: first.screen })),
        h("div", { class: "row" }, h("button", { class: "btn primary", testid: "first-approve", onclick: () => send("") }, t("dm_approve"))),
        h("details", { testid: "first-other" }, h("summary", {}, t("dm_change")), text, window.AAI.voiceInput(text, { project_id: pid }),
          h("div", { class: "row end" }, h("button", { class: "btn", testid: "first-send", onclick: () => (text.value.trim() ? send(text.value) : text.focus()) }, t("dm_send")))));
    };
    const drawDecision = () => {
      const g = group.value, first = (data.first || []).find((x) => String(x.task) === g);
      if (first) return decision.replaceChildren(firstScreen(first));
      const mark = data.approved, done = (data.progress || []).some((p) => String(p.task_id) === g && p.status === "succeeded");
      if (mark && (g === String(mark.draft) || g === "current")) return decision.replaceChildren(h("p", { class: "notice good", testid: "studio-approved" }, words("da_approved", { n: mark.draft, who: mark.by, when: fmt(mark.at) })));
      if (g === "current" || !done) return decision.replaceChildren();
      if (!data.approvable.includes(g)) return decision.replaceChildren(h("p", { class: "notice", testid: "studio-too-old" }, t("da_too_old")));
      return decision.replaceChildren(can("approval.decide") ? h("div", { class: "notice row" }, h("span", {}, t("da_ask")), h("span", { class: "spacer" }),
        h("button", { class: "btn primary", testid: "studio-approve", onclick: () => guarded(async () => {
          if (!await confirmed(words("da_sure", { n: g }), t("da_approve"))) return;
          const r = await api("POST", `/api/projects/${pid}/design-studio/${g}/approve`, {});
          toast(r.missing.length ? words("da_missing", { n: r.missing.length }) : r.note ? `${t("da_wait")} ${r.note}` : t(r.pipeline ? "da_done" : "da_done_alone"));
          if (r.pipeline) location.hash = `#/pipeline/${r.pipeline}`; else route(); }) }, t("da_approve"))) : h("p", { class: "notice" }, t("da_not_you")));
    };
    const choose = () => { drawGallery(); drawDocument(); drawProgress(); drawDecision(); count.textContent = `${listed(group.value).length} ${t("ds_screens")}`; const first = listed(group.value)[0]; if (first) view(inLanguage(first)); };
    filter.addEventListener("input", drawGallery); group.addEventListener("change", choose);
    choose();
    return h("div", { class: "card", testid: "design-studio" }, h("div", { class: "card-head" }, h("h3", {}, t("ds_title")), count, h("span", { class: "spacer" }), create),
      data.document_warning && !(data.first || []).length ? h("p", { class: "notice" }, t("ds_doc_warning")) : null, progress, decision,
      data.screens.length ? [h("div", { class: "row" }, group, filter, pdf), gallery, h("h4", {}, t("ds_preview")), tools, status, h("div", { class: "studio-frames" }, h("div", {}, frame), compareBox), docPanel] : empty(t("ds_none")));
  }
  /* What the person asked for a draft, what AAI did about it and what it could not do. */
  function wishes(q, status) {
    const where = (d) => (d.screen ? `${d.screen}: ` : "");
    const over = !["queued", "running", "paused", "waiting_approval"].includes(status);
    const list = (title, items, line, testid) => (items.length ? h("details", { open: items.length <= 8, testid }, h("summary", {}, `${title} (${items.length})`), h("ul", { class: "facts" }, items.map((d) => h("li", { dir: "auto" }, line(d))))) : null);
    return h("div", { testid: "studio-request" }, h("p", { dir: "auto" }, h("strong", {}, `${t("dr_asked")}: `), q.text, q.screens ? h("span", { class: "muted" }, ` (${q.screens.join(", ")})`) : null),
      over && !q.done.length ? h("p", { testid: "studio-nothing-done" }, t("dr_nothing")) : null,
      list(t("dr_done"), q.done, (d) => `${where(d)}${t(`dr_${d.what}`)}: ${d.what === "layout" ? t(`dr_kind_${d.value}`) : d.what === "languages" ? t("dr_separate") : d.what === "icons" ? t("dr_each_entry") : ["theme", "menu_position", "spacing", "corners", "text_size"].includes(d.what) ? t(`dr_${d.value}`) : d.value}`, "studio-done"),
      list(t("dr_not_done"), q.refused, (d) => `${where(d)}${d.text} – ${t(`dr_why_${d.why}`)}`, "studio-not-done"));
  }
  /* Asks what the new draft should change. Gives {text, screen}, or null when the person goes back. */
  function askChanges(pid, screen, earlier) {
    return new Promise((done) => {
      let answer = null;
      const text = h("textarea", { rows: 6, maxlength: 4000, dir: "auto", placeholder: t("dr_example"), testid: "redesign-changes" });
      if (earlier) text.value = earlier.text;
      const before = (earlier && earlier.screens && earlier.screens[0]) || "";
      const only = h("select", { testid: "redesign-screens" }, h("option", { value: "" }, t("dr_all_screens")), [...new Set([screen, before].filter(Boolean))].map((n) => h("option", { value: n }, `${t("dr_only")}: ${n}`)));
      only.value = before;
      const missing = h("p", { class: "notice bad hidden", role: "alert", testid: "redesign-missing" }, t("dr_missing"));
      const el = dialog(t("dr_title"), h("form", { onsubmit: (e) => {
        e.preventDefault();
        if (!text.value.trim()) { missing.classList.remove("hidden"); text.focus(); return; }
        answer = { text: text.value.trim(), screen: only.value }; el.close(); } },
      h("label", {}, h("span", {}, t("dr_question")), text), earlier ? h("p", { class: "muted small", testid: "redesign-earlier" }, words("dr_earlier", { n: earlier.group })) : null,
      window.AAI.voiceInput(text, { project_id: pid }), missing, h("p", { class: "muted small" }, t("dr_can")), field(t("dr_where"), only), h("p", { class: "muted small" }, t("dr_safe")),
      h("div", { class: "row end" }, h("button", { class: "btn", type: "button", testid: "redesign-back", onclick: () => el.close() }, t("keep")),
        h("button", { class: "btn", type: "button", testid: "redesign-plain", onclick: () => { answer = { text: "", screen: "" }; el.close(); } }, t("dr_plain")),
        h("button", { class: "btn primary", type: "submit", testid: "redesign-create" }, t("ds_create")))), "redesign-dialog");
      el.addEventListener("close", () => done(answer));
      text.focus();
    });
  }
  const REDESIGN = "Compose complete requirement-specific application screens using an enterprise design system, not a restyled form. For analytics use KPI summaries, charts and result tables only when supported by requirements, with clearly labeled sample data. For approvals use queue, detail and decision layout. For records use searchable tables and detail views. Use consistent navigation and stable selectors. Use requirement-specific layouts, tables for lists, clear section hierarchy, responsive forms and accessible navigation where supported by existing requirements. Do not invent data or actions. Preserve approved workflows, labels, language and selectors. Save separate draft and traceability document for human review.";
  function stagePage(key) {
    return (page) => projectPicker(page, async (pid, body) => {
      const [d, { agents }] = await Promise.all([api("GET", `/api/projects/${pid}/stage/${key}`), api("GET", "/api/agents")]);
      const docs = d.documents.length ? d.documents.map((doc) => h("details", { class: "card" }, h("summary", { dir: "ltr" }, `${doc.path} (${doc.size} B)`),
        doc.content === null ? h("p", { class: "muted" }, "…") : documentText(doc.path, doc.content))) : [h("p", { class: "empty" }, t("st_none"))];
      const kids = [h("div", { class: "card" }, h("h3", {}, t("st_docs")), ...docs), h("div", { class: "card" }, h("h3", {}, t("st_tasks")),
        table(["id", "title", "agent_id", "status", "created_at"], d.tasks, (r) => { location.hash = `#/workflow/${r.id}`; }))];
      if (can("task.create")) {
        const ag = h("select", {}, agents.filter((a) => d.agents.includes(a.id)).map((a) => h("option", { value: a.id, disabled: !a.available }, agentName(a))));
        const title = h("input", {}); const ins = h("textarea", { rows: 3 });
        kids.push(h("div", { class: "card" }, h("h3", {}, t("st_start")), h("div", { class: "grid-2" }, field(t("agent"), ag), field(t("title"), title)), field(t("instructions"), ins), window.AAI.voiceInput(ins, { project_id: pid }),
          h("button", { class: "btn primary", onclick: () => guarded(async () => {
            const task = await api("POST", "/api/tasks", { project_id: pid, title: title.value, agent_id: ag.value, instructions: ins.value, verify_commands: [] });
            location.hash = `#/workflow/${task.id}`;
          }) }, t("create"))));
      }
      if (key === "requirements") kids.unshift(await window.AAI.engineering.requirements(pid));
      if (key === "uiux") kids.unshift(await designStudio(pid));
      body.replaceChildren(...kids);
    });
  }
  ["requirements", "reverse", "modernization", "masterdata", "architecture", "uiux"].forEach((k) => { PAGES[k] = stagePage(k); });
})();
