import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from aai.harness import loop, tools, portable_runtime as r, policy
from aai.pipeline.artifacts import register
from aai.llm.types import ChatResponse
class Gateway:
 def __init__(self,replies):self.replies=iter(replies);self.requests=[]
 def model_for(self,*a):return {"context_window":8192,"native_tools":True}
 def chat(self,purpose,req,**kw):
  self.requests.append(req);assert not req.tools and req.json_mode
  return ChatResponse(json.dumps(next(self.replies)),model_id="fake")
def state():
 return {"step":40,"messages":[{"role":"user","content":"Original task"},{"role":"assistant","content":"OLD SEARCH LOG"}],"action_counts":{},"consecutive_errors":0,"verify_failures":0,"strategy_warnings":0}
with TemporaryDirectory() as t:
 p=Path(t);rt=p/'tools';ws=p/'workspace';ws.mkdir()
 (rt/'modes').mkdir(parents=True);(rt/'modes/28.source-only').touch()
 plan=ws/'docs/aai/dev_plan.json';plan.parent.mkdir(parents=True)
 plan.write_text(json.dumps([{"id":"trip-create","title":"Trip Create","status":"todo"},{"id":"trip-list","title":"Trip List","status":"todo"}]))
 (ws/'docs/aai/REQUIREMENTS.md').write_text('Approved trip requirements: create and list.')
 (ws/'target').mkdir();(ws/'target/report.xml').write_text("STALE BUILD")
 reg=tools.builtin_registry();register(reg)
 allowed={'write_file','save_artifact','read_file','search_code','finish','run_command'}
 ctx=tools.ToolContext(policy.Policy(ws,allowed,{'mvn'}),task_id=28)
 agent=loop.AgentSpec('autonomous_coding','Developer','Generate code',allowed,max_steps=40)
 task={'id':28,'title':'Bus Trip','instructions':'Java 17 and Angular. Implement approved requirements.','verify_commands':[['mvn','verify']]}
 good_plan={"items":[{"id":"trip-create","title":"Trip Create","files":["src/Create.java"],"contract":"Create trip"},
                        {"id":"trip-list","title":"Trip List","files":["src/List.java"],"contract":"List trips"},
                        {"id":"tests","title":"Tests","files":["src/test/TripTest.java"]}]}
 g=Gateway([{"tool":"search_code","args":{"query":"trip"}},{"tool":"search_code","args":{"query":"trip"}}])
 with patch.object(r,'root',return_value=rt):
  result=loop.AgentRunner(g,reg).run(agent,task,ctx,loop.NullHooks(),state())
 assert result.status=='failed' and 'two attempts' in result.error and len(g.requests)==2
 assert not (ws/'src').exists()
 s=state()
 g=Gateway([good_plan,{"path":"src/Create.java","action":"write","content":"class Create {}"}, 
       {"tool":"search_code","args":{"query":"trip"}},{"tool":"search_code","args":{"query":"trip"}}])
 hooks=loop.NullHooks()
 with patch.object(r,'root',return_value=rt):
  result=loop.AgentRunner(g,reg).run(agent,task,ctx,hooks,s)
 assert result.status=='failed' and len(g.requests)==4, result
 assert (ws/'src/Create.java').exists() and not (ws/'src/List.java').exists()
 assert json.loads(plan.read_text())[0]['status']=='done'
 assert s['structured_source_v25']['receipts']['src/Create.java']
 # retry must NOT replan or regenerate first file
 g=Gateway([{"path":"src/List.java","action":"write","content":"class List {}"},{"path":"src/test/TripTest.java","action":"write","content":"class TripTest {}"}])
 with patch.object(r,'root',return_value=rt):
  result=loop.AgentRunner(g,reg).run(agent,task,ctx,loop.NullHooks(),s)
 assert result.status=='failed' and 'UNVERIFIED' in result.error and len(g.requests)==2,result
 assert all(i['status']=='done' for i in json.loads(plan.read_text()))
 assert len(s['structured_source_v25']['receipts'])==3
 assert s['messages'][1]['content']=='OLD SEARCH LOG'
 assert (ws/'target/report.xml').read_text()=='STALE BUILD'
 print('PASS: search loop stops after 2 malformed replies; direct source save, plan progress, retry skips completed files; verification remains unverified.')
