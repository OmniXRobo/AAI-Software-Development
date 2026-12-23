/* Local LLM Manager: engines, models (served, files, registered), offline import, locally managed model processes,
   per-agent routing with fallbacks, live monitoring, and the benchmarking engine with recommendations.
   All text is inserted with textContent. */
(() => {
  "use strict";
  const { h, api, t, tr, label, agentName, confirmed, rowOpens, show, readable, empty, pill, fmt, toast, guarded, table, can, every, PAGES, route } = window.AAI;

  Object.assign(window.I18N.en, {
    llm_overview: "Overview", llm_models: "Models", llm_processes: "Model processes", llm_routing: "Agent models",
    llm_bench: "Benchmarks", llm_config: "Configuration", llm_engines: "Inference engines", llm_served: "Models served by endpoints",
    llm_files: "Model files (GGUF) on this PC", llm_registered: "Registered models", llm_register: "Register model",
    llm_import: "Import approved offline model", llm_start: "Start", llm_stop: "Stop", llm_restart: "Restart", llm_log: "Log",
    llm_add_proc: "Add or change a model process", llm_save: "Save", llm_default: "Default model and fallbacks",
    llm_agent: "Agent", llm_model: "Model", llm_fallbacks: "Fallbacks", llm_run_bench: "Run benchmark", llm_recs: "Recommendations",
    llm_apply: "Apply recommended", llm_resources: "Resources", llm_shared_note: "Shared or remote endpoints are only monitored; AAI never starts or stops them.",
    llm_bench_note: "Each task is checked here: code is compiled and run against hidden tests, SQL runs on a sample database, JSON and tool calls are compared field by field. Java, C# and PHP tasks are skipped when that toolchain is not installed.",
  });
  Object.assign(window.I18N.ar, {
    llm_overview: "نظرة عامة", llm_models: "النماذج", llm_processes: "عمليات النماذج", llm_routing: "نماذج الوكلاء",
    llm_bench: "قياس الأداء", llm_config: "الإعدادات", llm_engines: "محركات الاستدلال", llm_served: "النماذج المتاحة عبر النقاط",
    llm_files: "ملفات النماذج (GGUF) على هذا الجهاز", llm_registered: "النماذج المسجلة", llm_register: "تسجيل نموذج",
    llm_import: "استيراد نموذج معتمد دون اتصال", llm_start: "تشغيل", llm_stop: "إيقاف", llm_restart: "إعادة تشغيل", llm_log: "السجل",
    llm_add_proc: "إضافة أو تعديل عملية نموذج", llm_save: "حفظ", llm_default: "النموذج الافتراضي والبدائل",
    llm_agent: "الوكيل", llm_model: "النموذج", llm_fallbacks: "البدائل", llm_run_bench: "تشغيل القياس", llm_recs: "التوصيات",
    llm_apply: "تطبيق التوصية", llm_resources: "الموارد", llm_shared_note: "النقاط المشتركة أو البعيدة تتم مراقبتها فقط؛ لا يقوم AAI بتشغيلها أو إيقافها.",
    llm_bench_note: "يتم التحقق من كل مهمة هنا: يُترجم الكود ويُشغَّل مع اختبارات مخفية، ويُنفَّذ SQL على قاعدة بيانات تجريبية، وتُقارن مخرجات JSON حقلاً بحقل. تُتخطى مهام Java وC# وPHP إذا لم تكن أدواتها مثبتة.",
  });

  const manage = () => can("llm.manage");
  // replaceChildren would print "null" for skipped parts; drop them like h() does
  const put = (el, ...kids) => el.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
  const field = (label, el) => h("label", {}, h("span", {}, label), el);
  const num = (v, d = 1) => (v === null || v === undefined ? "—" : Number(v).toFixed(d));

  PAGES.llm = async (page) => {
    const tabs = h("div", { class: "row ws-tabs" });
    const container = h("div", { testid: "llm-panel" });
    const TABS = { overview: ["llm_overview", overview], models: ["llm_models", models], processes: ["llm_processes", processes],
      routing: ["llm_routing", routing], bench: ["llm_bench", bench], config: ["llm_config", config] };
    // Each tab owns its own DOM so pending responses cannot replace another tab.
    const panels = Object.fromEntries(Object.keys(TABS).map(k => [k, h("div", {})]));
    let activeTab = null;
    let overviewGeneration = 0;
    let overviewBusy = false;
    function show(key) {
      tabs.querySelectorAll("button").forEach((b) => { b.classList.toggle("primary", b.dataset.k === key); b.setAttribute("aria-pressed", String(b.dataset.k === key)); });
      activeTab = key;
      overviewGeneration++;
      if (!panels[key].firstChild) panels[key].append(window.AAI.skeleton());
      container.replaceChildren(panels[key]);
      guarded(() => TABS[key][1]());
    }
    tabs.append(...Object.entries(TABS).filter(([k]) => manage() || !["config"].includes(k)).map(([k, [name]]) => {
      const b = h("button", { class: "btn small", testid: `llm-tab-${k}`, onclick: () => show(k) }, t(name)); b.dataset.k = k; return b; }));
    page.append(h("div", { class: "card" }, tabs, container));

    // ---------------- overview ----------------
    async function overview() {
      if (activeTab !== "overview" || !container.isConnected || overviewBusy) return;
      const panel = panels.overview;
      const generation = overviewGeneration;
      overviewBusy = true;
      try {
        const d = await api("GET", "/api/llm/monitor");
        if (activeTab !== "overview" || generation !== overviewGeneration || !container.isConnected) return;
        const r = d.resources;
        put(panel, 
          h("h4", {}, t("llm_resources")),
          h("div", { class: "row", testid: "llm-resources" },
            pill(`CPU ${num(r.cpu_pct)}% · ${r.cpu_count} cores`),
            pill(`RAM ${r.ram.used_mb ?? "—"} / ${r.ram.total_mb ?? "—"} MB`),
            pill(r.gpu.available ? `GPU ${r.gpu.utilization_pct}% · VRAM ${r.gpu.used_mb} / ${r.gpu.total_mb} MB` : "No NVIDIA GPU detected")),
          h("h4", {}, tr("Endpoints")), h("p", { class: "muted small" }, t("llm_shared_note")),
          table(["endpoint", "kind", "management", "base_url", "ok", "models", "in_flight", "waiting", "max_concurrency", "latency_ms", "error"], d.endpoints.map((e) => ({ ...e, models: (e.models || []).join(", "), ok: e.ok ? "✓" : "✗" })), null, "llm-endpoints"),
          h("h4", {}, tr("Models (last 24 hours)")),
          table(["model_id", "calls", "ok_calls", "error_rate_pct", "tokens_per_s", "avg_latency_ms", "context_window", "avg_context_pct", "max_context_pct"], d.models, null, "llm-model-stats"),
          ...(d.processes.length ? [h("h4", {}, t("llm_processes")), table(["id", "engine", "status", "pid", "port", "rss_mb", "vram_mb", "started_at"], d.processes)] : []));
      } finally {
        overviewBusy = false;
      }
    }

    // ---------------- models ----------------
    async function models() {
      const panel = panels.models;
      const [d, engines] = await Promise.all([api("GET", "/api/llm/models"), manage() ? api("GET", "/api/llm/engines") : Promise.resolve([])]);
      const cfg = (await api("GET", "/api/llm")).config;
      const out = [];
      if (engines.length) out.push(h("h4", {}, t("llm_engines")), table(["name", "installed", "version", "path", "note"], engines.map((e) => ({ ...e, installed: e.installed ? "✓" : "—" })), null, "llm-engines"));
      out.push(h("h4", {}, t("llm_served")));
      for (const s of d.served) out.push(h("p", {}, h("b", {}, s.endpoint), ` (${s.kind}) `, s.error ? h("span", { class: "muted" }, s.error) : ""),
        s.models.length ? table(["name", "parameter_size", "quantization", "family", "size_mb"], s.models, (m) => { regModel.value = m.name; regEp.value = s.endpoint; }) : null);
      out.push(h("h4", {}, t("llm_files")), h("p", { class: "muted small" }, d.model_dirs.join(" · ")),
        table(["file", "architecture", "size_label", "quantization", "context_length", "size_mb", "error"], d.files, null, "llm-files"));
      out.push(h("h4", {}, t("llm_registered")), table(["id", "endpoint", "model", "context_window", "capabilities"], d.registered, null, "llm-registered"));
      const regId = h("input", { testid: "llm-reg-id", placeholder: "coder-7b" });
      const regEp = h("select", { testid: "llm-reg-ep" }, cfg.endpoints.map((e) => h("option", { value: e.id }, e.id)));
      const regModel = h("input", { testid: "llm-reg-model", placeholder: "qwen2.5-coder:7b" });
      const regCtx = h("input", { type: "number", value: 8192, testid: "llm-reg-ctx" });
      if (manage()) {
        out.push(h("details", {}, h("summary", { testid: "llm-reg-open" }, t("llm_register")),
          h("div", { class: "grid-2" }, field(tr("Id"), regId), field(tr("Endpoint"), regEp), field(tr("Model name in the engine"), regModel), field(tr("Context window"), regCtx)),
          h("button", { class: "btn primary", testid: "llm-reg-save", onclick: () => guarded(async () => {
            await api("POST", "/api/llm/models", { id: regId.value, endpoint: regEp.value, model: regModel.value, context_window: Number(regCtx.value) });
            toast(tr("Registered")); await models(); }) }, t("llm_register"))));
        const src = h("input", { testid: "llm-imp-src", placeholder: "D:\\ApprovedModels\\qwen2.5-coder-7b-q4_k_m.gguf" });
        const name = h("input", { testid: "llm-imp-name", placeholder: "qwen-coder-7b" });
        const sha = h("input", { testid: "llm-imp-sha", placeholder: "SHA-256 from the approved model list" });
        const oll = h("input", { type: "checkbox" });
        const res = h("pre", { testid: "llm-imp-out" });
        out.push(h("details", {}, h("summary", {}, t("llm_import")),
          h("div", { class: "grid-2" }, field(tr("GGUF file path on this PC"), src), field(tr("Name"), name), field(tr("SHA-256"), sha), h("label", { class: "inline" }, oll, " Also create an Ollama model")),
          h("button", { class: "btn", testid: "llm-imp-go", onclick: () => guarded(async () => {
            res.textContent = "Copying and verifying…";
            const r = await api("POST", "/api/llm/models/import", { source: src.value, name: name.value, sha256: sha.value, ollama_create: oll.checked });
            res.textContent = JSON.stringify(r, null, 2); }) }, t("llm_import")), res));
      }
      put(panel, ...out);
    }

    // ---------------- processes ----------------
    async function processes() {
      const panel = panels.processes;
      const list = await api("GET", "/api/llm/processes");
      const logBox = h("pre", { class: "ws-term", testid: "llm-proc-log" });
      const op = (id, o) => guarded(async () => { toast(`${o}…`); await api("POST", `/api/llm/processes/${encodeURIComponent(id)}/${o}`); await processes(); });
      const rows = list.map((p) => h("tr", {},
        h("td", {}, p.id), h("td", {}, p.engine), h("td", {}, pill(p.status)), h("td", {}, p.pid ?? ""), h("td", {}, String(p.port)),
        h("td", {}, p.rss_mb ?? ""), h("td", {}, p.vram_mb ?? ""), h("td", { class: "small" }, (p.argv || []).join(" ")),
        h("td", {}, manage() ? h("div", { class: "row" },
          h("button", { class: "btn small", testid: `llm-proc-start-${p.id}`, onclick: () => op(p.id, "start") }, t("llm_start")),
          h("button", { class: "btn small", testid: `llm-proc-stop-${p.id}`, onclick: () => op(p.id, "stop") }, t("llm_stop")),
          h("button", { class: "btn small", onclick: () => op(p.id, "restart") }, t("llm_restart")),
          h("button", { class: "btn small", testid: `llm-proc-log-${p.id}`, onclick: () => guarded(async () => { logBox.textContent = (await api("GET", `/api/llm/processes/${encodeURIComponent(p.id)}/log`)).log || "(empty)"; }) }, t("llm_log"))) : null)));
      const out = [h("p", { class: "muted small" }, tr("Model servers AAI starts on this PC (llama.cpp server or Ollama). They listen on 127.0.0.1 only and are stopped when AAI stops. ") + t("llm_shared_note")),
        list.length ? h("div", { class: "table-wrap" }, h("table", { testid: "llm-procs" }, h("thead", {}, h("tr", {}, ["id", "engine", "status", "pid", "port", "RAM MB", "VRAM MB", "command", ""].map((c) => h("th", {}, label(c))))), h("tbody", {}, rows))) : h("p", { class: "empty" }, t("no_data")),
        logBox];
      if (manage()) {
        const f = { id: h("input", { testid: "llm-p-id", placeholder: "local-coder" }), engine: h("select", { testid: "llm-p-engine" }, [["llama_server", "llama.cpp server"], ["ollama", "Ollama"]].map(([v, l]) => h("option", { value: v }, l))),
          port: h("input", { type: "number", value: 8081, testid: "llm-p-port" }), exe: h("input", { placeholder: "Leave empty to use the detected engine", testid: "llm-p-exe" }),
          model_path: h("input", { placeholder: "…\\home\\models\\gguf\\model.gguf", testid: "llm-p-model" }), context: h("input", { type: "number", value: 8192 }),
          threads: h("input", { type: "number", value: 0 }), gpu_layers: h("input", { type: "number", value: 0 }), parallel: h("input", { type: "number", value: 1 }),
          autostart: h("input", { type: "checkbox" }), extra: h("input", { placeholder: "--flash-attn (space separated)" }) };
        out.push(h("details", {}, h("summary", { testid: "llm-p-open" }, t("llm_add_proc")),
          h("div", { class: "grid-2" }, field(tr("Id"), f.id), field(tr("Engine"), f.engine), field(tr("Port"), f.port), field(tr("Executable"), f.exe), field(tr("Model file (llama.cpp)"), f.model_path),
            field(tr("Context"), f.context), field(tr("CPU threads (0 = half the cores)"), f.threads), field(tr("GPU layers"), f.gpu_layers), field(tr("Parallel requests"), f.parallel), field(tr("Extra arguments"), f.extra),
            h("label", { class: "inline" }, f.autostart, " Start with AAI")),
          h("button", { class: "btn primary", testid: "llm-p-save", onclick: () => guarded(async () => {
            await api("POST", "/api/llm/processes", { id: f.id.value, engine: f.engine.value, port: Number(f.port.value), exe: f.exe.value, model_path: f.model_path.value,
              context: Number(f.context.value), threads: Number(f.threads.value), gpu_layers: Number(f.gpu_layers.value), parallel: Number(f.parallel.value),
              autostart: f.autostart.checked, extra_args: f.extra.value.split(/\s+/).filter(Boolean) });
            toast(tr("Saved")); await processes(); }) }, t("llm_save"))));
      }
      put(panel, ...out);
    }

    // ---------------- routing ----------------
    async function routing() {
      const panel = panels.routing;
      const [cfg, { agents }, recs] = await Promise.all([api("GET", "/api/llm"), api("GET", "/api/agents"), api("GET", "/api/llm/benchmarks/recommendations")]);
      const routes = { ...cfg.config.routes };
      const ids = cfg.config.models.map((m) => m.id);
      const recOf = Object.fromEntries(recs.map((r) => [r.agent_id, r]));
      const sel = (purpose, idx) => {
        const s = h("select", { testid: `llm-route-${purpose}-${idx}`, disabled: !manage() || null }, h("option", { value: "" }, idx === 0 && purpose !== "default" ? "(default)" : "—"), ids.map((i) => h("option", { value: i }, i)));
        s.value = (routes[purpose] || [])[idx] || "";
        s.addEventListener("change", () => { const c = [...(routes[purpose] || [])]; c[idx] = s.value; routes[purpose] = c.filter(Boolean); });
        return s;
      };
      const rows = [["default", t("llm_default_row")], ...agents.map((a) => [a.id, agentName(a)])].map(([pid, name]) => {
        const r = recOf[pid];
        return h("tr", {}, h("td", {}, name), h("td", {}, sel(pid, 0)), h("td", {}, sel(pid, 1), " ", sel(pid, 2)),
          h("td", { class: "small" }, r ? (r.recommended ? [h("b", {}, r.recommended), ` ${num(r.score, 2)} · ${r.reason}`] : h("span", { class: "muted" }, r.reason)) : ""),
          h("td", {}, manage() && r && r.recommended && r.recommended !== (routes[pid] || [])[0] ? h("button", { class: "btn small", testid: `llm-apply-${pid}`, onclick: () => {
            routes[pid] = [r.recommended, ...r.fallbacks]; guarded(async () => { await api("PUT", "/api/llm/routes", { routes }); toast(tr("Saved")); await routing(); }); } }, t("llm_apply")) : null));
      });
      // Small and strong models: used only for work that has no model of its own (see aai/llm/tiers.py).
      const tiers = { light: [], strong: [], ...(cfg.config.tiers || {}) }, before = JSON.stringify(tiers);
      const tierRow = (key) => [0, 1].map((i) => { const s = h("select", { testid: `llm-tier-${key}-${i}`, "aria-label": `${t(`llm_tier_${key}`)} ${i + 1}`, disabled: !manage() || null }, h("option", { value: "" }, i ? "—" : t("llm_same")), ids.map((x) => h("option", { value: x }, x)));
        s.value = tiers[key][i] || ""; s.addEventListener("change", () => { const c = [...tiers[key]]; c[i] = s.value; tiers[key] = c.filter(Boolean); }); return s; });
      const save = async () => {
        await api("PUT", "/api/llm/routes", { routes });
        if (JSON.stringify(tiers) !== before) await api("PUT", "/api/llm", { ...(await api("GET", "/api/llm")).config, tiers });
        toast(t("saved")); await routing();
      };
      put(panel, h("h4", {}, t("llm_tier_title")), h("p", { class: "muted small" }, t("llm_tier_note")),
        h("div", { class: "two", testid: "llm-tiers" }, ["light", "strong"].map((k) => h("div", {}, h("b", {}, t(`llm_tier_${k}`)), h("div", { class: "row" }, tierRow(k))))),
        h("h4", {}, t("llm_routing")), h("p", { class: "muted small" }, tr("Each agent uses its own model when one is set, then its fallbacks in order, otherwise the default chain. Agents are not changed; only this table is.")),
        h("div", { class: "table-wrap" }, h("table", { testid: "llm-routing" }, h("thead", {}, h("tr", {}, [t("llm_agent"), t("llm_model"), t("llm_fallbacks"), t("llm_recs"), ""].map((c) => h("th", {}, c)))), h("tbody", {}, rows))),
        manage() ? h("button", { class: "btn primary", testid: "llm-routes-save", onclick: () => guarded(save) }, t("llm_save")) : null);
    }

    // ---------------- benchmarks ----------------
    async function bench() {
      const panel = panels.bench;
      const [d, cfg] = await Promise.all([api("GET", "/api/llm/benchmarks"), api("GET", "/api/llm")]);
      const chat = cfg.config.models.filter((m) => { const c = m.capabilities || []; return c.includes("chat") || !c.includes("embeddings"); });
      const mBoxes = chat.map((m) => { const c = h("input", { type: "checkbox", checked: true, testid: `llm-b-model-${m.id}` }); c.dataset.id = m.id; return c; });
      const cBoxes = Object.entries(d.suite.categories).map(([k]) => { const c = h("input", { type: "checkbox", checked: true }); c.dataset.id = k; return c; });
      const detail = h("div", { testid: "llm-bench-detail" });
      const showRun = (rid) => guarded(async () => {
        const r = await api("GET", `/api/llm/benchmarks/${rid}`);
        const models = Object.keys(r.scores);
        const cats = Object.keys(d.suite.categories).filter((c) => models.some((m) => r.scores[m].categories[c] !== undefined));
        put(detail, h("h4", {}, `Run #${r.id} · ${r.status}`, r.error ? h("span", { class: "muted" }, ` ${r.error}`) : ""),
          r.status === "running" ? h("p", {}, `${r.progress.model || ""} · ${r.progress.task || ""} (${r.progress.task_index || 0}/${r.progress.tasks || 0}, model ${r.progress.model_index || 0}/${r.progress.models || 0})`,
            manage() ? h("button", { class: "btn small", onclick: () => guarded(async () => { await api("POST", `/api/llm/benchmarks/${rid}/cancel`); }) }, "Cancel") : "") : "",
          h("div", { class: "table-wrap" }, h("table", { testid: "llm-bench-matrix" },
            h("thead", {}, h("tr", {}, h("th", {}, tr("Category")), models.map((m) => h("th", {}, m)))),
            h("tbody", {}, cats.map((c) => h("tr", {}, h("td", {}, d.suite.categories[c]), models.map((m) => h("td", {}, num(r.scores[m].categories[c], 2))))),
              ...[["overall", "Overall"], ["tokens_per_s", "Tokens per second"], ["avg_latency_ms", "Average latency ms"], ["tool_reliability", "Valid JSON / tool calls"],
                ["compile_rate", "Compiles"], ["test_rate", "Tests pass"], ["security_findings", "Risky code patterns"], ["error_recovery", "Recovered after failure"], ["skipped", "Skipped (toolchain missing)"]]
                .map(([k, label]) => h("tr", {}, h("td", {}, h("b", {}, label)), models.map((m) => h("td", {}, String(r.scores[m][k] ?? "—"))))),
              h("tr", {}, h("td", {}, h("b", {}, tr("Peak RAM / process / VRAM MB"))), models.map((m) => { const p = r.scores[m].peak || {}; return h("td", {}, `${p.ram_used_mb ?? "—"} / ${p.process_rss_mb ?? "—"} / ${p.gpu_used_mb ?? "—"}`); }))))),
          h("details", {}, h("summary", {}, tr("Task results")), table(["model_id", "category", "task_id", "status", "score", "detail"], r.results, null, "llm-bench-results")));
        if (r.status === "running") setTimeout(() => showRun(rid), 4000);
      });
      put(panel, h("p", { class: "muted small" }, t("llm_bench_note")),
        h("p", { class: "small" }, `Toolchains here: ${Object.entries(d.suite.toolchains).map(([k, v]) => `${k} ${v ? "✓" : "—"}`).join(" · ")} · pytest ${d.suite.pytest ? "✓" : "—"}`),
        manage() ? h("div", {}, h("div", { class: "row" }, h("b", {}, tr("Models: ")), mBoxes.map((c) => h("label", { class: "inline" }, c, ` ${c.dataset.id}`))),
          h("details", {}, h("summary", {}, `Categories (${cBoxes.length})`), h("div", { class: "row" }, cBoxes.map((c) => h("label", { class: "inline" }, c, ` ${d.suite.categories[c.dataset.id]}`)))),
          h("button", { class: "btn primary", testid: "llm-bench-start", onclick: () => guarded(async () => {
            const r = await api("POST", "/api/llm/benchmarks", { models: mBoxes.filter((c) => c.checked).map((c) => c.dataset.id), categories: cBoxes.filter((c) => c.checked).map((c) => c.dataset.id) });
            toast(`Benchmark #${r.id} started`); await bench(); showRun(r.id); }) }, t("llm_run_bench"))) : null,
        h("h4", {}, tr("Runs")), table(["id", "status", "models", "created_by", "created_at", "finished_at"], d.runs.map((r) => ({ ...r, models: r.models.join(", "), created_at: fmt(r.created_at), finished_at: r.finished_at ? fmt(r.finished_at) : "" })), (r) => showRun(r.id), "llm-bench-runs"),
        detail);
      if (d.runs.length) showRun(d.runs[0].id);
    }

    // ---------------- raw configuration and test ----------------
    async function config() {
      const panel = panels.config;
      const d = await api("GET", "/api/llm");
      const purpose = h("input", { value: "default", testid: "llm-test-purpose" });
      const out = h("pre", { testid: "llm-test-output" });
      const cfg = h("textarea", { testid: "llm-config-editor", rows: 18 }, JSON.stringify(d.config, null, 2));
      put(panel, h("h4", {}, t("test_model")), h("div", { class: "row" }, purpose,
        h("button", { class: "btn", testid: "llm-test-button", onclick: () => guarded(async () => {
          out.textContent = JSON.stringify(await api("POST", "/api/llm/test", { purpose: purpose.value }), null, 2); }) }, t("test_model"))), out,
        h("h4", {}, tr("Configuration (endpoints, models, routes, managed processes)")), cfg,
        h("button", { class: "btn primary", testid: "llm-config-save", onclick: () => guarded(async () => {
          await api("PUT", "/api/llm", JSON.parse(cfg.value)); toast(tr("Saved")); route(); }) }, t("save")));
    }

    show("overview");
    // One page-scoped timer; app.js clears it when navigating away.
    every(10000, overview);
  };
})();
