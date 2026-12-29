/* One task, one member or one merge request of an AI team, with what a person can do about it. */
(() => {
  "use strict";
  const { h, api, t, teamWords: tr, label, num, fmt, ago, pill, toast, guarded, dialog, confirmed, ask, can, useProject, documentText, PAGES } = window.AAI;
  const { fill, link, card, grid, percentBar, live, act, manage, prioritySelect, taskLine, mergeTable, checkTable, commitList, defectTable, messageList, activityList } = window.AAI.teamParts;

  Object.assign(window.I18N.en, {
    td_back_board: "Task board", td_back_team: "Team dashboard", td_back_code: "Code integration", td_retry: "Try again", td_retry_q: "What should the member do differently or know?", td_cancel: "Cancel the task", td_cancel_q: "Cancel this task? Tasks that need it go on without it.", td_split: "Split the task", td_split_hint: "Give each part a title. Tasks that need this task then need all parts.",
    td_part: "Part {n}", td_more_part: "Another part", td_member: "Give it to", td_due: "Due date", td_save: "Save changes", td_saved: "Saved.", td_needs: "Needs", td_needed_by: "Needed by", td_criteria: "Acceptance criteria", td_deliverable: "Deliverable", td_start: "Starts when", td_stories: "User stories", td_rounds: "Attempts", td_runs: "Work of the agents", td_kind: "Work", td_model: "Model", td_agent_task: "Steps",
    td_history: "History", td_blocked: "Why it does not go on", td_module: "Module", td_area: "Area", td_created: "Created by", td_started: "Started", td_ended: "Finished", td_parts: "Parts", td_branch: "Branch", td_review: "Review status", td_no_runs: "No agent has worked on it yet.", td_description: "Description", td_actions: "Change this task",
    td_pause: "Pause", td_resume: "Continue", td_cancel_member: "Cancel this agent", td_remove: "Remove from the team", td_cancel_member_q: "Cancel this agent? Its open tasks go to other members with the same role.", td_remove_q: "Remove this member from the team? Its open tasks go to other members. Its commits and history stay.", td_edit: "Edit the profile",
    td_profile: "Profile", td_skills: "Skills", td_duties: "Responsibilities", td_modules: "Modules", td_current: "Works on", td_deliverables: "Deliverables", td_files: "{n} files", td_commits: "Commits", td_checks: "Builds and tests", td_reviews: "Reviews by this member", td_reported: "Reported defects", td_correct: "Defects to correct", td_talk: "Messages", td_tasks: "Tasks", td_member_id: "Member ID", td_none: "Nothing yet.",
    td_author: "Author", td_reviewer: "Reviewer", td_files_changed: "Changed files", td_conflict: "Conflicts in", td_diff: "Changes", td_approve: "Accept the change", td_changes: "Ask for changes", td_changes_q: "What must be changed?", td_gate: "A person approves this document on the Approvals page.", td_open_approval: "Open the approval", td_decide: "Your review", td_decide_hint: "Your decision counts instead of the review of the member. The change is merged after its build and tests pass.", td_decided: "Your review is recorded.", td_notes: "Notes of the review", td_task: "Task", td_merged: "Merged", td_no_diff: "No changes to show.", td_mockups: "Screens of the design",
  });
  Object.assign(window.I18N.ar, {
    td_back_board: "لوحة المهام", td_back_team: "لوحة الفريق", td_back_code: "تكامل الشفرة", td_retry: "إعادة المحاولة", td_retry_q: "ما الذي يجب أن يفعله العضو بشكل مختلف أو يعرفه؟", td_cancel: "إلغاء المهمة", td_cancel_q: "هل تريد إلغاء هذه المهمة؟ تستمر المهام التي تحتاجها بدونها.", td_split: "تقسيم المهمة", td_split_hint: "أعطِ كل جزء عنواناً. المهام التي تحتاج هذه المهمة ستحتاج كل الأجزاء.",
    td_part: "الجزء {n}", td_more_part: "جزء آخر", td_member: "إسنادها إلى", td_due: "تاريخ الاستحقاق", td_save: "حفظ التغييرات", td_saved: "تم الحفظ.", td_needs: "تحتاج", td_needed_by: "تحتاجها", td_criteria: "معايير القبول", td_deliverable: "المُخرَج", td_start: "تبدأ عندما", td_stories: "قصص المستخدمين", td_rounds: "المحاولات", td_runs: "عمل الوكلاء", td_kind: "العمل", td_model: "النموذج", td_agent_task: "الخطوات",
    td_history: "السجل", td_blocked: "لماذا لا تستمر", td_module: "الوحدة", td_area: "المجال", td_created: "أنشأها", td_started: "البدء", td_ended: "الانتهاء", td_parts: "الأجزاء", td_branch: "الفرع", td_review: "حالة المراجعة", td_no_runs: "لم يعمل عليها أي وكيل بعد.", td_description: "الوصف", td_actions: "تغيير هذه المهمة",
    td_pause: "إيقاف مؤقت", td_resume: "متابعة", td_cancel_member: "إلغاء هذا الوكيل", td_remove: "إزالة من الفريق", td_cancel_member_q: "هل تريد إلغاء هذا الوكيل؟ تنتقل مهامه المفتوحة إلى أعضاء آخرين في الدور نفسه.", td_remove_q: "هل تريد إزالة هذا العضو من الفريق؟ تنتقل مهامه المفتوحة إلى أعضاء آخرين. تبقى التزاماته وسجله.", td_edit: "تعديل الملف",
    td_profile: "الملف", td_skills: "المهارات", td_duties: "المسؤوليات", td_modules: "الوحدات", td_current: "يعمل على", td_deliverables: "المُخرَجات", td_files: "{n} ملفات", td_commits: "الالتزامات", td_checks: "البناء والاختبارات", td_reviews: "مراجعات هذا العضو", td_reported: "العيوب المبلغ عنها", td_correct: "عيوب للتصحيح", td_talk: "الرسائل", td_tasks: "المهام", td_member_id: "معرّف العضو", td_none: "لا شيء بعد.",
    td_author: "الكاتب", td_reviewer: "المراجع", td_files_changed: "الملفات المتغيرة", td_conflict: "تعارضات في", td_diff: "التغييرات", td_approve: "قبول التغيير", td_changes: "طلب تغييرات", td_changes_q: "ما الذي يجب تغييره؟", td_gate: "يوافق شخص على هذا المستند في صفحة الموافقات.", td_open_approval: "فتح الموافقة", td_decide: "مراجعتك", td_decide_hint: "يُحتسب قرارك بدلاً من مراجعة العضو. يُدمج التغيير بعد نجاح بنائه واختباراته.", td_decided: "تم تسجيل مراجعتك.", td_notes: "ملاحظات المراجعة", td_task: "المهمة", td_merged: "دُمج", td_no_diff: "لا توجد تغييرات للعرض.", td_mockups: "شاشات التصميم",
  });

  const ltr = (...x) => h("bdi", { dir: "ltr" }, x);
  const patchView = (text) => h("pre", { class: "ws-term ws-patch ws-change tm-patch", dir: "ltr", tabindex: 0 }, String(text).split("\n").map((l) => h("div", { class: /^(\+\+\+|---|diff |index )/.test(l) ? "d-head" : l[0] === "+" ? "d-add" : l[0] === "-" ? "d-del" : l.startsWith("@@") ? "d-at" : null }, l || " ")));
  window.AAI.patchView = patchView;
  const mockups = (merge, names) => {
    const frame = h("iframe", { class: "mock-frame", sandbox: "", title: t("screen_preview"), testid: "team-mockup-frame" }), show = (n) => { frame.src = `/api/team/merges/${merge}/mockups/${encodeURIComponent(n)}`; };
    show(names[0]);
    return h("div", { testid: "team-mockups" }, h("h4", {}, t("td_mockups")), h("div", { class: "row" }, names.map((n) => h("button", { class: "btn small", type: "button", testid: `team-mockup-${n}`, onclick: () => show(n) }, n))), frame);
  };
  window.AAI.teamMockups = mockups;
  const facts = (rows) => h("dl", { class: "facts-grid" }, rows.filter(([, v]) => v !== null && v !== undefined && v !== "" && !(Array.isArray(v) && !v.length)).map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", { dir: "auto" }, v))));
  const back = (key, href) => h("a", { class: "btn small", href, testid: "team-back" }, t(key));
  const items = (rows) => (rows.length ? h("ul", { class: "tm-list" }, rows) : h("p", { class: "muted" }, t("td_none")));
  const some = (title, testid, rows, make) => (rows.length ? card(`${title} (${num(rows.length)})`, testid, make(rows)) : null);
  const one = (page, path, draw) => { const box = h("div", { class: "tm" }); page.append(box); return live(box, async () => { const d = await api("GET", path); useProject(d.team ? d.team.project_id : d.project_id); return d; }, draw); };

  // ---------------- one task ----------------
  PAGES["team-task"] = (page, arg) => one(page, `/api/team/tasks/${Number(arg)}`, (x, again) => {
    const over = ["completed", "cancelled"].includes(x.status), post = (action, note) => api("POST", `/api/team/tasks/${x.id}/control`, { action, note: note || "" });
    const refs = (rows) => rows.map((o, i) => [i ? ", " : "", link("task", o.id, `${o.code} ${tr(o.title)}`), " ", pill(o.status)]);
    const actions = manage() ? h("div", { class: "row" },
      ["failed", "blocked", "cancelled"].includes(x.status) ? h("button", { class: "btn small primary", testid: "task-retry", onclick: () => act(again, async () => { const note = await ask(t("td_retry_q")); if (note === null) return false; await post("retry", note); return true; }) }, t("td_retry")) : null,
      ["develop", "test", "automation"].includes(x.kind) && !over && !["pending_review", "approved"].includes(x.status) ? h("button", { class: "btn small", testid: "task-split", onclick: () => split(x, again) }, t("td_split")) : null,
      over ? null : h("button", { class: "btn small danger", testid: "task-cancel", onclick: () => act(again, async () => { if (!await confirmed(t("td_cancel_q"), t("td_cancel"))) return false; await post("cancel"); return true; }) }, t("td_cancel"))) : null;
    return [h("section", { class: "card", testid: "team-task" }, h("div", { class: "card-head" }, h("h3", { dir: "auto" }, `${x.code} ${tr(x.title)}`), pill(x.status), h("span", { class: "spacer" }), back("td_back_board", "#/team-board")), percentBar(x.progress, x.code),
      x.blocked_reason && !over ? h("div", { class: "notice", role: "alert", testid: "task-blocked" }, h("b", {}, `${t("td_blocked")}: `), h("span", { class: "tm-text", dir: "auto" }, x.blocked_reason)) : null, actions,
      facts([[t("tm_member"), x.member ? link("member", x.member_id, x.member, { dir: "ltr" }) : t("tm_nobody")], [t("tm_role"), tr(label(x.role))], [t("td_area"), label(x.area)], [t("td_module"), x.module || x.epic], [t("tm_priority"), num(x.priority)], [t("tw_size"), num(x.weight)], [t("td_rounds"), num(x.rounds)], [t("td_review"), x.review_status ? label(x.review_status) : ""],
        [t("td_branch"), x.branch ? h("code", { dir: "ltr" }, x.branch) : ""], [t("td_due"), x.due_at], [t("td_started"), fmt(x.started_at)], [t("td_ended"), fmt(x.completed_at)], [t("td_created"), x.created_by], [t("td_deliverable"), tr(x.deliverable)], [t("td_start"), tr(x.start_condition)], [t("td_stories"), x.stories.join(", ")], [t("td_needs"), refs(x.needs)], [t("td_needed_by"), refs(x.needed_by)], [t("td_parts"), refs(x.parts)]])),
    x.description || x.criteria.length ? card(t("td_description"), "task-text", x.description ? h("p", { class: "tm-text", dir: "auto" }, tr(x.description)) : null, x.criteria.length ? [h("h4", {}, t("td_criteria")), h("ul", {}, x.criteria.map((c) => h("li", { dir: "auto" }, tr(c))))] : null) : null,
    manage() && !over ? change(x, again) : null,
    some(t("tm_merges"), "task-merges", x.merges, (r) => mergeTable(r)), some(t("tm_defects"), "task-defects", x.defects, (r) => defectTable(r, again)),
    card(t("td_runs"), "task-runs", grid([t("td_kind"), t("tm_member"), label("status"), t("td_model"), t("td_started"), t("td_ended"), t("td_agent_task")], x.runs.map((r) => h("tr", {}, h("td", {}, label(r.kind)), h("td", {}, ltr(r.member)), h("td", {}, pill(r.status), r.error ? h("div", { class: "small error", dir: "auto" }, String(r.error).slice(0, 240)) : null), h("td", { class: "small" }, ltr(r.model_used || "—")), h("td", { "data-sort": r.created_at }, fmt(r.created_at)), h("td", {}, fmt(r.finished_at) || "—"), h("td", {}, r.task_id ? h("a", { href: `#/workflow/${r.task_id}` }, `#${r.task_id}`) : "—"))), "task-runs-table", t("td_no_runs"))),
    some(t("tm_checks"), "task-checks", x.checks, (r) => checkTable(r)), some(t("td_talk"), "task-messages", x.messages, (r) => messageList(r, again)), card(t("td_history"), "task-history", activityList(x.history))];
  });
  function change(x, again) {
    const box = h("section", { class: "card", testid: "task-change" }, h("h3", {}, t("td_actions")));
    const who = h("select", { name: "member_id", testid: "task-member" }, h("option", { value: x.member_id || "" }, x.member || t("tm_nobody"))), due = h("input", { type: "date", value: x.due_at || "", testid: "task-due" }), first = prioritySelect(x.priority, { testid: "task-priority" });
    who.addEventListener("focus", () => guarded(async () => { if (who.dataset.full) return; who.dataset.full = "1"; const b = await api("GET", `/api/projects/${x.team.project_id}/team/board`); who.append(...b.members.filter((m) => m.id !== x.member_id).map((m) => h("option", { value: m.id }, `${m.code} · ${tr(label(m.role))}`))); }), { once: true });
    box.append(h("div", { class: "fields" }, h("label", {}, h("span", {}, t("td_member")), who), first, h("label", {}, h("span", {}, t("td_due")), due)), h("div", { class: "row end" }, h("button", { class: "btn primary", testid: "task-save", onclick: () => act(again, async () => {
      const data = { priority: Number(first.querySelector("select").value), ...(due.value ? { due_at: due.value } : {}), ...(who.value && Number(who.value) !== x.member_id ? { member_id: Number(who.value) } : {}) };
      await api("PATCH", `/api/team/tasks/${x.id}`, data); toast(t("td_saved")); }) }, t("td_save"))));
    return box;
  }
  function split(x, again) {
    const list = h("div"), add = () => { const n = list.children.length + 1; if (n <= 10) list.append(h("div", { class: "tm-part" }, h("label", {}, h("span", {}, fill("td_part", { n: num(n) })), h("input", { required: true, minlength: 5, maxlength: 300, testid: `part-${n}-title` })), h("label", {}, h("span", {}, t("tm_what")), h("textarea", { rows: 2, maxlength: 8000, testid: `part-${n}-text` })))); };
    add(); add();
    const f = h("form", {}, h("p", { class: "muted" }, t("td_split_hint")), list, h("div", { class: "row end" }, h("button", { class: "btn", type: "button", testid: "part-more", onclick: add }, t("td_more_part")), h("button", { class: "btn primary", type: "submit", testid: "split-save" }, t("td_split"))));
    const win = dialog(t("td_split"), f, "split-dialog");
    f.addEventListener("submit", (e) => { e.preventDefault(); act(again, async () => { await api("POST", `/api/team/tasks/${x.id}/split`, { parts: [...list.children].map((p) => ({ title: p.querySelector("input").value, description: p.querySelector("textarea").value })) }); win.close(); }); });
  }

  // ---------------- one member ----------------
  PAGES["team-member"] = (page, arg) => one(page, `/api/team/members/${Number(arg)}`, (m, again) => {
    const post = (action, question, yes) => act(again, async () => { if (question && !await confirmed(t(question), t(yes))) return false; await api("POST", `/api/team/members/${m.id}/control`, { action }); if (action === "remove") location.hash = "#/team"; return action !== "remove"; });
    const button = (key, action, cls, question) => h("button", { class: `btn small ${cls || ""}`, testid: `member-${action}`, onclick: () => post(action, question, key) }, t(key));
    const now = m.membership;
    return [h("section", { class: "card", testid: "team-member" }, h("div", { class: "card-head" }, h("h3", { dir: "auto" }, m.name === m.code ? m.code : `${m.code} · ${m.name}`), pill(m.state), h("span", { class: "muted" }, tr(m.role_name || label(m.role))), h("span", { class: "spacer" }), back("td_back_team", "#/team")),
      now === "removed" ? null : [percentBar(m.progress, m.code), manage() ? h("div", { class: "row" }, h("button", { class: "btn small", testid: "member-edit", onclick: () => edit(m, again) }, t("td_edit")), now === "active" ? button("td_pause", "pause") : button("td_resume", "resume", "primary"), now === "cancelled" ? null : button("td_cancel_member", "cancel", "", "td_cancel_member_q"), button("td_remove", "remove", "danger", "td_remove_q")) : null],
      facts([[t("tw_specialization"), tr(m.specialization)], [t("td_skills"), (m.skills || []).map(tr).join(", ")], [t("td_duties"), tr(m.responsibilities || "")], [t("td_modules"), [...new Set([...(m.modules || []), ...(m.epics || [])])].join(", ")], [t("td_current"), m.current ? [link("task", m.current.task_id, `${m.current.code} ${tr(m.current.title)}`), " ", h("a", { href: `#/workflow/${m.current.agent_task}`, class: "small" }, t("td_agent_task"))] : ""],
        [t("tm_assigned"), m.assigned === undefined ? "" : fill("tm_of", { a: num(m.completed), b: num(m.assigned) })], [t("tm_last"), m.last_activity_at ? ago(m.last_activity_at) : ""], [t("tm_blockers"), m.blockers && m.blockers.length ? m.blockers.map((b) => h("div", {}, b)) : ""]])),
    card(`${t("td_tasks")} (${num(m.tasks.length)})`, "member-tasks", items(m.tasks.map(taskLine))),
    h("div", { class: "grid-2" }, some(t("td_deliverables"), "member-deliverables", m.deliverables, (r) => items(r.map((x) => h("li", { dir: "auto" }, h("b", {}, x.task), ` ${tr(x.deliverable)}`, x.files.length ? h("details", { "data-key": x.task }, h("summary", { class: "small" }, fill("td_files", { n: num(x.files.length) })), x.files.map((f) => h("div", { class: "small", dir: "ltr" }, h("code", {}, typeof f === "string" ? f : f.path)))) : null)))),
      some(t("td_commits"), "member-commits", m.commits, commitList)),
    some(t("tm_merges"), "member-merges", m.merges, (r) => mergeTable(r)), some(t("td_reviews"), "member-reviews", m.reviews, (r) => mergeTable(r)), some(t("td_checks"), "member-checks", m.checks, (r) => checkTable(r)),
    some(t("td_reported"), "member-reported", m.reported, (r) => defectTable(r, again)), some(t("td_correct"), "member-correct", m.to_correct, (r) => defectTable(r, again)), some(t("td_talk"), "member-messages", m.messages, (r) => messageList(r, again)), card(t("td_history"), "member-history", activityList(m.history))];
  });
  function edit(m, again) {
    const field = (name, title, value, attrs) => h("label", {}, h("span", {}, title), h("input", { name, value: value || "", testid: `edit-${name}`, dir: "auto", ...attrs }));
    const f = h("form", {}, h("div", { class: "fields" }, field("name", t("tw_member_name"), m.name, { maxlength: 80 }), field("specialization", t("tw_specialization"), m.specialization, { maxlength: 120 }), field("skills", t("tw_skills"), (m.skills || []).join(", ")), field("modules", t("tw_modules"), (m.modules || []).join(", "))),
      h("label", {}, h("span", {}, t("tw_duties")), h("textarea", { name: "responsibilities", rows: 4, maxlength: 2000, value: m.responsibilities || "", testid: "edit-responsibilities" })), h("div", { class: "row end" }, h("button", { class: "btn primary", type: "submit", testid: "edit-save" }, t("save"))));
    const win = dialog(`${t("td_edit")}: ${m.code}`, f, "member-edit-dialog"), list = (v) => String(v).split(",").map((x) => x.trim()).filter(Boolean);
    f.addEventListener("submit", (e) => { e.preventDefault(); act(again, async () => { const v = Object.fromEntries(new FormData(f)); await api("PATCH", `/api/team/members/${m.id}`, { ...v, skills: list(v.skills), modules: list(v.modules) }); win.close(); }); });
  }

  // ---------------- one merge request ----------------
  PAGES["team-merge"] = (page, arg) => one(page, `/api/team/merges/${Number(arg)}`, (m, again) => {
    const screens = m.files.map((f) => /^docs\/aai\/mockups\/(.+)\.html$/.exec(f)).filter(Boolean).map((f) => f[1]);
    const decide = (decision) => act(again, async () => { let comment = ""; if (decision === "changes") { comment = await ask(t("td_changes_q")); if (!comment) return false; } await api("POST", `/api/team/merges/${m.id}/decide`, { decision, comment }); toast(t("td_decided")); return true; });
    return [h("section", { class: "card", testid: "team-merge" }, h("div", { class: "card-head" }, h("h3", { dir: "auto" }, `${m.code} ${tr(m.title)}`), pill(m.status), h("span", { class: "spacer" }), back("td_back_code", "#/team-code")),
      facts([[t("td_task"), link("task", m.team_task_id, m.code)], [t("tm_branch"), h("code", { dir: "ltr" }, m.source)], [t("tm_target"), h("code", { dir: "ltr" }, m.target)], [t("td_author"), m.author], [t("td_reviewer"), m.reviewer], [t("tm_review_by"), m.verdict ? label(m.verdict) : ""], [t("tm_check"), m.check ? pill(m.check.status) : ""], [t("td_rounds"), num(m.rounds)], [t("tm_changed"), h("span", { dir: "ltr" }, `+${num(m.additions)} −${num(m.deletions)}`)], [t("td_merged"), m.merged_at ? `${fmt(m.merged_at)} · ${String(m.merged_sha || "").slice(0, 8)}` : ""]]),
      m.conflicts.length && m.status !== "merged" ? h("div", { class: "notice", role: "alert" }, h("b", {}, `${t("td_conflict")}: `), h("span", { dir: "ltr" }, m.conflicts.join(", "))) : null, m.review_notes ? h("div", {}, h("h4", {}, t("td_notes")), h("div", { dir: "auto" }, documentText("notes.md", m.review_notes))) : null,
      m.gate && m.approval_id ? h("div", { class: "notice info" }, t("td_gate"), " ", h("a", { href: `#/approvals/${m.approval_id}` }, t("td_open_approval"))) : !m.gate && m.approval_id && m.status === "waiting_approval" ? h("p", {}, h("a", { class: "btn primary", href: `#/approvals/${m.approval_id}`, testid: "merge-approval" }, t("td_open_approval"))) : null),
    !m.gate && ["review", "needs_person"].includes(m.status) && can("approval.decide") ? card(t("td_decide"), "merge-decide", h("p", { class: "muted small" }, t("td_decide_hint")), h("div", { class: "row" }, h("button", { class: "btn primary", testid: "merge-approve", onclick: () => decide("approve") }, t("td_approve")), h("button", { class: "btn", testid: "merge-changes", onclick: () => decide("changes") }, t("td_changes")))) : null,
    some(t("tm_checks"), "merge-checks", m.checks, (r) => checkTable(r)), some(t("td_commits"), "merge-commits", m.commits, commitList),
    screens.length ? h("section", { class: "card" }, mockups(m.id, screens)) : null,
    card(`${t("td_diff")} (${fill("td_files", { n: num(m.files.length) })})`, "merge-diff", m.diff ? patchView(m.diff) : h("p", { class: "muted" }, t("td_no_diff")))];
  });
})();
