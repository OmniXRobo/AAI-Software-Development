"""What a workflow does when it runs. Python only, needs rule_runtime.py beside it. AAI uses it itself and writes it next to the
Python code it generates; the JavaScript and Java versions (workflow_code.py) must give the same answers.

The state of one record is a plain dict, so a program can keep it as JSON and save it together with the record in ONE transaction:
read it with a lock, call ``act``, write state and history. ``Refused.code`` says why something is not permitted."""

from __future__ import annotations

try:
    from . import rule_runtime as rt
except ImportError:  # in a generated program
    import rule_runtime as rt


class Refused(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Workflow:
    """``inputs`` as in rule_runtime; ``conditions``: name of a condition -> function(data) -> bool."""

    def __init__(self, flow: dict, inputs: list, conditions: dict) -> None:
        self.flow, self.inputs, self.conditions = flow, inputs, conditions

    def start(self, actor: str, now: str) -> dict:
        state = self.flow["initial"]
        return {"state": state, "since": now, "pending": None,
                "history": [{"at": now, "actor": actor, "action": "start", "from": "", "to": state, "comment": ""}]}

    def _holds(self, name: str, data: dict) -> bool:
        if name not in self.conditions:
            return True
        read = rt.Run(data, "", [], "").read(self.inputs)
        if read is None:
            raise Refused("input")
        return self.conditions[name](read)

    def act(self, record: dict, action: str, actor: str, roles: list[str], data: dict, comment: str, now: str, to: str = "") -> dict:
        """The record after the action; the given one is not changed. ``to``: who gets the vote, for "delegate"."""
        r = {**record, "history": list(record["history"])}
        if action in ("approve", "reject", "withdraw", "delegate"):
            return self._decide(r, action, actor, roles, comment, now, to)
        t = self.flow["transitions"].get(action)
        if t is None:
            raise Refused("unknown")
        if r["pending"]:
            raise Refused("waiting")
        if r["state"] not in t["from"]:
            raise Refused("wrong_state")
        if not any(x in t["roles"] for x in roles):
            raise Refused("not_permitted")
        if any(e["actor"] == actor and e["action"] in t["not_by"] for e in r["history"]):
            raise Refused("same_person")
        if t["comment"] and not comment.strip():
            raise Refused("comment")
        if not self._holds(action, data):
            raise Refused("condition")
        steps = [{"role": s["role"], "need": s["count"], "given": [], "delegates": []}
                 for i, s in enumerate(t["steps"], 1) if self._holds(f"{action}#{i}", data)]
        if not steps:
            return self._move(r, action, actor, t["to"], comment, now)
        r["pending"] = {"action": action, "by": actor, "at": now, "steps": steps, "escalated": False}
        self._note(r, action, actor, comment, now)
        return r

    def _move(self, r: dict, action: str, actor: str, to: str, comment: str, now: str) -> dict:
        r["history"].append({"at": now, "actor": actor, "action": action, "from": r["state"], "to": to, "comment": comment})
        r["state"], r["since"], r["pending"] = to, now, None
        return r

    def _note(self, r: dict, action: str, actor: str, comment: str, now: str) -> None:
        r["history"].append({"at": now, "actor": actor, "action": action, "from": r["state"], "to": r["state"], "comment": comment})

    def _decide(self, r: dict, action: str, actor: str, roles: list[str], comment: str, now: str, to: str) -> dict:
        p = r["pending"]
        if not p:
            raise Refused("nothing_pending")
        p = r["pending"] = {**p, "steps": [{**s, "given": list(s["given"]), "delegates": list(s["delegates"])} for s in p["steps"]]}
        t = self.flow["transitions"][p["action"]]
        if action == "withdraw":
            if actor != p["by"]:
                raise Refused("not_permitted")
            r["pending"] = None
            self._note(r, action, actor, comment, now)
            return r
        if actor == p["by"]:
            raise Refused("same_person")
        steps = [s for s in p["steps"] if len(s["given"]) < s["need"]]
        if not t["parallel"]:
            steps = steps[:1]
        mine = [s for s in steps if s["role"] in roles or actor in s["delegates"] or (p["escalated"] and t["escalate_to"] in roles)]
        if not mine:
            raise Refused("not_permitted")
        if action == "reject":
            if not comment.strip():
                raise Refused("comment")
            if t["reject_to"]:
                return self._move(r, action, actor, t["reject_to"], comment, now)
            r["pending"] = None
            self._note(r, action, actor, comment, now)
            return r
        if any(actor in s["given"] for s in p["steps"]):
            raise Refused("already")
        if action == "delegate":
            if not to or to == p["by"] or to == actor:
                raise Refused("same_person")
            mine[0]["delegates"].append(to)
            self._note(r, action, actor, f"{to}: {comment}" if comment else to, now)
            return r
        mine[0]["given"].append(actor)
        self._note(r, action, actor, comment, now)
        if all(len(s["given"]) >= s["need"] for s in p["steps"]):
            return self._move(r, p["action"], p["by"], t["to"], "", now)
        return r

    def tick(self, record: dict, now: str) -> dict:
        """Call it regularly, for example every hour: what happens when nobody acts in time."""
        r = {**record, "history": list(record["history"])}
        p = r["pending"]
        if p:
            t = self.flow["transitions"][p["action"]]
            if t["escalate_to"] and not p["escalated"] and now >= (rt.shift("datetime", p["at"], "1", str(t["escalate_after"] * 60)) or "~"):
                r["pending"] = {**p, "escalated": True}
                self._note(r, "escalate", "system", t["escalate_to"], now)
            return r
        limit = self.flow["timeouts"].get(r["state"])
        if limit and now >= (rt.shift("datetime", r["since"], "1", str(limit["hours"] * 60)) or "~"):
            return self._move(r, limit["transition"], "system", self.flow["transitions"][limit["transition"]]["to"], "", now)
        return r


def summary(r: dict) -> str:
    """One line that is the same in every language; the generated tests compare it."""
    p = r["pending"]
    waits = "" if not p else p["action"] + ("!" if p["escalated"] else "") + ":" + ",".join(
        f"{s['role']} {len(s['given'])}/{s['need']}" for s in p["steps"])
    return f"{r['state']} | {waits} | {len(r['history'])} | {r['history'][-1]['actor']} {r['history'][-1]['action']}"
