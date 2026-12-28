"""Deterministic, offline restyling for memory-constrained PCs."""
from html.parser import HTMLParser
from html import escape
import re
from ..llm.procinfo import memory

def low_memory():
    ram = memory()
    total, used = ram.get("total_mb"), ram.get("used_mb")
    return total is not None and (total <= 20480 or (used is not None and total-used < 3072))

CSS = """
:root{color-scheme:light;--aai-navy:#152b49;--aai-blue:#2463b5;--aai-border:#dbe3ed}
*{box-sizing:border-box}body{font-family:system-ui,'Segoe UI',Arial,sans-serif!important;background:#eef3f8!important;color:#172b43!important;margin:0!important;padding:24px!important;line-height:1.55}
h1,h2,h3{color:#173456!important;line-height:1.25}h1{font-size:clamp(22px,3vw,32px)!important;border-bottom:3px solid #2463b5;padding-bottom:14px}header,nav,aside{background:#152b49!important;color:#fff!important;border-radius:12px;padding:16px}header h1,header h2,nav a,aside a{color:#fff!important}
main,form,.container,.card,.panel{background:white!important;border:1px solid #dbe3ed!important;border-radius:14px!important;padding:clamp(14px,2vw,26px)!important;box-shadow:0 5px 18px #152b4910;max-width:100%!important}
label{font-weight:600;color:#33465e!important}input:not([type=checkbox]):not([type=radio]),select,textarea{border:1px solid #b7c5d7!important;border-radius:8px!important;padding:10px 12px!important;min-height:40px;max-width:100%;background:white;color:#172b43}
button,input[type=submit],.btn{background:#2463b5!important;color:#fff!important;border:0!important;border-radius:8px!important;padding:10px 16px!important;font-weight:600;cursor:pointer}button:disabled,input:disabled{opacity:.55;cursor:not-allowed}
a{color:#18539d}table{border-collapse:collapse;width:100%;background:white;display:table}th{background:#e5edf7!important;color:#173456!important;text-align:start}td,th{padding:12px!important;border-bottom:1px solid #dbe3ed!important}tr:nth-child(even) td{background:#f6f9fc} :focus-visible{outline:3px solid #d28b15!important;outline-offset:2px}
body{padding:clamp(16px,3vw,40px)!important;max-width:1440px;margin:auto!important;border-top:6px solid #2463b5}
body:before{content:"WORKSPACE  /  PREVIEW";display:block;font-size:11px;letter-spacing:.12em;font-weight:700;color:#496480;margin-bottom:18px}
form{display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;align-items:center}
form>h1,form>h2,form>fieldset,form>table,form>div,form>p,form>button,form>textarea{grid-column:1/-1}
form>label{margin:0!important}form>input,form>select{width:100%!important}
input,select,textarea{font:inherit}button{min-height:42px}button:hover{filter:brightness(.93)}
table{font-size:.92rem}th{font-size:.8rem;text-transform:none}
@media(max-width:600px){body{padding:12px!important}form{grid-template-columns:1fr!important}table{display:block;overflow-x:auto}form,main,.container{padding:12px!important}}
"""
CSS += """
body{max-width:none!important;padding:clamp(16px,3vw,48px)!important;border-top:5px solid #2463b5;min-height:100vh}
body:before{content:none}body>main,body>form,body>.container,body>.card,body>.panel{width:100%!important;max-width:1200px!important;margin-inline:auto!important}
main form,.container form,.card form{box-shadow:none;border:0;padding:0!important;width:100%!important;max-width:none!important}
form{grid-template-columns:minmax(140px,1fr) minmax(0,3fr)!important;gap:18px 24px!important}
form>button{justify-self:start;min-width:140px}h1{border-bottom:1px solid #dbe3ed;padding-bottom:20px}
body>header{margin-bottom:24px}input,select,textarea{min-width:0}table{table-layout:auto}td{overflow-wrap:anywhere}
@media(max-width:700px){form{grid-template-columns:minmax(0,1fr)!important}body{padding:12px!important}form>button{width:100%}}
"""
class Repair(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.source=source
        self.lines=[0]
        for m in re.finditer("\n",source):self.lines.append(m.end())
        self.edits=[];self.seen=set();self.counter=0;self.lang=False;self.viewport=False;self.head=False;self.html=False
    def handle_starttag(self, tag, attrs):
        a=dict(attrs);raw=self.get_starttag_text();pos=self.lines[self.getpos()[0]-1]+self.getpos()[1]
        if tag=="html":
            self.html=True
            if not a.get("lang"):
                lang="ar" if a.get("dir")=="rtl" or re.search(r"[\u0600-\u06ff]",self.source) else "en"
                self.edits.append((pos+len(raw)-1,' lang="'+lang+'"'))
            if not a.get("dir"):
                rtl=(a.get("lang", "").startswith("ar") or (not a.get("lang") and re.search(r"[\u0600-\u06ff]",self.source)))
                self.edits.append((pos+len(raw)-1,' dir="'+("rtl" if rtl else "ltr")+'"'))
        if tag=="head": self.head=True
        if tag=="meta" and a.get("name")=="viewport":self.viewport=True
        if tag in ("input","select","textarea","button","a") and a.get("type")!="hidden" and not a.get("data-testid"):
            self.counter+=1
            value=f"aai-draft-control-{self.counter}"
            while value in self.source:
                self.counter+=1;value=f"aai-draft-control-{self.counter}"
            cut=2 if raw.endswith("/>") else 1
            self.edits.append((pos+len(raw)-cut,' data-testid="'+value+'"'))
    handle_startendtag=handle_starttag

def restyle(source):
    # Keep original controls and labels intact; do not invent navigation actions.

    p=Repair(source);p.feed(source);p.close()
    out=source
    for pos,addition in sorted(p.edits,reverse=True):out=out[:pos]+addition+out[pos:]
    # Remove previous generated style to avoid accumulating conflicting rules.
    out=re.sub(r'<style id="aai-enterprise-v10[89]">.*?</style>', '', out, flags=re.S)
    addition=("" if p.viewport else '<meta name="viewport" content="width=device-width, initial-scale=1">')+'<style id="aai-enterprise-v109">'+CSS+'</style>'
    if re.search(r"</head\s*>",out,re.I):out=re.sub(r"</head\s*>",lambda m:addition+m.group(),out,count=1,flags=re.I)
    elif p.html:
        out=re.sub(r"<html\b[^>]*>",lambda m:m.group()+"<head>"+addition+"</head>",out,count=1,flags=re.I)
    else:
        lang="ar" if re.search(r"[\u0600-\u06ff]",source) else "en"
        out=f'<!doctype html><html lang="{lang}" dir="'+("rtl" if lang=="ar" else "ltr")+'"><head>'+addition+"</head><body>"+out+"</body></html>"
    return out

# Structural composition for low-memory generation; no fabricated business data.
_legacy_restyle = restyle
SHELL_CSS = '''
body{padding:0!important;border:0!important;background:#f3f6fa!important;max-width:none!important}
.aai-shell{display:grid;grid-template-columns:220px minmax(0,1fr);min-height:100vh}
.aai-rail{background:#142b46;color:#fff;padding:28px 20px;display:flex;flex-direction:column;gap:24px}
.aai-brand{font-size:21px;font-weight:750;line-height:1.4}.aai-rail small{color:#b9cbe0}.aai-current{background:#284866;border-inline-start:3px solid #71b6ff;padding:14px;border-radius:6px;overflow-wrap:anywhere}
.aai-work{min-width:0}.aai-top{background:white;border-bottom:1px solid #dbe3ed;padding:18px 32px;display:flex;justify-content:space-between;gap:12px;color:#40546c;font-size:13px}
.aai-content{padding:32px;max-width:1500px;margin:auto}.aai-heading{font-size:30px;font-weight:750;margin:0 0 24px;color:#142b46}.aai-panel{background:white;border:1px solid #dbe3ed;border-radius:12px;padding:24px;min-width:0}
.aai-panel main,.aai-panel .container,.aai-panel .card,.aai-panel form{max-width:none!important;width:100%!important;margin:0!important;box-shadow:none!important}
.aai-panel form{grid-template-columns:repeat(2,minmax(0,1fr))!important;align-items:start!important}.aai-panel form>label{grid-column:1/-1}.aai-panel form>input,.aai-panel form>select{grid-column:1/-1}
.aai-panel input,.aai-panel select{width:100%;min-width:0}.aai-panel table{width:100%}.aai-panel{overflow-x:auto}.aai-note{margin-top:18px;color:#53677f;font-size:13px}
@media(max-width:800px){.aai-shell{grid-template-columns:1fr}.aai-rail{padding:14px 18px;gap:8px}.aai-current{display:none}.aai-top{padding:12px 18px}.aai-content{padding:18px}.aai-panel{padding:14px}.aai-panel form{grid-template-columns:1fr!important}}
'''

def restyle(source):
    if 'id="aai-structure-v110"' in source:
        return source
    out = _legacy_restyle(source)
    match = re.search(r'<body\b[^>]*>(.*?)</body\s*>', out, re.I|re.S)
    if not match:
        return out
    body = match.group(1)
    heading = re.search(r'<h[12]\b[^>]*>(.*?)</h[12]>', body, re.I|re.S)
    rtl = bool(re.search(r'<html\b[^>]*\bdir=["\']rtl',out,re.I))
    title = re.sub(r'<[^>]+>', '', heading.group(1)).strip() if heading else ('مساحة العمل' if rtl else 'Workspace')
    # Existing heading remains intact; shell labels are presentation only.
    workspace, preview, current = ('مساحة العمل','مسودة تصميم','الشاشة الحالية') if rtl else ('Workspace','Design draft','Current screen')
    shell = f'<div class="aai-shell"><div class="aai-rail"><div class="aai-brand">{workspace}</div><small>{current}</small><div class="aai-current">{escape(title)}</div></div><div class="aai-work"><div class="aai-top"><span>{workspace} / {escape(title)}</span><span>{preview}</span></div><div class="aai-content"><div class="aai-panel">{body}</div></div></div></div>'
    out = out[:match.start(1)] + shell + out[match.end(1):]
    return re.sub(r'</head\s*>',lambda m:'<style id="aai-structure-v110">'+SHELL_CSS+'</style>'+m.group(),out,count=1,flags=re.I)

# V1.0.11: shared navigation and responsive field composition, preserving source controls.
def compose(source, name, names, layout='form'):
    if 'id="aai-v111"' in source:
        return source
    out = restyle(source)
    rtl = bool(re.search(r'<html\b[^>]*\bdir=["\']rtl',out,re.I))
    nav = '<nav aria-label="'+('الشاشات' if rtl else 'Screens')+'">'+''.join('<a href="'+escape(n,quote=True)+'"'+(' aria-current="page"' if n==name else '')+'>'+escape(n.replace('-',' ').replace('_',' '))+'</a>' for n in names if re.fullmatch(r'[a-zA-Z0-9_-]+',n))+'</nav>'
    out = re.sub(r'<div class="aai-current">.*?</div>',lambda m:nav,out,count=1,flags=re.S)
    # Group adjacent labels and controls, including labels wrapping their control.
    pattern=r'(<label\b[^>]*>[^<]*</label>)\s*(<(?:input\b[^>]*|select\b[^>]*>.*?</select|textarea\b[^>]*>.*?</textarea)>)'
    out=re.sub(pattern,lambda m:'<div class="aai-field">'+m.group(1)+m.group(2)+'</div>',out,flags=re.I|re.S)
    css='''
.aai-rail nav{display:grid;gap:5px;padding:0;background:transparent!important}.aai-rail nav a{display:block;padding:10px 12px;border-radius:6px;text-decoration:none;font-size:13px;overflow-wrap:anywhere}.aai-rail nav a[aria-current]{background:#315779}.aai-content{padding:clamp(16px,3vw,36px)}.aai-panel{padding:24px}.aai-panel main,.aai-panel .container,.aai-panel .card{border:0!important;padding:0!important;background:transparent!important}.aai-panel form{border:0!important;padding:0!important;display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:20px!important}.aai-panel form>div.aai-field{grid-column:auto!important;display:grid;gap:6px;min-width:0}.aai-field label{font-size:14px}.aai-field input,.aai-field select,.aai-field textarea{width:100%!important;margin:0!important}.aai-panel h1{font-size:28px!important;margin:0 0 24px}.aai-panel form>button{grid-column:1/-1;justify-self:start}.aai-panel form>label:has(input),.aai-panel form>label:has(select){grid-column:auto!important;display:grid;gap:6px}.aai-panel table{display:table;min-width:0}.aai-panel form>div:has(>label):has(>input),.aai-panel form>div:has(>label):has(>select){grid-column:auto!important;margin:0!important}.aai-panel input,.aai-panel select{min-height:44px!important}@media(max-width:800px){.aai-panel form{grid-template-columns:1fr!important}.aai-rail nav{grid-template-columns:repeat(2,minmax(0,1fr))}}
'''
    if layout in ('analytics','list','details','approval'):
        css += '.aai-panel form{align-items:start!important}.aai-panel table{margin-block:24px}.aai-panel th{font-weight:700}.aai-panel h2{margin-block:24px 12px}'
    return re.sub(r'</head\s*>',lambda m:'<style id="aai-v111">'+css+'</style>'+m.group(),out,count=1,flags=re.I)


# Final pass runs AFTER shell composition, including newly generated anchors.
def repair_selectors(source):
    class Final(Repair):
        def handle_starttag(self, tag, attrs):
            a=dict(attrs); raw=self.get_starttag_text(); pos=self.lines[self.getpos()[0]-1]+self.getpos()[1]
            if tag not in ("input","select","textarea","button","a") or a.get("type")=="hidden": return
            old=a.get("data-testid")
            if old and old not in self.seen:
                self.seen.add(old); return
            stem=re.sub(r"[^a-zA-Z0-9_-]+","-",a.get("href") or a.get("id") or a.get("name") or tag).strip("-")
            base="aai-v112-"+stem; value=base; i=1
            while value in self.source or value in self.seen:
                i+=1; value=base+"-"+str(i)
            self.seen.add(value)
            if old is not None:
                m=re.search(r"\sdata-testid\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s>]+)",raw,re.I)
                if m: self.edits.append((pos+m.start(),pos+m.end(),' data-testid="'+value+'"')); return
            cut=2 if raw.endswith("/>") else 1
            self.edits.append((pos+len(raw)-cut,pos+len(raw)-cut,' data-testid="'+value+'"'))
        handle_startendtag=handle_starttag
    p=Final(source);p.feed(source);p.close()
    for start,end,value in sorted(p.edits,reverse=True):source=source[:start]+value+source[end:]
    return source

# Static bilingual preview: no scripts or external dependencies.
WORDS={"مساحة العمل":"Workspace","مسودة تصميم":"Design draft","الشاشة الحالية":"Current screen","موافقة الرحلة":"Trip approval","تفاصيل الرحلة":"Trip details","إحصائيات الرحلات":"Trip statistics","رقم الرحلة":"Trip number","رقم السائق":"Driver number","التاريخ":"Date","الحالة":"Status","موافقة":"Approve","رفض":"Reject","عرض التفاصيل":"View details","عرض الإحصائيات":"View statistics","التاريخ البداية":"Start date","التاريخ النهاية":"End date","تسجيل رحلة":"Record trip","أرشيف الرحلات":"Trip archive","سجل الرحلات":"Trip history","الإشعارات":"Notifications","إلغاء وتعديل رحلة":"Cancel or reschedule trip","حجز":"Book","الوقت":"Time","حفظ":"Save","إلغاء":"Cancel","بحث":"Search","الشاشات":"Screens"}

def bilingual(source, translations=None):
    if 'id="aai-language-v112"' in source:return source
    mapping=dict(WORDS);mapping.update({k:v for k,v in (translations or {}).items() if isinstance(k,str) and isinstance(v,str) and k.strip() and v.strip()})
    reverse={v:k for k,v in mapping.items()}
    class Texts(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=False);self.lines=[0]+[m.end() for m in re.finditer("\n",source)];self.stack=[];self.edits=[]
        def handle_starttag(self,t,a):
            if t not in ('input','meta','link','br','hr','img','area','base','col','embed','param','source','track','wbr'):self.stack.append(t)
        def handle_endtag(self,t):
            if t in self.stack:
                while self.stack.pop()!=t:pass
        def handle_data(self,d):
            if 'body' not in self.stack or any(t in self.stack for t in ('style','script','textarea')):return
            key=d.strip(); core=key.rstrip(':：').strip(); suffix=key[len(core):]
            if core in mapping: ar,en=core,mapping[core]
            elif core in reverse: ar,en=reverse[core],core
            else:return
            if 'option' in self.stack: value=escape(en+" / "+ar+suffix)
            else:value='<span class="aai-en" lang="en">'+escape(en+suffix)+'</span><span class="aai-ar" lang="ar">'+escape(ar+suffix)+'</span>'
            pos=self.lines[self.getpos()[0]-1]+self.getpos()[1];self.edits.append((pos,pos+len(d),value))
    t=Texts();t.feed(source);t.close()
    for a,b,v in sorted(t.edits,reverse=True):source=source[:a]+v+source[b:]
    source=re.sub(r'(<html\b[^>]*)(>)',lambda m:re.sub(r'\s(?:lang|dir)\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)','',m.group(1))+' lang="en" dir="ltr">',source,count=1,flags=re.I)
    switch='<div class="aai-language"><label><input type="checkbox" data-testid="aai-language-ar"> English / العربية</label></div>'
    source=re.sub(r'<body\b[^>]*>',lambda m:m.group()+switch,source,count=1,flags=re.I)
    css='.aai-language{padding:12px 24px;background:white;text-align:end}.aai-ar{display:none}body:has(.aai-language input:checked){direction:rtl}body:has(.aai-language input:checked) .aai-en{display:none}body:has(.aai-language input:checked) .aai-ar{display:inline}body:not(:has(.aai-language input:checked)){direction:ltr}'
    return re.sub(r'</head\s*>',lambda m:'<style id="aai-language-v112">'+css+'</style>'+m.group(),source,count=1,flags=re.I)

# V1.0.13: compact, requirement-aware component composition. Original controls
# remain authoritative; empty states are explicitly prototype-only.
_compose_v111 = compose
_bilingual_v112 = bilingual
WORDS.update({'لوحة العمل':'Workspace','قائمة المراجعة':'Review queue','لا توجد بيانات متصلة':'No connected data','معاينة فقط':'Preview only','ملخص الرحلة':'Trip summary','بيانات السجل':'Record data','نتائج التحليل':'Analysis results','معايير البحث':'Search criteria','إجراءات الطلب':'Request actions','التخطيط':'Planning','الموافقة':'Approval','الأرشفة':'Archive','الإلغاء وإعادة الجدولة':'Cancellation and rescheduling','البحث عن الرحلات':'Trip search','التحقق من الرحلة':'Trip validation','تخطيط الرحلة':'Trip planning','إشعارات الرحلات':'Trip notifications'})

class Asked(str):
    """The kind of screen that a person asked for. It counts more than what the name of the screen suggests."""

def choose_layout(name, proposed='form'):
    if isinstance(proposed, Asked):return proposed
    tokens=set(re.split(r'[-_ ]+',name.lower()))
    for keys,kind in [({'approval','authorization','validation'},'approval'),({'statistics','analytics','report'},'analytics'),({'search','history','archiving','notifications','list'},'list'),({'details','detail'},'details')]:
        if tokens & keys:return kind
    return proposed if proposed in ('form','list','details','approval','analytics') else 'form'

def compose(source,name,names,layout='form'):
    layout=choose_layout(name,layout)
    out=_compose_v111(source,name,names,layout)
    # Group common nested form fields without altering original control attributes.
    out=re.sub(r'<div class="aai-panel">', '<div class="aai-panel aai-layout-'+layout+'">',out,count=1)
    # Remove fixed inline widths only from layout containers, not controls.
    def clean(m):
        return re.sub(r'(\bstyle\s*=\s*)(["\'])(.*?)\2',lambda s:s[1]+s[2]+re.sub(r'(?i)(?:^|;)\s*(?:max-width|width)\s*:\s*\d+(?:\.\d+)?px\s*(?=;|$)','',s[3])+s[2],m[0],flags=re.S)
    out=re.sub(r'<(?:main|form|div|section)\b[^>]*>',clean,out,flags=re.I)
    headings={'approval':'قائمة المراجعة','analytics':'نتائج التحليل','list':'بيانات السجل','details':'بيانات السجل'}
    if layout in headings:
        # Explicit empty state; never fabricate business records, KPI values or actions.
        block='<section class="aai-context" aria-label="Prototype data"><h2>'+headings[layout]+'</h2><p>لا توجد بيانات متصلة</p><small>معاينة فقط</small></section>'
        out=re.sub(r'</div></div></div></div>\s*</body>',lambda m:block+m[0],out,count=1,flags=re.I)
    css='''
.aai-shell{grid-template-columns:240px minmax(0,1fr)}.aai-rail{gap:16px;padding:22px 16px}.aai-rail nav a{font-size:14px;text-transform:capitalize;padding:12px 14px}.aai-top{min-height:64px;align-items:center}.aai-content{max-width:1600px;padding:28px}.aai-panel{border:0;box-shadow:none;background:transparent;padding:0;overflow:visible}.aai-panel h1{font-size:30px!important;border:0;margin:0 0 18px!important}.aai-panel form{background:white!important;border:1px solid #dbe3ed!important;border-radius:12px;padding:24px!important;box-shadow:0 3px 12px #152b4909!important;display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:16px 24px!important}.aai-panel form>div:has(input),.aai-panel form>div:has(select),.aai-panel form>div:has(textarea){grid-column:auto!important;display:grid;gap:6px;min-width:0}.aai-panel form>div:has(button){grid-column:1/-1!important}.aai-panel form>label{grid-column:auto!important}.aai-panel form>input,.aai-panel form>select{grid-column:auto!important}.aai-panel form>button{grid-column:1/-1!important}.aai-context{background:white;border:1px solid #dbe3ed;border-radius:12px;padding:20px;margin-block:20px;color:#40546c}.aai-context h2{font-size:18px;margin:0 0 10px}.aai-context small{color:#53677f}.aai-panel table{border:1px solid #dbe3ed;border-radius:8px}.aai-language{border-bottom:1px solid #dbe3ed}.aai-language label{display:inline-flex;align-items:center;gap:10px}.aai-language input{appearance:none;width:42px;height:24px;border-radius:20px;background:#64748b;cursor:pointer;position:relative}.aai-language input:before{content:'';position:absolute;top:3px;left:3px;width:18px;height:18px;background:white;border-radius:50%}.aai-language input:checked{background:#2463b5}.aai-language input:checked:before{left:21px}@media(max-width:800px){.aai-shell{grid-template-columns:1fr}.aai-content{padding:16px}.aai-panel form{grid-template-columns:1fr!important;padding:16px!important}}
'''
    return re.sub(r'</head\s*>',lambda m:'<style id="aai-v113">'+css+'</style>'+m[0],out,count=1,flags=re.I)

def bilingual(source,translations=None):
    mapping=dict(translations or {})
    # Split known breadcrumb and bilingual option text before applying text spans.
    source=re.sub(r'(<span>)(مساحة العمل) / ([^<]+)(</span>)',lambda m:m[1]+m[2]+m[4]+' / <span>'+m[3]+m[4],source)
    out=_bilingual_v112(source,mapping)
    # Native select options cannot reliably contain spans. Keep a single label in
    # English preview and preserve submitted values. Arabic option localization
    # requires a runtime implementation; do not silently change business values.
    return out


# V1.0.14: separate component composition from source controls. Sample rows are
# deliberately generic and never imply connected business records or permissions.
_compose_v113 = compose
WORDS.update({'بيانات تجريبية':'Sample data','بحث في المعاينة':'Search preview','معرف السجل':'Record ID','قيد المراجعة':'In review','مثال':'Example','عدد الأمثلة':'Sample count','معاينة تفاعلية':'Interactive preview','لا يتم حفظ البيانات':'No data is saved'})
def compose(source,name,names,layout='form'):
    layout=choose_layout(name,layout)
    out=_compose_v113(source,name,names,layout)
    if layout in ('approval','list','analytics','details'):
        rows=''.join('<tr><td>DEMO-'+str(i).zfill(3)+'</td><td>مثال</td></tr>' for i in range(1,4))
        table='<div class="aai-demo-scroll"><table class="aai-demo-table"><thead><tr><th>معرف السجل</th><th>بيانات تجريبية</th></tr></thead><tbody>'+rows+'</tbody></table></div>'
        search='<label>بحث في المعاينة <input type="search" data-aai-filter="1" data-testid="aai-demo-filter"></label>'
        metrics='<div class="aai-metrics"><div><small>عدد الأمثلة</small><strong>3</strong></div></div>' if layout=='analytics' else ''
        block='<section class="aai-context aai-demo"><h2>بيانات تجريبية</h2><p>لا يتم حفظ البيانات</p>'+metrics+search+table+'</section>'
        out=re.sub(r'<section class="aai-context".*?</section>',lambda m:block,out,count=1,flags=re.S)
    out=re.sub(r'</body\s*>',lambda m:'<p class="aai-demo-feedback" role="status" aria-live="polite"></p>'+m.group(),out,count=1,flags=re.I)
    css=' .aai-demo{padding:24px}.aai-demo-scroll{overflow:auto}.aai-demo-table{margin-top:16px}.aai-demo label{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.aai-demo input{max-width:320px}.aai-metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:16px 0}.aai-metrics>div{padding:18px;background:#edf4fc;border-radius:10px}.aai-metrics strong{display:block;font-size:32px}.aai-demo-feedback{position:fixed;bottom:12px;inset-inline-end:12px;background:white;color:#173456;padding:8px;border-radius:8px}.aai-demo-feedback:empty{display:none}.aai-demo-table tr[hidden]{display:none}'
    return re.sub(r'</head\s*>',lambda m:'<style id="aai-v114">'+css+'</style>'+m.group(),out,count=1,flags=re.I)


# V1.0.15: bounded structured prototype data, never executable model HTML.
_compose_v114 = compose
WORDS.update({'سجلات توضيحية':'Illustrative records','لا يتم حفظ البيانات':'No data is saved','عدد السجلات التجريبية':'Sample records','توزيع البيانات التجريبية':'Sample distribution'})
def compose(source,name,names,layout='form',prototype=None):
    layout=choose_layout(name,layout)
    out=_compose_v114(source,name,names,layout)
    if layout not in ('approval','list','analytics','details'):return out
    data=prototype if isinstance(prototype,dict) else {}
    columns=data.get('columns',[]); rows=data.get('rows',[])
    def valid(v):return isinstance(v,str) and 0<len(v.strip())<=100
    good=isinstance(columns,list) and 2<=len(columns)<=6 and all(valid(c) for c in columns) and isinstance(rows,list) and 1<=len(rows)<=6 and all(isinstance(r,list) and len(r)==len(columns) and all(valid(v) for v in r) for r in rows)
    if not good:
        # Derive column names from original controls rather than fabricate domain facts.
        class Labels(HTMLParser):
            def __init__(self):super().__init__();self.inside=False;self.labels=[]
            def handle_starttag(self,t,a):
                if t=='label':self.inside=True
            def handle_endtag(self,t):
                if t=='label':self.inside=False
            def handle_data(self,d):
                if self.inside and d.strip():self.labels.append(d.strip().rstrip(':'))
        parser=Labels();parser.feed(source)
        columns=list(dict.fromkeys(parser.labels))[:6]
        if len(columns)<2:
            return re.sub(r'<section class="aai-context aai-demo".*?</section>',lambda m:'<section class="aai-context"><h2>سجلات توضيحية</h2><p>لا توجد بيانات متصلة</p></section>',out,count=1,flags=re.S)
        rows=[['—']*len(columns)]
    head=''.join('<th scope="col">'+escape(c)+'</th>' for c in columns)
    body=''.join('<tr>'+''.join('<td>'+escape(v)+'</td>' for v in r)+'</tr>' for r in rows)
    metrics=''
    if layout=='analytics' and good:
        from collections import Counter
        counts=Counter(r[-1] for r in rows)
        bars=''.join('<div class="aai-bar"><span>'+escape(k)+'</span><meter min="0" max="'+str(len(rows))+'" value="'+str(v)+'"></meter><strong>'+str(v)+'</strong></div>' for k,v in counts.items())
        metrics='<div class="aai-metrics"><div><small>عدد السجلات التجريبية</small><strong>'+str(len(rows))+'</strong></div></div><h3>توزيع البيانات التجريبية</h3>'+bars
    block='<section class="aai-context aai-demo"><h2>سجلات توضيحية</h2><p>لا يتم حفظ البيانات</p>'+metrics+'<label>بحث في المعاينة <input type="search" data-aai-filter="1" data-testid="aai-demo-filter"></label><div class="aai-demo-scroll"><table class="aai-demo-table"><thead><tr>'+head+'</tr></thead><tbody>'+body+'</tbody></table></div></section>'
    out=re.sub(r'<section class="aai-context aai-demo".*?</section>',lambda m:block,out,count=1,flags=re.S)
    css='.aai-bar{display:grid;grid-template-columns:minmax(80px,1fr) 3fr 32px;gap:12px;align-items:center;margin:10px 0}.aai-bar meter{width:100%;height:18px}.aai-demo th{white-space:normal}.aai-demo td{font-variant-numeric:tabular-nums}.aai-demo-table tbody tr:hover td{background:#eaf2fc}.aai-rail nav a:hover{background:#284866}.aai-content{max-width:1440px}.aai-demo h2{font-size:20px}.aai-demo p{font-size:13px;color:#53677f}'
    return re.sub(r'</head\s*>',lambda m:'<style id="aai-v115">'+css+'</style>'+m.group(),out,count=1,flags=re.I)


# V1.0.16 structured workspace renderer: original controls remain available.
_compose_v115 = compose
WORDS.update({'مركز المراجعة':'Review center','إجمالي الطلبات':'Total requests','قيد الانتظار':'Pending','تمت الموافقة':'Approved','مرفوض':'Rejected','مراجعة':'Review','بيانات السجل المحدد':'Selected record','اختر سجلاً':'Select a record','إجراءات الطلب الأصلية':'Original request actions','توزيع الحالات':'Status distribution','لا توجد بيانات تحليلية مناسبة':'No suitable analytical data','الكل':'All','تصفية الحالة':'Filter status','سجلات تجريبية':'Sample records','عرض السجل':'View record'})
def compose(source,name,names,layout='form',prototype=None):
    layout=choose_layout(name,layout)
    out=_compose_v115(source,name,names,layout,prototype)
    if layout not in ('approval','details','list','analytics'):return out
    data=prototype if isinstance(prototype,dict) else {}
    cols=data.get('columns'); rows=data.get('rows')
    valid=lambda x:isinstance(x,str) and 0<len(x.strip())<=100
    if not (isinstance(cols,list) and 2<=len(cols)<=6 and all(valid(c) for c in cols) and isinstance(rows,list) and 1<=len(rows)<=6 and all(isinstance(r,list) and len(r)==len(cols) and all(valid(v) for v in r) for r in rows)):return out
    # Never treat action labels or date filter fields as analytical dimensions.
    status=next((i for i,c in enumerate(cols) if c.strip().lower() in ('status','trip status','request status','الحالة','حالة الرحلة')),None)
    from collections import Counter
    counts=Counter(r[status] for r in rows) if status is not None else Counter()
    def metric(label,n):return '<div class="aai16-metric"><small>'+escape(label)+'</small><strong>'+str(n)+'</strong></div>'
    metrics=metric('إجمالي الطلبات' if layout=='approval' else 'سجلات تجريبية',len(rows))+''.join(metric(k,v) for k,v in counts.items())
    head=''.join('<th scope="col">'+escape(c)+'</th>' for c in cols)
    body=''.join('<tr>'+''.join('<td>'+escape(v)+'</td>' for v in r)+'<td><button type="button" data-aai16-review="'+str(i)+'" data-testid="aai16-review-'+str(i)+'">مراجعة</button></td></tr>' for i,r in enumerate(rows))
    table='<div class="aai-demo-scroll"><table class="aai-demo-table"><thead><tr>'+head+'<th scope="col">مراجعة</th></tr></thead><tbody>'+body+'</tbody></table></div>'
    search='<label>بحث في المعاينة <input type="search" data-aai-filter="1" data-testid="aai-demo-filter"></label>'
    detail='<div class="aai16-detail"><h3>بيانات السجل المحدد</h3>'+''.join('<div class="aai16-record" data-aai16-record="'+str(i)+'"'+(' hidden' if i else '')+'><dl>'+''.join('<div><dt>'+escape(c)+'</dt><dd>'+escape(v)+'</dd></div>' for c,v in zip(cols,r))+'</dl></div>' for i,r in enumerate(rows))+'</div>'
    if layout=='analytics':
        bars=''.join('<div class="aai-bar"><span>'+escape(k)+'</span><meter min="0" max="'+str(len(rows))+'" value="'+str(v)+'"></meter><strong>'+str(v)+'</strong></div>' for k,v in counts.items())
        content=('<div class="aai16-metrics">'+metrics+'</div><h3>توزيع الحالات</h3>'+bars) if counts else '<p>لا توجد بيانات تحليلية مناسبة</p>'
        content+=search+table+detail
    elif layout=='details':content=detail+search+table
    elif layout=='approval':content='<div class="aai16-metrics">'+metrics+'</div>'+search+'<div class="aai16-split">'+table+detail+'</div>'
    else:content=search+table+detail
    block='<section class="aai-context aai-demo aai16-workspace"><h2>'+('مركز المراجعة' if layout=='approval' else 'سجلات توضيحية')+'</h2><p>لا يتم حفظ البيانات</p>'+content+'</section>'
    out=re.sub(r'<section class="aai-context aai-demo".*?</section>',lambda m:'',out,count=1,flags=re.S)
    # Put the business workspace before original form, preserving every source selector.
    out=re.sub(r'(<h1\b[^>]*>.*?</h1>)',lambda m:m.group()+block,count=1,flags=re.S|re.I,string=out)
    css=""".aai16-metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:12px;margin:16px 0}.aai16-metric{border:1px solid #dbe3ed;border-inline-start:4px solid #2463b5;border-radius:10px;padding:16px;background:#f8fafc}.aai16-metric strong{display:block;font-size:28px}.aai16-split{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:16px;align-items:start}.aai16-detail{background:#f4f7fb;border:1px solid #dbe3ed;border-radius:10px;padding:16px}.aai16-detail dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:12px}.aai16-detail dt{font-size:12px;color:#53677f}.aai16-detail dd{margin:4px 0;font-weight:600}.aai16-record[hidden]{display:none}.aai16-workspace button{padding:6px 10px!important;font-size:12px}.aai16-workspace table{margin:12px 0!important}@media(max-width:1000px){.aai16-split{grid-template-columns:1fr}}"""
    return re.sub(r'</head\s*>',lambda m:'<style id="aai-v116">'+css+'</style>'+m.group(),out,count=1,flags=re.I)


# V1.0.17: shared premium design tokens and accessible preview filtering.
_compose_v116 = compose
WORDS.update({'تصفية حسب الحالة':'Filter by status','كل الحالات':'All statuses','لا توجد نتائج':'No matching records','بيانات للعرض فقط':'Illustrative preview data','إجراءات النموذج':'Original form actions'})
def compose(source,name,names,layout='form',prototype=None):
    out=_compose_v116(source,name,names,layout,prototype)
    data=prototype if isinstance(prototype,dict) else {}
    cols=data.get('columns',[]); rows=data.get('rows',[])
    if 'aai16-workspace' in out and isinstance(cols,list) and isinstance(rows,list):
        idx=next((i for i,c in enumerate(cols) if isinstance(c,str) and c.lower().strip() in ('status','trip status','request status','الحالة','حالة الرحلة')),None)
        if idx is not None and rows and all(isinstance(r,list) and len(r)>idx and isinstance(r[idx],str) for r in rows):
            states=list(dict.fromkeys(r[idx] for r in rows))
            options=''.join('<option value="'+str(i)+'">'+escape(s)+'</option>' for i,s in enumerate(states))
            control='<label class="aai17-status">تصفية حسب الحالة <select data-testid="aai17-status" data-aai17-status="'+str(idx)+'"><option value="">كل الحالات</option>'+options+'</select></label>'
            anchor = '<div class="aai16-split">' if '<div class="aai16-split">' in out else '<div class="aai-demo-scroll">'
            out=out.replace(anchor,control+anchor,1)
            n=[0]
            def mark(m):
                i=n[0];n[0]+=1
                return '<tr data-aai17-state="'+str(states.index(rows[i][idx]))+'">' if i<len(rows) else m.group()
            out=re.sub(r'<tr>(?=<td>)',mark,out)
    css="""
    :root{--aai-ink:#14263d;--aai-muted:#536780;--aai-line:#dce5ef;--aai-accent:#176b78}
    body{font-family:system-ui,'Segoe UI',Tahoma,sans-serif!important;background:#edf2f7!important;color:var(--aai-ink)!important}
    .aai-shell{grid-template-columns:230px minmax(0,1fr)!important;min-height:100vh}.aai-rail{background:#10263d!important;padding:22px 14px!important}.aai-brand{font-size:21px!important;letter-spacing:-.4px}.aai-rail nav a{border-radius:8px!important;padding:11px 13px!important;line-height:1.35;display:flex!important;gap:10px;align-items:center}.aai-rail nav a:before{content:'';width:8px;height:8px;border:1px solid #91a9c2;border-radius:3px;flex:none}.aai-rail nav a:hover{background:#23445d!important}.aai-top{padding:16px 24px!important}.aai-content{padding:24px!important}.aai-panel{background:transparent!important;border:0!important;padding:0!important;overflow:visible!important}.aai-panel h1{font-size:30px!important;letter-spacing:-.7px;margin:0 0 22px!important}.aai-context,.aai-panel form{border:1px solid var(--aai-line)!important;border-radius:14px!important;background:white!important;padding:22px!important;box-shadow:0 3px 12px #14263d09!important}.aai16-metrics{gap:12px!important}.aai16-metric{background:white!important;border:1px solid var(--aai-line)!important;border-block-start:3px solid var(--aai-accent)!important;padding:16px!important;box-shadow:0 2px 6px #14263d08}.aai16-metric strong{font-size:30px!important;color:var(--aai-ink)!important}.aai16-detail{background:#f6f9fc!important}.aai-demo-table th{background:#edf3f8!important;color:#334b65!important;text-align:start!important}.aai-demo-table td{border-bottom:1px solid var(--aai-line)!important;padding:12px!important}.aai-demo-table tr[hidden]{display:none!important}.aai17-status{display:block;margin:10px 0;max-width:260px}.aai-panel button{background:#176b78!important;border-radius:8px!important}.aai-panel :focus-visible,.aai-rail a:focus-visible{outline:3px solid #d18b25!important;outline-offset:2px}.aai-language{border-bottom:1px solid var(--aai-line)}
    @media(max-width:800px){.aai-shell{grid-template-columns:1fr!important}.aai-content{padding:14px!important}.aai-rail nav{display:flex!important;flex-wrap:wrap}.aai-context,.aai-panel form{padding:14px!important}}
    """
    return re.sub(r'</head\s*>',lambda m:'<style id="aai-v117">'+css+'</style>'+m.group(),out,count=1,flags=re.I)

# V1.0.18: stable review layout and compact controls.
_compose_v117 = compose
def compose(source,name,names,layout='form',prototype=None):
    out = _compose_v117(source,name,names,layout,prototype)
    css = """.aai16-split{grid-template-columns:minmax(0,1.7fr) minmax(0,1fr);align-items:start;gap:16px}.aai16-split>.aai-demo-scroll{min-width:0;overflow:auto}.aai16-split>.aai16-detail{min-width:0;margin:0}.aai16-split table{width:100%;margin:0!important}.aai17-status{margin-block:12px!important}.aai16-metric:nth-child(2){border-block-start-color:#b7791f!important}.aai16-metric:nth-child(3){border-block-start-color:#16805b!important}.aai16-metric:nth-child(4){border-block-start-color:#b44b50!important}.aai-rail nav a:before{border-radius:50%;width:6px;height:6px}.aai-rail nav a[aria-current]:before{background:#fff}.aai16-detail dd{overflow-wrap:anywhere}@media(max-width:1000px){.aai16-split{grid-template-columns:minmax(0,1fr)}}"""
    return re.sub(r'</head\s*>',lambda m:'<style id="aai-v118">'+css+'</style>'+m.group(),out,count=1,flags=re.I)

# V1.0.19: normalize plans before the renderer, independent of model success.
_compose_v118 = compose
def compose(source,name,names,layout='form',prototype=None):
    from .design_plan import plan
    layout=choose_layout(name,layout)
    if layout in ('approval','details','list','analytics'):
        prototype, origin=plan(source,layout,prototype)
        # Do not manufacture statistics from missing data.
        if layout=='analytics' and origin=='local empty-data fallback':
            prototype={'columns':['Record ID','Details'],'rows':[['—','—']]}
    out=_compose_v118(source,name,names,layout,prototype)
    if layout=='approval' and ('class="aai16-split"' not in out or 'data-aai16-review=' not in out):
        raise ValueError('Approval workspace regression: required components missing')
    return out

# Engine 2.0 shared presentation layer.
_compose_v119=compose
def compose(source,name,names,layout='form',prototype=None):
    from .design_engine import decorate
    return decorate(_compose_v119(source,name,names,layout,prototype),choose_layout)
