"""Deployments that a person asks AAI Commander for, and the way back to the version before.

Each one goes through the project's own rules: the tests it waits for, AAI's approval engine, the deployment target of the
project. Every deployment, also one of a delivery, keeps a checkpoint of the files, and a rollback deploys such a checkpoint again.
A rollback brings back the program files. It does not turn back changes of a database; the message says so.
"""

from __future__ import annotations

import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any

from ..approvals.engine import artifact_hash
from ..integrations import deploy as deploy_mod
from ..security.redaction import redact
from ..storage.db import dumps, loads, now_iso

STAGE = {"test": "test_deployment", "production": "production_release"}
HELD = "On hold: a person asked AAI Commander not to deploy yet."
OPEN = ("waiting_tests", "waiting_approval", "held")


class Releases:
    def __init__(self, f: Any) -> None:
        self.f, self.db = f, f.db
        self.health_attempts = 5
        self.background = False  # the running server deploys beside everything else, so that a "stop" is heard meanwhile
        f.pipelines.deploy_hold = lambda pid: HELD if self.held(pid) else ""
        f.pipelines.deploy_listeners.append(self._of_delivery)
        f.approvals.involved.append(self._involved)

    def _involved(self, approval: dict[str, Any]) -> dict[str, str]:
        ref = str(approval["artifact_ref"])
        row = self.db.one("SELECT requested_by FROM commander_releases WHERE id=?", (ref.split(":")[1],)) if ref.startswith("release:") else None
        return {row["requested_by"]: "asked for this release"} if row else {}

    # ------------------------------------------------------------------ hold
    def held(self, project_id: int) -> bool:
        return bool(self.db.one("SELECT id FROM commander_releases WHERE project_id=? AND kind='hold' AND status='active'", (project_id,)))

    def hold(self, project_id: int, by: str) -> list[int]:
        """Nothing is deployed until ``let_go``. A deployment whose command already runs is not cut off."""
        if not self.held(project_id):
            self.db.execute("INSERT INTO commander_releases (project_id, environment, kind, status, requested_by, created_at) VALUES (?,'all','hold','active',?,?)",
                            (project_id, by, now_iso()))
        waiting = [r["id"] for r in self.list(project_id) if r["status"] in ("waiting_tests", "waiting_approval")]
        for rid in waiting:
            self._set(rid, "held")
        self.f.audit.record(actor=by, action="deploy.hold", project_id=project_id, target=f"project:{project_id}", details={"releases": waiting})
        return waiting

    def let_go(self, project_id: int, by: str) -> bool:
        cur = self.db.execute("UPDATE commander_releases SET status='ended', finished_at=? WHERE project_id=? AND kind='hold' AND status='active'", (now_iso(), project_id))
        for r in self.list(project_id):
            if r["status"] == "held":
                self._set(r["id"], "waiting_tests")
        if cur.rowcount:
            self.f.audit.record(actor=by, action="deploy.hold_end", project_id=project_id, target=f"project:{project_id}")
            self.f.pipelines.wake()
        return bool(cur.rowcount)

    # ------------------------------------------------------------------ records
    def list(self, project_id: int, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM commander_releases WHERE project_id=? AND kind<>'hold' ORDER BY id DESC LIMIT ?", (project_id, limit))
        return [{**r, "result": loads(r["result"], {})} for r in rows]

    def get(self, rid: int) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM commander_releases WHERE id=?", (rid,))
        if not r:
            raise LookupError("There is no such deployment.")
        return {**r, "result": loads(r["result"], {})}

    def _set(self, rid: int, status: str, **result: Any) -> None:
        r = self.get(rid)
        done = status not in (*OPEN, "deploying")
        self.db.execute("UPDATE commander_releases SET status=?, result=?, finished_at=? WHERE id=?",
                        (status, dumps({**r["result"], **redact(result)}), now_iso() if done else None, rid))

    def _of_delivery(self, project_id: int, env: str, result: dict[str, Any]) -> None:
        """A deployment of the delivery itself: remembered, so that there is a version to go back to."""
        cp = self.f.checkpoints.create(project_id, label=f"Deployed to {env}", actor="commander")
        self.db.execute("INSERT INTO commander_releases (project_id, environment, kind, checkpoint_id, status, requested_by, result, created_at, finished_at)"
                        " VALUES (?,?,'deploy',?,?,'pipeline',?,?,?)", (project_id, env, cp, "succeeded" if result["ok"] else "failed",
                                                                        dumps(redact({k: result.get(k) for k in ("target", "exit_code", "health", "url", "output")})), now_iso(), now_iso()))

    # ------------------------------------------------------------------ ask for one
    def request(self, project_id: int, env: str, by: str, *, after: list[int] | None = None) -> int:
        if self.f.pipelines._target(project_id, env) is None and not (env == "test" and self.f._this_pc_as_test_server(project_id, by)):
            raise ValueError(f"The project has no {env} server. Add a deployment target under Integrations.")
        cur = self.db.execute("INSERT INTO commander_releases (project_id, environment, kind, status, requested_by, result, created_at) VALUES (?,?,'deploy',?,?,?,?)",
                              (project_id, env, "waiting_tests", by, dumps({"after": after or []}), now_iso()))
        return int(cur.lastrowid)

    def before(self, project_id: int, env: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """The version that is on the server and the one before it."""
        good = [r for r in self.list(project_id, 200) if r["environment"] == env and r["status"] == "succeeded" and r["checkpoint_id"]]
        now = good[0] if good else None
        manifest = self.f.checkpoints.get(now["checkpoint_id"])["manifest"] if now else None
        return now, next((r for r in good[1:] if self.f.checkpoints.get(r["checkpoint_id"])["manifest"] != manifest), None)

    def rollback(self, project_id: int, env: str, by: str) -> int:
        now, old = self.before(project_id, env)
        if not old:
            raise ValueError(f"There is no earlier version on the {env} server that AAI could bring back.")
        cur = self.db.execute("INSERT INTO commander_releases (project_id, environment, kind, checkpoint_id, status, requested_by, result, created_at)"
                              " VALUES (?,?,'rollback',?,?,?,?,?)", (project_id, env, old["checkpoint_id"], "waiting_tests", by,
                                                                     dumps({"after": [], "back_to": old["id"], "from": now["id"] if now else None}), now_iso()))
        return int(cur.lastrowid)

    def cancel(self, project_id: int, by: str) -> list[int]:
        ids = [r["id"] for r in self.list(project_id) if r["status"] in OPEN]
        for rid in ids:
            self._set(rid, "cancelled", cancelled_by=by)
        return ids

    # ------------------------------------------------------------------ the work
    def tick(self) -> None:
        for r in self.db.query("SELECT id FROM commander_releases WHERE status IN ('waiting_tests','waiting_approval') ORDER BY id"):
            self._advance(self.get(r["id"]))

    def recover(self) -> None:
        """AAI stopped while a deployment ran: its end is unknown, and that is what the record says."""
        for r in self.db.query("SELECT id FROM commander_releases WHERE status='deploying'"):
            self._set(r["id"], "failed", why="AAI stopped while this deployment was running. Look at the server, then deploy again.")

    def _advance(self, r: dict[str, Any]) -> None:
        pid, env = r["project_id"], r["environment"]
        if self.held(pid):
            return self._set(r["id"], "held")
        after = r["result"].get("after") or []
        if r["status"] == "waiting_tests":
            rows = self.db.query(f"SELECT id, status FROM tasks WHERE id IN ({','.join('?' * len(after))})", after) if after else []
            bad = [x["id"] for x in rows if x["status"] in ("failed", "cancelled", "rejected", "blocked")]
            if bad or r["result"].get("defects"):
                return  # ``watch`` corrects them and puts the new tests here, or ends this release
            if any(x["status"] != "succeeded" for x in rows) or r["result"].get("unproven"):
                return
            if self.f.orchestrator.busy_task(pid):
                return  # files are being written: wait for a whole version
            cp = r["checkpoint_id"] or self.f.checkpoints.create(pid, label=f"Before deployment to {env}", actor=r["requested_by"])
            sha = artifact_hash(dumps([env, r["kind"], sorted(self.f.checkpoints.get(cp)["manifest"].items())]))
            what = "Roll back" if r["kind"] == "rollback" else "Deploy"
            aid = self.f.approvals.request(project_id=pid, stage=STAGE[env], title=f"{what} {self.f.orchestrator.project(pid)['name']} on the {env} server (AAI Commander)",
                                           artifact_ref=f"release:{r['id']}", artifact_sha=sha, requested_by="commander")
            self.db.execute("UPDATE commander_releases SET checkpoint_id=?, approval_id=? WHERE id=?", (cp, aid, r["id"]))
            self._set(r["id"], "waiting_approval", sha=sha)
            r = self.get(r["id"])
        a = self.f.approvals.get(r["approval_id"])
        if a["status"] == "pending":
            return
        if a["status"] != "approved":
            return self._set(r["id"], "rejected", why="; ".join(d["comment"] for d in a["decisions"] if d["comment"]) or f"The approval is {a['status']}.")
        self.f.approvals.require_approved(r["approval_id"], r["result"]["sha"], STAGE[env])
        self._set(r["id"], "deploying")
        if self.background:
            threading.Thread(target=self._deploy, args=(r,), daemon=True, name=f"aai-release-{r['id']}").start()
        else:
            self._deploy(r)

    def _deploy(self, r: dict[str, Any]) -> None:
        pid, env = r["project_id"], r["environment"]
        conn = self.f.pipelines._target(pid, env)
        if conn is None:
            return self._set(r["id"], "failed", why=f"The project has no {env} server any more.")
        folder = Path(tempfile.mkdtemp(prefix="aai-release-", dir=self._temp()))
        try:
            # Exactly the approved version, not what the agents have changed since then.
            if r["kind"] == "rollback" or self._changed(r):
                for rel, sha in self.f.checkpoints.get(r["checkpoint_id"])["manifest"].items():
                    (folder / rel).parent.mkdir(parents=True, exist_ok=True)
                    (folder / rel).write_bytes(self.f.checkpoints.content(pid, sha))
                where = folder
            else:
                where = Path(self.f.orchestrator.workspace(pid))
            result = deploy_mod.run_deployment(conn, where, self.f.connections.secret(conn["id"]), health_attempts=self.health_attempts)
        except Exception as e:
            result = {"ok": False, "target": conn["name"], "exit_code": None, "health": "not checked", "url": conn["config"]["url"], "output": f"{type(e).__name__}: {e}"}
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        self.f.audit.record(actor=r["requested_by"], action=f"deploy.{env}", project_id=pid, target=f"release:{r['id']}", result="ok" if result["ok"] else "failed",
                            details={"kind": r["kind"], "target": result["target"], "exit_code": result["exit_code"], "health": result["health"]})
        self._set(r["id"], "succeeded" if result["ok"] else "failed", **{k: result.get(k) for k in ("target", "exit_code", "health", "url", "output")})

    def _temp(self) -> str:
        folder = Path(self.f.settings.home) / "tmp"
        folder.mkdir(parents=True, exist_ok=True)
        return str(folder)

    def _changed(self, r: dict[str, Any]) -> bool:
        return bool(self.f.orchestrator.busy_task(r["project_id"]) or self.f.checkpoints.changes(r["checkpoint_id"]))
