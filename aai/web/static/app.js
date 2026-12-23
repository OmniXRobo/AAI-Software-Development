/* AAI Software Development dashboard. Plain JavaScript, no external libraries or CDN (offline).
   All DOM is built with createElement/textContent, never innerHTML with data (XSS-safe).
   Every interactive element has a stable data-testid for Playwright. */
(() => {
  "use strict";
  const S = { user: null, csrf: "", perms: new Set(), lang: localGet("aai.lang", "en"), timers: [] };

  function localGet(k, d) { try { return localStorage.getItem(k) || d; } catch { return d; } }
  function localSet(k, v) { try { localStorage.setItem(k, v); } catch { /* ignore */ } }
  const t = (k) => (window.I18N[S.lang] && window.I18N[S.lang][k]) || window.I18N.en[k] || k;
  const $ = (id) => document.getElementById(id);
  const can = (p) => S.perms.has("*") || S.perms.has(p);

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "testid") el.dataset.testid = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }
  const pill = (status) => h("span", { class: `pill s-${status}` }, status);
  const fmt = (ts) => (ts ? new Date(ts).toLocaleString(S.lang === "ar" ? "ar-AE" : "en-GB") : "");

  async function api(method, path, body) {
    const opts = { method, headers: {}, credentials: "same-origin" };
    if (body instanceof Blob) { opts.headers["Content-Type"] = body.type || "application/octet-stream"; opts.body = body; }
    else if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    if (method !== "GET") opts.headers["X-CSRF-Token"] = S.csrf;
    const r = await fetch(path, opts);
    let data = null;
    try { data = await r.json(); } catch { data = null; }
    if (r.status === 401 && path !== "/api/auth/login") { showLogin(); throw new Error(t("signin")); }
    if (!r.ok) throw new Error((data && (data.detail || data.message)) || `HTTP ${r.status}`);
    return data;
  }
  function toast(msg, isError) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.toggle("hidden", false);
    el.style.background = isError ? "var(--bad)" : "";
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.add("hidden"), 4000);
  }
  async function guarded(fn) { try { await fn(); } catch (e) { toast(e.message, true); } }

  // ---------------- language / theme ----------------
  function applyLang() {
    document.documentElement.lang = S.lang;
    document.documentElement.dir = S.lang === "ar" ? "rtl" : "ltr";
    document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
    $("lang-toggle").textContent = t("lang_toggle");
    $("login-lang").textContent = t("lang_toggle");
  }
  function toggleLang() { S.lang = S.lang === "ar" ? "en" : "ar"; localSet("aai.lang", S.lang); applyLang(); if (S.user) { buildNav(); route(); } }
  function applyTheme(th) { document.documentElement.dataset.theme = th; localSet("aai.theme", th); }

  // ---------------- navigation ----------------
  // [route, i18n key, permission, implemented]
  const MENU = [
    ["g_management", [["command", "management.view", true], ["scorecard", "management.view", true]]],
    ["g_overview", [["dashboard", "dashboard.view", true], ["pipeline", "project.read", true], ["workflow", "project.read", true], ["approvals", "project.read", true]]],
    ["g_delivery", [["projects", "project.read", true], ["applications", "project.read", true], ["graph", "project.read", true], ["requirements", "project.read", true],
      ["reverse", "project.read", true], ["modernization", "project.read", true], ["rules", "project.read", true],
      ["matrix", "project.read", true], ["masterdata", "project.read", true], ["architecture", "project.read", true],
      ["uiux", "project.read", true], ["workspace", "project.read", true], ["technology", "dashboard.view", true],
      ["database", "project.read", true], ["integration", "project.read", true], ["sourcecontrol", "project.read", true],
      ["tfs", "project.read", true], ["cicd", "project.read", true], ["deployments", "project.read", true]]],
    ["g_quality", [["testing", "project.read", true], ["security", "project.read", true], ["performance", "project.read", true],
      ["defects", "project.read", true], ["reports", "management.view", true], ["maps", "project.read", true]]],
    ["g_meetings", [["standup", "project.read", true], ["blockers", "project.read", true], ["identities", "dashboard.view", true],
      ["notifications", "dashboard.view", true]]],
    ["g_ai", [["agents", "dashboard.view", true], ["llm", "dashboard.view", true], ["gpu", "dashboard.view", true],
      ["voice", "task.create", true], ["support", "project.read", true], ["scheduler", "project.read", true]]],
    ["g_admin", [["users", "users.manage", true], ["roles", "users.manage", true], ["audit", "audit.read", true],
      ["settings", "settings.write", true], ["health", "dashboard.view", true], ["backup", "system.control", true],
      ["versions", "dashboard.view", true], ["help", "dashboard.view", true]]],
  ];
  function buildNav() {
    const nav = $("nav");
    nav.replaceChildren();
    for (const [group, items] of MENU) {
      const visible = items.filter(([, perm]) => can(perm));
      if (!visible.length) continue;
      nav.append(h("div", { class: "nav-group" }, t(group)));
      for (const [key, , impl] of visible) {
        nav.append(h("a", { href: `#/${key}`, testid: `nav-${key}`, "data-route": key },
          h("span", {}, t(key)), impl ? null : h("span", { class: "planned" }, t("planned"))));
      }
    }
  }

  const PAGES = {};
  function route() {
    S.timers.forEach(clearInterval); S.timers = [];
    const [key, arg] = (location.hash.replace(/^#\//, "") || "dashboard").split("/");
    document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.route === key));
    $("page-title").textContent = t(key);
    const page = $("page");
    page.replaceChildren();
    $("app-view").classList.remove("open");
    const fn = PAGES[key] || plannedPage;
    guarded(() => fn(page, arg, key));
  }
  function every(ms, fn) {
    let running = false;
    S.timers.push(setInterval(async () => {
      if (running) return;
      running = true; try { await guarded(fn); } finally { running = false; }
    }, ms));
  }

  function plannedPage(page, _arg, key) {
    page.append(h("div", { class: "card", testid: `planned-${key}` }, h("h3", {}, t("planned_title")),
      h("p", { class: "muted" }, t("planned_body"))));
  }

  // ---------------- dashboard ----------------
  PAGES.dashboard = async (page) => {
    let dp = null, dpId = null, lastDashboard = "";
    const render = async () => {
      const d = await api("GET", "/api/dashboard");
      $("kill-indicator").classList.toggle("hidden", !d.kill_switch);
      const candidate = can("project.read") && (d.recent_tasks || []).filter(x => x.agent_id === "autonomous_coding")
        .sort((a,b) => Number(["running","paused","queued"].includes(b.status))-Number(["running","paused","queued"].includes(a.status)) || b.id-a.id)[0];
      if (candidate && candidate.id !== dpId) {
        dpId = candidate.id; dp = window.AAI.developmentProgress.panel("/api/tasks/"+dpId+"/development-progress");
      } else if (!candidate) { dp = null; dpId = null; }
      const signature = JSON.stringify(d);
      if (signature === lastDashboard) { if (dp) await dp.update(); return; }
      lastDashboard = signature;
      const st = d.tasks_by_status || {};
      const stats = [
        ["total_projects", d.projects_total], ["active_projects", d.projects_active], ["running_agents", d.agents_running],
        ["pending_approvals", d.approvals_pending], ["queued", st.queued || 0], ["succeeded", st.succeeded || 0],
        ["failed", st.failed || 0], ["blocked", st.blocked || 0],
        ["agents_available", `${d.agents_available} / ${d.agents_total}`],
        ["audit_ok", d.audit_chain.ok ? `✔ ${d.audit_chain.checked}` : `✖ #${d.audit_chain.broken_at}`],
      ];
      const grid = h("div", { class: "grid", testid: "dashboard-stats" },
        stats.map(([k, v]) => h("div", { class: "card stat", testid: `stat-${k}` }, h("div", { class: "value", dir: "ltr" }, v), h("div", { class: "label" }, t(k)))));
      const recent = h("div", { class: "card" }, h("h3", {}, t("recent_tasks")), taskTable(d.recent_tasks));
      const usage = h("div", { class: "card" }, h("h3", {}, t("llm_usage")),
        d.llm_usage.length ? table(["model_id", "purpose", "calls", "ok_calls", "prompt_tokens", "completion_tokens", "avg_latency_ms"], d.llm_usage)
          : h("p", { class: "empty" }, t("no_data")));
      const perf = d.llm_performance;
      const cols = ["model_id", "purpose", "calls", "ok_calls", "failed_calls", "prompt_tokens", "completion_tokens", "avg_latency_ms"];
      const performance = perf ? h("div", { class: "card", testid: "performance-v102" },
        h("h3", {}, "Model performance since usage tracking began (V" + perf.version + ")"),
        h("p", {}, "Activation: " + (perf.started_at || "not recorded") + " (UTC). Latency averages successful calls only."),
        table(cols, perf.current), h("h3", {}, "Historical / other-version usage (untagged)"),
        table(cols, perf.historical), h("h3", {}, "Inference queues"),
        table(["endpoint", "in_flight", "waiting", "max_concurrency", "configured_max_concurrency"],
              Object.entries(perf.queues || {}).map(([endpoint, q]) => ({endpoint, ...q})))) : null;
      page.replaceChildren(grid, ...(dp ? [dp.el] : []), h("div", { class: "two" }, recent, usage), ...(performance ? [performance] : []));
      if (dp) await dp.update();
    };
    await render();
    every(5000, render);
  };

  function table(cols, rows, onClick, testid) {
    if (!rows || !rows.length) return h("p", { class: "empty" }, t("no_data"));
    return h("div", { class: "table-wrap" }, h("table", { testid },
      h("thead", {}, h("tr", {}, cols.map((c) => h("th", {}, c)))),
      h("tbody", {}, rows.map((r, i) => h("tr", { class: onClick ? "clickable" : "", onclick: onClick ? () => onClick(r) : null, testid: testid ? `${testid}-row-${i}` : null },
        cols.map((c) => h("td", {}, c === "status" ? pill(r[c]) : (typeof r[c] === "object" && r[c] !== null ? JSON.stringify(r[c]) : (r[c] ?? "")))))))));
  }
  function taskTable(rows) {
    return table(["id", "title", "agent_id", "stage", "status", "error"], rows, (r) => { location.hash = `#/workflow/${r.id}`; }, "tasks-table");
  }

  // ---------------- projects ----------------
  PAGES.projects = async (page, arg) => {
    if (arg) return projectDetail(page, Number(arg));
    const projects = await api("GET", "/api/projects");
    if (can("project.create")) {
      const f = h("form", { class: "card", testid: "project-form" }, h("h3", {}, t("new_project")),
        h("div", { class: "two" },
          h("label", {}, h("span", {}, t("name")), h("input", { name: "name", required: true, testid: "project-name" })),
          h("label", {}, h("span", {}, t("scenario")), h("select", { name: "scenario", testid: "project-scenario" },
            ["new_application", "maintenance", "integration", "modernization"].map((s) => h("option", { value: s }, s)))),
          h("label", {}, h("span", {}, t("language")), h("select", { name: "language", testid: "project-language" },
            ["java", "dotnet", "php", "python", "javascript", "typescript", "other"].map((s) => h("option", { value: s }, s)))),
          h("label", {}, h("span", {}, t("mode")), h("select", { name: "automation_mode", testid: "project-mode" },
            ["semi_automatic", "fully_automatic"].map((s) => h("option", { value: s }, s))))),
        (() => { const ta = h("textarea", { name: "description", testid: "project-description" }); return h("div", { class: "field" }, h("label", {}, h("span", {}, t("description")), ta), voiceInput(ta)); })(),
        h("label", {}, h("span", {}, t("source_path")), h("input", { name: "source_path", testid: "project-source-path" })),
        h("label", {}, h("span", {}, t("department")), h("input", { name: "department", testid: "project-department" })),
        h("button", { class: "btn primary", type: "submit", testid: "project-create-button" }, t("create")));
      f.addEventListener("submit", (e) => { e.preventDefault(); guarded(async () => {
        const fd = new FormData(f);
        const p = await api("POST", "/api/projects", { name: fd.get("name"), scenario: fd.get("scenario"), description: fd.get("description"),
          automation_mode: fd.get("automation_mode"), technology: { language: fd.get("language") }, source_path: fd.get("source_path") || null,
          department: fd.get("department") || null });
        location.hash = `#/projects/${p.id}`;
      }); });
      page.append(f);
    }
    page.append(h("div", { class: "card" }, h("h3", {}, t("projects")),
      table(["id", "name", "scenario", "automation_mode", "tasks", "open_tasks", "created_at"], projects, (p) => { location.hash = `#/projects/${p.id}`; }, "projects-table")));
  };

  async function projectDetail(page, pid) {
    const p = await api("GET", `/api/projects/${pid}`);
    const k = p.knowledge;
    page.append(h("div", { class: "card" }, h("h3", {}, `${p.name}`),
      h("p", { class: "muted" }, `${p.scenario} · ${p.automation_mode} · ${JSON.stringify(p.technology)}`),
      h("p", {}, p.description),
      h("p", { class: "muted" }, `Workspace: ${p.workspace}`),
      h("p", {}, `${k.files} files · ${k.lines} lines · ${k.symbols} symbols`),
      can("knowledge.index") ? h("button", { class: "btn", testid: "project-index-button", onclick: () => guarded(async () => {
        const s = await api("POST", `/api/projects/${pid}/index`); toast(JSON.stringify(s)); route(); }) }, t("index_code")) : null));

    const results = h("div");
    const q = h("input", { placeholder: t("search"), testid: "knowledge-search-input" });
    page.append(h("div", { class: "card" }, h("h3", {}, t("search")),
      h("div", { class: "row" }, q,
        h("button", { class: "btn", testid: "knowledge-search-button", onclick: () => guarded(async () => {
          results.replaceChildren(table(["path", "snippet"], await api("GET", `/api/projects/${pid}/search?q=${encodeURIComponent(q.value)}`)));
        }) }, t("search")),
        h("button", { class: "btn", testid: "impact-button", onclick: () => guarded(async () => {
          results.replaceChildren(h("pre", {}, JSON.stringify(await api("GET", `/api/projects/${pid}/impact?symbol=${encodeURIComponent(q.value)}`), null, 2)));
        }) }, t("impact"))), results));

    if (can("task.create")) page.append(await taskForm(pid));
    page.append(h("div", { class: "card" }, h("h3", {}, t("recent_tasks")), taskTable(await api("GET", `/api/tasks?project_id=${pid}`))));
  }

  async function taskForm(pid) {
    const { agents } = await api("GET", "/api/agents");
    const f = h("form", { class: "card", testid: "task-form" }, h("h3", {}, t("new_task")),
      h("div", { class: "two" },
        h("label", {}, h("span", {}, t("title")), h("input", { name: "title", required: true, testid: "task-title" })),
        h("label", {}, h("span", {}, t("agent")), h("select", { name: "agent_id", testid: "task-agent" },
          agents.map((a) => h("option", { value: a.id, disabled: !a.available }, `${a.name}${a.available ? "" : " (needs " + a.missing_adapters.join(", ") + ")"}`))))),
      (() => { const ta = h("textarea", { name: "instructions", testid: "task-instructions" }); return h("div", { class: "field" }, h("label", {}, h("span", {}, t("instructions")), ta), voiceInput(ta)); })(),
      h("label", {}, h("span", {}, t("verify")), h("textarea", { name: "verify", testid: "task-verify" })),
      h("button", { class: "btn primary", type: "submit", testid: "task-create-button" }, t("create")));
    f.addEventListener("submit", (e) => { e.preventDefault(); guarded(async () => {
      const fd = new FormData(f);
      const verify = String(fd.get("verify") || "").split("\n").map((l) => l.trim()).filter(Boolean).map((l) => l.split(/\s+/));
      const task = await api("POST", "/api/tasks", { project_id: pid, title: fd.get("title"), agent_id: fd.get("agent_id"),
        instructions: fd.get("instructions"), verify_commands: verify });
      location.hash = `#/workflow/${task.id}`;
    }); });
    return f;
  }

  // ---------------- live agent workflow ----------------
  const LANES = ["queued", "waiting_approval", "running", "paused", "succeeded", "failed", "blocked", "cancelled", "rejected"];
  // Opening a card draws the page again; the board keeps the place the user scrolled to.
  const boardScroll = { left: 0, lanes: {} };
  PAGES.workflow = async (page, arg) => {
    let selected = arg ? Number(arg) : null;
    let lastEvent = 0, lastLaneSignature = "", lastTaskSignature = "", progress = null, lanesDrawn = false;
    const lanesEl = h("div", { class: "lanes", testid: "workflow-lanes" });
    const laneParts = Object.fromEntries(LANES.map((lane) => [lane, {
      head: h("h3", { id: `lane-head-${lane}` }, lane),
      list: h("div", { class: "lane-list", testid: `lane-list-${lane}`, tabindex: "0", role: "group", "aria-labelledby": `lane-head-${lane}`,
        onscroll: (e) => { if (e.target.isConnected) boardScroll.lanes[lane] = e.target.scrollTop; } }) }]));
    lanesEl.append(...LANES.map((lane) => h("div", { class: "lane", testid: `lane-${lane}` }, laneParts[lane].head, laneParts[lane].list)));
    lanesEl.addEventListener("scroll", () => { if (lanesEl.isConnected) boardScroll.left = lanesEl.scrollLeft; });
    const detail = h("div", { class: "card", testid: "task-detail" }, h("p", { class: "empty" }, t("no_data")));
    const timeline = h("ul", { class: "timeline", testid: "task-timeline" });
    page.append(h("div", { class: "card board" }, lanesEl), detail);

    const renderLanes = async () => {
      const tasks = await api("GET", "/api/tasks");
      const sig = JSON.stringify(tasks.map(x=>[x.id,x.status,x.title,x.error]));
      if(sig===lastLaneSignature)return;
      lastLaneSignature=sig;
      const first = !lanesDrawn;
      lanesDrawn = true;
      for (const lane of LANES) {
        const items = tasks.filter((x) => x.status === lane || (lane === "running" && /requested$/.test(x.status)));
        // Only the cards are replaced, so a refresh leaves each column where the user scrolled it.
        laneParts[lane].head.textContent = `${lane} (${items.length})`;
        laneParts[lane].list.replaceChildren(...items.map((x) => h("div", { class: `task-card${x.id === selected ? " selected" : ""}`, testid: `task-card-${x.id}`,
          onclick: () => { location.hash = `#/workflow/${x.id}`; } },
          h("div", { class: "t" }, `#${x.id} ${x.title}`), h("div", { class: "muted" }, `${x.agent_id} · ${x.stage}`),
          x.error ? h("div", { class: "error" }, x.error.slice(0, 120)) : null)));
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
      const ctl = (a) => h("button", { class: "btn small", testid: `task-${a}-button`, onclick: () => guarded(async () => { await api("POST", `/api/tasks/${selected}/control`, { action: a }); await renderDetail(); }) }, t(a));
      if (can("task.control")) {
        if (["queued", "running"].includes(task.status)) actions.push(ctl("pause"));
        if (task.status === "paused") actions.push(ctl("resume"));
        if (["queued", "running", "waiting_approval", "paused", "failed"].includes(task.status)) actions.push(ctl("cancel"));
        if (["failed", "cancelled", "blocked"].includes(task.status)) actions.push(ctl("retry"));
      }
      const verification = task.result && task.result.verification ? task.result.verification.map((v) =>
        h("div", {}, h("strong", {}, `$ ${v.argv.join(" ")} → exit ${v.exit_code}`), h("pre", {}, v.output))) : [];
      detail.replaceChildren(...[
        h("div", { class: "row" }, h("h3", {}, `#${task.id} ${task.title}`), pill(task.status), ...actions),
        h("p", { class: "muted" }, `${task.agent_id} · ${task.stage} · attempts ${task.attempts}/${task.max_attempts} · model ${task.model_used || "-"}` +
          (task.checkpoint ? ` · checkpoint step ${task.checkpoint.step}` : "")),
        progress ? progress.el : null,
        task.instructions ? h("details", {testid:"task-instructions",open:instructionsOpen}, h("summary", {}, t("instructions")), h("pre", {}, task.instructions)) : null,
        task.result ? h("p", {}, h("strong", {}, "Summary: "), task.result.summary || "", task.result.verified === false ? h("span", { class: "pill danger" }, " not verified") : null) : null,
        task.error ? h("p", { class: "error" }, task.error) : null,
        ...verification,
        h("h3", {}, t("events"), " · " + (S.lang === "ar" ? "الأحدث أولاً" : "Newest first")), timeline].filter(Boolean));
      }
      if(progress)await progress.update();
      const events = await api("GET", `/api/tasks/${selected}/events?after=${lastEvent}`);
      for (const ev of events) {
        lastEvent = ev.id;
        timeline.prepend(eventItem(ev));
      }
    };
    await renderLanes(); await renderDetail();
    every(4000, renderLanes);
    every(3000, renderDetail);
  };

  function eventItem(ev) {
    const d = ev.data || {};
    const parts = [h("span", { class: "kind" }, ev.kind), " ", h("span", { class: "muted" }, fmt(ev.ts))];
    if (ev.kind === "action") parts.push(h("pre", {}, `${d.tool} ${JSON.stringify(d.args)}`));
    else if (ev.kind === "observation") {
      parts.push(" ", pill(d.ok ? "succeeded" : "failed"), h("pre", {}, d.output || ""));
      if (d.data && d.data.diff) parts.push(diffView(d.data.diff));
    } else if (ev.kind === "verification") {
      for (const r of d.results || []) parts.push(h("pre", {}, `$ ${r.argv.join(" ")} → exit ${r.exit_code}\n${r.output}`));
      if (!(d.results || []).length) parts.push(h("span", { class: "pill danger" }, " no verification commands"));
    } else if (Object.keys(d).length) parts.push(h("pre", {}, JSON.stringify(d, null, 1)));
    return h("li", { testid: `event-${ev.id}` }, ...parts);
  }
  function diffView(diff) {
    return h("pre", {}, diff.split("\n").map((l) => h("div", { class: l.startsWith("+") ? "diff-add" : l.startsWith("-") ? "diff-del" : "" }, l)));
  }

  // ---------------- approvals ----------------
  PAGES.approvals = async (page, arg) => {
    if (arg) return approvalDetail(page, Number(arg));
    const rows = await api("GET", "/api/approvals");
    page.append(h("div", { class: "card" }, table(["id", "title", "stage", "status", "requested_by", "requested_at"], rows,
      (a) => { location.hash = `#/approvals/${a.id}`; }, "approvals-table")));
  };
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
      const r = await api("POST", `/api/approvals/${aid}/decide`, { decision: d, artifact_sha: a.artifact_hash, comment: comment.value });
      toast(`${d}: ${r.status}`); route();
    });
    page.append(h("div", { class: "card" }, h("div", { class: "row" }, h("h3", {}, a.title), pill(a.status)),
      h("p", { class: "muted" }, `stage ${a.stage} · requested by ${a.requested_by} · ${fmt(a.requested_at)}`),
      h("p", { class: "muted" }, `artifact ${a.artifact_ref} · sha256 ${a.artifact_hash.slice(0, 16)}…` +
        (a.current_sha && a.current_sha !== a.artifact_hash ? " · CHANGED since request" : "")),
      a.artifact ? h("pre", {}, JSON.stringify(a.artifact, null, 2)) : null,
      a.criteria_tree && a.criteria_tree.stories.length ? h("div", {}, h("h4", {}, t("ac_title")), criteriaTree(a.criteria_tree)) : null,
      (a.documents || []).map((d) => h("div", { testid: "approval-document" }, h("h4", {}, d.path), h("pre", {}, d.content),
        d.truncated ? h("p", { class: "muted" }, "…") : null)),
      table(["username", "role", "decision", "comment", "ts"], a.decisions),
      a.status === "pending" && can("approval.decide") ? h("div", {},
        h("label", {}, h("span", {}, t("comment")), comment),
        h("div", { class: "row" }, h("button", { class: "btn primary", testid: "approve-button", onclick: () => decide("approve") }, t("approve")),
          h("button", { class: "btn danger", testid: "reject-button", onclick: () => decide("reject") }, t("reject")))) : null,
      a.status === "pending" && can("task.create") ? h("button", { class: "btn small", testid: "approval-remind", onclick: () => guarded(async () => {
        const r = await api("POST", `/api/approvals/${aid}/remind`); toast(`Reminder ${r.status}: ${r.recipients.join(", ")}`); }) }, "E-mail reminder to approvers") : null));
  }

  // ---------------- business rules / data matrix / workspace ----------------
  async function projectPicker(page, onPick) {
    const projects = await api("GET", "/api/projects");
    const sel = h("select", { testid: "project-picker" }, projects.map((p) => h("option", { value: p.id }, p.name)));
    const body = h("div");
    sel.addEventListener("change", () => guarded(() => onPick(Number(sel.value), body)));
    page.append(h("div", { class: "card row" }, h("span", {}, t("projects")), sel), body);
    if (projects.length) await onPick(Number(sel.value), body);
    else body.append(h("p", { class: "empty" }, t("no_data")));
  }
  PAGES.rules = (page) => projectPicker(page, async (pid, body) => {
    const { rules, conflicts } = await api("GET", `/api/projects/${pid}/rules`);
    body.replaceChildren(
      conflicts.length ? h("div", { class: "notice" }, `Possible duplicates: ${JSON.stringify(conflicts)}`) : "",
      h("div", { class: "card" }, h("div", { class: "table-wrap" }, h("table", { testid: "rules-table" },
        h("thead", {}, h("tr", {}, ["rule_key", "version", "name", "description", "source", "status", ""].map((c) => h("th", {}, c)))),
        h("tbody", {}, rules.map((r) => h("tr", {}, h("td", {}, r.rule_key), h("td", {}, r.version), h("td", {}, r.name), h("td", {}, r.description),
          h("td", {}, r.source), h("td", {}, pill(r.status)),
          h("td", {}, r.status === "draft" ? h("button", { class: "btn small", testid: `rule-approve-${r.id}`, onclick: () => guarded(async () => {
            await api("POST", `/api/rules/${r.id}/status`, { status: "approved" }); route(); }) }, t("approve")) : null))))))));
  });
  PAGES.matrix = (page) => projectPicker(page, async (pid, body) => {
    const m = await api("GET", `/api/projects/${pid}/matrix`);
    body.replaceChildren(h("div", { class: "card" }, h("h3", {}, "Cascade order"), h("pre", {}, JSON.stringify(m.order, null, 2)),
      table(["screen", "field", "parent_fields", "body", "status"], m.rows, null, "matrix-table")));
  });
  PAGES.workspace = (page) => projectPicker(page, async (pid, body) => {
    body.replaceChildren(await taskForm(pid), h("div", { class: "card" }, taskTable(await api("GET", `/api/tasks?project_id=${pid}`))));
  });

  PAGES.scheduler = (page) => projectPicker(page, async (pid, body) => {
    const rows = await api("GET", `/api/schedules?project_id=${pid}`);
    const parts = [];
    if (can("task.create")) {
      const { agents } = await api("GET", "/api/agents");
      const f = h("form", { class: "card", testid: "schedule-form" }, h("h3", {}, t("new_schedule")),
        h("div", { class: "two" },
          h("label", {}, h("span", {}, t("name")), h("input", { name: "name", required: true, testid: "schedule-name" })),
          h("label", {}, h("span", {}, t("interval_minutes")), h("input", { name: "interval", type: "number", min: "5", value: "1440", required: true, testid: "schedule-interval" })),
          h("label", {}, h("span", {}, t("title")), h("input", { name: "title", required: true, testid: "schedule-title" })),
          h("label", {}, h("span", {}, t("agent")), h("select", { name: "agent_id", testid: "schedule-agent" },
            agents.map((a) => h("option", { value: a.id, disabled: !a.available }, a.name))))),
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
      parts.push(f);
    }
    const list = rows.length ? h("div", { class: "table-wrap" }, h("table", { testid: "schedules-table" },
      h("thead", {}, h("tr", {}, ["id", "name", "interval_minutes", "agent", "next_run_at", "last_run_at", "last_task", ""].map((c) => h("th", {}, c)))),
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
        h("thead", {}, h("tr", {}, ["id", "summary", "contact", "status", "created_by", "created_at", ""].map((c) => h("th", {}, c)))),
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

  // ---------------- delivery pipeline (request -> production) ----------------
  PAGES.pipeline = (page, arg) => projectPicker(page, async (pid, body) => {
    const list = await api("GET", `/api/pipelines?project_id=${pid}`);
    const parts = [];
    const active = list.find((p) => !["completed", "cancelled"].includes(p.status));
    if (!active && can("task.create")) {
      const req = h("textarea", { rows: 6, testid: "pipeline-request", placeholder: t("pipeline_request_hint") });
      parts.push(h("div", { class: "card", testid: "pipeline-start" }, h("h3", {}, t("start_pipeline")),
        h("p", { class: "muted" }, t("pipeline_intro")), voiceInput(req), req,
        h("div", { class: "row" }, h("button", { class: "btn primary", testid: "pipeline-start-button", onclick: () => guarded(async () => {
          await api("POST", "/api/pipelines", { project_id: pid, request: req.value }); route(); }) }, t("start_pipeline")))));
    }
    const chosen = list.find((p) => String(p.id) === String(arg)) || active || list[0];
    if (chosen) parts.push(await pipelineView(chosen.id));
    if (list.length > 1) parts.push(h("div", { class: "card" }, h("h3", {}, t("history")),
      table(["id", "title", "status", "cycle", "created_at"], list, (p) => { location.hash = `#/pipeline/${p.id}`; }, "pipelines-table")));
    body.replaceChildren(...parts);
    if (chosen && !["completed", "cancelled"].includes(chosen.status)) {
      every(5000, async () => { const fresh = await pipelineView(chosen.id); const old = document.querySelector("[data-testid=pipeline-view]");
        if (old && !old.contains(document.activeElement)) old.replaceWith(fresh); });
    }
  });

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
      const ev = s.evidence || {};
      const facts = [];
      if (s.task_id) facts.push(h("a", { href: `#/workflow/${s.task_id}` }, `${t("task")} #${s.task_id}`));
      if (ev.artifact) facts.push(h("code", {}, ev.artifact));
      if (ev.mapping) facts.push(`TFS: ${Object.keys(ev.mapping).length}`);
      if (ev.url) facts.push(h("a", { href: ev.url, target: "_blank", rel: "noopener" }, ev.url));
      if (ev.p95_ms !== undefined) facts.push(`p95 ${ev.p95_ms} ms · ${ev.throughput_rps} req/s · errors ${(ev.error_rate * 100).toFixed(1)}%`);
      if (ev.verdict) facts.push(`verdict ${ev.verdict}`);
      return h("li", { class: s === firstOpen ? "current" : "", testid: `stage-${s.key}` },
        h("div", { class: "head" }, h("span", { class: "n" }, s.seq + 1), h("strong", {}, s.title), pill(s.status), facts.length ? h("span", { class: "muted" }, ...facts.flatMap((x, i) => (i ? [" · ", x] : [x]))) : null),
        s.message ? h("p", { class: "msg" }, s.message) : null, acts.length ? h("div", { class: "act" }, ...acts) : null);
    };
    const acTree = await api("GET", `/api/pipelines/${id}/criteria`);
    const screens = await api("GET", `/api/pipelines/${id}/screens`);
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
    const ver = await api("GET", `/api/pipelines/${id}/verification`);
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
    return h("div", { testid: "pipeline-view" },
      h("div", { class: "card" }, h("div", { class: "row" }, h("h3", {}, `#${p.id} ${p.title}`), pill(p.status), h("span", { class: "muted" }, `${t("cycle")} ${p.cycle}`),
        !["completed", "cancelled"].includes(p.status) ? h("button", { class: "btn small", testid: "pipeline-cancel", onclick: () => post("cancel", {}) }, t("cancel_pipeline")) : null),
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
      ["api_version", "text", "5.0"], ["criteria_type", "text", "optional: work item type for acceptance criteria (empty = detect, none = off)"], ["allow_write", "checkbox"], ["verify_tls", "checkbox", true]],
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
  async function integrationPage(page, fixedKind) {
    const [data, projects] = await Promise.all([api("GET", "/api/connections"), api("GET", "/api/projects")]);
    const rows = data.connections.filter((c) => !fixedKind || c.kind === fixedKind);
    page.append(h("div", { class: "card", testid: "adapter-status" }, h("h3", {}, t("adapters")),
      Object.entries(data.adapters).filter(([k]) => !fixedKind || KIND_ADAPTER[fixedKind] === k).map(([k, v]) =>
        h("p", {}, h("strong", {}, k), " ", pill(v.available ? "available" : "unavailable"), " ", h("span", { class: "muted" }, v.reason))),
      h("p", { class: "muted" }, `${t("secret_backend")}: ${data.secret_backend}`)));
    if (can("integrations.manage")) {
      const kindSel = h("select", { name: "kind", testid: "conn-kind" }, (fixedKind ? [fixedKind] : ["web_app", "tfs", "database", "deploy_target", "smtp", "ci_server", "message_broker"]).map((k) => h("option", { value: k }, k)));
      const fields = h("div", { class: "two" });
      const renderFields = () => {
        fields.replaceChildren(...CONN_FIELDS[kindSel.value].map(([name, type, hint]) => h("label", {}, h("span", {}, name),
          Array.isArray(type) ? h("select", { name: `cfg_${name}`, testid: `conn-${name}`, title: hint || "" }, type.map((o) => h("option", { value: o }, o || "default")))
            : type === "checkbox" ? h("input", { type: "checkbox", name: `cfg_${name}`, checked: hint === true, testid: `conn-${name}` })
              : h("input", { name: `cfg_${name}`, placeholder: hint, testid: `conn-${name}` }))));
      };
      kindSel.addEventListener("change", renderFields); renderFields();
      const f = h("form", { class: "card", testid: "connection-form" }, h("h3", {}, t("new_connection")),
        h("div", { class: "two" },
          h("label", {}, h("span", {}, "kind"), kindSel),
          h("label", {}, h("span", {}, t("name")), h("input", { name: "name", required: true, testid: "conn-name" })),
          h("label", {}, h("span", {}, t("projects")), h("select", { name: "project_id", testid: "conn-project" },
            h("option", { value: "" }, t("all_projects")), projects.map((p) => h("option", { value: p.id }, p.name)))),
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
      page.append(f);
    }
    const pname = (id) => (id ? (projects.find((p) => p.id === id) || {}).name || `#${id}` : t("all_projects"));
    page.append(h("div", { class: "card" }, h("h3", {}, t("connections")), rows.length ? h("div", { class: "table-wrap" }, h("table", { testid: "connections-table" },
      h("thead", {}, h("tr", {}, ["id", "kind", "name", "project", "target", "secret", "last_test", ""].map((c) => h("th", {}, c)))),
      h("tbody", {}, rows.map((c) => h("tr", { testid: `conn-row-${c.id}` }, h("td", {}, c.id), h("td", {}, c.kind), h("td", {}, c.name), h("td", {}, pname(c.project_id)),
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
            await api("DELETE", `/api/connections/${c.id}`); route(); }) }, t("delete"))] : null)))))) : h("p", { class: "empty" }, t("no_data"))));
  }
  async function emailPanel(page) {
    const to = h("input", { placeholder: "you@company.local", testid: "email-test-to" });
    const log = await api("GET", "/api/email/log").catch(() => []);
    page.append(h("div", { class: "card", testid: "email-panel" }, h("h3", {}, "E-mail"),
      h("p", { class: "muted small" }, "Internal e-mail through the SMTP connection: approval requests go to the authorised approvers, and notifications are copied to users who have an e-mail address (Users page). Links need sign-in; an e-mail can never approve by itself."),
      h("div", { class: "row" }, to, h("button", { class: "btn", testid: "email-test-send", onclick: () => guarded(async () => {
        const r = await api("POST", "/api/email/test", { to: to.value }); toast(`E-mail ${r.status}`); route(); }) }, "Send test e-mail")),
      table(["ts", "kind", "recipients", "subject", "status", "error", "actor"], log.map((r) => ({ ...r, ts: fmt(r.ts) })), null, "email-log")));
  }
  const FN_EXAMPLE = { name: "driver_trips", description: "Trips of a driver", risk: "read", kind: "http", connection: "fleet-app",
    method: "GET", path: "/api/drivers/{driver}/trips", auth: "bearer", params: { driver: { type: "string", pattern: "[0-9]{1,8}", required: true } } };
  async function functionsPanel(page) {
    const projects = await api("GET", "/api/projects");
    if (!projects.length) return;
    const sel = h("select", { testid: "fn-project" }, projects.map((p) => h("option", { value: p.id }, p.name)));
    const body = h("div", {});
    const editor = h("textarea", { rows: 10, testid: "fn-editor" }, JSON.stringify(FN_EXAMPLE, null, 2));
    const render = () => guarded(async () => {
      const d = await api("GET", `/api/projects/${sel.value}/functions`);
      body.replaceChildren(
        d.functions.length ? h("div", { class: "table-wrap" }, h("table", { testid: "fn-table" },
          h("thead", {}, h("tr", {}, ["name", "risk", "kind", "target", "enabled", ""].map((c) => h("th", {}, c)))),
          h("tbody", {}, d.functions.map((fn) => h("tr", {}, h("td", {}, h("b", {}, fn.name), h("div", { class: "small muted" }, fn.description)),
            h("td", {}, pill(fn.risk === "change" ? "needs approval" : "read")), h("td", {}, fn.kind),
            h("td", { class: "small" }, fn.kind === "http" ? `${fn.method} ${fn.connection}${fn.path}` : (fn.command || []).join(" ")),
            h("td", {}, fn.enabled ? "yes" : "no"),
            h("td", {}, h("button", { class: "btn small", onclick: () => guarded(async () => { await api("PATCH", `/api/functions/${fn.id}`, { enabled: !fn.enabled }); render(); }) }, fn.enabled ? t("disable") : t("enable")),
              h("button", { class: "btn small", onclick: () => guarded(async () => { await api("DELETE", `/api/functions/${fn.id}`); render(); }) }, t("delete")))))))) : h("p", { class: "empty" }, t("no_data")),
        h("details", {}, h("summary", {}, "Recent calls"), table(["ts", "name", "params", "actor", "status", "code", "approval_id"], d.calls.map((c) => ({ ...c, ts: fmt(c.ts) })), null, "fn-calls")));
    });
    sel.addEventListener("change", render);
    page.append(h("div", { class: "card", testid: "functions-panel" }, h("h3", {}, "Business functions (AI Application Operations Agent)"),
      h("p", { class: "muted small" }, "The only operations the agent may run on a delivered application. Read functions run directly; change functions run only after another person approves that exact call. Parameters are checked against the types, patterns and lists below and are never passed to a shell."),
      h("div", { class: "row" }, h("span", {}, t("projects")), sel), body,
      h("details", {}, h("summary", { testid: "fn-new" }, "Register a function"), editor,
        h("button", { class: "btn primary", testid: "fn-save", onclick: () => guarded(async () => {
          await api("POST", `/api/projects/${sel.value}/functions`, JSON.parse(editor.value)); toast(t("saved")); render(); }) }, t("save")))));
    render();
  }
  PAGES.integration = async (page) => {
    await integrationPage(page, null);
    if (can("integrations.manage")) { await emailPanel(page); await functionsPanel(page); }
  };
  PAGES.tfs = (page) => integrationPage(page, "tfs");
  PAGES.database = (page) => integrationPage(page, "database");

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
      h("h3", {}, `${agents.length - off.length} of ${agents.length} agents available`),
      off.length ? [h("p", { class: "muted small" }, "These agents need a connection to a real system before they can work. AAI does not pretend to have one."),
        h("div", { class: "table-wrap" }, h("table", { testid: "agents-unavailable" },
          h("thead", {}, h("tr", {}, ["Agent", "Needs", "Status", ""].map((c) => h("th", {}, c)))),
          h("tbody", {}, off.map((a) => h("tr", {}, h("td", {}, a.name),
            h("td", {}, a.missing_adapters.map((m) => (ADAPTER_SETUP[m] || [m])[0]).join("; ")),
            h("td", { class: "small muted" }, a.missing_adapters.map((m) => (conns.adapters[m] || {}).reason || "not built in this version").join("; ")),
            h("td", {}, (() => { const link = (ADAPTER_SETUP[a.missing_adapters[0]] || [])[1];
              return link && can("integrations.manage") ? h("a", { class: "btn small", href: link, testid: `agent-setup-${a.id}` }, "Set up") : ""; })()))))))]
        : h("p", {}, "Every agent has what it needs.")));
    page.append(h("div", { class: "card" }, table(["id", "name", "stage", "profile", "model_purpose", "available", "missing_adapters", "version"], agents, null, "agents-table")),
      h("div", { class: "card" }, h("h3", {}, "Tools"), table(["name", "mode", "description"], tools)));
  };
  PAGES.llm = async (page) => {
    const d = await api("GET", "/api/llm");
    page.append(h("div", { class: "card" }, h("h3", {}, "Endpoints"),
      table(["endpoint", "kind", "base_url", "ok", "models", "missing_models", "error", "latency_ms"], d.health, null, "llm-health")));
    page.append(h("div", { class: "card" }, h("h3", {}, t("llm_usage")), table(["model_id", "purpose", "calls", "ok_calls", "prompt_tokens", "completion_tokens", "avg_latency_ms"], d.usage)));
    if (can("llm.manage")) {
      const purpose = h("input", { value: "default", testid: "llm-test-purpose" });
      const out = h("pre", { testid: "llm-test-output" });
      const cfg = h("textarea", { testid: "llm-config-editor", rows: 18 }, JSON.stringify(d.config, null, 2));
      page.append(h("div", { class: "card" }, h("h3", {}, t("test_model")), h("div", { class: "row" }, purpose,
        h("button", { class: "btn", testid: "llm-test-button", onclick: () => guarded(async () => {
          out.textContent = JSON.stringify(await api("POST", "/api/llm/test", { purpose: purpose.value }), null, 2); }) }, t("test_model"))), out),
        h("div", { class: "card" }, h("h3", {}, "Configuration (endpoints, models, routes)"), cfg,
          h("button", { class: "btn primary", testid: "llm-config-save", onclick: () => guarded(async () => {
            await api("PUT", "/api/llm", JSON.parse(cfg.value)); toast("Saved"); route(); }) }, t("save"))));
    }
  };
  PAGES.gpu = async (page) => {
    const render = async () => {
      const d = await api("GET", "/api/system/health");
      page.replaceChildren(h("div", { class: "card" }, h("h3", {}, "GPU"),
        d.gpu.available ? table(["name", "utilization_pct", "memory_used_mb", "memory_total_mb", "temperature_c"], d.gpu.gpus, null, "gpu-table") : h("p", { class: "muted" }, d.gpu.note)),
        h("div", { class: "card" }, h("h3", {}, "Resources"), h("pre", {}, JSON.stringify(d.resources, null, 2))));
    };
    await render(); every(5000, render);
  };
  PAGES.technology = async (page) => {
    page.append(h("p", { class: "muted" }, "Detecting installed tools by running them…"));
    const d = await api("GET", "/api/system/prerequisites");
    page.replaceChildren(h("div", { class: "card" }, h("h3", {}, "System"), h("pre", {}, JSON.stringify(d.system))),
      h("div", { class: "card" }, h("h3", {}, "Prerequisites"), table(["name", "category", "status", "version", "path", "reason", "resolution"], d.items, null, "prereq-table"),
        h("button", { class: "btn", testid: "prereq-recheck", onclick: () => route() }, t("refresh"))),
      h("div", { class: "card" }, h("h3", {}, "LLM endpoints"), table(["id", "url", "reachable", "error"], d.llm_endpoints)),
      h("div", { class: "card", testid: "prereq-voice" }, h("h3", {}, "Offline voice components"),
        table(["name", "kind", "status", "required_version", "installed_version", "license", "install"], d.voice || [], null, "prereq-voice-table"),
        h("p", { class: "muted small" }, "Voice resource packages (models too large for the core installer) are imported on the Voice Command Center page or with: aai voice-import <file.zip>")));
  };

  // ---------------- admin ----------------
  PAGES.health = async (page) => {
    const d = await api("GET", "/api/system/health");
    page.append(h("div", { class: "card" }, h("pre", { testid: "health-json" }, JSON.stringify(d, null, 2))));
    if (can("system.control")) page.append(h("div", { class: "card row" },
      h("button", { class: d.kill_switch ? "btn primary" : "btn danger", testid: "kill-switch-button", onclick: () => guarded(async () => {
        await api("POST", "/api/system/kill-switch", { on: !d.kill_switch }); route(); }) }, d.kill_switch ? t("kill_off") : t("kill_on"))));
  };
  PAGES.backup = async (page) => {
    const out = h("pre");
    page.append(h("div", { class: "card" }, h("button", { class: "btn primary", testid: "backup-button", onclick: () => guarded(async () => {
      out.textContent = JSON.stringify(await api("POST", "/api/system/backup"), null, 2); }) }, t("backup_now")), out,
      h("p", { class: "muted" }, "Restore runs offline with the service stopped: aai restore <file>")));
  };
  PAGES.users = async (page) => {
    const d = await api("GET", "/api/users");
    const f = h("form", { class: "card", testid: "user-form" }, h("h3", {}, t("users")),
      h("div", { class: "two" }, h("label", {}, h("span", {}, t("username")), h("input", { name: "username", required: true, testid: "user-username" })),
        h("label", {}, h("span", {}, "Temporary password"), h("input", { name: "password", type: "password", required: true, testid: "user-password" })),
        h("label", {}, h("span", {}, "Roles"), h("select", { name: "roles", multiple: true, testid: "user-roles" }, Object.keys(d.roles).map((r) => h("option", { value: r }, r)))),
        h("label", {}, h("span", {}, "Project ids (comma separated)"), h("input", { name: "projects", testid: "user-projects" })),
        h("label", {}, h("span", {}, "E-mail"), h("input", { name: "email", type: "email", testid: "user-email" }))),
      h("button", { class: "btn primary", type: "submit", testid: "user-create-button" }, t("create")));
    f.addEventListener("submit", (e) => { e.preventDefault(); guarded(async () => {
      const fd = new FormData(f);
      await api("POST", "/api/users", { username: fd.get("username"), password: fd.get("password"), roles: fd.getAll("roles"), email: fd.get("email") || null,
        projects: String(fd.get("projects") || "").split(",").map((x) => x.trim()).filter(Boolean).map(Number) });
      route();
    }); });
    const emailIn = h("input", { type: "email", testid: "user-email-edit", placeholder: "name@company.local" });
    const deptIn = h("input", { testid: "user-department-edit", placeholder: t("department") });
    const groupsIn = h("input", { testid: "user-groups-edit", placeholder: t("groups_hint") });
    let picked = null;
    const who = h("b", {}, "—");
    const setEmail = (u) => { picked = u; who.textContent = u.username; emailIn.value = u.email || ""; deptIn.value = u.department || "";
      groupsIn.value = (u.groups || []).join(", "); emailIn.focus(); };
    page.append(f, h("div", { class: "card" }, h("p", { class: "muted small" }, t("user_edit_hint")),
      h("div", { class: "row" }, who, emailIn, deptIn, groupsIn, h("button", { class: "btn small", testid: "user-email-save", onclick: () => guarded(async () => {
        if (!picked) return; await api("PATCH", `/api/users/${picked.id}`, { email: emailIn.value, department: deptIn.value,
          groups: groupsIn.value.split(",").map((x) => x.trim()).filter(Boolean) }); toast(t("saved")); route(); }) }, t("save"))),
      table(["id", "username", "email", "roles", "department", "groups", "projects", "active", "last_login_at", "locked_until"], d.users, setEmail, "users-table")));
  };
  PAGES.roles = async (page) => {
    const d = await api("GET", "/api/users");
    page.append(h("div", { class: "card" }, h("h3", {}, "Permission matrix"),
      table(["role", "permissions"], Object.entries(d.roles).map(([role, perms]) => ({ role, permissions: perms.join(", ") })), null, "permission-matrix")),
      h("div", { class: "card" }, h("h3", {}, "Approvers per stage"),
        table(["stage", "roles"], Object.entries(d.stage_approvers).map(([stage, roles]) => ({ stage, roles: roles.join(", ") })))));
    if (can("users.manage")) page.append(await accessPoliciesCard(Object.keys(d.roles)));
  };
  // record-level and field-level access policies
  async function accessPoliciesCard(roles) {
    const d = await api("GET", "/api/access-policies");
    const res = h("select", { testid: "policy-resource" }, Object.keys(d.resources).map((r) => h("option", { value: r }, r)));
    const roleSel = h("select", { multiple: true, testid: "policy-roles" }, roles.filter((r) => r !== "administrator").map((r) => h("option", { value: r }, r)));
    const field = h("select", { testid: "policy-field" });
    const value = h("input", { testid: "policy-value", list: "policy-refs", placeholder: "$user.groups, $user.department, $user.username or a value" });
    const hidden = h("input", { testid: "policy-hidden", placeholder: t("policy_hidden_hint") });
    const desc = h("input", { testid: "policy-description", placeholder: t("description") });
    const fill = () => field.replaceChildren(h("option", { value: "" }, t("policy_no_condition")), ...d.resources[res.value].map((x) => h("option", { value: x }, x)));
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
      d.policies.length ? h("table", { class: "table", testid: "policies-table" }, h("thead", {}, h("tr", {}, ["id", "resource", "roles", "condition", "hidden_fields", "description", "enabled", ""].map((c) => h("th", {}, c)))),
        h("tbody", {}, rows.map((p) => h("tr", {}, h("td", {}, p.id), h("td", {}, p.resource), h("td", {}, p.roles), h("td", {}, p.condition), h("td", {}, p.hidden_fields),
          h("td", {}, p.description), h("td", {}, p.enabled ? "\u2714" : "\u2014"),
          h("td", {}, h("button", { class: "btn small", testid: `policy-toggle-${p.id}`, onclick: () => guarded(async () => {
            await api("POST", `/api/access-policies/${p.id}/enabled`, { enabled: !p.enabled }); route(); }) }, p.enabled ? t("disable") : t("enable")),
            h("button", { class: "btn small", testid: `policy-delete-${p.id}`, onclick: () => guarded(async () => {
              await api("DELETE", `/api/access-policies/${p.id}`); route(); }) }, t("delete"))))))) : h("p", { class: "muted" }, t("no_data")));
  }
  PAGES.audit = async (page) => {
    const d = await api("GET", "/api/audit");
    page.append(h("div", { class: d.chain.ok ? "card" : "card notice" }, d.chain.ok ? `${t("audit_ok")} (${d.chain.checked})` : `Audit chain broken at record ${d.chain.broken_at}`),
      h("div", { class: "card" }, table(["id", "ts", "actor", "actor_type", "action", "target", "result", "details"], d.records, null, "audit-table")));
  };
  PAGES.settings = async (page) => {
    const d = await api("GET", "/api/settings");
    const ed = h("textarea", { rows: 24, testid: "settings-editor" }, JSON.stringify(d, null, 2));
    page.append(h("div", { class: "card" }, h("p", { class: "muted" }, "Secrets are not stored here; values with secret-like keys are rejected."), ed,
      h("button", { class: "btn primary", testid: "settings-save", onclick: () => guarded(async () => {
        await api("PATCH", "/api/settings", JSON.parse(ed.value)); toast("Saved"); }) }, t("save"))));
  };
  PAGES.help = async (page) => {
    page.append(h("div", { class: "card" }, h("h3", {}, t("help")),
      h("p", {}, "Documentation is installed with AAI in the docs folder: INSTALLATION_GUIDE.md, ARCHITECTURE.md, IMPLEMENTATION_STATUS.md, KNOWN_LIMITATIONS.md."),
      h("p", {}, "Workflow: create a project → index its source → create agent tasks with verification commands → approve gated stages → watch execution evidence on Agent Workflow.")));
  };

  // ---------------- session ----------------
  function showLogin() {
    $("app-view").classList.add("hidden");
    $("login-view").classList.remove("hidden");
    api("GET", "/api/health").then((d) => {
      $("setup-hint").classList.toggle("hidden", !d.setup_required);
      const sso = $("login-sso");
      if (sso && d.sign_in) { sso.classList.toggle("hidden", !d.sign_in.sso); sso.textContent = d.sign_in.sso_label || "Single sign-on"; }
    }).catch(() => {});
  }
  async function enter(me) {
    S.user = me.user; S.csrf = me.csrf; S.perms = new Set(me.permissions);
    $("user-name").textContent = me.user.display_name;
    api("GET", "/api/health").then(d => { $("user-name").textContent = me.user.display_name + " · AAI V" + d.version; }).catch(() => {});
    $("login-view").classList.add("hidden");
    $("app-view").classList.remove("hidden");
    if (me.user.must_change_password) return changePassword();
    buildNav(); route();
  }
  function changePassword() {
    const page = $("page");
    const cur = h("input", { type: "password", testid: "pw-current" }), nw = h("input", { type: "password", testid: "pw-new" });
    page.replaceChildren(h("div", { class: "card" }, h("h3", {}, "Choose a new password"),
      h("label", {}, h("span", {}, "Current"), cur), h("label", {}, h("span", {}, "New (12+ characters, mixed)"), nw),
      h("button", { class: "btn primary", testid: "pw-save", onclick: () => guarded(async () => {
        await api("POST", "/api/auth/password", { current_password: cur.value, new_password: nw.value }); showLogin(); }) }, t("save"))));
  }

  // Shared helpers for feature modules loaded after this file (standup.js).
  window.AAI = { h, api, t, pill, fmt, toast, guarded, table, projectPicker, voiceInput, can, every, route, PAGES, S, taskForm, taskTable };

  document.addEventListener("DOMContentLoaded", () => {
    applyTheme(localGet("aai.theme", window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
    applyLang();
    $("lang-toggle").addEventListener("click", toggleLang);
    $("login-lang").addEventListener("click", toggleLang);
    $("theme-toggle").addEventListener("click", () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
    $("sidebar-toggle").addEventListener("click", () => {
      const shell = $("app-view");
      if (window.innerWidth <= 900) shell.classList.toggle("open"); else shell.classList.toggle("collapsed");
    });
    $("logout").addEventListener("click", () => guarded(async () => { await api("POST", "/api/auth/logout"); showLogin(); }));
    $("login-form").addEventListener("submit", (e) => { e.preventDefault(); guarded(async () => {
      $("login-error").textContent = "";
      try {
        await enter(await api("POST", "/api/auth/login", { username: $("login-username").value, password: $("login-password").value }));
      } catch (err) { $("login-error").textContent = err.message; }
    }); });
    window.addEventListener("hashchange", () => { if (S.user) route(); });
    setInterval(() => { if (S.user) api("GET", "/api/heartbeat").catch(() => {}); }, 60000);
    api("GET", "/api/auth/me").then(enter).catch(showLogin);
  });
})();
