"""Versioned, project-local validated render cache and component presentation."""
import hashlib,json,os,tempfile,re
from pathlib import Path
from html.parser import HTMLParser

VERSION='2.0'
def key(*parts):
    return hashlib.sha256(json.dumps([VERSION,*parts],sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()

def load(folder,k):
    try:
        p=folder/(k+'.json')
        if p.stat().st_size>2_000_000:return None
        d=json.loads(p.read_text(encoding='utf-8'))
        if d['key']==k and key(d['html'],d['mapped'],d['note'],d['layout'])==d['checksum']:return d
    except (OSError,ValueError,KeyError,TypeError):pass
    return None

def store(folder,k,html,mapped,note,layout):
    folder.mkdir(parents=True,exist_ok=True)
    d=dict(key=k,html=html,mapped=mapped,note=note,layout=layout,checksum=key(html,mapped,note,layout))
    with tempfile.NamedTemporaryFile(dir=folder,delete=False,mode='w',encoding='utf-8') as f:
        tmp=Path(f.name);json.dump(d,f,ensure_ascii=False)
    try:os.replace(tmp,folder/(k+'.json'))
    finally:tmp.unlink(missing_ok=True)

class Audit(HTMLParser):
    def __init__(self):super().__init__();self.classes=set();self.ids=[];self.links=[]
    def handle_starttag(self,t,attrs):
        a=dict(attrs);self.classes.update(a.get('class','').split())
        if a.get('data-testid'):self.ids.append(a['data-testid'])
        if t=='a':self.links.append(a.get('href'))

def gate(html,layout,selectors,names):
    p=Audit();p.feed(html);errors=[]
    required={'aai-shell','aai-rail','aai-panel'}
    if layout in ('approval','details','list','analytics'):required.update(('aai16-workspace','aai-demo-table','aai16-detail'))
    if layout=='approval':required.update(('aai16-metrics','aai16-split','aai17-status'))
    if required-p.classes:errors.append('Missing components: '+', '.join(sorted(required-p.classes)))
    if set(selectors)-set(p.ids):errors.append('Original selectors lost')
    if len(p.ids)!=len(set(p.ids)):errors.append('Duplicate selectors')
    if set(names)-set(p.links):errors.append('Navigation targets missing')
    return errors

CSS='''
.aai-shell{grid-template-columns:224px minmax(0,1fr)!important}.aai-rail{background:#10253b!important}.aai-rail nav a:before{display:none!important}.aai20-icon{width:18px;height:18px;flex:none;stroke:currentColor;fill:none;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}.aai-top{justify-content:space-between!important;gap:12px}.aai-content{padding:clamp(14px,2vw,28px)!important}.aai-panel h1{font-size:28px!important;font-weight:650!important}.aai16-workspace{display:grid;gap:12px}.aai16-workspace h2,.aai16-workspace p{margin:0!important}.aai16-metrics{margin:0!important}.aai16-workspace>label{margin:0!important}.aai16-workspace>label input,.aai16-workspace>label select{margin:5px 0!important}.aai16-split{grid-template-columns:minmax(0,2fr) minmax(0,1fr)!important}.aai-demo-table td,.aai-demo-table th{padding:10px!important}.aai16-detail{padding:16px!important}.aai16-metric{min-width:0}.aai16-metric strong{font-size:26px!important}.aai20-preview{font-size:12px;color:#536780}.aai-demo-table tbody tr:hover td{background:#e9f3f5!important}@media(max-width:1100px){.aai16-split{grid-template-columns:minmax(0,1fr)!important}}@media(max-width:800px){.aai-shell{grid-template-columns:1fr!important}.aai16-metrics{grid-template-columns:repeat(2,minmax(0,1fr))!important}}
'''
ICONS={'approval':'M5 12l4 4L19 6','analytics':'M4 19V5m0 14h16M9 15v-4m5 4V7m5 8v-6','list':'M5 6h14M5 12h14M5 18h14','details':'M6 3h9l3 3v15H6zM9 10h6m-6 4h6','form':'M4 4h16v16H4zM8 9h8m-8 5h8'}
def decorate(html,choose):
    def nav(m):
        return re.sub(r'(<a\b[^>]*href="([a-zA-Z0-9_-]+)"[^>]*>)',lambda a:a[1]+'<svg class="aai20-icon" aria-hidden="true" viewBox="0 0 24 24"><path d="'+ICONS[choose(a[2])]+'"/></svg>',m[0])
    html=re.sub(r'<nav\b[^>]*>.*?</nav>',nav,html,count=1,flags=re.S)
    return re.sub(r'</head\s*>',lambda m:'<style id="aai-engine-2">'+CSS+'</style>'+m[0],html,count=1,flags=re.I)
