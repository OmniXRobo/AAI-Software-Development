import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/"payload/harness"))
from aai.harness.development_progress import read_plan,snapshot,WorkspaceFingerprint,plan_context

class DB:
    def __init__(self):
        self.conn=sqlite3.connect(":memory:")
        self.conn.row_factory=sqlite3.Row
        self.conn.executescript("CREATE TABLE task_events(id INTEGER PRIMARY KEY, task_id INTEGER, ts TEXT, kind TEXT, data TEXT); CREATE TABLE checkpoints(task_id INTEGER, step INTEGER, updated_at TEXT);")
    def one(self,sql,args):
        r=self.conn.execute(sql,args).fetchone()
        return dict(r) if r else None
    def event(self,kind,data,tid=28):
        self.conn.execute("INSERT INTO task_events(task_id,ts,kind,data) VALUES (?,?,?,?)",(tid,"2026-12-10T09:31:00Z",kind,json.dumps(data)))

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ws=Path(self.temp.name)
        self.file=self.ws/"docs/aai/dev_plan.json"
        self.file.parent.mkdir(parents=True)
        self.db=DB()
        self.task={"id":28,"project_id":1,"status":"running"}
    def plan(self):
        self.file.write_text(json.dumps([{"id":"1","title":"Backend","status":"done"},{"id":"2","title":"Angular","status":"doing"},{"id":"3","title":"Tests","status":"todo"}]))
    def test_missing(self):
        d=snapshot(self.db,self.ws,self.task)
        self.assertIsNone(d["percent"])
        self.assertEqual(d["verification"],"unverified")
    def test_real_plan(self):
        self.plan()
        d=snapshot(self.db,self.ws,self.task)
        self.assertEqual(d["counts"],{"done":1,"doing":1,"todo":1,"blocked":0})
        self.assertEqual(d["percent"],33)
        self.assertIn("doing 2: Angular",plan_context(self.ws))
    def test_historical_failure_not_current(self):
        self.plan()
        self.db.event("failed",{"error":"old error"})
        self.db.event("started",{})
        self.db.event("resumed",{"step":2})
        self.db.event("build_preflight",{"mode":"source-only"})
        self.db.event("action",{"tool":"write_file","args":{"path":"src/App.java","content":"private source"}})
        self.db.event("development_phase",{"phase":"model_wait","step":3,"step_limit":40})
        self.db.event("failed",{},29)
        d=snapshot(self.db,self.ws,self.task)
        self.assertEqual(d["phase"],"model_wait")
        self.assertEqual(d["mode"],"source-only")
        self.assertEqual(d["target"],"src/App.java")
        self.assertEqual(d["step"],3)
        self.assertEqual(d["step_limit"],40)
        self.assertNotIn("private source",json.dumps(d))
    def test_verify(self):
        self.db.event("started",{})
        self.db.event("build_preflight",{"mode":"local"})
        self.db.event("verification",{"results":[{"ok":True}]})
        self.assertEqual(snapshot(self.db,self.ws,self.task)["verification"],"pending")
        self.task["status"]="succeeded"
        self.assertEqual(snapshot(self.db,self.ws,self.task)["verification"],"passed")
        self.db.event("started",{})
        self.db.event("build_preflight",{"mode":"source-only"})
        self.db.event("verification",{"results":[{"ok":False}]})
        self.assertEqual(snapshot(self.db,self.ws,self.task)["verification"],"unverified")
    def test_invalid(self):
        self.file.write_text('[{"id":"x","title":"one","status":"done"},{"id":"x","title":"two","status":"todo"}]')
        self.assertEqual(read_plan(self.ws)[1],"invalid")
    def test_hash_cache(self):
        calls=[]
        f=WorkspaceFingerprint(self.ws,lambda w:calls.append(w) or str(len(calls)))
        self.assertEqual(f.get(),f.get())
        self.assertEqual(len(calls),1)
        f.invalidate()
        self.assertEqual(f.get(),"2")
if __name__=="__main__":unittest.main(verbosity=2)
