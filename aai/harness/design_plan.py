"""Validated local screen plans; no executable model output."""
from html.parser import HTMLParser
import re

class Fields(HTMLParser):
    def __init__(self):
        super().__init__(); self.labels=[]; self.label=False; self.options=[]; self.option=False
    def handle_starttag(self,t,a):
        if t=='label': self.label=True
        if t=='option': self.option=True
    def handle_endtag(self,t):
        if t=='label': self.label=False
        if t=='option': self.option=False
    def handle_data(self,d):
        d=d.strip().rstrip(':：')
        if d and self.label and not self.option: self.labels.append(d)
        if d and self.option: self.options.append(d)

def plan(source, layout, prototype):
    p=Fields(); p.feed(source)
    valid=lambda x:isinstance(x,str) and 0<len(x.strip())<=100
    data=prototype if isinstance(prototype,dict) else {}
    c=data.get('columns'); r=data.get('rows')
    status=lambda x:x.strip().lower() in ('status','trip status','request status','الحالة','حالة الرحلة')
    good=isinstance(c,list) and 2<=len(c)<=6 and all(valid(x) for x in c) and isinstance(r,list) and 1<=len(r)<=6 and all(isinstance(x,list) and len(x)==len(c) and all(valid(v) for v in x) for x in r)
    if good and (layout!='approval' or any(status(x) for x in c)):
        return {'columns':c,'rows':r}, 'model-proposed'
    labels=list(dict.fromkeys(p.labels))[:6]
    if layout=='approval':
        # Explicitly fictional review states, not authorized transitions.
        identity=next((x for x in labels if re.search(r'\bid\b|number|رقم|معرف',x,re.I)), 'Record ID')
        return {'columns':[identity,'Status'],'rows':[['SAMPLE-001','Pending'],['SAMPLE-002','Approved'],['SAMPLE-003','Rejected']]}, 'local illustrative fallback'
    if len(labels)<2: labels=['Record ID','Details']
    return {'columns':labels,'rows':[['—']*len(labels)]}, 'local empty-data fallback'
