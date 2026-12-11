from aai.harness import light_design as m
from aai.harness import design_engine as e
import unittest,tempfile
from pathlib import Path
class Engine(unittest.TestCase):
 def test_gate(self):
  names=['trip-approval','trip-details']; source='<html><head></head><body><h1>Approval</h1><form><label>Trip ID</label><input data-testid="original"></form></body></html>'
  out=m.repair_selectors(m.bilingual(m.compose(source,names[0],names,'approval')))
  self.assertEqual(e.gate(out,'approval',['original'],names),[]);self.assertIn('aai20-icon',out)
  self.assertTrue(e.gate(out.replace('aai16-split','removed'),'approval',['original'],names))
 def test_cache(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);k=e.key('requirements','model');e.store(p,k,'html',['1'],'note','form');self.assertEqual(e.load(p,k)['html'],'html');self.assertIsNone(e.load(p,e.key('changed','model')));(p/(k+'.json')).write_text('{}');self.assertIsNone(e.load(p,k))

if __name__=="__main__": unittest.main(verbosity=2)
