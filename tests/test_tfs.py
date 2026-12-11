import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import httpx
from aai.integrations.tfs import TfsClient, TfsError
from aai.pipeline.engine import PipelineEngine
from aai.pipeline.artifacts import ARTIFACTS

class FakeServer:
    def __init__(self, family, version):
        self.family, self.version = family, version
        self.plans, self.suites, self.members, self.writes = [], [], {}, []
        self.fail = False
    def handle(self, r):
        path = r.url.path.split('/_apis/')[1]
        family, route = path.split('/', 1)
        route = route.lower()
        if family != self.family or r.url.params['api-version'] != self.version:
            return httpx.Response(404)
        if r.method == 'GET':
            if route == 'plans': return httpx.Response(200,json={'value':self.plans})
            if route == 'plans/1/suites': return httpx.Response(200,json={'value':self.suites})
            if route.endswith('testcase') or route.endswith('testcases'):
                suite=int(route.split('/')[3])
                return httpx.Response(200,json={'value':[{'workItem':{'id':i}} for i in self.members.get(suite,set())]})
        self.writes.append(route)
        if route == 'plans':
            result={'id':1,'name':json.loads(r.content)['name'],'rootSuite':{'id':2}}
            self.plans.append(result)
            if self.fail:
                self.fail=False
                raise httpx.ReadTimeout('committed before timeout')
            return httpx.Response(200,json=result)
        if '/testcase' in route:
            suite=int(route.split('/')[3])
            ids=[x['workItem']['id'] for x in json.loads(r.content)] if self.family=='testplan' else list(map(int,route.split('/')[-1].split(',')))
            self.members.setdefault(suite,set()).update(ids)
            return httpx.Response(200,json=[])
        body=json.loads(r.content)
        parent=body['parentSuite']['id'] if self.family=='testplan' else int(route.split('/')[-1])
        result={'id':len(self.suites)+3,'name':body['name'],
                'parentSuite' if self.family=='testplan' else 'parent':{'id':parent}}
        self.suites.append(result)
        return httpx.Response(200,json=result)
    def client(self):
        return TfsClient({'collection_url':'http://tfs.local/tfs/Collection','project':'Project','api_version':'5.0'},'secret',transport=httpx.MockTransport(self.handle))

class Tests(unittest.TestCase):
    def run_stage(self, server):
        with TemporaryDirectory() as d:
            root=Path(d)
            stories=[{'id':f'US-{i}', 'title':f'Story {i}', 'epic':'E','feature':'F'} for i in range(6)]
            cases=[{'id':f'TC-{i*8+j}', 'story_id':f'US-{i}'} for i in range(6) for j in range(8)]
            for key, data in [('user_stories',stories),('test_cases',cases)]:
                f=root/ARTIFACTS[key]; f.parent.mkdir(parents=True,exist_ok=True); f.write_text(json.dumps(data))
            ctx={'tfs':{'user_stories':{s['id']:100+i for i,s in enumerate(stories)},'test_cases':{c['id']:200+i for i,c in enumerate(cases)}}}
            fake=SimpleNamespace(_workspace=lambda p:root,orch=SimpleNamespace(project=lambda i:{'name':'P'}),_save_ctx=lambda *a:None)
            mapping={}
            server.fail=True
            with self.assertRaises(TfsError):
                PipelineEngine._tfs_test_plan(fake,{'id':1,'project_id':1},ctx,server.client(),{},mapping)
            PipelineEngine._tfs_test_plan(fake,{'id':1,'project_id':1},ctx,server.client(),{},mapping)
            before=list(server.writes)
            PipelineEngine._tfs_test_plan(fake,{'id':1,'project_id':1},ctx,server.client(),{},mapping)
            self.assertEqual(before,server.writes)
            self.assertEqual(len(server.plans),1)
            self.assertEqual(len(server.suites),7)
            self.assertEqual(set.union(*server.members.values()),set(range(200,248)))
            self.assertEqual(len(ctx['tfs']['test_cases']),48)
    def test_legacy_404_and_timeout(self): self.run_stage(FakeServer('test','4.0'))
    def test_modern_404_and_timeout(self): self.run_stage(FakeServer('testplan','7.0'))
    def test_denied_no_fallback(self):
        calls=[]
        def denied(r):
            calls.append(r.method); return httpx.Response(403)
        client=TfsClient({'collection_url':'http://tfs','project':'P'},'secret',transport=httpx.MockTransport(denied))
        with self.assertRaises(TfsError): client.detect_test_api()
        self.assertEqual(calls,['GET'])
        self.assertNotIn('secret',str(client.diagnostics))
    def test_ambiguous_plan_no_write(self):
        s=FakeServer('test','5.0'); s.plans=[{'id':1,'name':'P'},{'id':2,'name':'P'}]
        with self.assertRaises(TfsError): s.client().ensure_plan('P')
        self.assertEqual(s.writes,[])
    def test_retry_only_stage9(self):
        from unittest.mock import Mock
        db=Mock()
        engine=PipelineEngine(db,orchestrator=Mock(),approvals=Mock(),connections=Mock(),audit=Mock())
        p={"id":1,"project_id":1,"context":{"tfs":{"test_cases":{"TC-1":123}}},"stages":[
            {"id":8,"key":"tfs_tests","status":"succeeded"},
            {"id":9,"key":"tfs_test_plan","status":"failed"},
            {"id":10,"key":"ui_ux","status":"succeeded"}]}
        engine.get=Mock(return_value=p);engine.advance=Mock()
        engine.retry(1,"tfs_test_plan",user=SimpleNamespace(roles=["administrator"],username="manager"))
        updates=[c.args[1] for c in db.execute.call_args_list if "UPDATE pipeline_stages" in c.args[0]]
        self.assertEqual(len(updates),1)
        self.assertEqual(updates[0][-1],9)
        self.assertEqual(p["context"]["tfs"]["test_cases"],{"TC-1":123})
if __name__=='__main__': unittest.main(verbosity=2)
