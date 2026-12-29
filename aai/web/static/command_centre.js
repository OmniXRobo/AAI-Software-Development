/* The dashboard as a command centre: how far every delivery is, what waits for a person, what the agents do now, quality,
   releases, the health of AAI and the trend of the last two weeks. All numbers come from records of this installation. */
(() => {
  "use strict";
  const { $, h, api, t, label, num, fmt, ago, icon, pill, empty, table, can, rowOpens, projectScope, taskTable, navCount, every, PAGES, ALL_PROJECTS, liveBox, S } = window.AAI;

  Object.assign(window.I18N.en, {
    hq_deliveries: "Projects and deliveries", hq_progress: "Progress", hq_step: "Current step", hq_tests: "Tests", hq_left: "Work left", hq_released: "Released to",
    hq_no_delivery: "No delivery started", hq_start: "Start", hq_open: "Open", hq_auto: "Full Auto", hq_done: "Finished", hq_not_yet: "not run yet", hq_unknown: "not measured yet",
    held_back: "Held back", hq_aside: "{n} set aside", hq_quality: "Quality", hq_defects: "Open defects", hq_security: "Open security findings", hq_no_scan: "No security scan yet", hq_none: "None",
    hq_speed: "Load test", hq_speed_is: "95 of 100 answers within {n} ms",
    hq_coverage: "Requirements built and proven", hq_no_coverage: "Shown after the first verification of a delivery", hq_system: "System health", hq_models: "AI models", hq_checking: "checking",
    hq_unreachable: "not reachable", hq_reachable: "reachable", hq_agents: "Agents", hq_agents_on: "ready to work", hq_agents_off: "paused by an administrator", hq_workers_off: "no worker is running", hq_disk: "Free disk space",
    hq_audit: "Audit record", hq_audit_ok: "complete, {n} entries", hq_audit_bad: "damaged at entry {n}", hq_answer: "Model answer time (24 h)", hq_calls: "{n} calls, {f} failed", hq_no_calls: "no calls",
    hq_trend: "Tasks finished in the last 14 days", hq_succeeded: "Succeeded", hq_failed: "Failed", hq_no_trend: "No task was finished in the last 14 days.", hq_as_table: "Show as a table", hq_day: "Day",
    hq_min: "about {n} min", hq_hours: "about {n} h", hq_seconds: "{n} s", hq_tps: "{n} tokens per second", hq_more: "{n} more", hq_team_tasks: "{a} of {b} tasks finished", hq_team_stuck: "{n} blocked or failed",
  });
  Object.assign(window.I18N.ar, {
    hq_deliveries: "المشاريع وعمليات التسليم", hq_progress: "التقدم", hq_step: "الخطوة الحالية", hq_tests: "الاختبارات", hq_left: "العمل المتبقي", hq_released: "أُطلق إلى",
    hq_no_delivery: "لم يبدأ التسليم", hq_start: "بدء", hq_open: "فتح", hq_auto: "تلقائي بالكامل", hq_done: "مكتمل", hq_not_yet: "لم تُشغّل بعد", hq_unknown: "لم يُقَس بعد",
    held_back: "موقوفة مؤقتاً", hq_aside: "{n} مؤجلة", hq_quality: "الجودة", hq_defects: "العيوب المفتوحة", hq_security: "الملاحظات الأمنية المفتوحة", hq_no_scan: "لا يوجد فحص أمني بعد", hq_none: "لا يوجد",
    hq_speed: "اختبار الحمل", hq_speed_is: "95 من كل 100 إجابة خلال {n} مللي ثانية",
    hq_coverage: "المتطلبات المنفذة والمثبتة", hq_no_coverage: "تظهر بعد أول تحقق من التسليم", hq_system: "حالة النظام", hq_models: "نماذج الذكاء الاصطناعي", hq_checking: "جارٍ الفحص",
    hq_unreachable: "لا يمكن الوصول إليه", hq_reachable: "متاح", hq_agents: "الوكلاء", hq_agents_on: "جاهزون للعمل", hq_agents_off: "أوقفهم المسؤول مؤقتاً", hq_workers_off: "لا يوجد عامل قيد التشغيل", hq_disk: "المساحة الحرة على القرص",
    hq_audit: "سجل التدقيق", hq_audit_ok: "مكتمل، {n} سجل", hq_audit_bad: "تالف عند السجل {n}", hq_answer: "زمن إجابة النموذج (24 ساعة)", hq_calls: "{n} طلب، فشل منها {f}", hq_no_calls: "لا توجد طلبات",
    hq_trend: "المهام المنتهية خلال آخر 14 يوماً", hq_succeeded: "ناجحة", hq_failed: "فاشلة", hq_no_trend: "لم تنتهِ أي مهمة خلال آخر 14 يوماً.", hq_as_table: "عرض كجدول", hq_day: "اليوم",
    hq_min: "حوالي {n} دقيقة", hq_hours: "حوالي {n} ساعة", hq_seconds: "{n} ث", hq_tps: "{n} رمز في الثانية", hq_more: "{n} أخرى", hq_team_tasks: "انتهت {a} من {b} مهام", hq_team_stuck: "{n} متوقفة أو فاشلة",
  });
  const fill = (key, values) => Object.entries(values).reduce((s, [k, v]) => s.replace(`{${k}}`, () => v), t(key));
  const SEVERITIES = ["critical", "high", "medium", "low"];

  /* The steps of a delivery on one line; a colour and a title say the state of each. */
  const steps = (list) => h("div", { class: "mini-track", role: "img", "aria-label": `${num(list.filter((s) => ["succeeded", "skipped"].includes(s.state)).length)} / ${num(list.length)} ${t("stages_done")}` },
    list.map((s) => h("span", { class: `st-${s.state}`, title: `${s.title}: ${label(s.state)}` })));
  function left(e) {
    if (!e || !e.minutes) return t("hq_unknown");
    return e.minutes >= 90 ? fill("hq_hours", { n: num(Math.round(e.minutes / 6) / 10) }) : fill("hq_min", { n: num(e.minutes) });
  }

  function deliveries(rows) {
    const line = (d) => {
      if (d.team) return h("tr", { ...rowOpens(() => { window.AAI.useProject(d.project_id); location.hash = "#/team"; }), testid: `live-project-${d.project_id}` },
        h("td", {}, h("a", { href: `#/projects/${d.project_id}`, dir: "auto" }, d.project), h("div", { class: "muted small" }, t("g_team"))),
        h("td", { class: "cc-progress" }, h("div", { class: "cc-percent" }, h("progress", { max: 100, value: d.percent, "aria-label": d.project }), h("b", { dir: "ltr" }, `${num(d.percent)}%`))),
        h("td", {}, fill("hq_team_tasks", { a: num(d.finished), b: num(d.tasks) }), d.stuck ? h("div", { class: "error small" }, fill("hq_team_stuck", { n: num(d.stuck) })) : null), h("td", {}, "—"), h("td", {}, "—"), h("td", {}, pill(d.status)));
      if (!d.id) return h("tr", { testid: `live-project-${d.project_id}` }, h("td", {}, h("a", { href: `#/projects/${d.project_id}`, dir: "auto" }, d.project)), h("td", { colspan: 4, class: "muted" }, t("hq_no_delivery")),
        h("td", {}, h("a", { class: "btn small", href: "#/pipeline", onclick: () => window.AAI.useProject(d.project_id) }, t("hq_start"))));
      const released = Object.keys(d.deployed || {}).map(label);
      return h("tr", { ...rowOpens(() => { location.hash = `#/pipeline/${d.id}`; }), testid: `live-project-${d.project_id}` },
        h("td", {}, h("a", { href: `#/projects/${d.project_id}`, dir: "auto" }, d.project), d.automatic ? h("div", { class: "muted small" }, t("hq_auto")) : null),
        h("td", { class: "cc-progress" }, h("div", { class: "cc-percent" }, steps(d.steps), h("b", { dir: "ltr" }, `${num(d.percent)}%`))),
        h("td", {}, d.at ? [h("div", { dir: "auto" }, d.at.title), d.set_aside ? h("div", { class: "muted small" }, fill("hq_aside", { n: num(d.set_aside) })) : null] : t("hq_done"), released.length ? h("div", { class: "muted small" }, `${t("hq_released")} ${released.join(", ")}`) : null),
        h("td", {}, d.tests ? pill(d.tests) : h("span", { class: "muted" }, t("hq_not_yet"))),
        h("td", {}, d.at ? left(d.estimate) : "—"),
        h("td", {}, pill(d.status)));
    };
    return h("section", { class: "card", testid: "deliveries" }, h("div", { class: "card-head" }, h("h3", {}, t("hq_deliveries")), h("span", { class: "spacer" }),
      can("project.create") ? h("a", { class: "btn small primary", href: "#/projects/new" }, t("new_project")) : null),
    rows.length ? h("div", { class: "table-wrap flush" }, h("table", { testid: "deliveries-table" }, h("thead", {}, h("tr", {}, [t("project"), t("hq_progress"), t("hq_step"), t("hq_tests"), t("hq_left"), label("status")].map((x) => h("th", {}, x)))),
      h("tbody", {}, rows.map(line)))) : empty(t("first_project")));
  }

  /* Bars for finished and failed tasks per day. The same numbers are in the table below it. */
  function trend(days) {
    const top = Math.max(...days.map((d) => d.succeeded + d.failed));
    const card = h("section", { class: "card", testid: "trend" }, h("div", { class: "card-head" }, h("h3", {}, t("hq_trend")), h("span", { class: "spacer" }),
      top ? h("span", { class: "legend" }, h("span", { class: "key k-good" }), t("hq_succeeded"), h("span", { class: "key k-bad" }), t("hq_failed")) : null));
    if (!top) { card.append(h("p", { class: "muted" }, t("hq_no_trend"))); return card; }
    const day = (d, long) => new Date(`${d}T12:00:00Z`).toLocaleDateString(S.lang === "ar" ? "ar-AE" : "en-GB", long ? { day: "numeric", month: "long" } : { day: "numeric", month: "short" });
    const tip = h("div", { class: "chart-tip", hidden: true, role: "status" });
    const bar = (n, cls) => (n ? h("span", { class: cls, style: `height:${(100 * n) / top}%` }) : null);
    const cols = days.map((d, i) => {
      const col = h("button", { type: "button", class: "chart-col", "aria-label": `${day(d.day, true)}: ${t("hq_succeeded")} ${num(d.succeeded)}, ${t("hq_failed")} ${num(d.failed)}` },
        h("span", { class: "chart-bars" }, bar(d.failed, "k-bad"), bar(d.succeeded, "k-good")), h("span", { class: "chart-day" }, (days.length - 1 - i) % 3 ? "" : day(d.day)));
      const say = () => { tip.replaceChildren(h("b", {}, day(d.day, true)), h("span", {}, `${t("hq_succeeded")}: ${num(d.succeeded)}`), h("span", {}, `${t("hq_failed")}: ${num(d.failed)}`)); tip.hidden = false;
        const box = plot.getBoundingClientRect(), c = col.getBoundingClientRect(); tip.style.left = `${Math.min(Math.max(0, c.left - box.left + c.width / 2 - tip.offsetWidth / 2), box.width - tip.offsetWidth)}px`; };
      col.addEventListener("pointerenter", say); col.addEventListener("focus", say);
      return col;
    });
    const plot = h("div", { class: "chart" }, h("span", { class: "chart-max muted small", dir: "ltr" }, num(top)), h("div", { class: "chart-cols" }, cols), tip);
    plot.addEventListener("pointerleave", () => { tip.hidden = true; }); plot.addEventListener("focusout", () => { tip.hidden = true; });
    card.append(plot, h("details", { "data-key": "trend" }, h("summary", { class: "small" }, t("hq_as_table")), h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, t("hq_day")), h("th", { class: "num" }, t("hq_succeeded")), h("th", { class: "num" }, t("hq_failed")))),
      h("tbody", {}, days.map((d) => h("tr", {}, h("td", { "data-sort": d.day }, day(d.day)), h("td", { class: "num" }, num(d.succeeded)), h("td", { class: "num" }, num(d.failed)))))))));
    return card;
  }

  const fact = (name, value, state, href) => h("li", {}, h("span", { class: `dot ${state || ""}`, "aria-hidden": "true" }), href ? h("a", { href }, name) : h("span", {}, name), h("span", { class: "fact-value", dir: "auto" }, value));
  function counts(by) {
    const some = SEVERITIES.filter((s) => by[s]);
    return some.length ? some.map((s) => `${num(by[s])} ${label(s).toLowerCase()}`).join(", ") : t("hq_none");
  }
  const worst = (by) => (by.critical || by.high ? "bad" : by.medium || by.low ? "warn" : "ok");
  function quality(q, rows) {
    const proven = rows.filter((d) => d.coverage), timed = rows.filter((d) => typeof d.p95_ms === "number");
    return h("section", { class: "card", testid: "quality" }, h("h3", {}, t("hq_quality")), h("ul", { class: "state-list" },
      fact(t("hq_defects"), counts(q.defects), worst(q.defects), "#/defects"),
      fact(t("hq_security"), q.scanned ? counts(q.security) : t("hq_no_scan"), q.scanned ? worst(q.security) : "", "#/security"),
      proven.length ? proven.slice(0, 5).map((d) => fact(`${t("hq_coverage")}: ${d.project}`, `${num(d.coverage.implemented)} / ${num(d.coverage.stories)}`, d.coverage.implemented >= d.coverage.stories ? "ok" : "warn", `#/pipeline/${d.id}`))
        : fact(t("hq_coverage"), h("span", { class: "muted", title: t("hq_no_coverage") }, t("hq_not_yet"))),
      timed.length ? timed.slice(0, 5).map((d) => fact(`${t("hq_speed")}: ${d.project}`, fill("hq_speed_is", { n: num(Math.round(d.p95_ms)) }), "ok", "#/performance"))
        : fact(t("hq_speed"), h("span", { class: "muted" }, t("hq_not_yet")), "", "#/performance")));
  }
  function system(s, d) {
    const use = s.model_day;
    return h("section", { class: "card", testid: "system-health" }, h("div", { class: "card-head" }, h("h3", {}, t("hq_system")), h("span", { class: "spacer" }), h("a", { class: "small", href: "#/health" }, t("hq_open"))), h("ul", { class: "state-list" },
      s.models ? s.models.map((m) => fact(m.name, m.ok ? t("hq_reachable") : t("hq_unreachable"), m.ok ? "ok" : "bad", "#/llm")) : fact(t("hq_models"), t("hq_checking")),
      fact(t("hq_agents"), s.paused ? t("hq_agents_off") : s.workers ? t("hq_agents_on") : t("hq_workers_off"), s.paused ? "warn" : s.workers ? "ok" : "bad", "#/agents"),
      fact(t("hq_answer"), use.calls ? [use.seconds !== null ? fill("hq_seconds", { n: num(use.seconds) }) : "—", h("div", { class: "muted small" }, fill("hq_calls", { n: num(use.calls), f: num(use.failed) }), use.tokens_per_second ? ` · ${fill("hq_tps", { n: num(use.tokens_per_second) })}` : "")] : t("hq_no_calls"), use.calls ? (use.failed * 5 > use.calls ? "warn" : "ok") : "", "#/llm"),
      fact(t("hq_disk"), h("span", { dir: "ltr" }, `${num(s.disk_free_gb)} GB (${num(s.disk_free_percent)}%)`), s.disk_free_gb < 5 ? "bad" : s.disk_free_gb < 20 ? "warn" : "ok"),
      fact(t("hq_audit"), d.audit_chain.ok ? fill("hq_audit_ok", { n: num(d.audit_chain.checked) }) : fill("hq_audit_bad", { n: d.audit_chain.broken_at }), d.audit_chain.ok ? "ok" : "bad", can("audit.read") ? "#/audit" : null)));
  }

  PAGES.dashboard = (page) => projectScope(page, dashboard, { first: ALL_PROJECTS });
  async function dashboard(pid, page) {
    const only = (path) => (pid ? `${path}${path.includes("?") ? "&" : "?"}project_id=${pid}` : path), reads = can("project.read");
    const live = reads ? liveBox(pid, { quiet: true }) : null;
    let dp = null, dpId = null, last = "";
    const render = async () => {
      const [d, cc, approvals, pipelines] = await Promise.all([api("GET", only("/api/dashboard")), reads ? api("GET", only("/api/command-centre")) : null,
        reads ? api("GET", only("/api/approvals?status=pending&limit=20")) : [], reads ? api("GET", only("/api/pipelines")) : []]);
      $("kill-indicator").classList.toggle("hidden", !d.kill_switch);
      navCount("approvals", d.approvals_pending_all ?? d.approvals_pending);
      const busy = (x) => Number(["running", "paused", "queued"].includes(x.status));
      const coding = reads && (d.recent_tasks || []).filter((x) => x.agent_id === "autonomous_coding" && (pid || ["running", "paused"].includes(x.status))).sort((a, b) => busy(b) - busy(a) || b.id - a.id)[0];
      if (coding && coding.id !== dpId) { dpId = coding.id; dp = window.AAI.developmentProgress.panel(`/api/tasks/${dpId}/development-progress`); } else if (!coding) { dp = null; dpId = null; }
      const signature = JSON.stringify([d, cc, approvals, pipelines]);
      if (signature === last) { if (dp) await dp.update(); return; }
      last = signature;
      const st = d.tasks_by_status || {};
      const tile = (key, value, href, tone) => h("a", { class: `stat ${tone || ""}`, href, testid: `stat-${key}` }, h("div", { class: "label" }, t(key)), h("div", { class: "value", dir: "ltr" }, typeof value === "number" ? num(value) : value));
      const stats = h("div", { class: "stats", testid: "dashboard-stats" },
        tile("pending_approvals", d.approvals_pending, "#/approvals", d.approvals_pending ? "warn" : ""), tile("running_agents", d.agents_running, "#/workflow", d.agents_running ? "info" : ""),
        tile("queued", st.queued || 0, "#/workflow"), tile("blocked", st.blocked || 0, "#/workflow", st.blocked ? "bad" : ""), tile("failed", st.failed || 0, "#/workflow", st.failed ? "bad" : ""),
        tile("succeeded", st.succeeded || 0, "#/workflow"), tile("active_projects", `${num(d.projects_active)} / ${num(d.projects_total)}`, "#/projects"), tile("agents_available", `${num(d.agents_available)} / ${num(d.agents_total)}`, "#/agents"));
      // What waits for a person comes first: approvals, then deliveries that stopped, then failed work.
      const attention = [
        ...approvals.map((a) => ({ href: `#/approvals/${a.id}`, title: a.title, note: `${t("approval_wanted")} · ${ago(a.requested_at)}`, status: "pending" })),
        ...pipelines.filter((p) => ["needs_attention", "waiting", "blocked", "failed"].includes(p.status)).map((p) => ({ href: `#/pipeline/${p.id}`, title: p.title, note: `${t("pipeline")} #${p.id}`, status: p.status })),
        ...(d.recent_tasks || []).filter((x) => ["failed", "blocked"].includes(x.status)).slice(0, 5).map((x) => ({ href: `#/workflow/${x.id}`, title: `#${x.id} ${x.title}`, note: (x.error || label(x.stage)).slice(0, 140), status: x.status })),
      ];
      const seen = new Set(), waiting = attention.filter((x) => !seen.has(x.href) && seen.add(x.href)), todo = waiting.slice(0, 6);
      const needs = h("section", { class: "card", testid: "needs-you" }, h("h3", {}, t("needs_you")), ...(todo.length
        ? [h("ul", { class: "todo" }, todo.map((x) => h("li", {}, h("a", { href: x.href }, h("span", { class: "todo-text" }, h("b", { dir: "auto" }, x.title), h("span", { class: "muted small", dir: "auto" }, x.note)), pill(x.status))))), waiting.length > todo.length ? h("a", { class: "small", href: "#/approvals" }, fill("hq_more", { n: num(waiting.length - todo.length) })) : ""]
        : [h("p", { class: "all-good" }, icon("check"), t("nothing_waits"))]));
      const recent = h("section", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, t("recent_tasks")), h("span", { class: "spacer" }), h("a", { class: "small", href: "#/workflow" }, t("open_board"))), taskTable(d.recent_tasks));
      const perf = d.llm_performance, cols = ["model_id", "purpose", "calls", "ok_calls", "failed_calls", "prompt_tokens", "completion_tokens", "avg_latency_ms"];
      const open = new Set([...page.querySelectorAll("details[open]")].map((x) => x.dataset.key));
      const performance = perf ? h("details", { class: "card", testid: "performance-v102", "data-key": "performance" }, h("summary", {}, t("model_details")),
        h("p", { class: "muted small" }, `${t("measured_since")}: ${perf.started_at ? fmt(perf.started_at) : "—"}. ${t("latency_note")}`), table(cols, perf.current),
        h("h4", {}, t("older_usage")), table(cols, perf.historical), h("h4", {}, t("model_queues")),
        table(["endpoint", "in_flight", "waiting", "max_concurrency", "configured_max_concurrency"], Object.entries(perf.queues || {}).map(([endpoint, q]) => ({ endpoint, ...q })))) : null;
      page.replaceChildren(...[stats, cc ? deliveries(cc.deliveries) : null,
        h("div", { class: "split" }, h("div", {}, needs, live ? live.el : null, dp ? dp.el : null), h("div", {}, cc ? quality(cc.quality, cc.deliveries.filter((x) => x.id)) : null, cc ? system(cc.system, d) : null)),
        cc ? trend(cc.trend) : null, recent, performance].filter(Boolean));
      page.querySelectorAll("details").forEach((x) => { if (open.has(x.dataset.key)) x.open = true; });
      if (dp) await dp.update();
    };
    await Promise.all([render(), live ? live.update() : null]);
    every(5000, render);
  }
  Object.assign(window.AAI, { fill, steps, workLeft: left });
})();
