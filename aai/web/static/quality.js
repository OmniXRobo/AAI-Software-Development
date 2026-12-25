/* Quality pages: security testing (scans and triage), defects, automated test results, performance and deployments.
   Everything shown is recorded evidence: commands that ran, their exit codes and output. Text uses textContent. */
(() => {
  "use strict";
  const { h, api, t, tr, label, confirmed, ask, rowOpens, show, readable, empty, pill, fmt, guarded, table, can, toast, projectPicker, PAGES } = window.AAI;

  Object.assign(window.I18N.en, {
    q_scan: "Run security scan", q_tools: "Scanners", q_scans: "Scans", q_findings: "Findings", q_triage: "Decide",
    q_reason: "Reason (required)", q_false_positive: "False positive", q_accepted_risk: "Accept risk", q_reopen: "Re-open",
    q_to_defect: "Record as defect", q_scan_note: "Pattern rules find candidates; a security engineer decides. Decisions are kept in later scans while the line is unchanged.",
    q_new_defect: "Record a defect", q_title: "Title", q_description: "Description and steps", q_severity: "Severity",
    q_fix: "Create fix task", q_verify: "Confirm fixed", q_close: "Close", q_reject: "Reject",
    q_defect_note: "A defect becomes 'fixed' only when its fix task passed its verification commands; QA confirms it.",
    q_runs: "Verification runs (builds and tests that really ran)", q_passed: "Passed", q_failed: "Failed", q_stages: "Pipeline stages",
    q_perf_runs: "Load test runs by agents", q_deploys: "Pipeline deployments", q_agent_runs: "Deployments and builds by agents",
  });
  Object.assign(window.I18N.ar, {
    q_scan: "تشغيل الفحص الأمني", q_tools: "أدوات الفحص", q_scans: "عمليات الفحص", q_findings: "النتائج", q_triage: "قرار",
    q_reason: "السبب (إلزامي)", q_false_positive: "إنذار خاطئ", q_accepted_risk: "قبول المخاطرة", q_reopen: "إعادة فتح",
    q_to_defect: "تسجيل كعيب", q_scan_note: "قواعد الأنماط تجد احتمالات؛ مهندس الأمن يقرر. تبقى القرارات في الفحوص اللاحقة ما دام السطر لم يتغير.",
    q_new_defect: "تسجيل عيب", q_title: "العنوان", q_description: "الوصف والخطوات", q_severity: "الخطورة",
    q_fix: "إنشاء مهمة إصلاح", q_verify: "تأكيد الإصلاح", q_close: "إغلاق", q_reject: "رفض",
    q_defect_note: "يصبح العيب 'مُصلحاً' فقط عندما تنجح مهمة الإصلاح في أوامر التحقق؛ ويؤكده فريق الجودة.",
    q_runs: "عمليات التحقق (البناء والاختبارات التي نُفذت فعلاً)", q_passed: "ناجحة", q_failed: "فاشلة", q_stages: "مراحل خط التسليم",
    q_perf_runs: "اختبارات الحمل التي نفذها الوكلاء", q_deploys: "عمليات النشر في خط التسليم", q_agent_runs: "النشر والبناء بواسطة الوكلاء",
  });
  const field = (label, el) => h("label", {}, h("span", {}, label), el);
  const isRole = (...r) => (window.AAI.S.user && window.AAI.S.user.roles || []).some((x) => r.includes(x));

  PAGES.security = (page) => projectPicker(page, async (pid, body) => {
    const load = async (scanId) => {
      const d = await api("GET", `/api/projects/${pid}/security${scanId ? `?scan_id=${scanId}` : ""}`);
      const scanBtn = can("task.create") ? h("button", { class: "btn primary", testid: "sec-scan", onclick: (e) => guarded(async () => {
        e.target.disabled = true;
        try { await api("POST", `/api/projects/${pid}/security/scan`); await load(); } finally { e.target.disabled = false; }
      }) }, t("q_scan")) : null;
      const tools = h("ul", {}, Object.entries(d.tools).map(([k, v]) => h("li", {}, h("strong", {}, k), `: ${v}`)));
      const scans = table(["id", "status", "started_at", "created_by", "open"], d.scans.map((s) => ({ ...s, started_at: fmt(s.started_at),
        open: JSON.stringify((s.summary || {}).open || {}) })), (s) => guarded(() => load(s.id)), "sec-scans");
      const findings = d.findings.length ? h("div", { class: "table-wrap" }, h("table", { testid: "sec-findings" },
        h("thead", {}, h("tr", {}, ["severity", "status", "tool", "rule", "file", "message", ""].map((c) => h("th", {}, label(c))))),
        h("tbody", {}, d.findings.map((fd) => {
          const note = h("input", { placeholder: t("q_reason"), class: "small" });
          const decide = (status) => guarded(async () => { await api("POST", `/api/security/findings/${fd.id}/triage`, { status, note: note.value }); await load(d.scan.id); });
          return h("tr", {}, h("td", {}, pill(fd.severity)), h("td", {}, pill(fd.status), fd.note ? h("div", { class: "muted" }, `${fd.decided_by}: ${fd.note}`) : null),
            h("td", {}, fd.tool), h("td", {}, fd.rule, fd.cwe ? h("div", { class: "muted" }, fd.cwe) : null),
            h("td", { dir: "ltr" }, `${fd.file}:${fd.line ?? ""}`), h("td", {}, fd.message),
            h("td", {}, can("security.triage") ? h("div", {}, note, fd.status === "open"
              ? [h("button", { class: "btn", onclick: () => decide("false_positive") }, t("q_false_positive")), h("button", { class: "btn", onclick: () => decide("accepted_risk") }, t("q_accepted_risk"))]
              : h("button", { class: "btn", onclick: () => decide("open") }, t("q_reopen"))) : null,
            can("task.create") && fd.status === "open" ? h("button", { class: "btn", onclick: () => guarded(async () => { const x = await api("POST", `/api/security/findings/${fd.id}/defect`); toast(`#${x.id}`); }) }, t("q_to_defect")) : null));
        })))) : h("p", { class: "empty" }, t("no_data"));
      body.replaceChildren(h("div", { class: "card" }, h("div", { class: "row" }, scanBtn), h("p", { class: "muted" }, t("q_scan_note")), h("h3", {}, t("q_tools")), tools),
        h("div", { class: "card" }, h("h3", {}, t("q_scans")), scans),
        h("div", { class: "card" }, h("h3", {}, `${t("q_findings")}${d.scan ? ` — #${d.scan.id}` : ""}`), findings));
    };
    await load();
  });

  PAGES.defects = (page) => projectPicker(page, async (pid, body) => {
    const load = async () => {
      const rows = await api("GET", `/api/projects/${pid}/defects`);
      const act = (d, status, needNote) => guarded(async () => {
        const note = needNote ? await ask(t("q_reason")) : "";
        if (needNote && !note) return;
        await api("POST", `/api/defects/${d.id}/status`, { status, note }); await load();
      });
      const list = rows.length ? h("div", { class: "table-wrap" }, h("table", { testid: "defects-table" },
        h("thead", {}, h("tr", {}, ["id", "severity", "status", "title", "source", "created_at", "fix_task_id", ""].map((c) => h("th", {}, label(c))))),
        h("tbody", {}, rows.map((d) => h("tr", {}, h("td", {}, d.id), h("td", {}, pill(d.severity)), h("td", {}, pill(d.status)),
          h("td", {}, d.title, d.description ? h("div", { class: "muted" }, d.description.slice(0, 300)) : null), h("td", {}, d.source),
          h("td", {}, fmt(d.created_at)), h("td", {}, d.fix_task_id ? h("a", { href: `#/workflow/${d.fix_task_id}` }, `#${d.fix_task_id}`) : ""),
          h("td", {}, can("task.create") ? [
            d.status === "open" ? h("button", { class: "btn", onclick: () => guarded(async () => { await api("POST", `/api/defects/${d.id}/fix`); await load(); }) }, t("q_fix")) : null,
            d.status === "fixed" && isRole("qa_engineer", "qa_lead", "administrator") ? h("button", { class: "btn primary", onclick: () => act(d, "verified") }, t("q_verify")) : null,
            d.status === "verified" ? h("button", { class: "btn", onclick: () => act(d, "closed") }, t("q_close")) : null,
            ["open", "in_progress"].includes(d.status) ? h("button", { class: "btn danger", onclick: () => act(d, "rejected", true) }, t("q_reject")) : null,
          ] : null)))))) : h("p", { class: "empty" }, t("no_data"));
      const kids = [h("div", { class: "card" }, h("p", { class: "muted" }, t("q_defect_note")), list)];
      if (can("task.create")) {
        const title = h("input", { testid: "defect-title" }); const desc = h("textarea", { rows: 3 });
        const sev = h("select", {}, ["critical", "high", "medium", "low"].map((x) => h("option", { value: x }, label(x)))); sev.value = "medium";
        kids.push(h("details", { class: "card", testid: "defect-new" }, h("summary", {}, t("q_new_defect")), field(t("q_title"), title), field(t("q_description"), desc), window.AAI.voiceInput(desc, { project_id: pid }), field(t("q_severity"), sev),
          h("button", { class: "btn primary", testid: "defect-create", onclick: () => guarded(async () => {
            await api("POST", `/api/projects/${pid}/defects`, { title: title.value, description: desc.value, severity: sev.value }); title.value = ""; desc.value = ""; await load();
          }) }, t("q_new_defect"))));
      }
      body.replaceChildren(...kids);
    };
    await load();
  });

  const evidenceRow = (r) => h("details", { class: "card" }, h("summary", {}, pill(r.ok ? "passed" : "failed"), ` ${fmt(r.ts)} · `,
    h("a", { href: `#/workflow/${r.task_id}` }, `#${r.task_id} ${r.title}`), ` · ${r.agent_id}`),
    (r.commands || [{ argv: r.tool, ok: r.ok, output: r.output }]).map((c) => h("div", {}, h("code", { dir: "ltr" }, c.argv), " ", pill(c.ok ? "passed" : "failed"),
      c.exit_code !== undefined && c.exit_code !== null ? ` exit ${c.exit_code}` : "", h("pre", { class: "log" }, c.output || ""))));

  PAGES.testing = (page) => projectPicker(page, async (pid, body) => {
    const d = await api("GET", `/api/projects/${pid}/testing`);
    body.replaceChildren(h("div", { class: "grid" }, h("div", { class: "card stat" }, h("div", { class: "value" }, d.passed), h("div", { class: "label" }, t("q_passed"))),
      h("div", { class: "card stat" }, h("div", { class: "value" }, d.failed), h("div", { class: "label" }, t("q_failed")))),
    h("div", { class: "card" }, h("h3", {}, t("q_stages")), table(["ptitle", "title", "status", "finished_at"], d.stages, (s) => { location.hash = `#/pipeline/${s.pipeline_id}`; })),
    h("div", { class: "card" }, h("h3", {}, t("q_runs")), d.runs.length ? d.runs.map(evidenceRow) : h("p", { class: "empty" }, t("no_data"))));
  });

  PAGES.performance = (page) => projectPicker(page, async (pid, body) => {
    const d = await api("GET", `/api/projects/${pid}/performance`);
    body.replaceChildren(h("div", { class: "card" }, h("h3", {}, t("q_stages")), table(["title", "status", "finished_at", "evidence"], d.stages)),
      h("div", { class: "card" }, h("h3", {}, t("q_perf_runs")), d.runs.length ? d.runs.map(evidenceRow) : h("p", { class: "empty" }, t("no_data"))));
  });

  PAGES.deployments = (page) => projectPicker(page, async (pid, body) => {
    const d = await api("GET", `/api/projects/${pid}/deployments`);
    body.replaceChildren(h("div", { class: "card" }, h("h3", {}, t("q_deploys")), table(["ptitle", "title", "status", "finished_at", "message", "evidence"], d.pipeline,
      (s) => { location.hash = `#/pipeline/${s.pipeline_id}`; }, "deploy-table")),
    h("div", { class: "card" }, h("h3", {}, t("q_agent_runs")), d.agent_runs.length ? d.agent_runs.map(evidenceRow) : h("p", { class: "empty" }, t("no_data"))));
  });
})();
