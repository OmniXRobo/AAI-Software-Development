/* Panels at the bottom of the Development Workspace: problems (syntax, last runs, security findings), Git, and the trace
   from each requirement to its code, its tests and what was proven. */
(() => {
  "use strict";
  const { h, api, t, label, num, fmt, icon, pill, empty, toast, guarded, can } = window.AAI;

  Object.assign(window.I18N.en, {
    wp_problems: "Problems", wp_git: "Git", wp_trace: "Traceability", wp_all_good: "No problems found in the files, the last runs and the last security scan.", wp_source: "Found by", wp_place: "Place", wp_message: "Message",
    wp_syntax: "syntax", wp_compile: "compiling", wp_test: "tests", wp_run: "run", wp_security: "security scan", wp_severity_error: "Error", wp_severity_warning: "Warning",
    wp_git_source: "Branches, merging and roll back", wp_git_clean: "Everything is committed.", wp_git_staged: "Commit all changes", wp_ahead: "Branch",
    wp_story: "Requirement", wp_code: "Code", wp_tests: "Tests", wp_result: "Test result", wp_state: "State", wp_no_trace: "There are no user stories yet. A delivery writes them after the requirements.",
    wp_verified: "Results of the verification on {at}.", wp_not_verified: "Nothing was verified yet: the files and tests below exist, but no result was measured.", wp_none: "none",
  });
  Object.assign(window.I18N.ar, {
    wp_problems: "المشكلات", wp_git: "Git", wp_trace: "التتبع", wp_all_good: "لا توجد مشكلات في الملفات وآخر عمليات التشغيل وآخر فحص أمني.", wp_source: "اكتشفها", wp_place: "الموضع", wp_message: "الرسالة",
    wp_syntax: "الصياغة", wp_compile: "التجميع", wp_test: "الاختبارات", wp_run: "التشغيل", wp_security: "الفحص الأمني", wp_severity_error: "خطأ", wp_severity_warning: "تحذير",
    wp_git_source: "الفروع والدمج والتراجع", wp_git_clean: "كل التغييرات محفوظة.", wp_git_staged: "حفظ كل التغييرات", wp_ahead: "الفرع",
    wp_story: "المتطلب", wp_code: "الكود", wp_tests: "الاختبارات", wp_result: "نتيجة الاختبار", wp_state: "الحالة", wp_no_trace: "لا توجد قصص مستخدم بعد. يكتبها التسليم بعد المتطلبات.",
    wp_verified: "نتائج التحقق بتاريخ {at}.", wp_not_verified: "لم يتم التحقق بعد: الملفات والاختبارات أدناه موجودة، لكن لم تُقَس أي نتيجة.", wp_none: "لا يوجد",
  });

  Object.assign(window.LABEL_EN, { implemented: "Implemented", not_implemented: "Not implemented", not_run: "Not run", no_tests_collected: "No tests found", access_rule_failed: "Permission test failed" });
  Object.assign(window.LABEL_AR, { implemented: "منفّذ", not_implemented: "غير منفّذ", not_run: "لم تُشغّل", no_tests_collected: "لا توجد اختبارات", access_rule_failed: "فشل اختبار الصلاحيات" });

  /* ws: { pid, open(path, line), count(n) shows the number of problems on the tab }. Each function gives the content of its tab. */
  function workspacePanels(ws) {
    const base = `/api/projects/${ws.pid}`;
    const file = (path, line) => h("button", { class: "rn-link", type: "button", dir: "ltr", title: path, onclick: () => guarded(() => ws.open(path, line)) }, line ? `${path}:${line}` : path);
    async function problems() {
      const d = await api("GET", `${base}/ws/problems`);
      if (ws.found) ws.found(d.problems);
      ws.count(d.total);
      if (!d.problems.length) return [h("p", { class: "all-good", testid: "ws-no-problems" }, icon("check"), t("wp_all_good"))];
      return [h("div", { class: "table-wrap flush" }, h("table", { class: "dense", testid: "ws-problems" }, h("thead", {}, h("tr", {}, [label("severity"), t("wp_message"), t("wp_place"), t("wp_source")].map((x) => h("th", {}, x)))),
        h("tbody", {}, d.problems.map((p) => h("tr", {}, h("td", {}, h("span", { class: `sev ${p.severity}` }, t(`wp_severity_${p.severity}`))), h("td", { dir: "auto" }, p.message), h("td", {}, file(p.file, p.line)), h("td", {}, t(`wp_${p.source}`)))))))];
    }
    async function git() {
      const g = await api("GET", `${base}/git`), write = can("project.write");
      if (!g.available) return [h("p", { class: "notice" }, t("sc_no_git"), " ", g.reason || "")];
      if (!g.repo) return [empty(t("no_data"), write ? h("button", { class: "btn", testid: "ws-git-init", onclick: () => guarded(async () => { await api("POST", `${base}/git/init`); await ws.again(); }) }, t("sc_init")) : null)];
      const msg = h("input", { testid: "ws-git-message", placeholder: t("sc_message"), maxlength: 500 }), diff = h("pre", { class: "ws-patch", dir: "ltr", hidden: true, testid: "ws-git-diff" });
      const showDiff = () => guarded(async () => {
        const text = (await api("GET", `${base}/git/diff`)).diff || "";
        diff.hidden = false;
        diff.replaceChildren(...text.split("\n").map((l) => h("span", { class: /^(\+\+\+|---|diff |index )/.test(l) ? "d-head" : l[0] === "+" ? "d-add" : l[0] === "-" ? "d-del" : l.startsWith("@@") ? "d-at" : null }, `${l}\n`)));
      });
      return [h("div", { class: "ws-git" }, h("section", {}, h("h4", {}, `${t("sc_changes")} (${num(g.changes.length)})`),
        g.changes.length ? h("ul", { class: "ws-list", testid: "ws-git-changes" }, g.changes.map((c) => h("li", {}, h("code", { class: "git-code" }, c.code.trim() || "M"), " ", file(c.path.replace(/^.* -> /, "").replace(/^"|"$/g, ""))))) : h("p", { class: "muted" }, t("wp_git_clean")),
        g.changes.length ? h("div", { class: "row" }, h("button", { class: "btn small", testid: "ws-git-show", onclick: showDiff }, t("sc_diff"))) : null,
        write && g.changes.length ? h("div", { class: "row ws-git-commit" }, msg, h("button", { class: "btn small primary", testid: "ws-git-commit", onclick: () => guarded(async () => {
          if (!msg.value.trim()) { msg.focus(); return; }
          await api("POST", `${base}/git/commit`, { message: msg.value.trim() }); toast(t("sc_commit")); await ws.again(); }) }, t("wp_git_staged"))) : null, diff),
      h("section", {}, h("div", { class: "card-head" }, h("h4", {}, `${t("sc_history")} · ${t("sc_branch")} `, h("bdi", {}, g.branch)), h("span", { class: "spacer" }), h("a", { class: "small", href: "#/sourcecontrol" }, t("wp_git_source"))),
        g.log.length ? h("ol", { class: "ws-commits", testid: "ws-git-log" }, g.log.map((c) => h("li", {}, h("code", {}, c.sha.slice(0, 8)), h("span", { dir: "auto" }, c.subject), h("span", { class: "muted small" }, `${c.author} · ${fmt(c.date)}`)))) : h("p", { class: "muted" }, t("no_data"))))];
    }
    async function trace() {
      const d = await api("GET", `${base}/ws/trace`);
      if (!d.stories.length) return [empty(t("wp_no_trace"))];
      const files = (list) => (list.length ? h("div", { class: "trace-files" }, list.slice(0, 6).map((f) => file(f)), list.length > 6 ? h("span", { class: "muted small", title: list.slice(6).join("\n") }, `+${num(list.length - 6)}`) : null) : h("span", { class: "muted" }, t("wp_none")));
      return [h("p", { class: "muted small", testid: "ws-trace-note" }, d.verified_at ? t("wp_verified").replace("{at}", () => fmt(d.verified_at)) : t("wp_not_verified")),
        h("div", { class: "table-wrap flush" }, h("table", { class: "dense", testid: "ws-trace" }, h("thead", {}, h("tr", {}, [t("wp_story"), t("wp_code"), t("wp_tests"), t("wp_result"), t("wp_state")].map((x) => h("th", {}, x)))),
          h("tbody", {}, d.stories.map((s) => h("tr", {}, h("td", { dir: "auto" }, h("b", {}, s.story), ` ${s.title || ""}`), h("td", {}, files(s.code)), h("td", {}, files(s.tests)), h("td", {}, label(s.result.replaceAll(" ", "_"))), h("td", {}, pill(s.status.replaceAll(" ", "_"))))))))];
    }
    return { problems, git, trace };
  }
  Object.assign(window.AAI, { workspacePanels });
})();
