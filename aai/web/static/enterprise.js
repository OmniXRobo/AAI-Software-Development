/* Enterprise pages: source control (Git), CI/CD, application catalogue, knowledge graph and the delivery stage pages
   (requirements, reverse engineering, modernization, master data, architecture, UI/UX). Text uses textContent. */
(() => {
  "use strict";
  const { h, api, t, pill, fmt, guarded, table, can, toast, projectPicker, PAGES } = window.AAI;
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
      const sel = (v) => { const s = h("select", {}, names.map((n) => h("option", { value: n }, n))); if (v) s.value = v; return s; };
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
  PAGES.cicd = async (page) => {
    const d = await api("GET", "/api/cicd");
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
  };

  // ---------------- application catalogue ----------------
  PAGES.applications = async (page, arg) => {
    const d = await api("GET", "/api/applications");
    if (arg) return appDetail(page, Number(arg), d);
    page.append(h("div", { class: "card" }, h("h3", {}, t("ap_view")), depGraph(d.graph)),
      h("div", { class: "card" }, table(["name", "technology", "business_owner", "technical_owner", "modernization_status", "open_defects", "business_rules"],
        d.apps.map((a) => ({ id: a.id, name: a.name, ...a.data, open_defects: a.measured.open_defects ?? "—", business_rules: a.measured.business_rules ?? "—" })),
        (a) => { location.hash = `#/applications/${a.id}`; }, "apps-table")));
    if (can("project.write")) {
      const name = h("input", { testid: "app-name" });
      page.append(h("div", { class: "card" }, h("h3", {}, t("ap_new")), field(t("name"), name),
        h("button", { class: "btn primary", onclick: () => guarded(async () => { const a = await api("POST", "/api/applications", { name: name.value, data: {} }); location.hash = `#/applications/${a.id}`; }) }, t("ap_new"))));
    }
  };
  async function appDetail(page, id, d) {
    const a = await api("GET", `/api/applications/${id}`);
    const inputs = {};
    const form = h("div", { class: "grid-2" }, d.fields.map((k) => {
      const el = k === "modernization_status" ? h("select", {}, h("option", { value: "" }, "—"), d.modernization_statuses.map((m) => h("option", { value: m }, m)))
        : h(k === "description" || k.endsWith("requirements") ? "textarea" : "input", { rows: 2 });
      el.value = a.data[k] || ""; inputs[k] = el; return field(k.replaceAll("_", " "), el);
    }));
    const measured = h("ul", {}, Object.entries(a.measured).map(([k, v]) => h("li", {}, `${k.replaceAll("_", " ")}: `, v === null || v === undefined ? t("ap_not_recorded") : (typeof v === "object" ? JSON.stringify(v) : String(v)))));
    const others = d.apps.filter((x) => x.id !== id);
    const to = h("select", {}, others.map((x) => h("option", { value: x.id }, x.name)));
    const kind = h("select", {}, d.dependency_kinds.map((k) => h("option", { value: k }, k)));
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
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, class: "map-box", role: "img" });
    const pos = {};
    const center = focus && g.nodes.find((n) => n.id === focus);
    const ring = g.nodes.filter((n) => n !== center);
    if (center) pos[center.id] = [cx, cy];
    const rings = [ring.slice(0, 24), ring.slice(24, 72), ring.slice(72, 160)];
    rings.forEach((r, i) => r.forEach((n, j) => { const a = (2 * Math.PI * j) / r.length; const rad = 120 + i * 95; pos[n.id] = [cx + rad * Math.cos(a), cy + rad * Math.sin(a)]; }));
    g.edges.forEach((e) => { if (!pos[e.from] || !pos[e.to]) return;
      const l = svgEl("line", { x1: pos[e.from][0], y1: pos[e.from][1], x2: pos[e.to][0], y2: pos[e.to][1], stroke: e.verified ? "#7a8899" : "#b0b8c4", "stroke-width": e.verified ? 1.4 : 1, "stroke-dasharray": e.verified ? "" : "4 3" });
      l.append(svgEl("title", {}, `${e.rel} (${e.verified ? t("kg_verified") : t("kg_inferred")}): ${e.evidence}`)); svg.append(l); });
    g.nodes.forEach((n) => { if (!pos[n.id]) return;
      const grp = svgEl("g", { class: "kg-node" });
      grp.append(svgEl("circle", { cx: pos[n.id][0], cy: pos[n.id][1], r: n === center ? 11 : 7, fill: COLORS[n.kind] || "#888" }));
      grp.append(svgEl("text", { x: pos[n.id][0] + 10, y: pos[n.id][1] + 4, "font-size": 10, fill: "currentColor" }, n.label.length > 32 ? n.label.slice(0, 30) + "…" : n.label));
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
  async function designStudio(pid) {
    const data = await api("GET", `/api/projects/${pid}/design-studio`);
    const frame = h("iframe", { sandbox: "allow-scripts", title: "Design preview", style: "width:100%;height:650px;background:white;border:1px solid #64748b" });
    const compare = h("iframe", { sandbox: "", title: "Comparison", style: "width:100%;height:650px;background:white;border:1px solid #64748b" });
    const compareBox = h("div", { class: "hidden", style: "flex:1;min-width:0" }, compare);
    const main = h("div", { style: "flex:1 1 100%;min-width:0;width:100%;overflow:auto" }, frame);
    const status = h("p", { class: "muted" });
    const revision = h("select", {});
    const other = h("select", {}, ...data.screens.map((s,i)=>h("option",{value:String(i)},s.group+" / "+s.name)));
    let selected = null, width = 1280, zoom = 1, language = "en";
    const resizePreview = () => { frame.style.width=width+"px"; frame.style.maxWidth="100%"; frame.style.height="900px"; frame.style.zoom=String(zoom); };
    resizePreview();
    const url = (screen, rev = "") => `/api/projects/${pid}/design-studio/${screen.group}/${encodeURIComponent(screen.name)}?revision=${encodeURIComponent(rev)}`;
    const show = (screen) => {
      selected = screen; frame.src = url(screen) + "&format=interactive&language=" + language; frame.scrollIntoView({block:"nearest",behavior:"smooth"});
      status.textContent = screen.group === "current" ? "Current workspace • " : "Draft task #" + screen.group + " • ";
      status.textContent += screen.quality.length ? screen.quality.join(" · ") : "Structural checks passed; visual and workflow review required";
      revision.replaceChildren(h("option", { value: "" }, "Current"), ...screen.versions.map(v => h("option", { value: v }, v.slice(0,12))));
      compareBox.classList.add("hidden");
    };
    const onPreviewMessage = (event) => {
      if (!frame.isConnected) { window.removeEventListener("message", onPreviewMessage); return; }
      if (event.source !== frame.contentWindow || event.origin !== "null" || !event.data || event.data.aaiPreview !== true || !selected) return;
      if (event.data.type === "language" && ["en","ar"].includes(event.data.value)) language = event.data.value;
      if (event.data.type === "navigate") {
        const next = data.screens.find(s => s.group === selected.group && s.name === event.data.value);
        if (next) show(next); else toast("Screen not available in this draft", true);
      }
    };
    window.addEventListener("message", onPreviewMessage);
    const open = (format) => { if (selected) window.open(url(selected, revision.value) + "&format=" + format + "&width=" + width, "_blank", "noopener"); };
    const widgets = h("div", { class: "row" }, ...[["Desktop",1280],["Tablet",768],["Mobile",390]].map(([label,w]) =>
      h("button", { class:"btn", onclick: () => { width=w; resizePreview(); } }, label)),
      h("button", { class:"btn", onclick: () => { if (frame.requestFullscreen) frame.requestFullscreen().catch(()=>open("preview")); else open("preview"); } }, "Full screen"),
      h("button", { class:"btn", onclick:()=>open("html") }, "Download HTML"),
      h("button", { class:"btn", onclick:()=>open("png") }, "Download PNG"),
      revision, h("button", { class:"btn", onclick:()=>{if(selected){compare.src=url(selected,revision.value);compareBox.classList.remove("hidden");}} }, "Compare revision"),
      other, h("button", { class:"btn", onclick:()=>{if(data.screens[Number(other.value)]){compare.src=url(data.screens[Number(other.value)]);compareBox.classList.remove("hidden");}} }, "Compare screen"),
      h("button", { class:"btn", onclick:()=>{zoom=.75;resizePreview();} }, "75%"),
      h("button", { class:"btn", onclick:()=>{zoom=1;resizePreview();} }, "100%"),
      h("button", {class:"btn",onclick:()=>{if(selected){const original=data.screens.find(s=>s.name===selected.name&&s.group==="current");if(original){compare.src=url(original);compareBox.classList.remove("hidden");}}}}, "Compare original"),
      h("button", { class:"btn", onclick:()=>{compareBox.classList.add("hidden");compare.src="about:blank";} }, "Close comparison"));
    const filter = h("input", { placeholder:"Search screen IDs" });
    const groups = [...new Set(data.screens.map(s=>s.group))];
    const latest = groups.filter(g=>g!=="current").sort((a,b)=>Number(b)-Number(a))[0] || "current";
    const group = h("select", {}, ...groups.map(g=>h("option",{value:g},g==="current"?"Original workspace":"Draft #"+g)));
    group.value=latest;
    const documentBox=h("pre",{style:"white-space:pre-wrap;max-height:450px;overflow:auto"});
    const docStatus=h("p",{class:"muted"});
    const loadDoc=()=>guarded(async()=>{
      const result=await api("GET",`/api/projects/${pid}/design-document/${group.value}`);
      documentBox.textContent=result.content;
    });
    const docPanel=h("details",{class:"card"},h("summary",{},"Design documentation and review"),
      docStatus,h("button",{class:"btn",onclick:loadDoc},"Read selected document"),documentBox,
      h("p",{class:"notice"},"Drafts are not approved. Review traceability, business rules and selectors before requesting the existing approval/change process. No automatic promotion."));
    const syncDoc=()=>{documentBox.textContent="";const d=(data.documents||[]).find(d=>d.group===group.value);docStatus.textContent=d?.valid?"Document available for review": "Document missing or incomplete";};
    const create=h("button",{class:"btn primary",onclick:()=>guarded(async()=>{
      if(!confirm("Create a separate V1.0.15 redesign draft? Existing approved files remain unchanged."))return;
      create.disabled=true;
      try {const task=await api("POST","/api/tasks",{project_id:pid,agent_id:"ui_ux_design",title:"Enterprise UI/UX redesign V1.0.15",instructions:"Compose complete requirement-specific application screens using an enterprise design system, not a restyled form. For analytics use KPI summaries, charts and result tables only when supported by requirements, with clearly labeled sample data. For approvals use queue, detail and decision layout. For records use searchable tables and detail views. Use consistent navigation and stable selectors. Use requirement-specific layouts, tables for lists, clear section hierarchy, responsive forms and accessible navigation where supported by existing requirements. Do not invent data or actions. Preserve approved workflows, labels, language and selectors. Save separate draft and traceability document for human review."});toast("Draft task #"+task.id+" queued");location.reload();}catch(e){create.disabled=false;throw e;}
    })},"Create enterprise redesign draft");
    const active=data.active_design;
    create.disabled=active;

    const gallery = h("div", { style:"display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,250px),1fr));gap:12px;width:100%" });
    const observers=[];
    const render = () => {
      observers.splice(0).forEach(o=>o.disconnect());
      gallery.replaceChildren(...data.screens.filter(s=>s.group===group.value && s.name.includes(filter.value.toLowerCase())).map(s=>{
        const thumb = h("iframe", { sandbox:"", loading:"lazy", title:s.name, src:url(s), style:"position:absolute;inset:0;width:1280px;height:900px;transform-origin:top left;pointer-events:none;border:0" });
        const viewport=h("div",{style:"position:relative;width:100%;aspect-ratio:1280/900;overflow:hidden;background:white"},thumb);
        const fit=()=>{if(viewport.clientWidth)thumb.style.transform=`scale(${viewport.clientWidth/1280})`;};
        const observer=new ResizeObserver(fit);observer.observe(viewport);observers.push(observer);requestAnimationFrame(fit);
        return h("button", { class:"btn", style:"display:block;min-width:0;width:100%;text-align:start;overflow:hidden;padding:8px", onclick:()=>show(s) },
          viewport,
          h("div",{},s.name),h("small",{},s.group==="current"?"Current workspace":"Draft #"+s.group));
      }));
    };
    const progressBox=h("div");
    const selectGroup=()=>{render();syncDoc();renderProgress();const first=data.screens.find(s=>s.group===group.value);if(first)show(first);};
    filter.addEventListener("input",render);group.addEventListener("change",selectGroup);
    const renderProgress=()=>progressBox.replaceChildren(...(data.progress || []).filter(p=>String(p.task_id)===group.value || ["queued","running","paused","waiting_approval"].includes(p.status)).map(p=>h("div",{class:"card"},h("strong",{},"Draft #"+p.task_id+" • "+p.status+" • "+p.completed+"/"+p.total+" screens ("+p.percentage+"%)"),
        h("progress",{max:p.total,value:p.completed,style:"width:100%"}),
        p.design_mode?h("p",{class:"muted"},"Mode: "+p.design_mode.mode):null,
        p.design_screen_started && p.completed<p.total?h("p",{class:"muted"},"Last screen started: "+p.design_screen_started.screen):null,
        p.design_model_result && p.design_mode?.mode==="full-llm"?h("p",{class:"muted"},"Last model call: "+(p.design_model_result.tokens_per_second_including_latency??"unavailable")+" tokens/s including latency"):null,
        h("p",{class:"muted"},p.remaining_seconds_estimate===null?"ETA available after first screen":("Estimated remaining: "+Math.ceil(p.remaining_seconds_estimate/60)+" min (based on completed screens)")))));
    selectGroup();
    return h("div",{class:"card"},h("h3",{},"Enterprise UI/UX Design Studio"),
      h("p",{class:"muted"},data.screens.length+" screens • Existing designs and draft versions • No files changed by browsing"),
      data.document_warning?h("p",{class:"notice"},"Design document missing or contains a compressed placeholder. Existing mock-ups are preserved. Generate a separate draft to repair; do not overwrite an approved design during development."):null,
      progressBox,
      h("button",{class:"btn",onclick:()=>location.reload()},"Refresh progress"),
      h("div",{class:"row"},group,filter,can("task.create")?create:null),
      widgets,status,h("div",{style:"display:flex;gap:10px;flex-wrap:wrap"},main,compareBox),gallery,docPanel);
  }
  function stagePage(key) {
    return (page) => projectPicker(page, async (pid, body) => {
      const [d, { agents }] = await Promise.all([api("GET", `/api/projects/${pid}/stage/${key}`), api("GET", "/api/agents")]);
      const docs = d.documents.length ? d.documents.map((doc) => h("details", { class: "card" }, h("summary", { dir: "ltr" }, `${doc.path} (${doc.size} B)`),
        doc.content === null ? h("p", { class: "muted" }, "…") : h("pre", { class: "log" }, doc.content))) : [h("p", { class: "empty" }, t("st_none"))];
      const kids = [h("h3", {}, t("st_docs")), ...docs, h("div", { class: "card" }, h("h3", {}, t("st_tasks")),
        table(["id", "title", "agent_id", "status", "created_at"], d.tasks, (r) => { location.hash = `#/workflow/${r.id}`; }))];
      if (can("task.create")) {
        const ag = h("select", {}, agents.filter((a) => d.agents.includes(a.id)).map((a) => h("option", { value: a.id, disabled: !a.available }, a.name)));
        const title = h("input", {}); const ins = h("textarea", { rows: 3 });
        kids.push(h("div", { class: "card" }, h("h3", {}, t("st_start")), h("div", { class: "grid-2" }, field(t("agent"), ag), field(t("title"), title)), field(t("instructions"), ins), window.AAI.voiceInput(ins, { project_id: pid }),
          h("button", { class: "btn primary", onclick: () => guarded(async () => {
            const task = await api("POST", "/api/tasks", { project_id: pid, title: title.value, agent_id: ag.value, instructions: ins.value, verify_commands: [] });
            location.hash = `#/workflow/${task.id}`;
          }) }, t("create"))));
      }
      if (key === "uiux") kids.unshift(await designStudio(pid));
      body.replaceChildren(...kids);
    });
  }
  ["requirements", "reverse", "modernization", "masterdata", "architecture", "uiux"].forEach((k) => { PAGES[k] = stagePage(k); });
})();
