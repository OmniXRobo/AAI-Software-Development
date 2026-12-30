"""Full Auto: a delivery goes on until everything that can be done is done.

A person switched the "Fully automated" mode on for the project (approvals/autopilot.py). When a step stops, AAI works
through a short list of different strategies, never the same one for ever, and records each one with the reason:

1. ``retry``        do it again where it stopped (for a check: with new fix cycles)
2. ``new_start``    start it again from the beginning with the facts of the failure; a failed check sends the code back to
                    the recovery agent
3. ``other_model``  the same with another model, when one is installed and answers

A step that still fails is *set aside*: the exact reason stays on it, and everything that does not depend on it goes on
(``NEEDS``). Nothing is overridden: a failed review or scan stays failed and there is no production release with it.
What only a person can do (a decision, a rejection, a release, missing tools) stays with a person.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

from .. import __version__
from ..generators import WORK
from ..harness import blueprint_batches
from ..storage.db import now_iso
from . import blueprints

log = logging.getLogger(__name__)

# What a step cannot do without. Not in the list: it needs everything before it (production releases, unknown steps).
NEEDS: dict[str, tuple[str, ...]] = {
    "requirements": (), "approve_requirements": ("requirements",), "user_stories": ("approve_requirements",),
    "approve_stories": ("user_stories",), "tfs_stories": ("approve_stories",),
    "test_design": ("approve_stories",), "approve_tests": ("test_design",), "tfs_tests": ("approve_tests",),
    "tfs_test_plan": ("approve_tests",), "ui_ux": ("approve_stories",), "approve_design": ("ui_ux",),
    "technology": ("approve_stories",), "engineering_model": ("technology",),
    "development": ("approve_design", "technology"), "verify_app": ("development",), "code_review": ("development",),
    "security_scan": ("development",), "approve_test_deploy": ("verify_app", "security_scan"),
    "deploy_test": ("approve_test_deploy",), "system_test": ("deploy_test", "approve_tests"),
    "performance": ("deploy_test",), "manual_testing": ("system_test",), "po_acceptance": ("manual_testing",),
    "user_manual": ("verify_app",), "publish_manual": ("user_manual",), "deploy_production": ("approve_production",),
    "support_handover": ("deploy_production",),
}
# These save their work piece by piece: starting from the beginning would throw good pieces away.
KEEPS_ITS_WORK = {"requirements", "user_stories", "test_design", "ui_ux"}
RECOVERABLE = {"agent", "evidence", "security_scan", "load_test", "manual", "model"}
ACTIVE = ("queued", "running", "paused", "pause_requested", "waiting_approval", "cancel_requested")
RECHECK_SECONDS = 600
DONE = ("succeeded", "skipped")


def held_back(stages: list[dict[str, Any]], aside: dict[str, Any]) -> set[str]:
    """The keys of the steps that were set aside and of everything that needs them."""
    out: set[str] = set()
    before: list[dict[str, Any]] = []
    for s in stages:  # in their order: what a step needs always comes before it
        if s["status"] not in DONE:
            needs = NEEDS.get(s["key"], tuple(b["key"] for b in before if b["type"] != "tfs_sync"))
            if s["key"] in aside or any(n in out for n in needs):
                out.add(s["key"])
        before.append(s)
    return out


class FullAuto:
    """The part of the PipelineEngine that decides what happens next without a person."""

    AUTOPILOT_RETRIES = 2
    # callable(project_id, by) -> bool, wired by the application: make this PC the test server when none is configured and
    # the setting pipeline.local_test_server allows it
    offline_target: Any = None

    # ------------------------------------------------------------------ which steps can go on
    def _open_stages(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        open_ = [s for s in p["stages"] if s["status"] not in DONE]
        aside = p["context"].get("set_aside")
        if not aside or not self._autopilot(p):
            return open_
        held = held_back(p["stages"], aside)
        return [s for s in open_ if s["key"] not in held]

    def _dependants(self, p: dict[str, Any], key: str) -> set[str]:
        """The step and every step that needs it, directly or not."""
        fresh = [{**s, "status": "pending"} for s in p["stages"]]
        return held_back(fresh, {key: {}})

    # ------------------------------------------------------------------ recovery
    def _continue_automatically(self, pid: int) -> None:
        with self._lock:
            p = self.get(pid)
            auto = self._autopilot(p)
            if not auto or p["status"] != "needs_attention":
                return
            aside = p["context"].setdefault("set_aside", {})
            stage = next((s for s in p["stages"] if s["status"] in ("failed", "blocked") and s["key"] not in aside), None)
            me = SimpleNamespace(username=f"autopilot (allowed by {auto['by']})", roles=["project_manager"], automatic=True)
            if stage is None:
                key = self._possible_again(p)
                if key is None:
                    return
                step, why = "retry", "What it was missing may be there now."
            else:
                key = stage["key"]
                task = self.orch.task(stage["task_id"]) if stage.get("task_id") else None
                if task and task["status"] in (*ACTIVE, "cancelled", "rejected"):
                    return  # at work, or a person stopped it
                if stage["type"] in ("approval", "design_review", "confirmation", "question") \
                        and not (stage["evidence"] or {}).get("blocked_on"):
                    return  # a person said no
                why = str(stage["message"] or "")
                step = self._strategy(p, stage)
            tid = next(s["task_id"] for s in p["stages"] if s["key"] == key)
            unfinished = bool(tid) and self.orch.task(tid)["status"] != "succeeded"
            tried = p["context"].setdefault("recovery", {}).setdefault(key, [])
            model = self._other_model(p, key) if step == "other_model" else None
            if step == "other_model" and model is None:
                step = "set_aside"
            if step in ("retry", "new_start", "other_model", "this_pc"):
                tried.append({"at": now_iso(), "strategy": step, "why": why[:500], **({"model": model} if model else {})})
            if model:
                p["context"].setdefault("prefer_model", {}).update({key: model, self._builder_of(p, key): model})
            if step == "set_aside":
                aside[key] = {"at": now_iso(), "reason": why[:1500], "tried": [t["strategy"] for t in tried],
                              "blocked_on": (stage["evidence"] or {}).get("blocked_on"), "checked": now_iso(), "version": __version__}
            else:
                aside.pop(key, None)
            self._save_ctx(pid, p["context"])
            if step != "skip":
                self.audit.record(actor="autopilot", actor_type="system", action=f"pipeline.recovery_{step}",
                                  project_id=p["project_id"], target=f"pipeline:{pid}",
                                  details={"stage": key, "why": why[:500], "model": model, "allowed_by": auto["by"]})
        if step == "set_aside":
            self._go_on(pid)
        elif step == "skip":
            self.skip(pid, key, user=me, reason="the project is in the Fully automated mode and TFS did not"
                      f" accept the items: {why[:600]} Use 'Create in TFS now' to do it later.")
        elif step == "this_pc":
            self.retry(pid, key, user=me)
        elif (key in KEEPS_ITS_WORK and unfinished) or (step == "retry" and key not in KEEPS_ITS_WORK):
            self._first_model(p, key, model)
            self.retry(pid, key, user=me)
        else:
            self._new_start(pid, key, why)

    def _strategy(self, p: dict[str, Any], stage: dict[str, Any]) -> str:
        """What to do now about a step that stopped."""
        tried = [t["strategy"] for t in p["context"].get("recovery", {}).get(stage["key"], [])]
        waits_for = (stage["evidence"] or {}).get("blocked_on")
        if stage["type"] == "tfs_sync":
            return "retry" if stage["status"] == "failed" and "retry" not in tried else "skip"
        if waits_for == "test server" and "this_pc" not in tried and self.offline_target \
                and self.offline_target(p["project_id"], self._autopilot(p)["by"]):
            return "this_pc"
        if waits_for or stage["status"] == "blocked":
            return "set_aside"  # trying again cannot bring what is missing; it is looked at again later
        if stage["type"] == "deploy":  # production is never repeated without a person
            return "retry" if stage["key"] == "deploy_test" and len(tried) < self.AUTOPILOT_RETRIES else "set_aside"
        if stage["type"] not in RECOVERABLE:
            return "set_aside"
        return next((s for s in ("retry", "new_start", "other_model") if s not in tried), "set_aside")

    def _possible_again(self, p: dict[str, Any]) -> str | None:
        """A step that was set aside because something was missing on the PC: at most every ten minutes, is it there?"""
        for s in p["stages"]:
            a = p["context"].get("set_aside", {}).get(s["key"])
            if not a or s["status"] in DONE:
                continue
            if s["key"] == "deploy_test" and not a.get("blocked_on") and a.get("version") != __version__:
                return s["key"]  # set aside under another version of AAI: this one may start the application here
            if not a.get("blocked_on"):
                continue
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(a["checked"])).total_seconds()
            if age < RECHECK_SECONDS:
                continue
            a["checked"] = now_iso()
            self._save_ctx(p["id"], p["context"])
            env = {"test server": "test", "production server": "production"}.get(a["blocked_on"])
            if self._target(p["project_id"], env) if env else self._tools_ready(p, s):
                return s["key"]
        return None

    def _tools_ready(self, p: dict[str, Any], stage: dict[str, Any]) -> bool:
        return not self._tools(p, self._verify(p, self._defs(p)[stage["key"]]))["missing"]

    def _go_on(self, pid: int) -> None:
        """After a step was set aside: continue with what does not need it."""
        with self._lock:
            p = self.get(pid)
            if self._open_stages(p):
                self._save_ctx(pid, p["context"], "running")
        self.advance(pid)

    def _builder_of(self, p: dict[str, Any], key: str) -> str:
        """The step whose work this step checks, or the step itself."""
        return self._defs(p).get(key, {}).get("on_fail") or key

    def _other_model(self, p: dict[str, Any], key: str) -> str | None:
        """Another installed model that answers now, for a step that the usual one could not do."""
        d = self._defs(p)[self._builder_of(p, key)]
        if self.gateway is None or not d.get("agent"):
            return None
        try:
            spec = self.orch.catalog.spec(d["agent"], self.orch.harness_cfg)
            return self.gateway.alternative(spec.model_purpose, spec.required_capabilities)
        except Exception:  # noqa: BLE001 - without another model the step is set aside
            log.exception("Looking for another model failed")
            return None

    def _first_model(self, p: dict[str, Any], key: str, model: str | None) -> None:
        """A task that goes on where it stopped uses the other model too."""
        tid = next((s["task_id"] for s in p["stages"] if s["key"] == key), None)
        if model and tid:
            self.db.execute("UPDATE tasks SET prefer_model=? WHERE id=?", (model, tid))

    def _new_start(self, pid: int, key: str, why: str) -> None:
        """Do the step again from the beginning, with what went wrong. After a failed check the builder starts again."""
        with self._lock:
            p = self.get(pid)
            target, ctx = self._builder_of(p, key), p["context"]
            ctx.setdefault("fix_notes", []).append({"stage": key, "detail": why, "at": now_iso()})
            ctx["fix_cycles"] = 0
            if target != key:
                ctx["stuck_cycles"] = max(1, ctx.get("stuck_cycles", 0))  # the recovery agent, with the facts so far
            self._save_ctx(pid, ctx)
            self._restart(pid, target, actor="autopilot", reason=f"{key} failed: a new start with the reason of the failure")
        self.advance(pid)

    # ------------------------------------------------------------------ rules, data model and workflows
    MODEL_TASKS = (
        ("data_model", "data_matrix", "Propose the data model", "propose_data_model",
         "the data model of the application: every table with its fields, links, limits, unique combinations and access by role"),
        ("workflow", "business_rules_discovery", "Propose the workflows", "propose_workflow",
         "the workflow of each main record of the application: states, transitions, roles, conditions and approvals, one"
         " workflow at a time"),
        ("rules", "business_rules_discovery", "Propose the business rules", "propose_business_rule",
         "the business rules of the application: what it must check, calculate or decide, one rule at a time, with \"logic\""
         " when the rule compares values"),
    )

    def _drafts(self, p: dict[str, Any], stage: dict[str, Any]) -> list[str] | None:
        """Full Auto: agents write the rules, data model and workflows that do not exist yet. None: they are at work.
        Otherwise what could not be written (the development then works from the requirements for that part)."""
        k, pid = self.orch.knowledge, p["project_id"]
        ev = stage["evidence"] or {}
        tasks: dict[str, int] = ev.get("proposals") or {}
        if "proposals" not in ev:
            have = {"rules": bool(k.rules(pid)), "data_model": bool(k.models.versions(pid, "data_model")),
                    "workflow": bool(k.models.versions(pid, "workflow"))}
            if blueprints.versions(k, pid):  # a design that is written already holds all three
                have = dict.fromkeys(have, True)
            elif not have["data_model"] and not have["workflow"] and not k.runnable_rules(pid, drafts=True) and self._designs(p):  # rules in words only are read with the documents
                have = dict.fromkeys(have, True)
                tasks["design"] = self.orch.create_task(
                    project_id=pid, title="Write the detailed design: tables, fields, workflows and checks", agent_id="data_matrix", created_by=f"pipeline:{p['id']}", requires_approval=False,
                    instructions=f"{blueprint_batches.MARK}: tables with their fields, workflows, access and checks, from the request, docs/aai/REQUIREMENTS.md and docs/aai/user_stories.json. AAI asks for one"
                                 f" piece at a time, checks it and adds what follows from it.\n\nUSER REQUEST:\n{p['request']}")
            for kind, agent, title, tool, what in self.MODEL_TASKS:
                if not have[kind] and agent in self.orch.catalog.agents:
                    tasks[kind] = self.orch.create_task(
                        project_id=pid, title=title, agent_id=agent, created_by=f"pipeline:{p['id']}", requires_approval=False,
                        instructions=f"Read docs/aai/REQUIREMENTS.md and docs/aai/user_stories.json. Write {what}. Use only what the"
                                     f" documents say; name what they leave open in your summary. Save it with {tool}, correct what"
                                     " AAI refuses, then call finish.")
            self._set_stage(stage["id"], "running", evidence={**ev, "proposals": tasks},
                            message="Writing: " + ", ".join(tasks) if tasks else "Rules, data model and workflows exist")
        states = {kind: self.orch.task(t) for kind, t in tasks.items()}
        if any(t["status"] in ACTIVE for t in states.values()):
            return None

        def written(kind: str) -> bool:
            return bool(k.rules(pid) if kind == "rules" else blueprints.versions(k, pid) if kind == "design" else k.models.versions(pid, kind))
        return [f"{kind.replace('_', ' ')} (task #{t['id']}: {str(t.get('error') or (t.get('result') or {}).get('summary') or t['status'])[:160]})"
                for kind, t in states.items() if not written(kind)]

    def _designs(self, p: dict[str, Any]) -> bool:
        """The application comes from a generator that knows the whole blueprint, and it is too large for one answer of a local model."""
        return blueprints.technology(p["context"]) in WORK and blueprint_batches.fits(self._workspace(p), str(p["request"]))

    def _approve_drafts(self, p: dict[str, Any], auto: dict[str, Any]) -> list[str]:
        """Drafts that pass AAI's checks take effect, recorded as decided by the mode and not by a person. Returns what
        did not pass."""
        k, pid, refused = self.orch.knowledge, p["project_id"], []
        if not self.approvals.autopilot.covers(pid, "business_rules"):
            return []
        note = f"Approved automatically: Fully automated mode, allowed by {auto['by']}. No person reviewed it."
        todo = [("rule", r["rule_key"], r["id"]) for r in k.rules(pid) if r["status"] == "draft"]
        seen: set[tuple[str, str]] = set()
        for kind in ("data_model", "workflow"):
            for m in k.models.versions(pid, kind):  # the newest version comes first
                if (kind, m["item_key"]) not in seen and m["status"] == "draft":
                    todo.append((kind, m["item_key"], m["id"]))
                seen.add((kind, m["item_key"]))
        for again in (False, True):  # a rule can depend on one that comes later in the list
            left, refused = [], []
            for kind, key, item in todo:
                try:
                    if kind == "rule":
                        k.set_rule_status(item, "approved", by="autopilot", comment=note)
                    else:
                        k.models.decide(item, "approved", by="autopilot", comment=note)
                except ValueError as e:
                    left.append((kind, key, item))
                    refused.append(f"{kind.replace('_', ' ')} {key}: {str(e)[:200]}")
                    continue
                self.approvals.autopilot.record(pid, "model.approved_automatically", f"{kind}:{key}", {"allowed_by": auto["by"]})
            todo = left
            if not left or again:
                break
        return refused
