/* AAI Software Development: navigation, sign-in and the main pages. The shared parts are in core.js. */
(() => {
  "use strict";
  const { S, $, h, t, tr, label, agentName, fmt, num, size, ago, api, toast, guarded, dialog, confirmed, icon, pill, skeleton, empty, show, readable, rowOpens, table, can,
    localGet, localSet } = window.AAI;

  // ---------------- language / theme ----------------
  function applyLang() {
    document.documentElement.lang = S.lang;
    document.documentElement.dir = S.lang === "ar" ? "rtl" : "ltr";
    document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
    document.querySelectorAll("[data-i18n-label]").forEach((el) => { el.setAttribute("aria-label", t(el.dataset.i18nLabel)); el.title = t(el.dataset.i18nLabel); });
    $("nav").setAttribute("aria-label", t("menu"));
    $("lang-toggle").textContent = t("lang_toggle");
    $("login-lang").textContent = t("lang_toggle");
  }
  function toggleLang() { S.lang = S.lang === "ar" ? "en" : "ar"; localSet("aai.lang", S.lang); applyLang(); if (S.user) { buildNav(); route(); } }
  function applyTheme(th) { document.documentElement.dataset.theme = th; localSet("aai.theme", th); }

  // ---------------- navigation ----------------
  // [group, icon, [[page, permission]]]: a page shows its groups by the work people do, not by module.
  const MENU = [
    ["g_overview", "overview", [["dashboard", "dashboard.view"], ["approvals", "project.read"], ["command", "management.view"], ["reports", "management.view"], ["scorecard", "management.view"]]],
    ["g_delivery", "build", [["projects", "project.read"], ["pipeline", "project.read"], ["workflow", "project.read"], ["workspace", "project.read"], ["sourcecontrol", "project.read"]]],
    ["g_design", "design", [["requirements", "project.read"], ["architecture", "project.read"], ["uiux", "project.read"], ["rules", "project.read"], ["datamodel", "project.read"], ["flows", "project.read"], ["matrix", "project.read"],
      ["masterdata", "project.read"], ["applications", "project.read"], ["reverse", "project.read"], ["modernization", "project.read"], ["graph", "project.read"], ["maps", "project.read"]]],
    ["g_quality", "quality", [["testing", "project.read"], ["defects", "project.read"], ["security", "project.read"], ["performance", "project.read"], ["cicd", "project.read"],
      ["deployments", "project.read"], ["support", "project.read"]]],
    ["g_connect", "connect", [["integration", "project.read"], ["tfs", "project.read"], ["database", "project.read"]]],
    ["g_meetings", "meet", [["standup", "project.read"], ["blockers", "project.read"], ["identities", "dashboard.view"], ["notifications", "dashboard.view"]]],
    ["g_ai", "ai", [["agents", "dashboard.view"], ["llm", "dashboard.view"], ["gpu", "dashboard.view"], ["voice", "task.create"], ["scheduler", "project.read"]]],
    ["g_admin", "admin", [["health", "dashboard.view"], ["backup", "system.control"], ["technology", "dashboard.view"], ["versions", "dashboard.view"], ["users", "users.manage"],
      ["roles", "users.manage"], ["audit", "audit.read"], ["settings", "settings.write"], ["help", "dashboard.view"]]],
  ];
  const pagesAllowed = () => MENU.flatMap(([group, , items]) => items.filter(([, perm]) => can(perm)).map(([key]) => ({ key, group })));
  const openGroups = new Set(localGet("aai.menu", "g_overview,g_delivery").split(","));
  function buildNav() {
    const nav = $("nav");
    nav.replaceChildren();
    for (const [group, sign, items] of MENU) {
      const visible = items.filter(([, perm]) => can(perm));
      if (!visible.length) continue;
      const list = h("div", { class: "nav-items", id: `nav-${group}`, hidden: !openGroups.has(group) }, visible.map(([key]) =>
        h("a", { href: `#/${key}`, testid: `nav-${key}`, "data-route": key }, h("span", {}, t(key)), h("span", { class: "nav-count hidden", "data-count": key }))));
      const head = h("button", { class: "nav-group", type: "button", testid: `nav-group-${group}`, title: t(group), "aria-expanded": String(openGroups.has(group)), "aria-controls": `nav-${group}`,
        onclick: () => {
          if ($("app-view").classList.contains("collapsed") && window.innerWidth > 900) { $("app-view").classList.remove("collapsed"); openGroups.add(group); } else if (list.hidden) openGroups.add(group); else openGroups.delete(group);
          localSet("aai.menu", [...openGroups].join(",")); list.hidden = !openGroups.has(group); head.setAttribute("aria-expanded", String(!list.hidden));
        } }, icon(sign), h("span", {}, t(group)), icon("chevron", "turn"));
      nav.append(h("div", { class: "nav-section" }, head, list));
    }
    markNav();
  }
  function markNav() {
    const [key] = (location.hash.replace(/^#\//, "") || "dashboard").split("/");
    document.querySelectorAll("#nav a").forEach((a) => {
      const on = a.dataset.route === key;
      a.classList.toggle("active", on);
      if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    // The group of the open page shows; the others stay as the person left them.
    document.querySelectorAll("#nav .nav-items").forEach((box) => {
      const here = box.querySelector(".active");
      box.hidden = !here && !openGroups.has(box.id.slice(4));
      box.previousElementSibling.setAttribute("aria-expanded", String(!box.hidden));
      if (here) here.scrollIntoView({ block: "nearest" });
    });
  }
  function navCount(key, n) {
    const el = document.querySelector(`[data-count="${key}"]`);
    if (!el) return;
    el.textContent = n ? num(n) : ""; el.classList.toggle("hidden", !n);
  }

  // ---------------- go to anything (Ctrl+K) ----------------
  function goTo() {
    if (document.querySelector("[data-testid=go-dialog]")) return;
    const input = h("input", { type: "search", testid: "go-input", placeholder: t("go_hint"), "aria-label": t("go_hint"), autocomplete: "off", role: "combobox", "aria-expanded": "true", "aria-controls": "go-list" });
    const list = h("ul", { class: "go-list", id: "go-list", role: "listbox", testid: "go-list", "aria-label": t("results") });
    let items = pagesAllowed().map(({ key, group }) => ({ text: t(key), note: t(group), href: `#/${key}` })), at = 0, shown = [];
    const box = dialog(t("go_to"), [input, list], "go-dialog");
    const pick = (x) => { box.close(); location.hash = x.href; };
    const draw = () => {
      const words = input.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      shown = items.filter((x) => words.every((w) => `${x.text} ${x.note} ${x.href}`.toLowerCase().includes(w))).slice(0, 12);
      at = Math.min(at, Math.max(0, shown.length - 1));
      list.replaceChildren(...(shown.length ? shown.map((x, i) => h("li", { role: "option", id: `go-${i}`, "aria-selected": String(i === at), testid: `go-item-${i}`, onclick: () => pick(x) },
        h("span", { dir: "auto" }, x.text), h("span", { class: "muted small", dir: "auto" }, x.note))) : [h("li", { class: "muted", role: "option", "aria-disabled": "true" }, t("no_match"))]));
      input.setAttribute("aria-activedescendant", `go-${at}`);
    };
    input.addEventListener("input", () => { at = 0; draw(); });
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") at = Math.min(at + 1, shown.length - 1); else if (e.key === "ArrowUp") at = Math.max(at - 1, 0);
      else if (e.key === "Enter" && shown[at]) { e.preventDefault(); pick(shown[at]); return; } else return;
      e.preventDefault(); draw();
    });
    draw(); input.focus();
    if (can("project.read")) Promise.all([api("GET", "/api/projects"), api("GET", "/api/tasks?view=list")]).then(([projects, tasks]) => {
      items = [...items, ...projects.map((p) => ({ text: p.name, note: t("project"), href: `#/projects/${p.id}` })),
        ...tasks.slice(0, 300).map((x) => ({ text: `#${x.id} ${x.title}`, note: `${t("task")} · ${label(x.status)}`, href: `#/workflow/${x.id}` }))];
      if (list.isConnected) draw();
    }).catch(() => {});
  }

  const PAGES = {};
  let visit = 0;
  /* Opens the page in the address. Every visit draws into its own element, so a slow page that the person already left
     cannot write into the next one. */
  function route() {
    S.timers.forEach(clearInterval); S.timers = [];
    const [key, arg] = (location.hash.replace(/^#\//, "") || "dashboard").split("/");
    const mine = ++visit;
    markNav();
    const group = MENU.find(([, , items]) => items.some(([k]) => k === key));
    $("page-title").textContent = t(key);
    $("page-group").textContent = group ? t(group[0]) : "";
    document.title = `${t(key)} · ${t("product")}`;
    $("app-view").classList.remove("open");
    const page = h("div", { class: `page page-${key}` }), wait = skeleton();
    const drawn = new MutationObserver(() => wait.remove());
    drawn.observe(page, { childList: true });
    $("page").replaceChildren(wait, page);
    const fn = PAGES[key] || unknownPage;
    (async () => {
      try { await fn(page, arg, key); } catch (e) {
        if (mine === visit) page.append(h("div", { class: "card error-state", role: "alert", testid: "page-error" }, icon("alert"), h("div", {}, h("h3", {}, t("page_failed")), h("p", { dir: "auto" }, e.message)),
          h("button", { class: "btn", testid: "page-retry", onclick: route }, t("try_again"))));
      } finally { wait.remove(); drawn.disconnect(); }
    })();
  }
  function every(ms, fn) {
    let running = false, down = false;
    S.timers.push(setInterval(async () => {
      if (running || document.hidden) return;
      running = true;
      // A server that is away for a moment is reported once, not at every refresh.
      try { await fn(); down = false; } catch (e) { if (!down) toast(e.message, true); down = true; } finally { running = false; }
    }, ms));
  }
  function unknownPage(page) {
    page.append(h("div", { class: "card", testid: "unknown-page" }, empty(t("no_such_page"), h("a", { class: "btn", href: "#/dashboard" }, t("dashboard")))));
  }

  // ---------------- dashboard ----------------
  PAGES.dashboard = (page) => projectScope(page, dashboard, { first: ALL });
  async function dashboard(pid, page) {
    const only = (path) => (pid ? `${path}${path.includes("?") ? "&" : "?"}project_id=${pid}` : path);
    const live = can("project.read") ? window.AAI.liveBox(pid) : null;
    let dp = null, dpId = null, last = "";
    const render = async () => {
      const [d, approvals, pipelines] = await Promise.all([api("GET", only("/api/dashboard")),
        can("project.read") ? api("GET", only("/api/approvals?status=pending&limit=20")) : [], can("project.read") ? api("GET", only("/api/pipelines")) : []]);
      $("kill-indicator").classList.toggle("hidden", !d.kill_switch);
      navCount("approvals", d.approvals_pending_all ?? d.approvals_pending);
      const candidate = can("project.read") && (d.recent_tasks || []).filter((x) => x.agent_id === "autonomous_coding")
        .sort((a, b) => Number(["running", "paused", "queued"].includes(b.status)) - Number(["running", "paused", "queued"].includes(a.status)) || b.id - a.id)[0];
      if (candidate && candidate.id !== dpId) {
        dpId = candidate.id; dp = window.AAI.developmentProgress.panel(`/api/tasks/${dpId}/development-progress`);
      } else if (!candidate) { dp = null; dpId = null; }
      const signature = JSON.stringify([d, approvals, pipelines]);
      if (signature === last) { if (dp) await dp.update(); return; }
      last = signature;
      const st = d.tasks_by_status || {};
      const tile = (key, value, href, tone) => h(href ? "a" : "div", { class: `card stat ${tone || ""}`, href, testid: `stat-${key}` }, h("div", { class: "label" }, t(key)), h("div", { class: "value", dir: "ltr" }, typeof value === "number" ? num(value) : value));
      const stats = h("div", { class: "grid stats", testid: "dashboard-stats" },
        tile("pending_approvals", d.approvals_pending, "#/approvals", d.approvals_pending ? "warn" : ""), tile("failed", st.failed || 0, "#/workflow", st.failed ? "bad" : ""),
        tile("blocked", st.blocked || 0, "#/workflow", st.blocked ? "bad" : ""), tile("running_agents", d.agents_running, "#/workflow", d.agents_running ? "info" : ""),
        tile("queued", st.queued || 0, "#/workflow"), tile("succeeded", st.succeeded || 0, "#/workflow"),
        tile("active_projects", `${num(d.projects_active)} / ${num(d.projects_total)}`, "#/projects"), tile("total_projects", d.projects_total, "#/projects"),
        tile("agents_available", `${num(d.agents_available)} / ${num(d.agents_total)}`, "#/agents"),
        tile("audit_ok", d.audit_chain.ok ? `✔ ${num(d.audit_chain.checked)}` : `✖ #${d.audit_chain.broken_at}`, can("audit.read") ? "#/audit" : null, d.audit_chain.ok ? "" : "bad"));
      // What waits for a person comes first: approvals, then pipelines that stopped, then failed work.
      const attention = [
        ...approvals.map((a) => ({ href: `#/approvals/${a.id}`, title: a.title, note: `${t("approval_wanted")} · ${ago(a.requested_at)}`, status: "pending" })),
        ...pipelines.filter((p) => ["needs_attention", "waiting", "blocked", "failed"].includes(p.status)).map((p) => ({ href: `#/pipeline/${p.id}`, title: p.title, note: `${t("pipeline")} #${p.id}`, status: p.status })),
        ...(d.recent_tasks || []).filter((x) => ["failed", "blocked"].includes(x.status)).slice(0, 5).map((x) => ({ href: `#/workflow/${x.id}`, title: `#${x.id} ${x.title}`, note: (x.error || label(x.stage)).slice(0, 140), status: x.status })),
      ];
      const seen = new Set(), todo = attention.filter((x) => !seen.has(x.href) && seen.add(x.href)).slice(0, 8);
      const needs = h("div", { class: "card", testid: "needs-you" }, h("h3", {}, t("needs_you")), todo.length
        ? h("ul", { class: "todo" }, todo.map((x) => h("li", {}, h("a", { href: x.href }, h("span", { class: "todo-text" }, h("b", { dir: "auto" }, x.title), h("span", { class: "muted small", dir: "auto" }, x.note)), pill(x.status)))))
        : h("p", { class: "all-good" }, icon("check"), t("nothing_waits")));
      const recent = h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, t("recent_tasks")), h("a", { href: "#/workflow" }, t("open_board"))), taskTable(d.recent_tasks));
      const usage = h("div", { class: "card" }, h("h3", {}, t("llm_usage")), table(["model_id", "purpose", "calls", "avg_latency_ms"], d.llm_usage));
      const perf = d.llm_performance, cols = ["model_id", "purpose", "calls", "ok_calls", "failed_calls", "prompt_tokens", "completion_tokens", "avg_latency_ms"];
      const wasOpen = !!page.querySelector("[data-testid=performance-v102][open]");
      const performance = perf ? h("details", { class: "card", testid: "performance-v102", open: wasOpen }, h("summary", {}, t("model_details")),
        h("p", { class: "muted small" }, `${t("measured_since")}: ${perf.started_at ? fmt(perf.started_at) : "—"}. ${t("latency_note")}`), table(cols, perf.current),
        h("h4", {}, t("older_usage")), table(cols, perf.historical), h("h4", {}, t("model_queues")),
        table(["endpoint", "in_flight", "waiting", "max_concurrency", "configured_max_concurrency"], Object.entries(perf.queues || {}).map(([endpoint, q]) => ({ endpoint, ...q })))) : null;
      page.replaceChildren(stats, h("div", { class: "split" }, h("div", {}, live ? live.el : null, needs, dp ? dp.el : null, recent), h("div", {}, shortcuts(), usage)), ...(performance ? [performance] : []));
      if (dp) await dp.update();
    };
    await Promise.all([render(), live ? live.update() : null]);
    every(5000, render);
  }
  const shortcuts = () => h("div", { class: "card", testid: "shortcuts" }, h("h3", {}, t("shortcuts")), h("div", { class: "row" },
    can("project.create") ? h("a", { class: "btn primary", href: "#/projects/new" }, t("new_project")) : null, can("project.read") ? h("a", { class: "btn", href: "#/pipeline" }, t("pipeline")) : null,
    can("project.read") ? h("a", { class: "btn", href: "#/workspace" }, t("workspace")) : null, h("button", { class: "btn", onclick: goTo }, t("go_to"))));

  function taskTable(rows) {
    return table(["id", "title", "agent_id", "stage", "status", "error"], rows, (r) => { location.hash = `#/workflow/${r.id}`; }, "tasks-table");
  }

  // ---------------- projects ----------------
  PAGES.projects = (page, arg) => projectScope(page, async (pid, body, projects) => {
    const add = can("project.create") ? h("button", { class: "btn primary", testid: "project-new-button", onclick: newProject }, t("new_project")) : null;
    if (arg === "new" && add) { history.replaceState(null, "", "#/projects"); newProject(); }
    if (pid || Number(arg)) {
      if (add) body.append(h("div", { class: "row end" }, add));
      return projectDetail(body, pid || Number(arg));
    }
    body.append(h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, t("projects")), add),
      projects.length ? table(["name", "scenario", "automation_mode", "tasks", "open_tasks", "created_at"], projects, (p) => { location.hash = `#/projects/${p.id}`; }, "projects-table")
        : empty(t("first_project"))));
    return null;
  }, { wanted: Number(arg) || null, first: ALL });
  function newProject() {
    const choice = (name, values, testid) => h("select", { name, testid }, values.map((s) => h("option", { value: s }, label(s))));
    const about = h("textarea", { name: "description", testid: "project-description" });
    const f = h("form", { testid: "project-form" },
      h("label", {}, h("span", {}, t("name")), h("input", { name: "name", required: true, testid: "project-name" })),
      h("div", { class: "field" }, h("label", {}, h("span", {}, t("description")), about), voiceInput(about)),
      h("div", { class: "two" },
        h("label", {}, h("span", {}, t("scenario")), choice("scenario", ["new_application", "maintenance", "integration", "modernization"], "project-scenario")),
        h("label", {}, h("span", {}, t("program_language")), choice("language", ["java", "dotnet", "php", "python", "javascript", "typescript", "other"], "project-language")),
        h("label", {}, h("span", {}, t("mode")), choice("automation_mode", ["semi_automatic", "fully_automatic", "autopilot"], "project-mode")),
        h("label", {}, h("span", {}, t("department")), h("input", { name: "department", testid: "project-department" }))),
      h("label", {}, h("span", {}, t("source_path")), h("input", { name: "source_path", testid: "project-source-path", dir: "ltr" })),
      h("div", { class: "row end" }, h("button", { class: "btn primary", type: "submit", testid: "project-create-button" }, t("create"))));
    const box = dialog(t("new_project"), f, "project-dialog");
    f.addEventListener("submit", (e) => { e.preventDefault(); guarded(async () => {
      const fd = new FormData(f);
      const p = await api("POST", "/api/projects", { name: fd.get("name"), scenario: fd.get("scenario"), description: fd.get("description"),
        automation_mode: fd.get("automation_mode"), technology: { language: fd.get("language") }, source_path: fd.get("source_path") || null,
        department: fd.get("department") || null });
      useProject(p.id); box.close(); location.hash = `#/projects/${p.id}`;
    }); });
  }

  async function projectDetail(page, pid) {
    const [p, tasks, pipelines] = await Promise.all([api("GET", `/api/projects/${pid}`), api("GET", `/api/tasks?project_id=${pid}&view=list`), api("GET", `/api/pipelines?project_id=${pid}`)]);
    const live = window.AAI.liveBox(pid);
    const k = p.knowledge, go = (key) => h("a", { class: "btn", href: `#/${key}` }, t(key));
    const fact = (name, value) => h("div", {}, h("dt", {}, name), h("dd", { dir: "auto" }, value || "—"));
    page.append(h("div", { class: "card", testid: "project-summary" }, h("div", { class: "card-head" }, h("h3", { dir: "auto" }, p.name), pill(p.status)),
      p.description ? h("p", { dir: "auto" }, p.description) : null,
      h("dl", { class: "facts-grid" }, fact(t("scenario"), label(p.scenario)), fact(t("mode"), label(p.automation_mode)), fact(t("technology_word"), show(p.technology)),
        fact(t("source_code"), `${num(k.files)} ${t("files_word")} · ${num(k.lines)} ${t("lines_word")} · ${num(k.symbols)} ${t("symbols_word")}`), fact(t("folder"), h("code", { dir: "ltr" }, p.workspace))),
      h("div", { class: "row" }, go("pipeline"), go("workspace"), go("requirements"), go("testing"), go("defects"),
        can("knowledge.index") ? h("button", { class: "btn", testid: "project-index-button", onclick: () => guarded(async () => {
          const s = await api("POST", `/api/projects/${pid}/index`); toast(show(s)); route(); }) }, t("index_code")) : null), window.AAI.approvalMode(p, route)), live.el);
    await live.update();
    if (pipelines.length) page.append(h("div", { class: "card" }, h("h3", {}, t("pipeline")),
      table(["id", "title", "status", "cycle", "created_at"], pipelines, (x) => { location.hash = `#/pipeline/${x.id}`; }, "project-pipelines")));
    page.append(h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, t("tasks_word")), can("task.create") ? h("button", { class: "btn primary", testid: "task-new-button", onclick: () => guarded(async () => {
      dialog(t("new_task"), await taskForm(pid), "task-dialog"); }) }, t("new_task")) : null), taskTable(tasks)));

    const results = h("div", { testid: "knowledge-results" });
    const q = h("input", { type: "search", placeholder: t("search_code_hint"), testid: "knowledge-search-input", "aria-label": t("search_code_hint") });
    const find = () => guarded(async () => results.replaceChildren(table(["path", "snippet"], await api("GET", `/api/projects/${pid}/search?q=${encodeURIComponent(q.value)}`))));
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") find(); });
    page.append(h("div", { class: "card" }, h("h3", {}, t("search_code")),
      h("div", { class: "row" }, q, h("button", { class: "btn", testid: "knowledge-search-button", onclick: find }, t("search")),
        h("button", { class: "btn", testid: "impact-button", onclick: () => guarded(async () => {
          results.replaceChildren(readable(await api("GET", `/api/projects/${pid}/impact?symbol=${encodeURIComponent(q.value)}`))); }) }, t("impact"))), results));
  }

  async function taskForm(pid) {
    const { agents } = await api("GET", "/api/agents");
    const f = h("form", { testid: "task-form" },
      h("div", { class: "two" },
        h("label", {}, h("span", {}, t("title")), h("input", { name: "title", required: true, testid: "task-title" })),
        h("label", {}, h("span", {}, t("agent")), h("select", { name: "agent_id", testid: "task-agent" },
          agents.map((a) => h("option", { value: a.id, disabled: !a.available }, a.available ? agentName(a) : `${agentName(a)} (${t("needs_word")}: ${a.missing_adapters.map(label).join(", ")})`))))),
      (() => { const ta = h("textarea", { name: "instructions", testid: "task-instructions" }); return h("div", { class: "field" }, h("label", {}, h("span", {}, t("instructions")), ta), voiceInput(ta)); })(),
      h("label", {}, h("span", {}, t("verify")), h("textarea", { name: "verify", testid: "task-verify" })),
      h("button", { class: "btn primary", type: "submit", testid: "task-create-button" }, t("create")));
    f.addEventListener("submit", (e) => { e.preventDefault(); guarded(async () => {
      const fd = new FormData(f);
      const verify = String(fd.get("verify") || "").split("\n").map((l) => l.trim()).filter(Boolean).map((l) => l.split(/\s+/));
      const task = await api("POST", "/api/tasks", { project_id: pid, title: fd.get("title"), agent_id: fd.get("agent_id"),
        instructions: fd.get("instructions"), verify_commands: verify });
      const box = f.closest("dialog"); if (box) box.close();
      location.hash = `#/workflow/${task.id}`;
    }); });
    return f;
  }

  // ---------------- live agent workflow ----------------
  const LANES = ["queued", "waiting_approval", "running", "paused", "succeeded", "failed", "blocked", "cancelled", "rejected"];
  // Opening a card draws the page again; the board keeps the place the user scrolled to.
  const boardScroll = { left: 0, lanes: {} };
  PAGES.workflow = async (page, arg) => projectScope(page, (pid, body, projects) => workflow(body, arg, pid, projects),
    { wanted: arg && chosenProject() !== ALL ? (await api("GET", `/api/tasks/${Number(arg)}`)).project_id : null, first: ALL });
  async function workflow(page, arg, pid, projects) {
    const names = new Map(projects.map((p) => [p.id, p.name])), live = window.AAI.liveBox(pid, { quiet: true });
    let selected = arg ? Number(arg) : null;
    let lastEvent = 0, lastLaneSignature = "", lastTaskSignature = "", progress = null, lanesDrawn = false;
    const lanesEl = h("div", { class: "lanes", testid: "workflow-lanes" });
    const laneParts = Object.fromEntries(LANES.map((lane) => [lane, {
      head: h("h3", { id: `lane-head-${lane}` }, label(lane)),
      list: h("div", { class: "lane-list", testid: `lane-list-${lane}`, tabindex: "0", role: "group", "aria-labelledby": `lane-head-${lane}`,
        onscroll: (e) => { if (e.target.isConnected) boardScroll.lanes[lane] = e.target.scrollTop; } }) }]));
    lanesEl.append(...LANES.map((lane) => h("div", { class: "lane", testid: `lane-${lane}` }, laneParts[lane].head, laneParts[lane].list)));
    lanesEl.addEventListener("scroll", () => { if (lanesEl.isConnected) boardScroll.left = lanesEl.scrollLeft; });
    const detail = h("div", { class: "card", testid: "task-detail" }, empty(t("pick_task")));
    const timeline = h("ul", { class: "timeline", testid: "task-timeline" });
    page.append(live.el, h("div", { class: "card board" }, lanesEl), detail);

    const renderLanes = async () => {
      const tasks = await api("GET", `/api/tasks?view=list${pid ? `&project_id=${pid}` : ""}`);
      const sig = JSON.stringify(tasks.map(x=>[x.id,x.status,x.title,x.error]));
      if(sig===lastLaneSignature)return;
      lastLaneSignature=sig;
      const first = !lanesDrawn;
      lanesDrawn = true;
      for (const lane of LANES) {
        const items = tasks.filter((x) => x.status === lane || (lane === "running" && /requested$/.test(x.status)));
        // Only the cards are replaced, so a refresh leaves each column where the user scrolled it.
        laneParts[lane].head.textContent = `${label(lane)} (${num(items.length)})`;
        lanesEl.children[LANES.indexOf(lane)].classList.toggle("lane-empty", !items.length);
        laneParts[lane].list.replaceChildren(...items.map((x) => h("a", { class: `task-card s-line-${lane}${x.id === selected ? " selected" : ""}`, testid: `task-card-${x.id}`,
          href: `#/workflow/${x.id}`, "aria-current": x.id === selected ? "true" : null },
          h("div", { class: "t", dir: "auto" }, `#${x.id} ${x.title}`), h("div", { class: "muted small" }, `${label(x.agent_id)} · ${label(x.stage)}`),
          pid || !names.get(x.project_id) ? null : h("div", { class: "muted small", dir: "auto" }, names.get(x.project_id)), x.error ? h("div", { class: "error" }, x.error.slice(0, 120)) : null)));
      }
      if (first) {
        for (const lane of LANES) laneParts[lane].list.scrollTop = boardScroll.lanes[lane] || 0;
        lanesEl.scrollLeft = boardScroll.left;
        showSelected();
      }
    };
    // Bring the open task's card into view inside the board, without moving the page itself.
    const showSelected = () => {
      const card = lanesEl.querySelector(".task-card.selected");
      if (!card) return;
      const list = card.parentElement, c = card.getBoundingClientRect(), v = list.getBoundingClientRect(), b = lanesEl.getBoundingClientRect();
      if (c.top < v.top || c.bottom > v.bottom) list.scrollTop += c.top - v.top - 4;
      if (v.left < b.left) lanesEl.scrollLeft += v.left - b.left - 8;
      else if (v.right > b.right) lanesEl.scrollLeft += v.right - b.right + 8;
    };
    const renderDetail = async () => {
      if (!selected) return;
      const task = await api("GET", `/api/tasks/${selected}`);
      if (task.agent_id === "autonomous_coding" && !progress)
        progress = window.AAI.developmentProgress.panel("/api/tasks/"+selected+"/development-progress");
      const taskSig=JSON.stringify([task.status,task.attempts,task.model_used,task.checkpoint,task.result,task.error,task.instructions]);
      if(taskSig!==lastTaskSignature){
      lastTaskSignature=taskSig;
      const instructionsOpen=!!detail.querySelector("[data-testid=task-instructions][open]");
      const actions = [];
      const ctl = (a) => h("button", { class: "btn small", testid: `task-${a}-button`, onclick: () => guarded(async () => {
        if (a === "cancel" && !await confirmed(t("cancel_task_question").replace("{n}", selected), t("cancel_task"))) return;
        await api("POST", `/api/tasks/${selected}/control`, { action: a }); await renderDetail(); }) }, t(a));
      if (can("task.control")) {
        if (["queued", "running"].includes(task.status)) actions.push(ctl("pause"));
        if (task.status === "paused") actions.push(ctl("resume"));
        if (["queued", "running", "waiting_approval", "paused", "failed"].includes(task.status)) actions.push(ctl("cancel"));
        if (["failed", "cancelled", "blocked"].includes(task.status)) actions.push(ctl("retry"));
      }
      const verification = task.result && task.result.verification ? task.result.verification.map((v) =>
        h("div", {}, h("strong", {}, `$ ${v.argv.join(" ")} → exit ${v.exit_code}`), h("pre", {}, v.output))) : [];
      detail.replaceChildren(...[
        h("div", { class: "card-head" }, h("h3", { dir: "auto" }, `#${task.id} ${task.title}`), pill(task.status), h("span", { class: "spacer" }), ...actions),
        h("p", { class: "muted" }, [label(task.agent_id), label(task.stage), `${t("attempts")} ${task.attempts}/${task.max_attempts}`, `${label("model")}: ${task.model_used || "—"}`,
          task.checkpoint ? `${t("saved_step")} ${task.checkpoint.step}` : null].filter(Boolean).join(" · ")),
        progress ? progress.el : null,
        task.instructions ? h("details", {testid:"task-instructions",open:instructionsOpen}, h("summary", {}, t("instructions")), h("pre", {}, task.instructions)) : null,
        task.result ? h("p", {}, h("strong", {}, `${label("summary")}: `), task.result.summary || "", " ", task.result.verified === false ? h("span", { class: "pill danger" }, t("not_verified")) : null) : null,
        task.error ? h("p", { class: "error" }, task.error) : null,
        ...verification,
        h("h3", {}, `${t("events")} · ${t("newest_first")}`), timeline].filter(Boolean));
      }
      if(progress)await progress.update();
      const events = await api("GET", `/api/tasks/${selected}/events?after=${lastEvent}`);
      for (const ev of events) {
        lastEvent = ev.id;
        timeline.prepend(eventItem(ev));
      }
    };
    await Promise.all([live.update(), renderLanes(), renderDetail()]);
    every(4000, renderLanes);
    every(3000, renderDetail);
  }

  function eventItem(ev) {
    const d = ev.data || {};
    const parts = [h("span", { class: "kind" }, label(ev.kind)), " ", h("time", { class: "muted small", title: fmt(ev.ts) }, ago(ev.ts))];
    if (ev.kind === "action") parts.push(" ", h("code", {}, d.tool), readable(d.args || {}));
    else if (ev.kind === "observation") {
      parts.push(" ", pill(d.ok ? "succeeded" : "failed"), d.output ? h("pre", {}, d.output) : null);
      if (d.data && d.data.diff) parts.push(diffView(d.data.diff));
    } else if (ev.kind === "verification") {
      for (const r of d.results || []) parts.push(h("pre", {}, `$ ${r.argv.join(" ")} → exit ${r.exit_code}\n${r.output}`));
      if (!(d.results || []).length) parts.push(h("span", { class: "pill danger" }, t("no_checks")));
    } else if (Object.keys(d).length) parts.push(readable(d));
    return h("li", { testid: `event-${ev.id}` }, ...parts);
  }
  function diffView(diff) {
    return h("pre", {}, diff.split("\n").map((l) => h("div", { class: l.startsWith("+") ? "diff-add" : l.startsWith("-") ? "diff-del" : "" }, l)));
  }

  // ---------------- approvals ----------------
  PAGES.approvals = async (page, arg) => {
    if (arg) return projectScope(page, (pid, body) => approvalDetail(body, Number(arg)), { wanted: (await api("GET", `/api/approvals/${Number(arg)}`)).project_id });
    return projectScope(page, approvals, { first: ALL });
  };
  async function approvals(pid, page, projects) {
    const names = new Map(projects.map((p) => [p.id, p.name]));
    const rows = (await api("GET", `/api/approvals${pid ? `?project_id=${pid}` : ""}`)).map((a) => ({ ...a, project: names.get(a.project_id), status: a.automatic && a.status === "approved" ? "approved_automatically" : a.status }));
    const cols = ["id", "title", ...(pid ? [] : ["project"]), "stage", "status", "requested_by", "requested_at"], open = (a) => { location.hash = `#/approvals/${a.id}`; };
    const wait = rows.filter((a) => a.status === "pending"), done = rows.filter((a) => a.status !== "pending");
    page.append(await window.AAI.account.standIns(), h("div", { class: "card" }, h("h3", {}, `${t("waiting_decision")} (${num(wait.length)})`),
      wait.length ? table(cols, wait, open, "approvals-table") : h("p", { class: "all-good" }, icon("check"), t("nothing_waits"))),
      done.length ? h("div", { class: "card" }, h("h3", {}, t("decided")), table(cols, done, open, "approvals-decided")) : "");
  }
  // User story -> acceptance criteria -> test cases (pipeline page and approvals)
  function criteriaTree(tr) {
    const tfs = (x) => (x.tfs_id ? h("span", { class: "muted" }, ` TFS ${x.tfs_id}`) : null);
    const tests = (list) => h("ul", { class: "ac-tests" }, list.map((c) => h("li", { testid: `tree-test-${c.id}` }, h("b", {}, c.id), " ", c.title,
      h("span", { class: "muted" }, ` (${[c.type, c.scenario].filter(Boolean).join(", ")})`), tfs(c))));
    const gaps = tr.criteria_without_tests.length;
    return h("div", { class: "ac-tree", testid: "criteria-tree", dir: "auto" },
      h("p", { class: "muted" }, `${tr.counts.stories} ${t("ac_stories")} · ${tr.counts.criteria} ${t("ac_criteria")} · ${tr.counts.test_cases} ${t("ac_tests")}`),
      gaps ? h("p", { class: "ac-gap", testid: "criteria-gaps" }, `${t("ac_without_tests")}: ${tr.criteria_without_tests.join(", ")}`) : null,
      tr.stories.map((s) => h("details", { class: "ac-story", testid: `tree-story-${s.id}`, open: tr.stories.length <= 3 },
        h("summary", {}, h("b", {}, s.id), " ", s.title, tfs(s), h("span", { class: "muted" }, ` · ${s.criteria.length} ${t("ac_criteria")}`)),
        h("p", { dir: "auto" }, t("ac_story_line").replace("{a}", () => s.as_a || "?").replace("{b}", () => s.i_want || "?").replace("{c}", () => s.so_that || "?")),
        s.criteria.map((c) => h("div", { class: "ac-item", testid: `tree-criterion-${s.id}-${c.id.replace(" ", "-")}`, dir: "auto" },
          h("h5", {}, `${c.id} ${c.title}`, tfs(c)), c.description ? h("p", {}, c.description) : null,
          c.tests.length ? tests(c.tests) : tr.counts.test_cases ? h("p", { class: "ac-gap" }, t("ac_no_test")) : null)),
        s.unlinked_tests.length ? h("div", { class: "ac-item" }, h("h5", {}, t("ac_unlinked")), tests(s.unlinked_tests)) : null)));
  }
  async function approvalDetail(page, aid) {
    const a = await api("GET", `/api/approvals/${aid}`);
    const comment = h("textarea", { testid: "approval-comment" });
    const decide = (d) => guarded(async () => {
      if (d === "reject" && !comment.value.trim()) { comment.focus(); throw new Error(t("reject_reason")); }
      const r = await api("POST", `/api/approvals/${aid}/decide`, { decision: d, artifact_sha: a.artifact_hash, comment: comment.value });
      toast(`${label("decision")}: ${label(r.status)}`); route();
    });
    page.append(h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", { dir: "auto" }, a.title), pill(a.status)),
      h("p", { class: "muted" }, `${label("stage")}: ${label(a.stage)} · ${label("requested_by")}: ${a.requested_by} · ${fmt(a.requested_at)}`),
      h("p", { class: "muted small" }, `${t("document")}: `, h("code", {}, a.artifact_ref), ` · ${label("sha")} `, h("code", { title: a.artifact_hash }, `${a.artifact_hash.slice(0, 16)}…`)),
      a.current_sha && a.current_sha !== a.artifact_hash ? h("div", { class: "notice", role: "alert" }, t("changed_since")) : null,
      a.artifact ? readable(a.artifact) : null,
      a.criteria_tree && a.criteria_tree.stories.length ? h("div", {}, h("h4", {}, t("ac_title")), criteriaTree(a.criteria_tree)) : null,
      (a.documents || []).map((d) => h("div", { testid: "approval-document" }, h("h4", {}, d.path), h("pre", {}, d.content),
        d.truncated ? h("p", { class: "muted" }, "…") : null)),
      a.automatic ? h("p", { class: "notice", testid: "approval-automatic" }, t("approved_automatically_by").replace("{by}", () => a.automatic.by), ` · ${fmt(a.automatic.at)}`) : null,
      a.decisions.length ? table(["username", ...(a.decisions.some((x) => x.on_behalf_of) ? ["on_behalf_of"] : []), "role", "decision", "comment", "ts"], a.decisions) : null,
      a.status === "pending" && can("approval.decide") ? h("div", {},
        a.conflict ? h("p", { class: "notice", role: "note", testid: "approval-conflict" }, S.lang === "ar" ? t("approval_conflict") : a.conflict) : null,
        h("label", {}, h("span", {}, t("comment")), comment),
        h("div", { class: "row" }, h("button", { class: "btn primary", testid: "approve-button", disabled: Boolean(a.conflict), onclick: () => decide("approve") }, t("approve")),
          h("button", { class: "btn danger", testid: "reject-button", onclick: () => decide("reject") }, t("reject")))) : null,
      a.status === "pending" && can("task.create") ? h("button", { class: "btn small", testid: "approval-remind", onclick: () => guarded(async () => {
        const r = await api("POST", `/api/approvals/${aid}/remind`); toast(`${t("remind")}: ${label(r.status)} ${r.recipients.join(", ")}`); }) }, t("remind")) : null));
  }

  // ---------------- business rules / data matrix / workspace ----------------
  /* One project list for every page that shows project data. What the person chooses in it is remembered, and every
     other page opens on it: one project, or all of them. */
  const ALL = "all", openSections = new Map();
  const chosenProject = () => String(S.project || localGet("aai.project", ""));
  function useProject(id) { S.project = id; localSet("aai.project", id); }
  const byActivity = (projects) => [...projects].sort((a, b) => (b.open_tasks || 0) - (a.open_tasks || 0) || b.id - a.id);
  /* draw(pid, body, projects) shows one project; draw(null, body, projects) shows all of them.
     wanted: the project of the item in the address. first: what a person sees who never chose ("all" or "busiest"). */
  async function projectScope(page, draw, { wanted, first } = {}) {
    const projects = can("project.read") ? await api("GET", "/api/projects") : [];
    const holder = h("div");
    const open = async (value) => {
      const body = h("div");  // a slow answer for the project chosen before cannot write into this one
      holder.replaceChildren(body);
      if (!projects.length || value === ALL) return draw(null, body, projects);
      return draw(Number(value), body, projects);
    };
    if (!projects.length) { page.append(holder); await open(ALL); return; }
    const known = (id) => projects.some((p) => String(p.id) === String(id));
    const last = chosenProject();
    const start = known(wanted) ? String(wanted) : last === ALL || known(last) ? last : first === ALL ? ALL : String(byActivity(projects)[0].id);
    if (known(wanted) && last !== ALL) useProject(Number(wanted));
    const sel = h("select", { testid: "project-picker" }, h("option", { value: ALL }, t("all_projects")), projects.map((p) => h("option", { value: p.id }, p.name)));
    sel.value = start;
    sel.addEventListener("change", () => {
      useProject(sel.value === ALL ? ALL : Number(sel.value));
      // An address that names an item of the other project no longer fits.
      const [key, arg] = location.hash.replace(/^#\//, "").split("/");
      if (arg) { location.hash = `#/${key}`; return; }
      S.timers.forEach(clearInterval); S.timers = [];
      guarded(() => open(sel.value));
      if (!holder.firstChild.hasChildNodes()) { const wait = skeleton(), body = holder.firstChild; body.append(wait); new MutationObserver((c, o) => { if (body.childNodes.length > 1 || body.firstChild !== wait) { wait.remove(); o.disconnect(); } }).observe(body, { childList: true }); }
    });
    page.append(h("div", { class: "picker" }, h("label", { class: "inline" }, h("span", {}, t("project")), sel)), holder);
    await open(start);
  }
  /* A page that is about one project. With "All projects" it shows one part for each project, drawn when it is opened;
     all(body, projects) replaces that for pages where it makes no sense. */
  function projectPicker(page, onPick, wanted, { all } = {}) {
    return projectScope(page, async (pid, body, projects) => {
      if (!projects.length) {
        body.append(h("div", { class: "card" }, empty(t("first_project"), can("project.create") ? h("button", { class: "btn primary", onclick: newProject }, t("new_project")) : null)));
        return null;
      }
      if (pid) return onPick(pid, body);
      return all ? all(body, projects) : projectSections(body, projects, onPick);
    }, { wanted });
  }
  async function projectSections(body, projects, onPick) {
    const key = location.hash.split("/")[1] || "", sorted = byActivity(projects);
    const open = openSections.get(key) || new Set(sorted.slice(0, 3).map((p) => p.id));
    openSections.set(key, open);
    const drawing = [];
    body.append(...sorted.map((p) => {
      const inner = h("div", { class: "section-body" });
      let drawn = false;
      const show = async () => {
        if (drawn) return;
        drawn = true;
        inner.replaceChildren(skeleton());
        try { const part = h("div"); await onPick(p.id, part); inner.replaceChildren(part); } catch (e) { drawn = false; inner.replaceChildren(h("p", { class: "error", role: "alert" }, e.message)); }
      };
      const box = h("details", { class: "project-section", open: open.has(p.id), testid: `project-section-${p.id}`, ontoggle: () => { if (box.open) { open.add(p.id); show(); } else open.delete(p.id); } },
        h("summary", {}, h("span", { dir: "auto" }, p.name), p.open_tasks ? h("span", { class: "muted small" }, ` · ${num(p.open_tasks)} ${t("open_tasks_word")}`) : null), inner);
      if (open.has(p.id)) drawing.push(show());
      return box;
    }));
    await Promise.all(drawing);
  }
  PAGES.matrix = (page) => projectPicker(page, async (pid, body) => {
    const m = await api("GET", `/api/projects/${pid}/matrix`);
    body.replaceChildren(h("div", { class: "card" }, h("h3", {}, t("cascade_order")), readable(m.order),
      table(["screen", "field", "parent_fields", "body", "status"], m.rows, null, "matrix-table")));
  });

  PAGES.scheduler = (page) => projectPicker(page, async (pid, body) => {
    const rows = await api("GET", `/api/schedules?project_id=${pid}`);
    const parts = [];
    if (can("task.create")) {
      const { agents } = await api("GET", "/api/agents");
      const f = h("form", { testid: "schedule-form" },
        h("div", { class: "two" },
          h("label", {}, h("span", {}, t("name")), h("input", { name: "name", required: true, testid: "schedule-name" })),
          h("label", {}, h("span", {}, t("interval_minutes")), h("input", { name: "interval", type: "number", min: "5", value: "1440", required: true, testid: "schedule-interval" })),
          h("label", {}, h("span", {}, t("title")), h("input", { name: "title", required: true, testid: "schedule-title" })),
          h("label", {}, h("span", {}, t("agent")), h("select", { name: "agent_id", testid: "schedule-agent" },
            agents.map((a) => h("option", { value: a.id, disabled: !a.available }, agentName(a)))))),
        h("label", {}, h("span", {}, t("instructions")), h("textarea", { name: "instructions", testid: "schedule-instructions" })),
        h("label", {}, h("span", {}, t("verify")), h("textarea", { name: "verify", testid: "schedule-verify" })),
        h("button", { class: "btn primary", type: "submit", testid: "schedule-create-button" }, t("create")));
      f.addEventListener("submit", (e) => { e.preventDefault(); guarded(async () => {
        const fd = new FormData(f);
        const verify = String(fd.get("verify") || "").split("\n").map((l) => l.trim()).filter(Boolean).map((l) => l.split(/\s+/));
        await api("POST", "/api/schedules", { project_id: pid, name: fd.get("name"), interval_minutes: Number(fd.get("interval")),
          template: { title: fd.get("title"), agent_id: fd.get("agent_id"), instructions: fd.get("instructions"), verify_commands: verify } });
        route();
      }); });
      parts.push(h("details", { class: "card", testid: "schedule-new", open: !rows.length }, h("summary", {}, t("new_schedule")), f));
    }
    const list = rows.length ? h("div", { class: "table-wrap" }, h("table", { testid: "schedules-table" },
      h("thead", {}, h("tr", {}, ["id", "name", "interval_minutes", "agent", "next_run_at", "last_run_at", "last_task", ""].map((c) => h("th", {}, label(c))))),
      h("tbody", {}, rows.map((r) => h("tr", {}, h("td", {}, r.id), h("td", {}, r.name), h("td", {}, r.interval_minutes),
        h("td", {}, r.task_template.agent_id), h("td", {}, fmt(r.next_run_at)), h("td", {}, fmt(r.last_run_at)),
        h("td", {}, r.last_task_id ? h("a", { href: `#/workflow/${r.last_task_id}` }, `#${r.last_task_id} `, pill(r.last_task_status || "")) : ""),
        h("td", {}, can("task.control") ? h("button", { class: "btn small", testid: `schedule-toggle-${r.id}`, onclick: () => guarded(async () => {
          await api("POST", `/api/schedules/${r.id}/enabled`, { enabled: !r.enabled }); route(); }) }, r.enabled ? t("disable") : t("enable")) : (r.enabled ? t("enable") : t("disable")))))))) :
      h("p", { class: "empty" }, t("no_data"));
    parts.push(h("div", { class: "card" }, h("h3", {}, t("scheduler")), list));
    body.replaceChildren(...parts);
  });


  // ---------------- offline voice (dictation + conversation) ----------------
  // The Universal Voice components live in voice.js (loaded right after this file); every prompt box uses them.
  function voiceInput(target, opts) { return window.AAI.voiceInput(target, opts); }

  // ---------------- voice input status / test ----------------
  PAGES.voice = async (page) => {
    const st = await api("GET", "/api/voice/status");
    const box = h("textarea", { rows: 4, testid: "voice-test-text" });
    page.append(h("div", { class: "card", testid: "voice-page" }, h("h3", {}, t("voice")),
      h("p", {}, pill(st.available ? "succeeded" : "failed"), " ", st.reason),
      h("p", { class: "muted" }, `${t("voice_models_dir")}: `, h("code", {}, st.models_dir)),
      h("p", { class: "muted" }, `${t("voice_models")}: ${(st.models || []).join(", ") || "-"}`),
      h("p", { class: "muted" }, t("voice_setup"))),
      h("div", { class: "card" }, h("h3", {}, t("voice_try")), voiceInput(box), box));
  };

  // ---------------- production support assistant ----------------
  PAGES.support = (page) => projectPicker(page, async (pid, body) => {
    const data = await api("GET", `/api/projects/${pid}/support`);
    const parts = [];
    let conv = null;
    const log = h("div", { class: "chat-log", testid: "support-log" });
    const q = h("textarea", { rows: 2, placeholder: t("support_question"), testid: "support-question" });
    const ask = () => guarded(async () => {
      const question = q.value.trim(); if (!question) return;
      log.append(h("div", { class: "chat-msg user" }, question)); q.value = "";
      const r = await api("POST", `/api/projects/${pid}/support/ask`, { question, conversation_id: conv });
      conv = r.conversation_id;
      log.append(h("div", { class: `chat-msg bot${r.answered ? "" : " unanswered"}`, testid: "support-answer" }, r.answer,
        r.sources.length ? h("div", { class: "muted small" }, r.sources.map((x) => `[${x.n}] ${x.source} - ${x.heading}`).join(" · ")) : null));
      log.scrollTop = log.scrollHeight;
    });
    parts.push(h("div", { class: "card", testid: "support-chat" }, h("h3", {}, t("support_chat")), h("p", { class: "muted" }, t("support_intro")),
      log, voiceInput(q, { bind_type: "assistant" }), q, h("div", { class: "row" }, h("button", { class: "btn primary", testid: "support-ask", onclick: ask }, t("support_ask")),
        h("button", { class: "btn", testid: "support-ticket", onclick: () => guarded(async () => {
          const summary = q.value.trim() || (log.lastChild ? log.lastChild.textContent : "");
          if (!summary) throw new Error(t("support_question"));
          const r = await api("POST", `/api/projects/${pid}/support/tickets`, { summary, conversation_id: conv });
          toast(`${t("ticket")} #${r.id}`); route(); }) }, t("support_raise_ticket")))));
    const manage = can("support.manage");
    parts.push(h("div", { class: "card", testid: "support-tickets" }, h("h3", {}, t("tickets")),
      data.tickets.length ? h("div", { class: "table-wrap" }, h("table", {},
        h("thead", {}, h("tr", {}, ["id", "summary", "contact", "status", "created_by", "created_at", ""].map((c) => h("th", {}, label(c))))),
        h("tbody", {}, data.tickets.map((tk) => h("tr", {}, h("td", {}, tk.id), h("td", {}, tk.summary), h("td", {}, tk.contact || ""),
          h("td", {}, pill(tk.status), tk.change_request_id ? ` CR-${tk.change_request_id}` : ""), h("td", {}, tk.created_by), h("td", {}, fmt(tk.created_at)),
          h("td", {}, manage && tk.status === "open" ? h("div", { class: "row" },
            h("button", { class: "btn small", testid: `ticket-cr-${tk.id}`, onclick: () => guarded(async () => {
              const r = await api("POST", `/api/support/tickets/${tk.id}/change-request`); toast(`CR-${r.change_request_id}`); route(); }) }, t("support_to_cr")),
            h("button", { class: "btn small", onclick: () => guarded(async () => {
              await api("POST", `/api/support/tickets/${tk.id}/close`, { note: "" }); route(); }) }, t("close"))) : "")))))) :
        h("p", { class: "empty" }, t("no_data"))));
    if (manage) {
      const name = h("input", { placeholder: t("name"), testid: "channel-name", value: "Help widget" });
      const origins = h("textarea", { rows: 2, placeholder: "https://transport.company.local", testid: "channel-origins" });
      const out = h("div", { testid: "channel-snippet" });
      parts.push(h("div", { class: "card", testid: "support-channels" }, h("h3", {}, t("support_widget")),
        h("p", { class: "muted" }, t("support_widget_intro")),
        table(["id", "name", "allowed_origins", "enabled", "created_by"], data.channels.map((c) => ({ ...c, allowed_origins: c.allowed_origins.join(", ") })), null, "channels-table"),
        name, origins, h("div", { class: "row" }, h("button", { class: "btn", testid: "channel-create", onclick: () => guarded(async () => {
          const r = await api("POST", `/api/projects/${pid}/support/channels`, { name: name.value, allowed_origins: origins.value.split(/[\s,]+/).filter(Boolean) });
          const snippet = `<script src="${location.origin}/static/support-widget.js" data-aai-channel="${r.token}" data-title="Help" defer></script>`;
          out.replaceChildren(h("div", { class: "notice" }, t("support_token_once")), h("pre", { testid: "channel-snippet-code" }, snippet));
        }) }, t("support_create_channel"))), out));
    }
    if (data.conversations.length) parts.push(h("div", { class: "card" }, h("h3", {}, t("support_conversations")),
      table(["id", "visitor", "questions", "unanswered", "updated_at"], data.conversations, null, "conversations-table")));
    body.replaceChildren(...parts);
  });

  // Requirements written outside AAI: check the ZIP, show what changes, then load it (requirements_package.py)
  function requirementsPackage(pid) {
    const file = h("input", { type: "file", accept: ".zip", testid: "rp-file" }), out = h("div", { testid: "rp-result", dir: "auto" });
    const list = (items) => h("ul", {}, items.slice(0, 15).map((x) => h("li", {}, x)), items.length > 15 ? h("li", { class: "muted" }, t("rp_more").replace("{n}", items.length - 15)) : null);
    const send = (load, others) => { const f = file.files[0]; return api("POST", `/api/requirements-package?project_id=${pid}&load=${load}&remove_others=${others}&name=${encodeURIComponent(f.name)}`, new Blob([f], { type: "application/zip" })); };
    const check = async (others) => {
      if (!file.files[0]) { file.focus(); return; }
      const r = await send(false, others), c = r.counts;
      const only = h("input", { type: "checkbox", testid: "rp-remove-others", checked: others, onchange: () => guarded(() => check(only.checked)) });
      out.replaceChildren(...[
        h("p", { class: r.ok ? "all-good" : "error", role: r.ok ? "status" : "alert" }, t(r.ok ? "rp_ok" : "rp_bad")),
        r.problems.length ? list(r.problems) : null,
        r.ok ? h("p", { testid: "rp-counts" }, `${num(c.stories)} ${t("ac_stories")} · ${num(c.criteria)} ${t("ac_criteria")} · ${num(c.test_cases)} ${t("ac_tests")} · ${num(c.business_rules)} ${t("rp_rules")} · ${num(c.documents)} ${t("rp_docs")}`) : null,
        r.ok && r.epics.length ? list(r.epics.map((e) => `${e.epic} (${num(e.stories)})`)) : null,
        r.warnings.length ? h("div", { class: "notice" }, list(r.warnings)) : null,
        r.others.length && c.stories ? h("div", {}, h("h4", {}, t("rp_others")), list(r.others.map((s) => `${s.id} ${s.title}`)), h("label", { class: "inline" }, only, h("span", {}, t("rp_remove_others")))) : null,
        r.removed.length ? h("div", { testid: "rp-removed" }, h("h4", {}, t("rp_removed")), list(r.removed)) : null,
        r.ok ? h("p", {}, r.pipeline ? t("rp_restart").replace("{n}", r.pipeline.id) : t("rp_none")) : null,
        r.ok ? h("button", { class: "btn primary", testid: "rp-load", onclick: () => guarded(async () => {
          if (!await confirmed(t("rp_question"), t("rp_load"))) return;
          await send(true, others); toast(t("rp_done")); route(); }) }, t("rp_load")) : null].filter(Boolean));
    };
    file.addEventListener("change", () => out.replaceChildren());
    return h("details", { class: "card", testid: "requirements-package" }, h("summary", {}, t("rp_title")), h("p", { class: "muted" }, t("rp_intro")),
      h("label", {}, h("span", {}, t("rp_file")), file), h("button", { class: "btn", testid: "rp-check", onclick: () => guarded(() => check(false)) }, t("rp_check")), out);
  }
  // ---------------- delivery pipeline (request -> production) ----------------
  PAGES.pipeline = async (page, arg) => projectPicker(page, async (pid, body) => {
    const list = await api("GET", `/api/pipelines?project_id=${pid}`);
    const parts = [h("div", { class: "card" }, window.AAI.approvalMode(await api("GET", `/api/projects/${pid}`), route))];
    const active = list.find((p) => !["completed", "cancelled"].includes(p.status));
    if (!active && can("task.create")) {
      const req = h("textarea", { rows: 6, testid: "pipeline-request", placeholder: t("pipeline_request_hint") });
      parts.push(h("div", { class: "card", testid: "pipeline-start" }, h("h3", {}, t("start_pipeline")),
        h("p", { class: "muted" }, t("pipeline_intro")), voiceInput(req), req,
        h("div", { class: "row" }, h("button", { class: "btn primary", testid: "pipeline-start-button", onclick: () => guarded(async () => {
          await api("POST", "/api/pipelines", { project_id: pid, request: req.value }); route(); }) }, t("start_pipeline")))));
    }
    const chosen = list.find((p) => String(p.id) === String(arg)) || active || list[0];
    const live = window.AAI.liveBox(pid, { quiet: true });
    parts.push(live.el);
    if (chosen) parts.push(await pipelineView(chosen.id));
    if (can("task.create")) parts.push(requirementsPackage(pid));
    if (list.length > 1) parts.push(h("div", { class: "card" }, h("h3", {}, t("history")),
      table(["id", "title", "status", "cycle", "created_at"], list, (p) => { location.hash = `#/pipeline/${p.id}`; }, "pipelines-table")));
    body.replaceChildren(...parts);
    await live.update();
    if (chosen && !["completed", "cancelled"].includes(chosen.status)) {
      let last = "";
      every(5000, async () => {
        const old = body.querySelector("[data-testid=pipeline-view]");
        // Someone who is typing an answer or reading a part they opened must not lose it to a refresh.
        if (!old || (old.contains(document.activeElement) && document.activeElement.matches("input,select,textarea")) || [...old.querySelectorAll("textarea,input[type=text],input:not([type])")].some((x) => x.value)) return;
        const now = JSON.stringify(await api("GET", `/api/pipelines/${chosen.id}`));
        if (now === last) return;
        const first = !last; last = now;
        if (first) return;
        const open = new Set([...old.querySelectorAll("details[open]")].map((x) => x.dataset.testid || x.querySelector("summary").textContent));
        const fresh = await pipelineView(chosen.id);
        fresh.querySelectorAll("details").forEach((x) => { if (open.has(x.dataset.testid || x.querySelector("summary").textContent)) x.open = true; });
        old.replaceWith(fresh);
      });
    }
  }, arg ? (await api("GET", `/api/pipelines/${arg}`)).project_id : null);

  async function pipelineView(id) {
    const p = await api("GET", `/api/pipelines/${id}`);
    const firstOpen = p.stages.find((s) => !["succeeded", "skipped"].includes(s.status));
    const post = (path, payload) => guarded(async () => { await api("POST", `/api/pipelines/${id}/${path}`, payload); route(); });
    const stageItem = (s) => {
      const acts = [];
      if (s.type === "question" && s.status === "waiting") {
        const name = `q-${s.id}`;
        const notes = h("input", { placeholder: t("ui_notes"), testid: "answer-notes" });
        const customLabel = h("input", { placeholder: t("custom_label"), testid: "answer-custom-label" });
        const customVerify = h("textarea", { rows: 2, placeholder: t("custom_verify"), testid: "answer-custom-verify" });
        const detailBox = h("div", { class: "tech-details", testid: "answer-details" });
        const apiSpecs = h("textarea", { rows: 3, placeholder: t("api_specs_hint"), testid: "answer-api-specs" });
        const other = h("input", { placeholder: t("other_tech_hint"), testid: "answer-other" });
        const field = (f) => {
          const choices = f.choices.map((c, i) => h("label", {}, h("input", { type: f.multiple ? "checkbox" : "radio", name: `${name}-${f.key}`, value: c,
            checked: !f.multiple && i === 0, testid: `detail-${f.key}-${i}` }), c));
          return h("fieldset", { class: "opts", testid: `detail-${f.key}` }, h("legend", {}, f.label), choices);
        };
        const renderDetails = () => {
          const v = (document.querySelector(`input[name=${name}]:checked`) || {}).value || (s.options[0] || {}).id;
          const opt = s.options.find((o) => o.id === v);
          detailBox.replaceChildren(...((opt ? opt.details : []).concat(s.common_details || [])).map(field));
        };
        const pick = h("div", { class: "opts", testid: "answer-options" },
          s.options.map((o, i) => h("label", {}, h("input", { type: "radio", name, value: o.id, checked: i === 0, testid: `answer-${o.id}`, onchange: renderDetails }), o.label)),
          h("label", {}, h("input", { type: "radio", name, value: "custom", testid: "answer-custom", onchange: renderDetails }), t("custom_option")));
        setTimeout(renderDetails, 0);
        acts.push(pick, detailBox, h("label", {}, h("span", {}, t("api_specs")), apiSpecs), other, customLabel, customVerify, notes,
          h("div", { class: "row" }, h("button", { class: "btn primary", testid: "answer-button", onclick: () => {
            const v = (document.querySelector(`input[name=${name}]:checked`) || {}).value;
            const details = {};
            const opt = s.options.find((o) => o.id === v);
            for (const f of ((opt ? opt.details : []).concat(s.common_details || []))) {
              const sel = [...document.querySelectorAll(`input[name="${name}-${f.key}"]:checked`)].map((x) => x.value);
              if (sel.length) details[f.key] = f.multiple ? sel : sel[0];
            }
            if (apiSpecs.value.trim()) details.api_specs = apiSpecs.value;
            if (other.value.trim()) details.other = other.value;
            const payload = { stage: s.key, notes: notes.value, details };
            if (v === "custom") payload.custom = { label: customLabel.value || "Custom", verify: customVerify.value.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => l.split(/\s+/)) };
            else payload.option_id = v;
            post("answer", payload);
          } }, t("answer"))));
      }
      if (s.type === "design_review" && ["waiting", "failed"].includes(s.status)) {
        const fb = h("textarea", { rows: 3, placeholder: t("design_feedback_hint"), testid: "design-feedback" });
        const files = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp,image/gif", multiple: true, testid: "design-upload" });
        acts.push(s.approval_id && s.status === "waiting" ? h("div", { class: "row" },
          h("a", { class: "btn primary", href: `#/approvals/${s.approval_id}`, testid: "open-approval-approve_design" }, t("approve_design"))) : null,
          h("p", { class: "muted" }, t("design_change_intro")), voiceInput(fb), fb, h("label", {}, h("span", {}, t("upload_mockups")), files),
          h("div", { class: "row" }, h("button", { class: "btn", testid: "design-feedback-send", onclick: () => guarded(async () => {
            const up = [];
            for (const f of files.files) {
              const b64 = await new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(",")[1]); r.onerror = bad; r.readAsDataURL(f); });
              up.push({ name: f.name, data_base64: b64 });
            }
            await api("POST", `/api/pipelines/${id}/design-feedback`, { text: fb.value, files: up });
            toast(t("design_feedback_sent")); route();
          }) }, t("ask_redesign"))),
          (s.design_feedback || []).length ? h("ul", { class: "muted" }, s.design_feedback.map((d) => h("li", {}, `${d.by}: ${d.text}`, d.files.length ? ` (${d.files.join(", ")})` : ""))) : null);
      }
      if (s.type === "confirmation" && s.status === "waiting") {
        const note = h("textarea", { rows: 2, placeholder: t("confirm_note"), testid: `confirm-note-${s.key}` });
        acts.push(h("p", { class: "muted" }, `${t("who_signs")}: ${(s.confirm_roles || []).join(", ")}`), note,
          h("div", { class: "row" },
            h("button", { class: "btn primary", testid: `confirm-ok-${s.key}`, onclick: () => post("confirm", { stage: s.key, ok: true, note: note.value }) }, t("confirm")),
            h("button", { class: "btn", testid: `confirm-reject-${s.key}`, onclick: () => post("confirm", { stage: s.key, ok: false, note: note.value }) }, t("reject"))));
      }
      if (s.type === "approval" && s.approval_id && s.status === "waiting") acts.push(h("div", { class: "row" },
        h("a", { class: "btn", href: `#/approvals/${s.approval_id}`, testid: `open-approval-${s.key}` }, t("open_approval"))));
      if (s.key === "deploy_test" && ["blocked", "failed", "succeeded"].includes(s.status) && can("integrations.manage")) {
        // fix v19: also after a deployment, to put the latest screens on the test server (the next stages run again)
        const again = s.status === "succeeded";
        acts.push(h("p", { class: "muted" }, t(again ? "local_test_again_hint" : "local_test_target_hint")), h("div", { class: "row" },
          h("button", { class: "btn", testid: "local-test-target", onclick: () => post("local_test_target", {}) }, t(again ? "local_test_again" : "local_test_target"))));
      }
      if (["failed", "blocked"].includes(s.status) || (p.status === "cancelled" && s.status === "running")) {
        const note = h("input", { placeholder: t("retry_note"), testid: `retry-note-${s.key}` });
        acts.push(note, h("div", { class: "row" },
          h("button", { class: "btn primary", testid: `retry-${s.key}`, onclick: () => post("retry", { stage: s.key, note: note.value }) }, t("retry")),
          s.type === "tfs_sync" ? h("button", { class: "btn", testid: `skip-${s.key}`, onclick: () => post("skip", { stage: s.key, note: note.value }) }, t("skip")) : null));
      }
      if (s.type === "tfs_sync" && s.status === "skipped") acts.push(h("p", { class: "muted" }, t("run_skipped_hint")), h("div", { class: "row" },
        h("button", { class: "btn", testid: `run-skipped-${s.key}`, onclick: () => post("run_skipped", { stage: s.key }) }, t("run_skipped"))));
      const ev = s.evidence || {};
      const facts = [];
      if (s.task_id) facts.push(h("a", { href: `#/workflow/${s.task_id}` }, `${t("task")} #${s.task_id}`));
      if (ev.artifact) facts.push(h("code", {}, ev.artifact));
      if (ev.mapping) facts.push(`TFS: ${Object.keys(ev.mapping).length}`);
      if (ev.url) facts.push(h("a", { href: ev.url, target: "_blank", rel: "noopener" }, ev.url));
      if (ev.p95_ms !== undefined) facts.push(`p95 ${ev.p95_ms} ms · ${ev.throughput_rps} req/s · errors ${(ev.error_rate * 100).toFixed(1)}%`);
      if (ev.verdict) facts.push(`verdict ${ev.verdict}`);
      const done = ["succeeded", "skipped"].includes(s.status);
      const more = [s.message ? h("p", { class: "msg", dir: "auto" }, s.message) : null, acts.length ? h("div", { class: "act" }, ...acts) : null];
      const head = [h("span", { class: `n s-mark-${s.status}` }, done ? icon("check") : num(s.seq + 1)), h("strong", { dir: "auto" }, s.title), pill(s.status),
        facts.length ? h("span", { class: "muted small" }, ...facts.flatMap((x, i) => (i ? [" · ", x] : [x]))) : null];
      return h("li", { class: s === firstOpen ? "current" : done ? "done" : "", id: `stage-${id}-${s.key}`, testid: `stage-${s.key}`, "aria-current": s === firstOpen ? "step" : null }, h("div", { class: "head" }, ...head), ...more);
    };
    // The whole path on one line: how far it is, where it stopped, and one press to any stage.
    const finished = p.stages.filter((s) => ["succeeded", "skipped"].includes(s.status)).length;
    const jump = (s) => { const el = document.getElementById(`stage-${id}-${s.key}`); if (el) el.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); };
    const needsPerson = firstOpen && ["waiting", "failed", "blocked"].includes(firstOpen.status);
    const overview = h("div", { class: "card", testid: "pipeline-overview" },
      h("div", { class: "card-head" }, h("h3", {}, `${num(finished)} / ${num(p.stages.length)} ${t("stages_done")}`), h("span", { class: "spacer" }), h("b", { dir: "ltr" }, `${Math.round((finished / Math.max(1, p.stages.length)) * 100)}%`)),
      h("div", { class: "track", role: "group", "aria-label": t("all_stages") }, p.stages.map((s) => h("button", { class: `step s-step-${s.status}${s === firstOpen ? " now" : ""}`, type: "button", title: `${s.seq + 1}. ${s.title}: ${label(s.status)}`,
        "aria-label": `${s.seq + 1}. ${s.title}: ${label(s.status)}`, onclick: () => jump(s) }))),
      firstOpen ? h("div", { class: `next-step ${needsPerson ? "needs" : ""}`, testid: "next-step" }, h("div", {}, h("b", {}, needsPerson ? t("your_turn") : t("working_now")), h("div", { dir: "auto" }, `${firstOpen.seq + 1}. ${firstOpen.title}`),
        firstOpen.message ? h("div", { class: "muted small", dir: "auto" }, firstOpen.message.slice(0, 240)) : null), h("button", { class: `btn ${needsPerson ? "primary" : ""}`, onclick: () => jump(firstOpen) }, t("show_stage"))) : h("p", { class: "all-good" }, icon("check"), t("pipeline_finished")));
    const [acTree, screens, ver] = await Promise.all(["criteria", "screens", "verification"].map((x) => api("GET", `/api/pipelines/${id}/${x}`)));
    const preview = h("iframe", { class: "mock-frame", sandbox: "", title: t("screen_preview"), testid: "mockup-frame" });
    const showMock = (n) => { preview.src = `/api/pipelines/${id}/mockups/${encodeURIComponent(n)}`; };
    if (screens.mockups.length) showMock(screens.mockups[0]);
    const screensCard = (screens.mockups.length || screens.plan.length || screens.screenshots.length || screens.manual.help) ? h("div", { class: "card", testid: "pipeline-screens" },
      h("h3", {}, t("progress_and_screens")),
      screens.plan.length ? h("ul", { class: "dev-plan", testid: "dev-plan" }, screens.plan.map((it) => h("li", { class: `plan-${it.status}` },
        h("span", { class: "tick" }, it.status === "done" ? "\u2714" : it.status === "doing" ? "\u25B6" : "\u25CB"), " ", it.title))) : null,
      screens.mockups.length ? [h("div", { class: "row" }, screens.mockups.map((n) => h("button", { class: "btn small", testid: `mockup-${n}`, onclick: () => showMock(n) }, n))), preview] : null,
      screens.screenshots.length ? h("div", { class: "shots" }, screens.screenshots.map((n) => h("a", { href: `/api/pipelines/${id}/screenshots/${n}`, target: "_blank", rel: "noopener" },
        h("img", { src: `/api/pipelines/${id}/screenshots/${n}`, alt: n, class: "shot" })))) : null,
      screens.manual.help ? h("div", { testid: "manual-links" }, h("p", {}, h("a", { href: `/api/pipelines/${id}/help/index.html`, target: "_blank", rel: "noopener", testid: "manual-help" }, t("open_help")),
        " · ", h("a", { href: `/api/pipelines/${id}/help/f1-help.js`, testid: "manual-f1" }, "f1-help.js")),
        (screens.manual.languages || []).map((lg) => h("p", { lang: lg }, h("b", {}, lg === "ar" ? "العربية" : "English"), ": ",
          h("a", { href: `/api/pipelines/${id}/help/${lg}/index.html`, target: "_blank", rel: "noopener", testid: `manual-help-${lg}` }, t("manual_text")),
          screens.manual.pdf[lg] ? [" · ", h("a", { href: `/api/pipelines/${id}/help/${lg}/USER_MANUAL.pdf`, target: "_blank", rel: "noopener", testid: `manual-pdf-${lg}` }, "PDF")] : null,
          screens.manual.video[lg] ? [" · ", h("a", { href: `/api/pipelines/${id}/help/${lg}/${screens.manual.video[lg]}`, target: "_blank", rel: "noopener", testid: `manual-video-${lg}` }, t("manual_video"))]
            : [" · ", h("span", { class: "muted" }, t("manual_no_video"))]))) : null) : null;
    const verCard = ver.available ? h("div", { class: "card", testid: "pipeline-verification" },
      h("h3", {}, t("verification_title")),
      h("p", {}, pill(ver.verdict === "PASS" ? "succeeded" : "failed"), " ",
        h("b", { testid: "coverage" }, `${t("story_coverage")}: ${ver.coverage.implemented}/${ver.coverage.stories} (${ver.coverage.percent} %)`),
        h("span", { class: "muted" }, ` · ${t("partial")} ${ver.coverage.partial} · ${t("not_implemented")} ${ver.coverage.not_implemented}`
          + ` · ${t("false_claims")} ${ver.platform.false_claims} · ${t("recoveries")} ${ver.platform.recoveries} · ${ver.started || ""}`)),
      h("p", { class: "muted" }, t("verification_note")),
      ver.findings.length ? h("details", { open: ver.verdict !== "PASS" }, h("summary", {}, `${t("findings")} (${ver.findings.length})`),
        h("ul", { testid: "verification-findings" }, ver.findings.slice(0, 60).map((f) => h("li", {}, h("b", {}, `[${f.check}] `), f.message)))) : null,
      h("details", {}, h("summary", {}, t("traceability")),
        table(["story", "title", "done_items", "code", "tests", "result", "status"],
          ver.traceability.map((r) => ({ ...r, done_items: r.done_items.join(", "), code: r.code.join(", "), tests: r.tests.join(", ") })), null, "traceability-table")),
      ver.access.length ? h("details", {}, h("summary", {}, t("permissions_tested")),
        table(["id", "endpoint", "roles", "checks", "ok"], ver.access.map((a) => ({ id: a.id, endpoint: `${a.method} ${a.path}`, roles: a.roles.join(", "),
          checks: a.checks.map((c) => `${c.who} ${c.status}${c.ok ? "" : " \u2717"}`).join(", "), ok: a.ok ? "pass" : "FAIL" })), null, "access-table")) : null,
      ver.screenshots.length ? h("div", { class: "shots" }, ver.screenshots.map((x) => h("a", { href: `/api/pipelines/${id}/evidence-shots/${x.file}`, target: "_blank", rel: "noopener", title: x.page },
        h("img", { src: `/api/pipelines/${id}/evidence-shots/${x.file}`, alt: x.page, class: "shot" })))) : null) : null;
    const crTitle = h("input", { placeholder: t("title"), testid: "cr-title" });
    const crPrompt = h("textarea", { rows: 3, placeholder: t("cr_prompt"), testid: "cr-prompt" });
    return h("div", { testid: "pipeline-view" }, overview,
      h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", { dir: "auto" }, `#${p.id} ${p.title}`), pill(p.status), h("span", { class: "muted" }, `${t("cycle")} ${p.cycle}`), h("span", { class: "spacer" }),
        !["completed", "cancelled"].includes(p.status) ? h("button", { class: "btn small", testid: "pipeline-cancel", onclick: () => guarded(async () => { if (await confirmed(t("cancel_pipeline_question"), t("cancel_pipeline_yes"))) await post("cancel", {}); }) }, t("cancel_pipeline")) : null),
        h("details", {}, h("summary", {}, t("request")), h("pre", {}, p.request)),
        p.context.technology ? h("p", {}, `${t("chosen_technology")}: ${p.context.technology.label}`) : null,
        h("ol", { class: "stages", testid: "pipeline-stages" }, p.stages.map(stageItem))),
      verCard,
      acTree.stories.length ? h("div", { class: "card", testid: "pipeline-criteria" }, h("h3", {}, t("ac_title")), criteriaTree(acTree)) : null,
      screensCard,
      h("div", { class: "card", testid: "change-requests" }, h("h3", {}, t("change_requests")),
        table(["id", "title", "status", "message", "created_by"], p.change_requests, null, "cr-table"),
        h("div", { class: "act" }, crTitle, voiceInput(crPrompt), crPrompt, h("div", { class: "row" },
          h("button", { class: "btn", testid: "cr-create", onclick: () => post("change-requests", { title: crTitle.value, prompt: crPrompt.value }) }, t("new_cr"))))));
  }

  // ---------------- integrations (connections to TFS, legacy web apps) ----------------
  const CONN_FIELDS = {
    web_app: [["base_url", "text", "https://legacy-app.local/"], ["environment", ["test", "uat", "development", "production"]],
      ["browser", ["auto", "msedge", "chrome", "chromium"]], ["executable_path", "text", "optional: full path to msedge.exe / chrome.exe"], ["username", "text", ""], ["allowed_hosts", "text", "other.host.local (comma separated)"]],
    tfs: [["collection_url", "text", "https://tfs.local/tfs/DefaultCollection"], ["project", "text", "Fleet"],
      ["api_version", "text", "5.0"], ["epic_type", "text", "optional: work item type for epics (empty = detect)"], ["feature_type", "text", "optional: work item type for features (empty = detect)"],
      ["story_type", "text", "optional: work item type for user stories (empty = detect: User Story, Product Backlog Item, Requirement or Issue)"], ["criteria_type", "text", "optional: work item type for acceptance criteria (empty = detect, none = off)"], ["allow_write", "checkbox"], ["verify_tls", "checkbox", true]],
    database: [["engine", ["sqlserver", "oracle", "postgresql", "mysql", "db2", "sqlite"]], ["environment", ["test", "development", "uat", "production"]],
      ["host", "text", "db01.company.local"], ["port", "text", "default for the engine"], ["database", "text", "FleetDB"],
      ["service_name", "text", "Oracle only: service name"], ["username", "text", "read-only login"], ["schema", "text", "optional"],
      ["path", "text", "SQLite only: full path to the .db file"],
      ["allow_data_read", ["", "true", "false"], "default: yes, except production (schema only)"], ["allow_write", "checkbox"],
      ["max_rows", "text", "200"], ["timeout_seconds", "text", "30"], ["mask_columns", "text", "*email*, national_id (comma separated)"]],
    deploy_target: [["environment", ["test", "uat", "production"]], ["command", "text", '["powershell", "-File", "deploy.ps1"]'],
      ["workdir", "text", "relative folder in the workspace (optional)"], ["url", "text", "https://test-server.local/fleet/"],
      ["health_path", "text", "/health"], ["timeout_seconds", "text", "900"], ["verify_tls", "checkbox", true]],
    smtp: [["host", "text", "mail.company.local"], ["security", ["starttls", "ssl", "none"]], ["port", "text", "587 (starttls), 465 (ssl), 25 (none)"],
      ["username", "text", "service account (password goes in Secret)"], ["from_address", "text", "aai@company.local"],
      ["allowed_domains", "text", "company.local (comma separated; default: domain of from_address)"],
      ["public_base_url", "text", "https://aai-pc.company.local:8790 (for links in e-mails)"], ["send_notifications", "checkbox", true],
      ["max_per_hour", "text", "60"], ["verify_tls", "checkbox", true]],
    ci_server: [["type", ["jenkins", "tfs_build"]], ["url", "text", "https://jenkins.company.local/ or TFS collection URL"],
      ["username", "text", "Jenkins user (API token goes in Secret)"], ["jobs", "text", "Jenkins jobs agents may use (comma separated)"],
      ["project", "text", "TFS project (tfs_build)"], ["definitions", "text", "TFS build definition ids (comma separated)"],
      ["allow_trigger", "checkbox"], ["verify_tls", "checkbox", true]],
    message_broker: [["product", ["activemq", "artemis", "amq7", "fuse"]], ["environment", ["test", "development", "uat", "production"]],
      ["host", "text", "STOMP host, e.g. amq-test.company.local (optional if management only)"], ["port", "text", "61613"],
      ["username", "text", "broker user (password goes in Secret)"], ["tls", "checkbox"],
      ["destinations", "text", "/queue/TRIP.*, /topic/FLEET.EVENTS (comma separated; required with a host)"],
      ["allow_send", "checkbox"], ["allow_receive", ["", "true", "false"], "default: yes, except production"],
      ["management_url", "text", "Jolokia URL, e.g. http://fuse-test:8181/hawtio/jolokia (Camel routes, queue depths)"],
      ["management_username", "text", "optional; default: the broker user"], ["timeout_seconds", "text", "15"], ["verify_tls", "checkbox", true]],
  };
  const KIND_ADAPTER = { message_broker: "message_broker", tfs: "tfs", database: "database_connections", web_app: "browser_automation", smtp: "smtp", ci_server: "ci_server", deploy_target: "deployment_targets" };
  async function integrationPage(page, fixedKind, pid, projects) {
    const data = await api("GET", "/api/connections");
    // A connection for all projects works in every one of them, so it is shown with each.
    const rows = data.connections.filter((c) => (!fixedKind || c.kind === fixedKind) && (!pid || !c.project_id || c.project_id === pid));
    page.append(h("div", { class: "card", testid: "adapter-status" }, h("h3", {}, t("adapters")),
      Object.entries(data.adapters).filter(([k]) => !fixedKind || KIND_ADAPTER[fixedKind] === k).map(([k, v]) =>
        h("p", {}, h("strong", {}, label(k)), " ", pill(v.available ? "available" : "unavailable"), " ", h("span", { class: "muted" }, v.reason))),
      h("p", { class: "muted" }, `${t("secret_backend")}: ${data.secret_backend}`)));
    if (can("integrations.manage")) {
      const kindSel = h("select", { name: "kind", testid: "conn-kind" }, (fixedKind ? [fixedKind] : ["web_app", "tfs", "database", "deploy_target", "smtp", "ci_server", "message_broker"]).map((k) => h("option", { value: k }, label(k))));
      const fields = h("div", { class: "two" });
      const renderFields = () => {
        fields.replaceChildren(...CONN_FIELDS[kindSel.value].map(([name, type, hint]) => h("label", { class: type === "checkbox" ? "check" : null }, h("span", {}, label(name)),
          Array.isArray(type) ? h("select", { name: `cfg_${name}`, testid: `conn-${name}`, title: hint || "" }, type.map((o) => h("option", { value: o }, label(o === "true" ? "yes" : o === "false" ? "no" : o || "default"))))
            : type === "checkbox" ? h("input", { type: "checkbox", name: `cfg_${name}`, checked: hint === true, testid: `conn-${name}` })
              : h("input", { name: `cfg_${name}`, placeholder: hint, testid: `conn-${name}` }))));
      };
      kindSel.addEventListener("change", renderFields); renderFields();
      const forProject = h("select", { name: "project_id", testid: "conn-project" }, h("option", { value: "" }, t("all_projects")), projects.map((p) => h("option", { value: p.id }, p.name)));
      if (pid) forProject.value = String(pid);
      const f = h("form", { testid: "connection-form" },
        h("div", { class: "two" },
          h("label", {}, h("span", {}, label("kind")), kindSel),
          h("label", {}, h("span", {}, t("name")), h("input", { name: "name", required: true, testid: "conn-name" })),
          h("label", {}, h("span", {}, t("projects")), forProject),
          h("label", {}, h("span", {}, t("secret_label")), h("input", { name: "secret", type: "password", autocomplete: "new-password", testid: "conn-secret" }))),
        fields, h("button", { class: "btn primary", type: "submit", testid: "conn-create-button" }, t("create")));
      f.addEventListener("submit", (e) => { e.preventDefault(); guarded(async () => {
        const fd = new FormData(f); const config = {};
        for (const [name, type] of CONN_FIELDS[kindSel.value]) {
          const el = f.elements[`cfg_${name}`];
          if (type === "checkbox") config[name] = el.checked;
          else if (["allowed_hosts", "mask_columns", "allowed_domains", "jobs"].includes(name)) config[name] = el.value.split(",").map((x) => x.trim()).filter(Boolean);
          else if (name === "definitions") config[name] = el.value.split(",").map((x) => x.trim()).filter(Boolean).map(Number);
          else if (name === "command") { const v = el.value.trim(); if (v) config[name] = v.startsWith("[") ? JSON.parse(v) : v.split(/\s+/); }
          else if (el.value === "true" || el.value === "false") config[name] = el.value === "true";
          else if (["port", "max_rows", "timeout_seconds", "max_per_hour"].includes(name) && /^\d+$/.test(el.value)) config[name] = Number(el.value);
          else if (el.value) config[name] = el.value;
        }
        await api("POST", "/api/connections", { kind: kindSel.value, name: fd.get("name"), project_id: fd.get("project_id") ? Number(fd.get("project_id")) : null,
          secret: fd.get("secret") || null, config });
        toast(t("saved")); route();
      }); });
      page.append(h("details", { class: "card", testid: "connection-new", open: !rows.length && !!fixedKind }, h("summary", {}, t("new_connection")), f));
    }
    const pname = (id) => (id ? (projects.find((p) => p.id === id) || {}).name || `#${id}` : t("all_projects"));
    page.append(h("div", { class: "card" }, h("h3", {}, t("connections")), rows.length ? h("div", { class: "table-wrap" }, h("table", { testid: "connections-table" },
      h("thead", {}, h("tr", {}, ["id", "kind", "name", "project", "target", "secret", "last_test", ""].map((c) => h("th", {}, label(c))))),
      h("tbody", {}, rows.map((c) => h("tr", { testid: `conn-row-${c.id}` }, h("td", {}, c.id), h("td", {}, label(c.kind)), h("td", {}, c.name), h("td", {}, pname(c.project_id)),
        h("td", {}, c.kind === "smtp" ? `${c.config.host}:${c.config.port} (${c.config.security}) from ${c.config.from_address}` :
          c.kind === "ci_server" ? `${c.config.type} ${c.config.url}: ${(c.config.jobs || c.config.definitions || []).join(", ")}${c.config.allow_trigger ? " (may start builds)" : ""}` : c.kind === "database" ? `${c.config.engine}: ${c.config.path || `${c.config.host}:${c.config.port}/${c.config.database || c.config.service_name}`}${c.config.allow_data_read ? "" : " (schema only)"}${c.config.allow_write ? " (writes allowed)" : ""}`
          : c.kind === "message_broker" ? `${c.config.product}: ${c.config.host ? `${c.config.host}:${c.config.port} ${(c.config.destinations || []).join(", ")}` : ""}${c.config.management_url ? ` Jolokia ${c.config.management_url}` : ""}${c.config.allow_send ? " (may send)" : ""}`
          : c.config.base_url || c.config.url || `${c.config.collection_url} / ${c.config.project}`, c.config.environment ? ` (${c.config.environment})` : ""),
        h("td", {}, c.has_secret ? "stored" : "none"),
        h("td", { testid: `conn-test-result-${c.id}` }, c.last_test_at ? [pill(c.last_test_ok ? "succeeded" : "failed"), " ", c.last_test_message || ""] : ""),
        h("td", {}, can("integrations.manage") ? [
          h("button", { class: "btn small", testid: `conn-test-${c.id}`, onclick: () => guarded(async () => {
            const r = await api("POST", `/api/connections/${c.id}/test`); toast(r.message, !r.ok); route(); }) }, t("test")),
          h("button", { class: "btn small", testid: `conn-toggle-${c.id}`, onclick: () => guarded(async () => {
            await api("PATCH", `/api/connections/${c.id}`, { enabled: !c.enabled }); route(); }) }, c.enabled ? t("disable") : t("enable")),
          h("button", { class: "btn small", testid: `conn-delete-${c.id}`, onclick: () => guarded(async () => {
            if (!await confirmed(`${t("delete")}: ${c.name}?`, t("delete"))) return; await api("DELETE", `/api/connections/${c.id}`); route(); }) }, t("delete"))] : null)))))) : h("p", { class: "empty" }, t("no_data"))));
  }
  async function emailPanel(page) {
    const to = h("input", { placeholder: "you@company.local", testid: "email-test-to" });
    const log = await api("GET", "/api/email/log").catch(() => []);
    page.append(h("div", { class: "card", testid: "email-panel" }, h("h3", {}, tr("E-mail")),
      h("p", { class: "muted small" }, tr("Internal e-mail through the SMTP connection: approval requests go to the authorised approvers, and notifications are copied to users who have an e-mail address (Users page). Links need sign-in; an e-mail can never approve by itself.")),
      h("div", { class: "row" }, to, h("button", { class: "btn", testid: "email-test-send", onclick: () => guarded(async () => {
        const r = await api("POST", "/api/email/test", { to: to.value }); toast(`E-mail ${r.status}`); route(); }) }, tr("Send test e-mail"))),
      table(["ts", "kind", "recipients", "subject", "status", "error", "actor"], log.map((r) => ({ ...r, ts: fmt(r.ts) })), null, "email-log")));
  }
  const FN_EXAMPLE = { name: "driver_trips", description: "Trips of a driver", risk: "read", kind: "http", connection: "fleet-app",
    method: "GET", path: "/api/drivers/{driver}/trips", auth: "bearer", params: { driver: { type: "string", pattern: "[0-9]{1,8}", required: true } } };
  async function functionsPanel(page, pid, projects) {
    if (!projects.length) return;
    const sel = h("select", { testid: "fn-project" }, projects.filter((p) => !pid || p.id === pid).map((p) => h("option", { value: p.id }, p.name)));
    const body = h("div", {});
    const editor = h("textarea", { rows: 10, testid: "fn-editor" }, JSON.stringify(FN_EXAMPLE, null, 2));
    const render = () => guarded(async () => {
      const d = await api("GET", `/api/projects/${sel.value}/functions`);
      body.replaceChildren(
        d.functions.length ? h("div", { class: "table-wrap" }, h("table", { testid: "fn-table" },
          h("thead", {}, h("tr", {}, ["name", "risk", "kind", "target", "enabled", ""].map((c) => h("th", {}, label(c))))),
          h("tbody", {}, d.functions.map((fn) => h("tr", {}, h("td", {}, h("b", {}, fn.name), h("div", { class: "small muted" }, fn.description)),
            h("td", {}, pill(fn.risk === "change" ? "needs approval" : "read")), h("td", {}, fn.kind),
            h("td", { class: "small" }, fn.kind === "http" ? `${fn.method} ${fn.connection}${fn.path}` : (fn.command || []).join(" ")),
            h("td", {}, label(fn.enabled ? "yes" : "no")),
            h("td", {}, h("button", { class: "btn small", onclick: () => guarded(async () => { await api("PATCH", `/api/functions/${fn.id}`, { enabled: !fn.enabled }); render(); }) }, fn.enabled ? t("disable") : t("enable")),
              h("button", { class: "btn small", onclick: () => guarded(async () => { if (!await confirmed(`${t("delete")}: ${fn.name}?`, t("delete"))) return; await api("DELETE", `/api/functions/${fn.id}`); render(); }) }, t("delete")))))))) : h("p", { class: "empty" }, t("no_data")),
        h("details", {}, h("summary", {}, tr("Recent calls")), table(["ts", "name", "params", "actor", "status", "code", "approval_id"], d.calls.map((c) => ({ ...c, ts: fmt(c.ts) })), null, "fn-calls")));
    });
    sel.addEventListener("change", render);
    page.append(h("div", { class: "card", testid: "functions-panel" }, h("h3", {}, tr("Business functions (AI Application Operations Agent)")),
      h("p", { class: "muted small" }, tr("The only operations the agent may run on a delivered application. Read functions run directly; change functions run only after another person approves that exact call. Parameters are checked against the types, patterns and lists below and are never passed to a shell.")),
      h("div", { class: "row" }, h("span", {}, t("projects")), sel), body,
      h("details", {}, h("summary", { testid: "fn-new" }, tr("Register a function")), editor,
        h("button", { class: "btn primary", testid: "fn-save", onclick: () => guarded(async () => {
          await api("POST", `/api/projects/${sel.value}/functions`, JSON.parse(editor.value)); toast(t("saved")); render(); }) }, t("save")))));
    render();
  }
  PAGES.integration = (page) => projectScope(page, async (pid, body, projects) => {
    await integrationPage(body, null, pid, projects);
    if (can("integrations.manage")) { await emailPanel(body); await functionsPanel(body, pid, projects); }
  }, { first: ALL });
  PAGES.tfs = (page) => projectScope(page, (pid, body, projects) => integrationPage(body, "tfs", pid, projects), { first: ALL });
  PAGES.database = (page) => projectScope(page, (pid, body, projects) => integrationPage(body, "database", pid, projects), { first: ALL });

  // ---------------- agents / LLM / GPU / technology ----------------
  const ADAPTER_SETUP = {
    browser_automation: ["a web application connection (kind web_app)", "#/integration"],
    tfs: ["a TFS connection", "#/tfs"],
    database_connections: ["a database connection", "#/database"],
    smtp: ["an e-mail (smtp) connection", "#/integration"],
    load_tools: ["a test or UAT target (deploy_target or web_app connection)", "#/integration"],
    ci_server: ["a CI server connection (Jenkins or TFS builds)", "#/integration"],
    deployment_targets: ["a development, test or UAT deploy_target connection", "#/integration"],
    business_function_registry: ["at least one registered business function", "#/integration"],
    message_broker: ["a message broker / Fuse connection (ActiveMQ, AMQ, Jolokia)", "#/integration"],
  };
  PAGES.agents = async (page) => {
    const [{ agents, tools }, conns] = await Promise.all([api("GET", "/api/agents"), api("GET", "/api/connections").catch(() => ({ adapters: {} }))]);
    const off = agents.filter((a) => !a.available);
    page.append(h("div", { class: "card", testid: "agents-setup" },
      h("h3", {}, `${t("agents_available")}: ${num(agents.length - off.length)} / ${num(agents.length)}`),
      off.length ? [h("p", { class: "muted small" }, tr("These agents need a connection to a real system before they can work. AAI does not pretend to have one.")),
        h("div", { class: "table-wrap" }, h("table", { testid: "agents-unavailable" },
          h("thead", {}, h("tr", {}, ["agent", "needs", "status", ""].map((c) => h("th", {}, label(c))))),
          h("tbody", {}, off.map((a) => h("tr", {}, h("td", {}, agentName(a)),
            h("td", {}, a.missing_adapters.map((m) => tr((ADAPTER_SETUP[m] || [label(m)])[0])).join("; ")),
            h("td", { class: "small muted" }, a.missing_adapters.map((m) => (conns.adapters[m] || {}).reason || "not built in this version").join("; ")),
            h("td", {}, (() => { const link = (ADAPTER_SETUP[a.missing_adapters[0]] || [])[1];
              return link && can("integrations.manage") ? h("a", { class: "btn small", href: link, testid: `agent-setup-${a.id}` }, tr("Set up")) : ""; })()))))))]
        : h("p", {}, tr("Every agent has what it needs."))));
    page.append(h("div", { class: "card" }, h("h3", {}, tr("What each agent is responsible for")),
      table(["agent_group", "name", "responsibility", "inputs", "outputs", "succeeds_with", "permissions", "available", "stage", "model_purpose", "version"], agents.map((a) => ({ ...a, agent_group: a.contract.lead ? `${tr(a.contract.group_name)} ★` : tr(a.contract.group_name), name: agentName(a), ...a.contract, responsibility: tr(a.contract.responsibility), succeeds_with: tr(a.contract.succeeds_with), permissions: a.contract.permissions.map(tr) }))
        .sort((x, y) => x.agent_group.localeCompare(y.agent_group)), null, "agents-table"),
      h("p", { class: "muted small" }, tr("★ leads the group. AAI enforces what an agent may do and what it must deliver."))),
      h("div", { class: "card" }, h("h3", {}, tr("Tools")), table(["name", "mode", "description"], tools)));
  };
  const meter = (name, pct, note) => h("div", { class: "meter" }, h("div", { class: "meter-head" }, h("span", {}, name), h("b", { dir: "ltr" }, pct === null || pct === undefined ? "—" : `${num(Math.round(pct))}%`)),
    h("progress", { max: 100, value: pct || 0, "aria-label": name, class: pct >= 90 ? "bad" : pct >= 75 ? "warn" : "" }), note ? h("span", { class: "muted small", dir: "auto" }, note) : null);
  const flat = (o, before) => Object.entries(o || {}).flatMap(([k, v]) => (v && typeof v === "object" && !Array.isArray(v) ? flat(v, before ? `${before} · ${label(k)}` : label(k)) : [{ setting: before ? `${before} · ${label(k)}` : label(k), value: v }]));
  const resourceMeters = (r) => [
    r.disk ? meter(t("disk_used"), (1 - r.disk.free_gb / r.disk.total_gb) * 100, `${num(r.disk.free_gb)} GB ${t("free_of")} ${num(r.disk.total_gb)} GB`) : null,
    r.memory ? meter(t("memory_used"), (1 - r.memory.free_gb / r.memory.total_gb) * 100, `${num(r.memory.free_gb)} GB ${t("free_of")} ${num(r.memory.total_gb)} GB`) : null,
    r.cpu_count ? h("div", {}, `${t("processors")}: ${num(r.cpu_count)}`) : null];
  PAGES.gpu = async (page) => {
    let last = "";
    const render = async () => {
      const d = await api("GET", "/api/system/health"), sig = JSON.stringify([d.gpu, d.resources]);
      if (sig === last) return;
      last = sig;
      page.replaceChildren(h("div", { class: "card" }, h("h3", {}, t("gpu")),
        d.gpu.available ? [h("div", { class: "grid" }, d.gpu.gpus.map((g) => meter(`${g.name} · ${label("memory_used_mb")}`, (g.memory_used_mb / g.memory_total_mb) * 100, `${num(g.memory_used_mb)} / ${num(g.memory_total_mb)} MB`))),
          table(["name", "utilization_pct", "memory_used_mb", "memory_total_mb", "temperature_c"], d.gpu.gpus, null, "gpu-table")] : empty(d.gpu.note)),
        h("div", { class: "card" }, h("h3", {}, t("computer")), h("div", { class: "grid" }, resourceMeters(d.resources)), table(["setting", "value"], flat(d.resources))));
    };
    await render(); every(5000, render);
  };
  PAGES.technology = async (page) => {
    const d = await api("GET", "/api/system/prerequisites");
    page.append(h("div", { class: "card" }, h("h3", {}, t("computer")), table(["setting", "value"], flat(d.system))),
      h("div", { class: "card" }, h("h3", {}, t("prereqs")), table(["name", "category", "status", "version", "path", "reason", "resolution"], d.items, null, "prereq-table"),
        h("button", { class: "btn", testid: "prereq-recheck", onclick: () => route() }, t("refresh"))),
      h("div", { class: "card" }, h("h3", {}, t("model_servers")), table(["id", "url", "reachable", "error"], d.llm_endpoints)),
      h("div", { class: "card", testid: "prereq-voice" }, h("h3", {}, t("voice_parts")),
        table(["name", "kind", "status", "required_version", "installed_version", "license", "install"], d.voice || [], null, "prereq-voice-table"),
        h("p", { class: "muted small" }, t("voice_parts_note"))));
  };

  // ---------------- admin ----------------
  PAGES.health = async (page) => {
    let last = "";
    const render = async () => {
      const d = await api("GET", "/api/system/health"), sig = JSON.stringify(d);
      if (sig === last) return;
      const open = !!page.querySelector("[data-testid=health-details][open]");
      last = sig;
      const check = (name, state, note) => h("li", {}, h("b", {}, name), h("span", { class: "muted small", dir: "auto" }, note), pill(state));
      const v = d.voice || {};
      page.replaceChildren(
        h("div", { class: "split" }, h("div", { class: "card" }, h("h3", {}, t("health")), h("ul", { class: "checks", testid: "health-checks" },
          check(t("product"), "healthy", `${label("version")} ${d.version} · ${label(d.deployment_mode)}`),
          check(t("agent_work"), d.kill_switch ? "paused" : "ready", d.kill_switch ? t("agents_paused") : `${num(d.workers)} ${t("workers_word")}`),
          check(t("voice"), (v.stt_ready || []).length ? "ready" : "unavailable", (v.stt_ready || []).length ? "" : t("voice_unavailable")),
          check(t("secret_backend"), "ready", d.secret_backend),
          check(t("gpu"), d.gpu.available ? "ready" : "unavailable", d.gpu.available ? d.gpu.gpus.map((g) => g.name).join(", ") : d.gpu.note),
          check(t("signed_in"), "info", num(d.active_sessions)))),
        h("div", { class: "card" }, h("h3", {}, t("computer")), h("div", { class: "meters" }, resourceMeters(d.resources)),
          can("system.control") ? h("div", { class: "row" }, h("button", { class: d.kill_switch ? "btn primary" : "btn danger", testid: "kill-switch-button", onclick: () => guarded(async () => {
            if (!d.kill_switch && !await confirmed(t("pause_all_question"), t("kill_on"))) return;
            await api("POST", "/api/system/kill-switch", { on: !d.kill_switch }); $("kill-indicator").classList.toggle("hidden", d.kill_switch); await render(); }) }, d.kill_switch ? t("kill_off") : t("kill_on"))) : null)),
        (d.tasks || []).length ? h("div", { class: "card" }, h("h3", {}, t("agent_work")), taskTable(d.tasks)) : "",
        h("details", { class: "card", testid: "health-details", open }, h("summary", {}, t("all_details")), h("div", { testid: "health-json" }, table(["setting", "value"], flat(d)))));
    };
    await render(); every(10000, render);
  };
  PAGES.backup = async (page) => {
    const [d, db] = await Promise.all([api("GET", "/api/system/backups"), api("GET", "/api/system/database")]);
    const auto = d.automatic || {};
    page.append(h("div", { class: "split" }, h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, t("backups_word")), h("button", { class: "btn primary", testid: "backup-button", onclick: () => guarded(async () => {
      const r = await api("POST", "/api/system/backup"); toast(`${t("backup_made")}: ${r.file}`); route(); }) }, t("backup_now"))),
    h("p", { class: "muted" }, auto.automatic ? t("backup_auto").replace("{h}", num(auto.every_hours)).replace("{k}", num(auto.keep)) : t("backup_auto_off")),
    table(["file", "created_at", "size_label", "kind"], d.backups.map((b) => ({ file: b.file || b.name, created_at: b.created_at || b.modified_at, size_label: size(b.size), kind: b.automatic ? "automatic" : b.kind || t("by_hand") })), null, "backups-table"),
    h("p", { class: "muted small" }, `${t("folder")}: `, h("code", { dir: "ltr" }, d.folder))),
    h("div", {}, h("div", { class: "card", testid: "database-card" }, h("div", { class: "card-head" }, h("h3", {}, t("data_file")), pill(db.ok === false ? "failed" : "healthy")), table(["setting", "value"], flat({ ...db, size: db.size ? size(db.size) : undefined }).filter((x) => x.value !== undefined && x.value !== null))),
      h("div", { class: "card" }, h("h3", {}, t("restore_title")), h("ol", {}, h("li", {}, t("restore_1")), h("li", {}, t("restore_2"), " ", h("code", { dir: "ltr" }, "aai restore <file>")), h("li", {}, t("restore_3")))))));
  };
  PAGES.users = async (page) => {
    const [d, projects] = await Promise.all([api("GET", "/api/users"), api("GET", "/api/projects")]);
    const names = new Map(projects.map((p) => [p.id, p.name]));
    const add = () => {
      const f = h("form", { testid: "user-form" }, h("div", { class: "two" },
        h("label", {}, h("span", {}, t("username")), h("input", { name: "username", required: true, autocomplete: "off", testid: "user-username" })),
        h("label", {}, h("span", {}, t("first_password")), h("input", { name: "password", type: "password", required: true, autocomplete: "new-password", testid: "user-password" })),
        h("label", {}, h("span", {}, label("email")), h("input", { name: "email", type: "email", testid: "user-email" }))),
      h("div", { class: "two" }, h("fieldset", { class: "picks", testid: "user-roles" }, h("legend", {}, label("roles")), Object.keys(d.roles).map((r) => h("label", { class: "check" }, h("input", { type: "checkbox", name: "roles", value: r, testid: `user-role-${r}` }), h("span", {}, label(r))))),
        h("fieldset", { class: "picks", testid: "user-projects" }, h("legend", {}, t("projects")), projects.length ? projects.map((p) => h("label", { class: "check" }, h("input", { type: "checkbox", name: "projects", value: p.id }), h("span", {}, p.name))) : h("p", { class: "muted" }, t("no_data")))),
      h("div", { class: "row end" }, h("button", { class: "btn primary", type: "submit", testid: "user-create-button" }, t("create"))));
      const box = dialog(t("new_user"), f, "user-dialog");
      f.addEventListener("submit", (e) => { e.preventDefault(); guarded(async () => {
        const fd = new FormData(f);
        await api("POST", "/api/users", { username: fd.get("username"), password: fd.get("password"), roles: fd.getAll("roles"), email: fd.get("email") || null, projects: fd.getAll("projects").map(Number) });
        box.close(); route();
      }); });
    };
    const edit = (u) => {
      const field = (name, value, testid, type) => h("label", {}, h("span", {}, label(name)), h("input", { value, type: type || "text", testid }));
      const email = field("email", u.email || "", "user-email-edit", "email"), dept = field("department", u.department || "", "user-department-edit"), groups = field("groups", (u.groups || []).join(", "), "user-groups-edit");
      const read = (el) => el.querySelector("input").value;
      const box = dialog(u.username, [h("p", { class: "muted small" }, t("user_edit_hint")), email, dept, groups, h("div", { class: "row end" }, u.second_factor && u.id !== S.user.id ? h("button", { class: "btn danger", testid: "user-factor-reset", onclick: () => guarded(async () => {
        if (!await confirmed(t("ac_reset_question").replace("{u}", () => u.username), t("ac_off"))) return; await api("DELETE", `/api/users/${u.id}/second-factor`); toast(t("saved")); box.close(); route(); }) }, t("ac_off")) : null, h("button", { class: "btn primary", testid: "user-email-save", onclick: () => guarded(async () => {
        await api("PATCH", `/api/users/${u.id}`, { email: read(email), department: read(dept), groups: read(groups).split(",").map((x) => x.trim()).filter(Boolean) });
        toast(t("saved")); box.close(); route(); }) }, t("save")))], "user-edit-dialog");
    };
    page.append(h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, t("users")), h("button", { class: "btn primary", testid: "user-new-button", onclick: add }, t("new_user"))),
      table(["username", "email", "roles", "department", "groups", "projects", "active", "second_factor", "last_login_at", "locked_until"],
        d.users.map((u) => ({ ...u, raw: u, roles: (u.roles || []).map(label), projects: (u.projects || []).map((x) => (x === "*" ? t("all_projects") : names.get(x) || `#${x}`)), active: !!u.active })), (r) => edit(r.raw), "users-table")));
  };
  /* Which role may do what: one line for each permission, one column for each role. */
  function permissionMatrix(roles) {
    const names = Object.keys(roles), all = [...new Set(Object.values(roles).flat())].filter((x) => x !== "*").sort();
    return h("div", { class: "table-wrap" }, h("table", { testid: "permission-matrix", class: "matrix" }, h("thead", {}, h("tr", {}, h("th", {}, t("permission")), names.map((r) => h("th", {}, label(r))))),
      h("tbody", {}, all.map((perm) => h("tr", {}, h("td", {}, h("code", {}, perm)), names.map((r) => { const yes = roles[r].includes("*") || roles[r].includes(perm);
        return h("td", { class: yes ? "yes" : "no", "data-sort": yes ? 1 : 0 }, h("span", { "aria-hidden": "true" }, yes ? "✓" : "·"), h("span", { class: "sr-only" }, label(yes ? "yes" : "no"))); }))))));
  }
  PAGES.roles = async (page) => {
    const d = await api("GET", "/api/users");
    page.append(h("div", { class: "card" }, h("h3", {}, t("permission_matrix")),
      permissionMatrix(d.roles)),
      h("div", { class: "card" }, h("h3", {}, t("approvers_per_stage")),
        table(["stage", "roles"], Object.entries(d.stage_approvers).map(([stage, roles]) => ({ stage, roles: roles.map(label).join(", ") })))));
    if (can("users.manage")) page.append(window.AAI.account.ownRoles(d), await accessPoliciesCard(Object.keys(d.roles)));
  };
  // record-level and field-level access policies
  async function accessPoliciesCard(roles) {
    const d = await api("GET", "/api/access-policies");
    const res = h("select", { testid: "policy-resource" }, Object.keys(d.resources).map((r) => h("option", { value: r }, label(r))));
    const roleSel = h("select", { multiple: true, testid: "policy-roles" }, roles.filter((r) => r !== "administrator").map((r) => h("option", { value: r }, label(r))));
    const field = h("select", { testid: "policy-field" });
    const value = h("input", { testid: "policy-value", list: "policy-refs", placeholder: "$user.groups, $user.department, $user.username or a value" });
    const hidden = h("input", { testid: "policy-hidden", placeholder: t("policy_hidden_hint") });
    const desc = h("input", { testid: "policy-description", placeholder: t("description") });
    const fill = () => field.replaceChildren(h("option", { value: "" }, t("policy_no_condition")), ...d.resources[res.value].map((x) => h("option", { value: x }, label(x))));
    res.addEventListener("change", fill); fill();
    const rows = d.policies.map((p) => ({ ...p, roles: p.roles.join(", ") || "all", condition: JSON.stringify(p.condition), hidden_fields: p.hidden_fields.join(", ") }));
    return h("div", { class: "card", testid: "access-policies" }, h("h3", {}, t("access_policies")), h("p", { class: "muted small" }, t("access_policies_intro")),
      h("datalist", { id: "policy-refs" }, d.references.map((r) => h("option", { value: r }))),
      h("div", { class: "two" }, h("label", {}, h("span", {}, t("resource")), res), h("label", {}, h("span", {}, t("roles")), roleSel),
        h("label", {}, h("span", {}, t("policy_field")), field), h("label", {}, h("span", {}, t("policy_value")), value),
        h("label", {}, h("span", {}, t("policy_hidden")), hidden), h("label", {}, h("span", {}, t("description")), desc)),
      h("button", { class: "btn primary", testid: "policy-create", onclick: () => guarded(async () => {
        const condition = field.value ? { [field.value]: value.value.includes(",") && !value.value.startsWith("$") ? value.value.split(",").map((x) => x.trim()) : value.value } : {};
        await api("POST", "/api/access-policies", { resource: res.value, roles: [...roleSel.selectedOptions].map((o) => o.value), condition,
          hidden_fields: hidden.value.split(",").map((x) => x.trim()).filter(Boolean), description: desc.value });
        toast(t("saved")); route(); }) }, t("create")),
      d.policies.length ? h("table", { class: "table", testid: "policies-table" }, h("thead", {}, h("tr", {}, ["id", "resource", "roles", "condition", "hidden_fields", "description", "enabled", ""].map((c) => h("th", {}, label(c))))),
        h("tbody", {}, rows.map((p) => h("tr", {}, h("td", {}, p.id), h("td", {}, p.resource), h("td", {}, p.roles), h("td", {}, p.condition), h("td", {}, p.hidden_fields),
          h("td", {}, p.description), h("td", {}, p.enabled ? "\u2714" : "\u2014"),
          h("td", {}, h("button", { class: "btn small", testid: `policy-toggle-${p.id}`, onclick: () => guarded(async () => {
            await api("POST", `/api/access-policies/${p.id}/enabled`, { enabled: !p.enabled }); route(); }) }, p.enabled ? t("disable") : t("enable")),
            h("button", { class: "btn small", testid: `policy-delete-${p.id}`, onclick: () => guarded(async () => {
              if (!await confirmed(`${t("delete")}: ${p.description || label(p.resource)}?`, t("delete"))) return; await api("DELETE", `/api/access-policies/${p.id}`); route(); }) }, t("delete"))))))) : h("p", { class: "muted" }, t("no_data")));
  }
  PAGES.audit = (page) => projectScope(page, async (pid, body) => audit(body, pid), { first: ALL });
  async function audit(page, pid) {
    const d = await api("GET", `/api/audit${pid ? `?project_id=${pid}` : ""}`);
    page.append(h("div", { class: d.chain.ok ? "card" : "card notice" }, d.chain.ok ? h("p", { class: "all-good" }, icon("check"), `${t("audit_ok")} (${num(d.chain.checked)})`) : `${t("audit_broken")} ${d.chain.broken_at}`),
      h("div", { class: "card" }, table(["id", "ts", "actor", "actor_type", "action", "target", "result", "details"], d.records, null, "audit-table")));
  }
  PAGES.settings = async (page) => {
    const d = await api("GET", "/api/settings");
    const readers = [];
    // Simple values get a field of their own; lists and tables of values are edited as JSON.
    const field = (path, v) => {
      const name = label(path.at(-1)), testid = `setting-${path.join("-")}`;
      if (typeof v === "boolean") { const el = h("input", { type: "checkbox", checked: v, testid }); readers.push([path, v, () => el.checked]); return h("label", { class: "check" }, el, h("span", {}, name)); }
      if (typeof v === "number") { const el = h("input", { type: "number", step: "any", value: v, testid }); readers.push([path, v, () => (el.value === "" ? v : Number(el.value))]); return h("label", {}, h("span", {}, name), el); }
      if (v !== null && typeof v === "object") {
        const el = h("textarea", { rows: Math.min(10, JSON.stringify(v, null, 2).split("\n").length), dir: "ltr", testid }, JSON.stringify(v, null, 2));
        readers.push([path, v, () => { try { return JSON.parse(el.value); } catch (e) { throw new Error(`${name}: ${e.message}`); } }]);
        return h("label", { class: "wide" }, h("span", {}, name), el);
      }
      const el = h("input", { value: v ?? "", dir: "auto", testid }); readers.push([path, v, () => (el.value === "" && v === null ? null : el.value)]);
      return h("label", {}, h("span", {}, name), el);
    };
    const section = (path, v) => Object.entries(v).flatMap(([k, x]) => (x && typeof x === "object" && !Array.isArray(x) && Object.keys(x).length && path.length < 2
      ? [h("fieldset", { class: "wide" }, h("legend", {}, label(k)), h("div", { class: "fields" }, section([...path, k], x)))] : [field([...path, k], x)]));
    const loose = Object.entries(d).filter(([, v]) => v === null || typeof v !== "object"), groups = Object.entries(d).filter(([, v]) => v && typeof v === "object");
    const save = h("button", { class: "btn primary", testid: "settings-save", onclick: () => guarded(async () => {
      const change = {};
      for (const [path, old, read] of readers) {
        const now = read();
        if (JSON.stringify(now) === JSON.stringify(old)) continue;
        path.reduce((o, k, i) => (o[k] = i === path.length - 1 ? now : o[k] || {}), change);
      }
      if (!Object.keys(change).length) { toast(t("nothing_changed")); return; }
      await api("PATCH", "/api/settings", change); toast(t("saved")); route(); }) }, t("save"));
    page.append(h("div", { class: "card sticky-bar" }, h("p", { class: "muted" }, t("settings_note")), h("span", { class: "spacer" }), save),
      h("div", { testid: "settings-form" }, loose.length ? h("div", { class: "card" }, h("div", { class: "fields" }, loose.map(([k, v]) => field([k], v)))) : null,
        groups.map(([k, v]) => h("details", { class: "card", testid: `settings-${k}` }, h("summary", {}, label(k)), h("div", { class: "fields" }, section([k], v))))));
  };
  PAGES.help = async (page) => {
    const steps = ["help_1", "help_2", "help_3", "help_4", "help_5"];
    page.append(h("div", { class: "split" }, h("div", { class: "card" }, h("h3", {}, t("help_start")), h("ol", { class: "steps" }, steps.map((k) => h("li", {}, t(k))))),
      h("div", {}, h("div", { class: "card" }, h("h3", {}, t("help_keys")), h("p", {}, h("kbd", {}, "Ctrl"), " + ", h("kbd", {}, "K"), ` ${t("go_hint")}`)),
        h("div", { class: "card" }, h("h3", {}, t("help_docs")), h("p", { class: "muted" }, t("help_docs_note")), h("ul", {}, ["INSTALLATION_GUIDE.md", "ARCHITECTURE.md", "IMPLEMENTATION_STATUS.md", "KNOWN_LIMITATIONS.md"].map((x) => h("li", {}, h("code", {}, `docs/${x}`))))))),
      h("div", { class: "card" }, h("h3", {}, t("all_pages")), h("div", { class: "grid" }, MENU.map(([g, sign, items]) => { const seen = items.filter(([, perm]) => can(perm));
        return seen.length ? h("div", {}, h("h4", {}, icon(sign), " ", t(g)), h("ul", { class: "plain" }, seen.map(([k]) => h("li", {}, h("a", { href: `#/${k}` }, t(k)))))) : null; }))));
  };

  // ---------------- session ----------------
  /* The session ended while the person was working: ask for the password on top of the page, so nothing on it is lost. */
  S.onSignedOut = () => { if (S.user) window.AAI.session.ask(); else showLogin(); };
  function showLogin() {
    S.user = null; S.ended = false;
    window.AAI.session.stop();
    S.timers.forEach(clearInterval); S.timers = [];
    document.querySelectorAll("dialog").forEach((x) => x.close());
    $("app-view").classList.add("hidden");
    $("login-view").classList.remove("hidden");
    api("GET", "/api/health").then((d) => {
      $("setup-hint").classList.toggle("hidden", !d.setup_required);
      const sso = $("login-sso");
      const days = d.sign_in ? d.sign_in.remember_days : 0;
      $("login-remember-row").classList.toggle("hidden", !days);
      $("login-remember-row").lastElementChild.textContent = t("ss_remember").replace("{n}", days);
      if (sso && d.sign_in) { sso.classList.toggle("hidden", !d.sign_in.sso); sso.textContent = d.sign_in.sso_label || t("sso"); }
    }).catch(() => {});
  }
  async function enter(me) {
    S.user = me.user; S.csrf = me.csrf; S.perms = new Set(me.permissions);
    $("user-name").textContent = me.user.display_name;
    api("GET", "/api/health").then(d => { $("user-name").textContent = me.user.display_name + " · AAI V" + d.version; }).catch(() => {});
    window.AAI.session.start(me);
    $("login-view").classList.add("hidden");
    $("app-view").classList.remove("hidden");
    if (me.user.must_change_password) return changePassword();
    if (me.second_factor_needed) return window.AAI.account.required();
    buildNav(); route();
  }
  function changePassword() {
    const page = $("page");
    const cur = h("input", { type: "password", testid: "pw-current" }), nw = h("input", { type: "password", testid: "pw-new" });
    page.replaceChildren(h("div", { class: "card" }, h("h3", {}, t("new_password_title")),
      h("label", {}, h("span", {}, t("current_password")), cur), h("label", {}, h("span", {}, t("new_password")), nw),
      h("button", { class: "btn primary", testid: "pw-save", onclick: () => guarded(async () => {
        await api("POST", "/api/auth/password", { current_password: cur.value, new_password: nw.value }); showLogin(); }) }, t("save"))));
  }

  // Shared helpers for feature modules loaded after this file (standup.js).
  Object.assign(window.AAI, { projectPicker, projectScope, byActivity, useProject, ALL_PROJECTS: ALL, voiceInput, every, route, PAGES, taskForm, taskTable });

  document.addEventListener("DOMContentLoaded", () => {
    applyTheme(localGet("aai.theme", window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
    applyLang();
    $("lang-toggle").addEventListener("click", toggleLang);
    $("login-lang").addEventListener("click", toggleLang);
    $("theme-toggle").replaceChildren(icon("theme"));
    $("theme-toggle").addEventListener("click", () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
    $("go-button").addEventListener("click", goTo);
    document.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && S.user) { e.preventDefault(); goTo(); } if (e.key === "Escape") $("app-view").classList.remove("open"); });
    $("scrim").addEventListener("click", () => $("app-view").classList.remove("open"));
    $("sidebar-toggle").addEventListener("click", () => {
      const shell = $("app-view");
      if (window.innerWidth <= 900) shell.classList.toggle("open"); else shell.classList.toggle("collapsed");
    });
    $("user-name").addEventListener("click", () => guarded(window.AAI.account.open));
    $("logout").addEventListener("click", () => guarded(async () => { await api("POST", "/api/auth/logout"); $("login-form").reset(); $("page").replaceChildren(); showLogin(); }));
    $("login-form").addEventListener("submit", (e) => { e.preventDefault(); guarded(async () => {
      $("login-error").textContent = "";
      try {
        const me = await api("POST", "/api/auth/login", { username: $("login-username").value, password: $("login-password").value, code: $("login-code").value, remember: $("login-remember").checked });
        $("login-code-row").classList.add("hidden");
        await enter(me);
      } catch (err) {
        if (err.secondFactor) { $("login-code-row").classList.remove("hidden"); $("login-code").focus(); }
        $("login-error").textContent = err.secondFactor && S.lang === "ar" ? t("ac_code") : err.message;
      } finally { $("login-code").value = ""; }
    }); });
    $("skip-link").addEventListener("click", (e) => { e.preventDefault(); $("page").focus(); });
    window.addEventListener("hashchange", () => { if (S.user) route(); });
    $("login-sso").addEventListener("click", (e) => { e.currentTarget.href = `/api/auth/sso/start${$("login-remember").checked ? "?remember=1" : ""}`; });
    const restore = () => api("GET", "/api/auth/me").then(enter).catch((e) => {
      showLogin();
      if (e.offline) { $("login-error").textContent = e.message; setTimeout(() => { if (!S.user) { $("login-error").textContent = ""; restore(); } }, 5000); } // AAI is starting: the session is still there
    });
    restore();
  });
})();
