/* Run and debug in the Development Workspace: compile, test, start the application, and stop it at a line to look at its
   values. Everything runs in a copy of the project on the AAI computer (aai/workspace/jobs.py). */
(() => {
  "use strict";
  const { h, api, t, tr, num, pill, icon, toast, guarded, can, every, empty, clock } = window.AAI;

  Object.assign(window.I18N.en, {
    rn_tab: "Run and debug", rn_compile: "Compile", rn_test: "Run all tests", rn_test_one: "Run this test", rn_start: "Start the application", rn_debug_app: "Debug the application",
    rn_debug_test: "Debug this test", rn_debug_tests: "Debug all tests", rn_which: "Test", rn_all_tests: "All tests", rn_stop: "Stop", rn_runs: "Runs", rn_none: "Nothing was run yet. Choose what to run above.",
    rn_intro: "Runs use a copy of the saved files, so they never disturb an agent that is working.", rn_no_start: "AAI does not know yet how to start this application. It learns that when the development stage is finished.",
    rn_no_debug: "Stopping at a line works for Java, .NET, PHP and Python projects.", rn_break_hint: "To stop at a line, open a file and click its line number (or press F9 on the line).",
    rn_preparing: "is being prepared", rn_building: "is being compiled", rn_running: "is running", rn_paused: "stopped at a line", rn_open_app: "Open the application", rn_accounts: "Test accounts",
    rn_continue: "Continue", rn_next: "Next line", rn_step: "Into the call", rn_out: "Out of the call", rn_calls: "How the program got here", rn_values: "Values", rn_eval: "Value of an expression", rn_eval_do: "Show",
    rn_why_break: "The program stopped at your line", rn_why_step: "The program stopped at the next line", rn_why_error: "The program stopped at an error", rn_no_values: "No values at this line.",
    rn_library: "Library code in between", rn_marks: "Stop at", rn_unmark: "Do not stop at", rn_fix: "Ask an agent to fix this", rn_fixing: "The development agent got the task", rn_output: "Output", rn_noted: "The program stops there the next time it reaches the line.",
    rn_wait_break: "The program runs. It stops when it reaches one of your lines.", rn_no_marks: "No line is chosen, so the program will not stop.", rn_assist: "Fix it with the assistant", rn_assist_ask: "This run failed. Find the cause and fix it.", rn_request: "The program stops when a page or an address of the application runs the line. Open the application and use it.",
  });
  Object.assign(window.I18N.ar, {
    rn_tab: "التشغيل وتتبع الأخطاء", rn_compile: "تجميع الكود", rn_test: "تشغيل كل الاختبارات", rn_test_one: "تشغيل هذا الاختبار", rn_start: "تشغيل التطبيق", rn_debug_app: "تتبع أخطاء التطبيق",
    rn_debug_test: "تتبع هذا الاختبار", rn_debug_tests: "تتبع كل الاختبارات", rn_which: "الاختبار", rn_all_tests: "كل الاختبارات", rn_stop: "إيقاف", rn_runs: "عمليات التشغيل", rn_none: "لم يتم تشغيل أي شيء بعد. اختر ما تريد تشغيله أعلاه.",
    rn_intro: "يستخدم التشغيل نسخة من الملفات المحفوظة، فلا يعطل أي وكيل يعمل.", rn_no_start: "لا يعرف النظام بعد كيفية تشغيل هذا التطبيق. سيعرف ذلك عند انتهاء مرحلة التطوير.",
    rn_no_debug: "التوقف عند سطر معين متاح لمشاريع Java و.NET وPHP وPython.", rn_break_hint: "للتوقف عند سطر، افتح ملفاً واضغط على رقم السطر (أو اضغط F9 على السطر).",
    rn_preparing: "قيد التحضير", rn_building: "قيد التجميع", rn_running: "قيد التشغيل", rn_paused: "متوقف عند سطر", rn_open_app: "فتح التطبيق", rn_accounts: "حسابات الاختبار",
    rn_continue: "متابعة", rn_next: "السطر التالي", rn_step: "الدخول إلى الاستدعاء", rn_out: "الخروج من الاستدعاء", rn_calls: "كيف وصل البرنامج إلى هنا", rn_values: "القيم", rn_eval: "قيمة تعبير", rn_eval_do: "عرض",
    rn_why_break: "توقف البرنامج عند السطر الذي اخترته", rn_why_step: "توقف البرنامج عند السطر التالي", rn_why_error: "توقف البرنامج عند خطأ", rn_no_values: "لا توجد قيم عند هذا السطر.",
    rn_library: "كود المكتبات بينها", rn_marks: "التوقف عند", rn_unmark: "عدم التوقف عند", rn_fix: "اطلب من وكيل إصلاح ذلك", rn_fixing: "استلم وكيل التطوير المهمة", rn_output: "المخرجات", rn_noted: "سيتوقف البرنامج هناك عند وصوله إلى السطر في المرة القادمة.",
    rn_wait_break: "البرنامج يعمل، وسيتوقف عند وصوله إلى أحد السطور التي اخترتها.", rn_no_marks: "لم يتم اختيار أي سطر، لذلك لن يتوقف البرنامج.", rn_assist: "إصلاحه بالمساعد", rn_assist_ask: "فشل هذا التشغيل. ابحث عن السبب وأصلحه.", rn_request: "يتوقف البرنامج عندما تشغّل صفحة أو عنوان في التطبيق هذا السطر. افتح التطبيق واستخدمه.",
  });

  const PLACE = /((?:[A-Za-z]:)?[\w./\\$-]+\.(?:java|py|cs|php|js|ts|tsx|jsx|html|sql|xml|css|vb))(?:"?, line |:\[|:|\()(\d+)/g;
  /* ws: { pid, files() -> paths, current() -> open path, open(path, line), save() -> saves unsaved text, marks: Map path -> Set of lines,
           now(path, line) shows where the program stands, alive() } */
  function runPanel(ws) {
    const write = can("project.write"), url = `/api/projects/${ws.pid}/ws/jobs`;
    const bar = h("div", { class: "row rn-bar" }), marksEl = h("div", { class: "rn-marks", testid: "rn-marks" }), runs = h("div", { class: "row rn-runs", testid: "rn-runs" });
    const head = h("div", { testid: "rn-head", role: "status" }), debug = h("div", { testid: "rn-debug" }), out = h("div", { class: "ws-term rn-out", testid: "rn-output", tabindex: "0", role: "log", "aria-label": t("rn_output") });
    const which = h("select", { testid: "rn-which", "aria-label": t("rn_which") });
    const el = h("div", { class: "rn" }, bar, h("p", { class: "muted small" }, t("rn_intro"), " ", h("span", { testid: "rn-hint" })), marksEl, runs, head, debug, out);
    let options = null, jobs = [], id = null, view = null, next = 0, rest = "", place = "", busy = false;

    // ---------------- output ----------------
    function fileOf(name) {  // the file of the project that a path of the output means (the run works in a copy)
      const path = name.replaceAll("\\", "/").replace(/^\.\//, ""), all = ws.files();
      const best = all.filter((f) => path === f || path.endsWith(`/${f}`)).sort((a, b) => b.length - a.length)[0];
      if (best) return best;
      const some = all.filter((f) => f.endsWith(`/${path}`));
      return some.length === 1 ? some[0] : null;
    }
    function line(text) {
      const parts = [];
      let last = 0;
      for (const m of text.matchAll(PLACE)) {
        const file = fileOf(m[1]);
        if (!file) continue;
        parts.push(text.slice(last, m.index), h("button", { class: "rn-link", type: "button", onclick: () => guarded(() => ws.open(file, Number(m[2]))) }, m[0]));
        last = m.index + m[0].length;
      }
      parts.push(text.slice(last));
      return h("div", { class: /\berror\b|\bFAILED\b|Exception|Traceback/i.test(text) ? "rn-bad" : null }, parts, text ? null : "\u00a0");
    }
    function print(text, ended) {
      const lines = (rest + text).split(/\r?\n/);
      rest = ended ? "" : lines.pop();
      if (ended && lines.at(-1) === "") lines.pop();
      if (!lines.length) return;
      const follow = out.scrollHeight - out.scrollTop - out.clientHeight < 40;
      out.append(...lines.map(line));
      while (out.childNodes.length > 5000) out.firstChild.remove();
      if (follow) out.scrollTop = out.scrollHeight;
    }

    // ---------------- lines to stop at ----------------
    const marks = () => [...ws.marks].flatMap(([file, lines]) => [...lines].sort((a, b) => a - b).map((n) => ({ file, line: n })));
    const debugging = () => view && view.kind.startsWith("debug") && view.status === "running";
    function drawMarks() {
      const all = marks();
      marksEl.replaceChildren(...(all.length ? [h("span", { class: "muted small" }, `${t("rn_marks")}: `), ...all.map((m) => h("span", { class: "rn-mark" },
        h("button", { class: "rn-link", type: "button", dir: "ltr", onclick: () => guarded(() => ws.open(m.file, m.line)) }, `${m.file.split("/").at(-1)}:${m.line}`),
        h("button", { class: "btn ghost small", type: "button", "aria-label": `${t("rn_unmark")} ${m.file}:${m.line}`, onclick: () => guarded(() => mark(m.file, m.line)) }, icon("close"))))] : []));
    }
    async function mark(file, n) {
      const lines = ws.marks.get(file) || new Set(), on = !lines.has(n);
      if (on) lines.add(n); else lines.delete(n);
      if (lines.size) ws.marks.set(file, lines); else ws.marks.delete(file);
      drawMarks(); ws.marked(file);
      if (debugging()) { await api("POST", `/api/ws/jobs/${id}/debug`, { do: on ? "break" : "clear", file, line: n }); if (on) toast(t("rn_noted")); }
    }

    // ---------------- buttons ----------------
    const start = (kind, file) => guarded(async () => {
      await ws.save();
      const job = await api("POST", url, { kind, file: file || "", breakpoints: marks() });
      await load(job.id);
    });
    const button = (kind, word, file, main) => h("button", { class: `btn small${main ? " primary" : ""}`, testid: `rn-${kind}`, disabled: !write, onclick: () => start(kind, file && file()) }, t(word));
    function drawBar() {
      const keep = which.value, tests = options.tests, cur = ws.current();
      which.replaceChildren(h("option", { value: "" }, t("rn_all_tests")), ...tests.map((f) => h("option", { value: f }, f)));
      which.value = tests.includes(keep) ? keep : tests.includes(cur) ? cur : "";
      const one = () => which.value;
      const test = button("test", "rn_test", one), dbg = options.debug_test ? button("debug_test", "rn_debug_tests", one) : null;
      const names = () => { test.textContent = t(one() ? "rn_test_one" : "rn_test"); if (dbg) dbg.textContent = t(one() ? "rn_debug_test" : "rn_debug_tests"); };
      which.onchange = names; names();
      bar.replaceChildren(button("compile", "rn_compile", null, true), h("span", { class: "rn-group" }, tests.length ? which : null, test, dbg),
        options.start ? h("span", { class: "rn-group" }, button("start", "rn_start"), options.debug_app ? button("debug_app", "rn_debug_app") : null) : "");
      el.querySelector("[data-testid=rn-hint]").textContent = [options.start ? "" : t("rn_no_start"), options.debug_missing || t(options.debug_test ? "rn_break_hint" : "rn_no_debug")].filter(Boolean).join(" ");
    }
    const WORD = { compile: "rn_compile", test: "rn_test", start: "rn_start", debug_app: "rn_debug_app", debug_test: "rn_debug_tests" };
    const nameOf = (j) => t(j.file && j.kind === "test" ? "rn_test_one" : j.file && j.kind === "debug_test" ? "rn_debug_test" : WORD[j.kind]) + (j.file ? ` · ${j.file.split("/").at(-1)}` : "");
    function drawRuns() {
      runs.replaceChildren(...(jobs.length > 1 ? [h("span", { class: "muted small" }, `${t("rn_runs")}:`), ...jobs.map((j) => h("button", { class: `btn small${j.id === id ? " primary" : ""}`, "aria-pressed": String(j.id === id), testid: `rn-run-${j.id}`, onclick: () => guarded(() => choose(j.id)) },
        `${j.status === "running" ? "● " : j.status === "succeeded" ? "✓ " : j.status === "failed" ? "✗ " : ""}${nameOf(j)}`))] : []));
    }

    // ---------------- one run ----------------
    function drawHead() {
      if (!view) { head.replaceChildren(empty(t("rn_none"))); return; }
      const run = view.status === "running";
      head.replaceChildren(h("div", { class: "row rn-head" }, h("b", { dir: "auto" }, nameOf(view)), run ? h("span", { class: `pill s-${view.phase === "paused" ? "waiting" : "running"}`, testid: "rn-phase" }, t(`rn_${view.phase}`)) : h("span", { testid: "rn-status" }, pill(view.status)),
        h("span", { class: "muted small", dir: "ltr", testid: "rn-time" }, clock(view.seconds)),
        view.url && run ? h("a", { class: "btn small primary", href: view.url, target: "_blank", rel: "noopener", testid: "rn-url" }, `${t("rn_open_app")} (${view.url})`) : null,
        run && write ? h("button", { class: "btn small danger", testid: "rn-stop", onclick: () => guarded(async () => { await api("POST", `/api/ws/jobs/${id}/stop`); await poll(); }) }, t("rn_stop")) : null,
        view.status === "failed" && ws.ask ? h("button", { class: "btn small primary", testid: "rn-assist", onclick: () => guarded(assist) }, t("rn_assist")) : null,
        view.status === "failed" && can("task.create") ? h("button", { class: "btn small", testid: "rn-fix", onclick: () => guarded(fix) }, t("rn_fix")) : null),
      view.error ? h("p", { class: "error", dir: "auto", testid: "rn-error" }, line(view.error)) : "",
      view.url && run && options.users.length ? h("details", {}, h("summary", {}, t("rn_accounts")), h("ul", { class: "ws-list" }, options.users.map((u) => h("li", { dir: "auto" }, `${u.role || ""}: `, h("code", {}, u.username), " / ", h("code", {}, u.password))))) : "");
    }
    /* The place of the error is opened, so that the assistant and the person look at the same code. */
    async function assist() {
      const place = view.error.match(/([\w./\\-]+\.\w+) line (\d+)/), file = place && fileOf(place[1]);
      if (file) await ws.open(file, Number(place[2]));
      await ws.ask(t("rn_assist_ask"), id);
    }
    async function fix() {
      const text = [...out.childNodes].map((x) => x.textContent).join("\n");
      const what = { compile: "compiling the project", test: "the tests", start: "starting the application", debug_app: "starting the application", debug_test: "the tests" }[view.kind];
      const task = await api("POST", "/api/tasks", { project_id: ws.pid, agent_id: "autonomous_coding", title: `Fix the error of ${what}${view.file ? ` (${view.file})` : ""}`.slice(0, 300),
        instructions: `A person ran this in the workspace and it failed: ${what}${view.file ? `, file ${view.file}` : ""}.\nFind the cause, correct it in the code of the application and check it. Do not weaken or remove tests.\n\nFirst error: ${view.error || "see the output"}\n\nEnd of the output:\n${text.slice(-6000)}` });
      toast(`${t("rn_fixing")}: #${task.id}`);
    }
    const act = (what, more) => guarded(async () => { await api("POST", `/api/ws/jobs/${id}/debug`, { do: what, ...more }); await poll(); });
    let shown = "";
    function drawDebug() {
      const stop = view && view.stopped, sig = JSON.stringify([id, stop, view && view.values, debugging(), marks().length]);
      if (sig === shown) return;
      shown = sig;
      if (!debugging()) { debug.replaceChildren(); return; }
      if (!stop) { debug.replaceChildren(h("p", { class: "muted", testid: "rn-waiting" }, t(marks().length ? "rn_wait_break" : "rn_no_marks"), marks().length && view.url ? ` ${t("rn_request")}` : "")); return; }
      const typed = debug.querySelector("input"), text = h("input", { testid: "rn-expr", dir: "ltr", "aria-label": t("rn_eval"), placeholder: "order.total", value: typed ? typed.value : "" }), focus = typed && document.activeElement === typed;
      const at = stop.stack[stop.frame] || {}, top = stop.stack[0] || {}, why = /exception|error|: /i.test(stop.why) ? "rn_why_error" : (ws.marks.get(top.file) || new Set()).has(top.line) ? "rn_why_break" : "rn_why_step";
      debug.replaceChildren(h("div", { class: "rn-stopped" }, h("p", { testid: "rn-why" }, h("b", {}, t(why)), " ", h("code", { dir: "ltr" }, `${at.file || ""}:${at.line || ""}`), why === "rn_why_error" ? h("span", { dir: "auto" }, ` ${stop.why}`) : null),
        write ? h("div", { class: "row" }, [["continue", "rn_continue", "F5", 1], ["next", "rn_next", "F10"], ["step", "rn_step", "F11"], ["out", "rn_out", "Shift+F11"]].map(([k, word, key, main]) => h("button", { class: `btn small${main ? " primary" : ""}`, testid: `rn-do-${k}`, title: key, onclick: () => act(k) }, t(word)))) : null,
        h("div", { class: "rn-cols" },
          h("div", {}, h("h4", {}, t("rn_values")), stop.variables.length ? h("div", { class: "scroll" }, h("table", { testid: "rn-values" }, h("tbody", {}, stop.variables.map((v) => h("tr", {}, h("th", { scope: "row", dir: "ltr" }, v.name), h("td", { dir: "ltr" }, h("code", {}, v.value)), h("td", { class: "muted small", dir: "ltr" }, v.type || "")))))) : h("p", { class: "muted small" }, t("rn_no_values")),
            write ? h("form", { class: "row", onsubmit: (e) => { e.preventDefault(); if (text.value.trim()) act("eval", { text: text.value.trim(), at: stop.frame }); } }, text, h("button", { class: "btn small", testid: "rn-eval" }, t("rn_eval_do"))) : null,
            view.values.length ? h("ul", { class: "ws-list", testid: "rn-evals" }, [...view.values].reverse().map((v) => h("li", { dir: "ltr" }, h("code", {}, v.expression), " = ", h("code", {}, v.value)))) : null),
          h("div", {}, h("h4", {}, t("rn_calls")), h("ol", { class: "ws-list", testid: "rn-stack" }, stop.stack.map((f, i) => [f, i]).filter(([f, i]) => f.ours || i === 0).map(([f, i]) => h("li", {}, f.ours ? h("button", { class: `rn-link${i === stop.frame ? " now" : ""}`, type: "button", dir: "ltr", disabled: !write, onclick: () => act("frame", { at: i }) }, `${f.function} · ${f.file.split("/").at(-1)}:${f.line}`) : h("span", { class: "muted small", dir: "ltr" }, f.function)))),
            stop.stack.some((f, i) => i && !f.ours) ? h("details", {}, h("summary", { class: "muted small" }, t("rn_library")), h("p", { class: "muted small", dir: "ltr" }, stop.stack.filter((f, i) => i && !f.ours).map((f) => f.function).join(" ← "))) : null))));
      if (focus) debug.querySelector("input").focus();
    }
    async function follow() {  // the editor shows the line where the program stands
      const stop = view && view.stopped, f = stop && stop.stack[stop.frame];
      const at = f && f.ours ? `${f.file}:${f.line}` : "";
      if (at === place) return;
      place = at;
      if (at) { ws.now(f.file, f.line); await ws.open(f.file, f.line, true); } else ws.now(null);
    }
    async function poll() {
      if (id === null || busy) return;
      busy = true;
      try {
        const asked = id, v = await api("GET", `/api/ws/jobs/${asked}?after=${next}`);
        if (asked !== id) return;
        const ended = v.status !== "running", was = view && view.status;
        view = v; print(v.output, ended && !v.output.length); next = v.next;
        if (ended && was === "running") { jobs = (await api("GET", url)).jobs; drawRuns(); }
        const sig = JSON.stringify([v.id, v.status, v.phase, v.url, v.error]);
        if (head.dataset.sig !== sig) { if (ws.changed) ws.changed(); drawHead(); head.dataset.sig = sig; } else { const time = head.querySelector("[data-testid=rn-time]"); if (time) time.textContent = clock(v.seconds); }
        drawDebug();
        await follow();
      } finally { busy = false; }
    }
    async function choose(which) {
      if (which !== id) { id = which; view = null; next = 0; rest = ""; out.replaceChildren(); }
      drawRuns();
      await poll();
    }
    async function load(want) {
      const d = await api("GET", url);
      options = d.options; jobs = d.jobs;
      drawBar(); drawMarks();
      const last = want ?? (jobs.some((j) => j.id === id) ? id : (jobs.find((j) => j.status === "running") || jobs[0] || {}).id);
      if (last === undefined) { id = null; view = null; drawHead(); return; }
      await choose(last);
    }
    // A run that ended is asked once more, for the last part of its output.
    every(1000, () => (ws.alive() && id !== null && view && (view.status === "running" || view.output.length || rest) ? poll() : null));
    /* F5, F10, F11 and Shift+F11, as in other development tools, while the program stands at a line. */
    document.addEventListener("keydown", (e) => {
      if (!ws.alive() || !write || !debugging() || !view.stopped) return;
      const what = { F5: "continue", F10: "next", F11: e.shiftKey ? "out" : "step" }[e.key];
      if (what && !e.ctrlKey && !e.altKey) { e.preventDefault(); act(what); }
    });
    return { el, load, mark, failed: () => (view && view.status === "failed" ? id : null), running: () => Boolean(view && view.status === "running") };
  }
  Object.assign(window.AAI, { runPanel });
})();
