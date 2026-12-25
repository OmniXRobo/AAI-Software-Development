"""Starting a delivery and adding steps after an upgrade, while the background runner looks at the same moment."""

import threading

from aai.pipeline.engine import TEMPLATES

KEYS = [st["key"] for st in TEMPLATES["enterprise_application"]]


def stages(f, pid):
    return [r["key"] for r in f.db.query("SELECT key FROM pipeline_stages WHERE pipeline_id=? ORDER BY seq", (pid,))]


def test_the_runner_never_sees_a_delivery_with_only_some_of_its_stages(factory, monkeypatch):
    seen, stop = set(), threading.Event()

    def look():
        while not stop.is_set():
            for r in factory.db.query("SELECT p.id, COUNT(s.id) AS n FROM pipelines p LEFT JOIN pipeline_stages s ON s.pipeline_id=p.id GROUP BY p.id"):
                seen.add(r["n"])
                factory.pipelines._sync_stages(r["id"])

    monkeypatch.setattr(factory.pipelines, "advance", lambda pid: "running")
    watchers = [threading.Thread(target=look) for _ in range(2)]
    [t.start() for t in watchers]
    try:
        made = [factory.pipelines.start(project_id=factory.orchestrator.create_project(name=f"P{i}", created_by="admin"), request="A booking application", created_by="admin")
                for i in range(12)]
    finally:
        stop.set()
        [t.join() for t in watchers]
    assert seen <= {len(KEYS)} and all(stages(factory, pid) == KEYS for pid in made)


def test_two_threads_add_a_new_stage_once_and_in_its_place(factory, monkeypatch):
    monkeypatch.setattr(factory.pipelines, "advance", lambda pid: "running")
    pid = factory.pipelines.start(project_id=factory.orchestrator.create_project(name="Older", created_by="admin"), request="A booking application", created_by="admin")
    failed = []

    def add(gate):
        try:
            gate.wait()
            factory.pipelines._sync_stages(pid)
        except Exception as e:  # noqa: BLE001 - reported below
            failed.append(e)

    for _ in range(10):
        factory.db.execute("DELETE FROM pipeline_stages WHERE pipeline_id=? AND key IN (?,?,?)", (pid, KEYS[2], KEYS[9], KEYS[10]))
        gate = threading.Barrier(4)
        threads = [threading.Thread(target=add, args=(gate,)) for _ in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert not failed and stages(factory, pid) == KEYS
