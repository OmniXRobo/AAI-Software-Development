"""Regression tests with simulated local model responses; no external network."""
import json
import tempfile
import unittest
from pathlib import Path
import httpx
from aai.llm.adapters import OllamaAdapter
from aai.llm.gateway import Gateway
from aai.llm.types import ChatRequest, ChatMessage, ChatResponse, LLMError
from aai.harness.loop import AgentRunner, AgentSpec, NullHooks
from aai.harness.tools import ToolRegistry, ToolContext
from aai.harness.policy import Policy
from aai.pipeline.artifacts import register
from aai.harness.qa_batches import _validate_batch


class Hooks(NullHooks):
    def checkpoint(self, step, state):
        self.state = json.loads(json.dumps(state))


class FakeGateway:
    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def model_for(self, purpose):
        return {"context_window": 32768}

    def chat(self, purpose, req, **kw):
        self.calls += 1
        if self.fail and self.calls == 2:
            raise LLMError("Simulated local server timeout", retryable=False)
        raw = req.messages[-1].content.split("STORY\n<untrusted>\n")[1].split("\n</untrusted>")[0]
        story = json.loads(raw)
        cases = [{"criterion": int(i), "scenario": "positive", "title": text, "type": "functional",
                  "preconditions": "Synthetic dataset", "steps": [{"action": "Perform " + text, "expected": text}],
                  "test_data": {"sample": "ASSUMPTION: use synthetic value"}} for i,text in story["criteria"].items()]
        return ChatResponse(content=json.dumps({"cases": cases}), model_id="mock")


class PatchTests(unittest.TestCase):
    def test_stream_and_small_context(self):
        def handler(request):
            body = json.loads(request.content)
            self.assertTrue(body["stream"])
            self.assertEqual(body["options"]["num_ctx"], 8192)
            chunks = [{"message": {"content": "hello "}, "done": False},
                      {"message": {"content": "world"}, "done": False},
                      {"done": True, "eval_count": 2, "prompt_eval_count": 10}]
            return httpx.Response(200, text="\n".join(map(json.dumps,chunks)))
        adapter = OllamaAdapter({"base_url": "http://127.0.0.1:11434"}, transport=httpx.MockTransport(handler))
        resp = adapter.chat({"model": "coder", "context_window": 32768},
                            ChatRequest([ChatMessage("user","test")], max_tokens=1024))
        self.assertEqual(resp.content, "hello world")
        self.assertEqual(resp.completion_tokens, 2)

    def test_timeout_no_retry(self):
        calls = []
        def handler(request):
            calls.append(1)
            raise httpx.ReadTimeout("simulated")
        cfg = {"endpoints":[{"id":"e", "kind":"ollama","base_url":"http://127.0.0.1:11434"}],
               "models":[{"id":"coder","endpoint":"e","model":"coder","capabilities":["chat"]}],
               "routes":{"default":["coder","coder"]},"allowed_hosts":["127.0.0.1"],"retries":2}
        gateway=Gateway(cfg,transports={"e":httpx.MockTransport(handler)})
        with self.assertRaises(LLMError):
            gateway.chat("default",ChatRequest([ChatMessage("user","test")]))
        self.assertEqual(len(calls),1)

    def test_interrupted_stream_rejected(self):
        adapter=OllamaAdapter({"base_url":"http://localhost"},
            transport=httpx.MockTransport(lambda _: httpx.Response(200,text='{"message":{"content":"partial"},"done":false}')))
        with self.assertRaises(LLMError):
            adapter.chat({"model":"coder"},ChatRequest([ChatMessage("user","test")]))

    def test_qa_checkpoint_resume_and_artifacts(self):
        with tempfile.TemporaryDirectory() as d:
            ws=Path(d)
            folder=ws / "docs/aai";folder.mkdir(parents=True)
            stories=[dict(id="US-001",title="Create trip",epic="Trips",feature="Create",as_a="User",i_want="Trip",so_that="Travel",
                          acceptance_criteria=["Enter route","Enter date","Confirm trip"])]
            (folder/"user_stories.json").write_text(json.dumps(stories))
            (folder/"REQUIREMENTS.md").write_text("# Trips\nCreate a transport trip using valid inputs.")
            registry=ToolRegistry();register(registry)
            agent=AgentSpec("test_case_generation","QA","Test",{"save_artifact"})
            ctx=ToolContext(Policy(ws,agent.tools))
            task={"id":7,"created_by":"pipeline:1","title":"Test design",
                  "instructions":"Read docs/aai/user_stories.json and docs/aai/REQUIREMENTS.md"}
            hooks=Hooks()
            result=AgentRunner(FakeGateway(True),registry).run(agent,task,ctx,hooks)
            self.assertEqual(result.summary,"Model unavailable")
            self.assertEqual(hooks.state["step"],1)
            self.assertFalse((folder/"test_cases.json").exists())
            gw=FakeGateway()
            result=AgentRunner(gw,registry).run(agent,task,ctx,Hooks(),resume_state=hooks.state)
            self.assertEqual(result.status,"succeeded")
            self.assertEqual(gw.calls,1)
            cases=json.loads((folder/"test_cases.json").read_text())
            self.assertEqual([c["id"] for c in cases],["TC-001","TC-002","TC-003"])
            self.assertEqual({c["criterion"] for c in cases},{1,2,3})
            self.assertTrue((folder/"TEST_PLAN.md").exists())
            self.assertEqual(len(json.loads((folder/"test_data.json").read_text())),3)

    def test_truncated_agent_action_rejected(self):
        call, err = AgentRunner._parse(ChatResponse(content='{"tool":"write_file","args":{"path":"x",'),False)
        self.assertIsNone(call)

    def test_parallel_design_track_not_blocked(self):
        from aai.pipeline.engine import PipelineEngine
        from unittest.mock import Mock
        engine = PipelineEngine(Mock(),orchestrator=Mock(),approvals=Mock(),connections=Mock(),audit=Mock())
        p={"id":1,"status":"running","context":{},"template":"enterprise_application",
           "stages":[{"id":7,"key":"test_design","status":"failed","type":"agent"},
                     {"id":8,"key":"ui_ux","status":"running","type":"agent"}]}
        engine.get=Mock(return_value=p)
        engine._run_agent=Mock(return_value=False)
        engine._save_ctx=Mock()
        self.assertEqual(engine._advance_group(p,"design"),"running")
        self.assertEqual(engine._run_agent.call_count,1)
        self.assertEqual(engine._run_agent.call_args.args[1]["key"],"ui_ux")

    def test_version_metrics_and_restart(self):
        from aai.storage.db import Database, now_iso
        db=Database(":memory:")
        db.execute("INSERT INTO llm_usage(ts,model_id,endpoint_id,purpose,ok) VALUES(?,?,?,?,?)",
                   (now_iso(),"old","e","default",1))
        cfg={"endpoints":[],"models":[],"routes":{}}
        gw=Gateway(cfg,db=db)
        gw._usage("new","e","scrum_master",ChatResponse(content="x",latency_ms=32),None)
        gw._usage("new","e","scrum_master",None,"timeout",failure_ms=100)
        perf=Gateway(cfg,db=db).performance_window()
        self.assertEqual(perf["historical"][0]["calls"],1)
        self.assertEqual(perf["current"][0]["calls"],2)
        self.assertEqual(perf["current"][0]["failed_calls"],1)
        self.assertEqual(perf["current"][0]["avg_latency_ms"],32)
        # Old software can run after rollback, without polluting tagged current measurements.
        db.execute("INSERT INTO llm_usage(ts,model_id,endpoint_id,purpose,ok) VALUES(?,?,?,?,?)",
                   (now_iso(),"old","e","default",1))
        self.assertEqual(gw.performance_window()["historical"][0]["calls"],2)
        db.close()

    def test_hardware_cap(self):
        from unittest.mock import patch
        ep={"base_url":"http://localhost:11434","max_concurrency":4}
        with patch("aai.llm.procinfo.memory",return_value={"total_mb":8192,"used_mb":1024}):
            self.assertEqual(Gateway._effective_capacity(ep),1)
        self.assertEqual(Gateway._effective_capacity({"base_url":"http://intranet:8000","max_concurrency":4}),4)

    def test_scrum_broadcast_and_cache(self):
        from aai.standup.meetings import MeetingEngine
        from unittest.mock import Mock
        gw=Mock();gw.config={};gw.chat.return_value=ChatResponse(content="Recorded facts only.")
        engine=MeetingEngine(Mock(),blockers=Mock(),identities=Mock(),notifier=Mock(),
                             orchestrator=Mock(),pipelines=Mock(),connections=Mock(),gateway=gw,audit=Mock())
        participants=[f"agent{i}" for i in range(20)]
        facts={a:{"current":[],"problems":[],"waiting":[],"completed":[],"next":[]} for a in participants}
        m={"id":1,"project_id":2,"status":"live","language":"en","participants":participants,
           "summary":{"facts":facts},"period_start":None,"period_end":"2026-12-09"}
        engine.get=Mock(return_value=m);engine._turn=Mock();engine.view=Mock(return_value={})
        engine.ask(1,actor="manager",question="What risks do you recommend addressing?",target="all")
        self.assertEqual(gw.chat.call_count,1)
        engine.ask(1,actor="manager",question="What risks do you recommend addressing?",target="all")
        self.assertEqual(gw.chat.call_count,1)
        m["summary"]["facts"]["agent0"]["problems"]=[{"task_id":1,"detail":"new problem"}]
        engine.ask(1,actor="manager",question="What risks do you recommend addressing?",target="all")
        self.assertEqual(gw.chat.call_count,2)

    def test_retry_does_not_reset_sibling(self):
        from aai.pipeline.engine import PipelineEngine
        from unittest.mock import Mock
        db=Mock();orch=Mock()
        engine=PipelineEngine(db,orchestrator=orch,approvals=Mock(),connections=Mock(),audit=Mock())
        p={"id":1,"project_id":1,"template":"enterprise_application","context":{},
           "stages":[{"id":1,"seq":1,"key":"test_design","status":"failed","task_id":7,"message":"timeout"},
                     {"id":2,"seq":2,"key":"approve_tests","status":"pending","task_id":None,"message":None},
                     {"id":3,"seq":3,"key":"ui_ux","status":"succeeded","task_id":8,"message":"done"}]}
        engine.get=Mock(return_value=p);orch.task.return_value={"status":"failed"}
        engine._restart(1,"test_design",actor="manager",reason="retry")
        updates=[c.args[1] for c in db.execute.call_args_list if "UPDATE pipeline_stages" in c.args[0]]
        # Stages 1 and 2 are reset (one statement since the PR 9 merge); the parallel UI/UX track (3) keeps its work.
        self.assertEqual([list(u) for u in updates],[[1,2]])

    def test_missing_criteria_rejected(self):
        with self.assertRaises(ValueError):
            _validate_batch({"cases":[]},{"id":"US-1"},[1])

if __name__=="__main__":
    unittest.main(verbosity=2)


def test_llama_cpp_gets_a_grammar_without_indentation():
    from aai.llm.adapters import OpenAICompatibleAdapter
    for owner, field in (("llamacpp", "grammar"), ("vllm", "response_format")):
        seen = []

        def handler(request, owner=owner, seen=seen):
            if request.method == "GET":
                return httpx.Response(200, json={"data": [{"id": "m", "owned_by": owner}]})
            seen.append(json.loads(request.content))
            return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})
        adapter = OpenAICompatibleAdapter({"base_url": "http://127.0.0.1:8081"}, transport=httpx.MockTransport(handler))
        adapter.chat({"model": "m"}, ChatRequest([ChatMessage("user", "test")], json_mode=True))
        assert field in seen[0] and len({"grammar", "response_format"} & set(seen[0])) == 1


def test_only_the_criteria_without_a_case_are_asked_again(tmp_path):
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / "docs/aai/user_stories.json").write_text(json.dumps([dict(id="US-001", title="Create trip", epic="Trips", feature="Create", as_a="User", i_want="Trip",
                                                                         so_that="Travel", acceptance_criteria=["Enter route", "Enter date"])]))
    (tmp_path / "docs/aai/REQUIREMENTS.md").write_text("# Trips\nCreate a transport trip using valid inputs.")
    asked = []

    class Model(FakeGateway):
        def chat(self, purpose, req, **kw):
            asked.append(req.messages[-1].content)
            n = len(asked)
            case = {"criterion": n, "scenario": "positive", "title": f"Case {n}", "type": "functional", "preconditions": "Synthetic dataset",
                    "steps": [{"action": "Save", "expected": "Saved"}], "test_data": {"sample": "1"}}
            return ChatResponse(content=json.dumps({"cases": [case, 7] if n == 1 else [case]}), model_id="mock")
    registry = ToolRegistry()
    register(registry)
    agent = AgentSpec("test_case_generation", "QA", "Test", {"save_artifact"})
    done = AgentRunner(Model(), registry).run(agent, {"id": 7, "created_by": "pipeline:1", "title": "Test design", "instructions": "Read docs/aai/user_stories.json and docs/aai/REQUIREMENTS.md"},
                                              ToolContext(Policy(tmp_path, agent.tools)), Hooks())
    assert done.status == "succeeded", done.error
    assert len(asked) == 2 and "ONLY for criterion 1 and 2 " in asked[0] and "ONLY for criterion 2 " in asked[1]


def test_a_large_project_has_short_steps_and_the_chapter_of_the_epic(tmp_path):
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / "docs/aai/user_stories.json").write_text(json.dumps([
        dict(id=f"US-{n:03d}", title=f"Story {n}", epic="Trips" if n % 2 else "Cars", feature="Create", as_a="User", i_want="Trip", so_that="Travel", acceptance_criteria=["Enter route", "Enter date", "Save"])
        for n in range(1, 32)]))
    (tmp_path / "docs/aai/REQUIREMENTS.md").write_text("# Trips\n\n### Functions\n" + "- Create a trip with a route\n" * 400 + "# Cars\n\n### Functions\n" + "- Keep a car in the list\n" * 400)
    asked = []

    class Model(FakeGateway):
        def chat(self, purpose, req, **kw):
            asked.append("".join(m.content for m in req.messages))
            return ChatResponse(content=json.dumps({"cases" if len(asked) % 2 else "/cases": {str(n): [{"scenario": "positive", "title": f"Case {n}", "preconditions": "Signed in",
                                                               "steps": ["Open the form", "Press Save"], "expected": "The trip is saved as a draft"}] for n in (1, 2, 3)}}), model_id="mock")
    registry = ToolRegistry()
    register(registry)
    agent = AgentSpec("test_case_generation", "QA", "Test", {"save_artifact"})
    done = AgentRunner(Model(), registry).run(agent, {"id": 7, "created_by": "pipeline:1", "title": "Test design", "instructions": "Read docs/aai/user_stories.json and docs/aai/REQUIREMENTS.md"},
                                              ToolContext(Policy(tmp_path, agent.tools)), Hooks())
    assert done.status == "succeeded", done.error
    assert len(asked) == 31 and "Keep a car" not in asked[0] and "Create a trip with" not in asked[1]
    cases = json.loads((tmp_path / "docs/aai/test_cases.json").read_text())
    assert len(cases) == 93 and cases[0]["steps"][1] == {"action": "Press Save", "expected": "The trip is saved as a draft"}
