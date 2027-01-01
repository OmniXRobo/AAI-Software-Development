#!/usr/bin/env python3
"""Makes AAI's own manuals and training videos for the Help and Learning Centre: docs/library/{en,ar}/ and catalog.json.

The pictures are taken from the running program with example data, the texts are in docs/library/source, the voices are the offline
voices of AAI. Run it after the screens or the texts changed, and commit the result:

    python tools/build_library.py --voices <folder with the Piper voices> [--browser <path>] [--pypdf <folder>] [--only en]

It needs the packages of requirements-dev.txt and pypdf (only here, to find the page of each chapter for F1)."""
from __future__ import annotations

import argparse
import base64
import html
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "library"
BY = "[data-testid='{}']".format
THEME = {"primary_color": "#0f3247"}

ORDER = {"en": "Create an online shop for electronics and home appliances. Customers sign in, choose a category, fill the cart and pay. Delivery costs AED 25.50 and is free above 500 AED. Use a premium black and gold design. Our number is +971 4 123 4567. Test it and deploy it.",
         "ar": "أنشئ متجراً إلكترونياً لبيع الأجهزة الإلكترونية والمنزلية. يسجل العملاء الدخول ويختارون الفئة ويملؤون السلة ويدفعون. سعر التوصيل 25.50 درهم ومجاني فوق 500 درهم. استخدم تصميماً فاخراً باللونين الأسود والذهبي. رقمنا 4567 123 4 971+. اختبره وانشره."}
CHANGE = {"en": "Use a blue and white theme instead.", "ar": "استخدم اللونين الأزرق والأبيض بدلاً من ذلك."}
TEST = {"en": "Run the functional tests", "ar": "نفذ الاختبارات الوظيفية"}
SECURE = {"en": "Do not deploy yet. First run all security tests.", "ar": "لا تنشر الآن. نفذ اختبارات الأمان أولاً."}

VIDEOS: list[tuple[str, str, dict[str, tuple[str, str]], list[tuple[str, dict[str, tuple[str, str]]]]]] = [
    ("build-a-project", "commander", {"en": ("Build a project by voice or text", "Speak or type a request, check the text, read the project instructions and start the agents."),
                                      "ar": ("أنشئ مشروعاً بالصوت أو الكتابة", "تحدث أو اكتب طلبك، وراجع النص، واقرأ تعليمات المشروع، وابدأ عمل الوكلاء.")}, [
        ("empty", {"en": ("Open AAI Commander", "Click the falcon at the top of any page. This is AAI Commander. Here you say what you want to build, and the agents of AAI do the work."),
                   "ar": ("افتح AAI Commander", "اضغط على الصقر في أعلى أي صفحة. هنا تقول ما تريد بناءه، وينجز الوكلاء العمل.")}),
        ("recording", {"en": ("Speak", "Press the microphone and speak. The red ring shows that AAI is listening. You can speak as long as you need, in English or in Arabic. Press stop when you are finished."),
                       "ar": ("تحدث", "اضغط على الميكروفون وتحدث. تدل الحلقة الحمراء على أن البرنامج يستمع. تحدث بالطول الذي تحتاجه بالعربية أو الإنجليزية، ثم اضغط على إيقاف.")}),
        ("typed", {"en": ("Check the text", "Your words appear in the field. Nothing is sent yet. Read the text, correct a word if needed, and press Send. You can also type the whole request."),
                   "ar": ("راجع النص", "تظهر كلماتك في الحقل ولا يرسل شيء بعد. اقرأ النص وصحح ما يلزم ثم اضغط على إرسال. يمكنك أيضاً كتابة الطلب كاملاً.")}),
        ("answered", {"en": ("The answer", "Commander confirms in a few sentences. Prices, telephone numbers and names stay exactly as you said them."),
                      "ar": ("الجواب", "يؤكد البرنامج ما فهمه بجمل قليلة. تبقى الأسعار وأرقام الهواتف والأسماء كما قلتها تماماً.")}),
        ("brief", {"en": ("Project instructions", "The complete instructions are beside the conversation, in twenty two sections. Press Edit to change them before the work starts. Every change is kept as a version."),
                   "ar": ("تعليمات المشروع", "التعليمات الكاملة بجانب المحادثة في اثنين وعشرين قسماً. اضغط على تعديل لتغييرها قبل بدء العمل. يحفظ كل تغيير كإصدار.")}),
        ("started", {"en": ("Start the project", "Press Start Project. Commander creates the project, and the first agent begins to write the requirements. You can close the page. The work goes on."),
                     "ar": ("ابدأ المشروع", "اضغط على بدء المشروع. ينشأ المشروع ويبدأ أول وكيل بكتابة المتطلبات. يمكنك إغلاق الصفحة ويستمر العمل.")}),
    ]),
    ("follow-and-change", "pipeline", {"en": ("Follow, change and approve the work", "See what every agent does, change a requirement while they work, hold a deployment and approve results."),
                                       "ar": ("تابع العمل وغيّره ووافق عليه", "شاهد ما يفعله كل وكيل، وغيّر متطلباً أثناء العمل، وأوقف النشر، ووافق على النتائج.")}, [
        ("started", {"en": ("The agents at work", "The right side shows the phase, the progress and the tasks. Open an agent to see its task, its last activity, its result and its problem."),
                     "ar": ("الوكلاء أثناء العمل", "يعرض الجانب الآخر المرحلة والتقدم والمهام. افتح أي وكيل لترى مهمته وآخر نشاط له ونتيجته ومشكلته.")}),
        ("phases", {"en": ("The timeline", "The timeline has ten phases, from the analysis of the requirements to the documentation. Open a phase to see each step."),
                    "ar": ("المراحل", "توجد عشر مراحل من تحليل المتطلبات حتى التوثيق. افتح أي مرحلة لترى كل خطوة فيها.")}),
        ("changed", {"en": ("Change something", "Say what should be different, also while agents work. Commander records the change, and only the work that it touches is done again."),
                     "ar": ("غيّر شيئاً", "قل ما يجب أن يتغير حتى أثناء عمل الوكلاء. يسجل البرنامج التغيير، ولا يعاد إلا العمل المتأثر به.")}),
        ("tested", {"en": ("Tests with proof", "Ask for a test. A test counts as passed only when it really ran. Defects go back to a developer and are tested again."),
                    "ar": ("اختبارات مع دليل", "اطلب اختباراً. لا يحسب الاختبار ناجحاً إلا إذا نفذ فعلاً. تعود العيوب إلى المطور ثم تختبر من جديد.")}),
        ("held", {"en": ("Hold a deployment", "Say: do not deploy yet, first run all security tests. Nothing goes to a server until you allow it again. Production always needs the approval of another person."),
                  "ar": ("أوقف النشر", "قل: لا تنشر الآن، نفذ اختبارات الأمان أولاً. لا ينشر شيء حتى تسمح به من جديد. ويحتاج الإنتاج دائماً إلى موافقة شخص آخر.")}),
        ("approvals", {"en": ("Approvals", "What waits for you is on the page Approvals. Open it, read the result, and approve it or send it back with a reason."),
                       "ar": ("الموافقات", "ما ينتظرك موجود في صفحة الموافقات. افتحه واقرأ النتيجة ثم وافق أو أعده مع السبب.")}),
    ]),
    ("help-and-services", "library", {"en": ("Help, voices and services", "The keys F1 and F2, the learning centre, and the services that an administrator sets."),
                                      "ar": ("المساعدة والأصوات والخدمات", "المفتاحان F1 وF2، ومركز التعلم، والخدمات التي يضبطها المسؤول.")}, [
        ("library", {"en": ("Help and Learning Centre", "All manuals, videos and documents are here, in English and Arabic. Press F one on any page to open the manual at the right place. Press F two for the videos."),
                     "ar": ("مركز المساعدة والتعلم", "هنا كل الأدلة والفيديوهات والوثائق بالعربية والإنجليزية. يفتح المفتاح الأول الدليل في المكان المناسب، ويفتح المفتاح الثاني الفيديوهات.")}),
        ("services", {"en": ("Services", "An administrator sees here whether the language model and the speech services are connected, and can test each one. Engines on this computer come first."),
                      "ar": ("الخدمات", "يرى المسؤول هنا ما إذا كان نموذج اللغة وخدمات الكلام متصلة، ويمكنه اختبار كل منها. تأتي المحركات الموجودة على هذا الحاسوب أولاً.")}),
        ("answered", {"en": ("Answers aloud", "Switch on Read answers aloud to hear Commander. Stop speaking ends it at once. Without a voice, everything works by typing."),
                      "ar": ("ردود بالصوت", "فعّل قراءة الردود بصوت لتسمع الجواب. يوقف زر إيقاف الكلام الصوت فوراً. وبدون صوت يعمل كل شيء بالكتابة.")}),
    ]),
]

DOCUMENTS = [  # the other documents of AAI, in English
    ("TROUBLESHOOTING.md", "Troubleshooting", "What to do when something does not work.", "health"),
    ("ADMIN_MANUAL.md", "Administrator manual", "Users, models, connections, backup and updates.", "settings"),
    ("INSTALLATION_GUIDE.md", "Installation guide", "Installing AAI, the models and the voices.", "technology"),
    ("AAI_COMMANDER.md", "AAI Commander: how it works", "Architecture, routing, approvals, data and interfaces of AAI Commander.", "commander"),
    ("AGENT_SPECIFICATIONS.md", "Agents and their instructions", "Every agent: its task, its tools and its limits.", "agents"),
    ("DELIVERY_FLOW.md", "The delivery in detail", "Each step from the request to production.", "pipeline"),
    ("DEVELOPMENT_WORKSPACE.md", "Development workspace", "Editor, assistant, run and debug.", "workspace"),
    ("SECURITY_GUIDE.md", "Security guide", "Roles, secrets, network and audit.", "security"),
    ("VOICE_CONFIGURATION_GUIDE.md", "Voice configuration", "Speech recognition, voices and microphones.", "voice"),
    ("UPGRADE_AND_RECOVERY.md", "Upgrade and recovery", "Installing an update and going back.", "versions"),
]


def pictures(lang: str, work: Path, browser_path: str | None) -> Path:
    """The pages of the running program, with example data: small for videos, normal for the manual."""
    sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tools")]
    import ui_check

    from aai.commander import planner
    from commander_app import PASSED, PW, Live
    from conftest import act
    from playwright.sync_api import expect, sync_playwright
    from test_voice_orchestrator import speechlike
    out = work / lang
    out.mkdir(parents=True)
    wav = work / "mic.wav"
    wav.write_bytes(speechlike(4))
    x = Live(work / f"home-{lang}", said=[ORDER[lang]], lang=lang, pause=1.2)
    x.voices.seconds = 0.3
    x.agents.say["Regression Testing Agent"] = PASSED[:]
    x.agents.say["Business Requirements Agent"] = [act("write_file", path=f"docs/notes/topic-{i}.md", content=f"# Topic {i}\n") for i in range(400)]
    plan, rules = planner.plan, {}

    def scripted(gateway, text, *, situation, names, **kw):  # the answer of a language model that understands the example
        rules.update(planner.by_rules(text, situation, names))
        return plan(gateway, text, situation=situation, names=names, **kw)
    planner.plan, planner.ask_model = scripted, lambda *a, **k: dict(rules)
    with sync_playwright() as p:
        b = p.chromium.launch(**({"executable_path": browser_path} if browser_path else {}), args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", f"--use-file-for-fake-audio-capture={wav}"])
        ctx = b.new_context(viewport={"width": 1280, "height": 640}, device_scale_factor=1.5, locale="ar" if lang == "ar" else "en")
        ctx.add_init_script(f"localStorage.setItem('aai.lang','{lang}');localStorage.setItem('aai.commander.aloud','')")
        pg = ctx.new_page()

        def shot(name: str, wait: float = 0.4) -> None:
            time.sleep(wait)
            pg.screenshot(path=str(out / f"{name}.jpg"), type="jpeg", quality=82)

        def send(text: str) -> None:
            pg.fill(BY("cm-text"), text)
            pg.click(BY("cm-send"))
        pg.goto(x.base)
        pg.fill(BY("login-username"), "boss")
        pg.fill(BY("login-password"), PW)
        pg.click(BY("login-submit"))
        pg.click(BY("commander-button"))
        pg.click("#sidebar-toggle")
        pg.wait_for_selector(BY("cm-welcome"))
        shot("empty")
        pg.click(BY("voice-button"))
        pg.wait_for_selector(f"{BY('cm-state')}[data-state=listening]")
        shot("recording", 1.5)
        pg.click(BY("vd-stop"))
        expect(pg.locator(BY("cm-text"))).to_have_value(re.compile(".{50}"), timeout=20_000)
        shot("typed")
        pg.click(BY("cm-send"))
        pg.wait_for_selector(BY("cm-confirm"))
        shot("answered", 1)
        pg.click(BY("cm-tab-brief"))
        pg.wait_for_selector(BY("cm-brief"))
        shot("brief")
        pg.click(BY("cm-confirm"))
        pg.click(BY("cm-tab-agents"))
        pg.wait_for_selector(BY("cm-agent-business_requirements"))
        pg.click(f"{BY('cm-agent-business_requirements')} > summary")
        shot("started", 5)
        pg.click(BY("cm-tab-phases"))
        pg.wait_for_selector(BY("cm-phases"))
        shot("phases")
        send(CHANGE[lang])
        pg.click(BY("cm-confirm"))
        pg.click(BY("cm-tab-brief"))
        expect(pg.locator(BY("cm-section-branding"))).to_contain_text(CHANGE[lang][:22], timeout=20_000)
        pg.click(f"{BY('cm-brief-history')} > summary")
        pg.locator(BY("cm-brief-history")).scroll_into_view_if_needed()
        shot("changed", 2)
        pid = x.project("Gold Shop" if lang == "en" else "متجر الذهب")
        pg.click(BY("cm-new"))
        pg.reload()
        pg.click("#sidebar-toggle")
        pg.click(BY("cm-new"))
        pg.select_option(BY("cm-project"), str(pid))
        send(TEST[lang])
        pg.click(BY("cm-tab-agents"))
        pg.wait_for_selector(f"{BY('cm-tests')} .pill.ok", timeout=60_000)
        pg.click(f"{BY('cm-agent-regression_testing')} > summary")
        shot("tested", 1)
        x.agents.say["Security Testing Agent"] = [act("security_scan"), act("finish", summary="No open finding.\nRESULT: PASSED")]
        send(SECURE[lang])
        pg.wait_for_selector(BY("cm-hold"), timeout=30_000)
        shot("held", 2)
        for name, page, ready in (("services", "commander-services", "commander-services"), ("library", "library", "library-page")):
            pg.evaluate("k => { location.hash = '#/' + k; }", page)
            pg.wait_for_selector(BY(ready))
            shot(name, 1)
        ctx.close()
        x.stop()
        f, server, base, _ = ui_check.start(work / f"seed-{lang}")  # pages with more data
        ctx = b.new_context(viewport={"width": 1280, "height": 640}, device_scale_factor=1.5)
        ctx.add_init_script(f"localStorage.setItem('aai.lang','{lang}')")
        pg = ctx.new_page()
        pg.goto(base)
        pg.fill(BY("login-username"), "admin")
        pg.fill(BY("login-password"), ui_check.PW)
        pg.click(BY("login-submit"))
        pg.wait_for_selector(BY("dashboard-stats"))
        for name in ("approvals", "pipeline", "blueprint"):
            pg.evaluate("k => { location.hash = '#/' + k; }", name)
            pg.wait_for_selector("#page .card")
            shot(name, 1.5)
        b.close()
        server.should_exit = True
        server.thread.join(20)
        f.db.close()
    for new, old in (("commander", "started"), ("commander-brief", "changed"), ("commander-phases", "phases")):
        shutil.copy(out / f"{old}.jpg", out / f"{new}.jpg")
    return out


def chapters(md: str) -> tuple[str, dict[str, str]]:
    """{#first second}: the chapter has the name ``first`` and is the help of every page that is named."""
    pages: dict[str, str] = {}

    def one(m: re.Match[str]) -> str:
        keys = m.group(1).split()
        pages.update({k: keys[0] for k in keys})
        return "{#" + keys[0] + "}"
    return re.sub(r"\{#([a-z0-9 -]+)\}", one, md), pages


def manual(lang: str, shots: Path, browser_path: str | None) -> tuple[bytes, dict[str, int]]:
    from playwright.sync_api import sync_playwright
    from pypdf import PdfReader

    from aai.pipeline.manual import markdown_to_html, page
    md, keys = chapters((OUT / "source" / f"user-manual.{lang}.md").read_text(encoding="utf-8"))
    md = re.sub(r"\]\(([a-z-]+)\.png\)", r"](screenshots/\1.jpg)", md)

    def image(name: str, alt: str) -> str:
        data = base64.b64encode((shots / name).read_bytes()).decode()
        return f'<figure><img src="data:image/jpeg;base64,{data}" alt="{html.escape(alt, quote=True)}"><figcaption>{html.escape(alt)}</figcaption></figure>'
    body, toc = markdown_to_html(md, image=image)
    title = md.splitlines()[0].lstrip("# ")
    body = re.sub(r"<h1[^>]*>.*?</h1>", "", body, count=1)
    text = page(title, body, [t for t in toc if t[0] == 2], lang=lang, for_pdf=True)
    falcon = base64.b64encode((ROOT / "aai/web/static/falcon.svg").read_bytes()).decode()
    text = text.replace("<header><h1>", f'<header><img alt="" src="data:image/svg+xml;base64,{falcon}"><h1>', 1).replace(
        "</style>", ":root{--accent:#0f3247!important}header{border-bottom:3px solid #e0a526}header img{width:64px;height:64px;border:0;box-shadow:none}main h2{break-after:avoid}figure,.row,li{break-inside:avoid}figure img{width:100%}"
        "main h2{break-before:page}main h2:first-of-type{break-before:auto}</style>", 1)
    with sync_playwright() as p:
        b = p.chromium.launch(**({"executable_path": browser_path} if browser_path else {}))
        pg = b.new_page()
        pg.set_content(text, wait_until="load")
        pdf = pg.pdf(format="A4", print_background=True, outline=True, tagged=True, margin={"top": "14mm", "bottom": "14mm", "left": "12mm", "right": "12mm"})
        b.close()
    reader = PdfReader(io.BytesIO(pdf))
    found: list[int] = []  # the page of every heading, in order: the title first, then the table of contents

    def walk(items: list[Any]) -> None:
        for i in items:
            if isinstance(i, list):
                walk(i)
            else:
                found.append((reader.get_destination_page_number(i) or 0) + 1)
    walk(reader.outline)
    if len(found) != len(toc) + 1:
        raise SystemExit(f"{lang}: {len(found)} headings in the PDF, {len(toc) + 1} in the text")
    where = {hid: n for (lvl, hid, _), n in zip(toc, found[1:], strict=True) if lvl == 2}
    return pdf, {k: where[v] for k, v in keys.items() if v in where}


def video(lang: str, name: str, title: str, parts: list[tuple[str, dict[str, tuple[str, str]]]], shots: Path, voices: Path, browser_path: str | None) -> dict[str, Any]:
    """Every slide is the real screen with its heading below; AAI's own video maker speaks it, cuts it and writes the subtitles."""
    from aai.pipeline.manual_video import make_video
    from aai.reports.pdf import html_to_pngs
    from aai.voice.speech import SpeechService
    speech = SpeechService({"models_dir": str(voices), "voices": {}}, voices)

    def slides(_pages: list[str]) -> list[bytes]:
        pages = []
        for i, (pic, words) in enumerate(parts, 1):
            data = base64.b64encode((shots / f"{pic}.jpg").read_bytes()).decode()
            pages.append(f'<!doctype html><html lang="{lang}" dir="{"rtl" if lang == "ar" else "ltr"}"><meta charset="utf-8"><style>body{{margin:0;width:1280px;height:720px;font-family:"Segoe UI",Tahoma,"Noto Sans Arabic","Noto Sans",Arial,sans-serif}}'
                         'img{display:block;width:1280px;height:640px}footer{box-sizing:border-box;height:80px;background:#0f3247;color:#fff;border-top:4px solid #e0a526;display:flex;align-items:center;justify-content:space-between;padding:0 36px;font-size:32px;font-weight:600}small{font-size:18px;font-weight:400;color:#cfe0ea}</style>'
                         f'<img src="data:image/jpeg;base64,{data}"><footer><span>{html.escape(words[lang][0])}</span><small>{html.escape(title)} · {i} / {len(parts)}</small></footer></html>')
        return html_to_pngs(pages, executable_path=browser_path)
    with tempfile.TemporaryDirectory() as tmp:
        sections = [{"id": pic, "title": "", "text": words[lang][1]} for pic, words in parts]
        made = make_video(lang=lang, title=title, sections=sections, images=Path(tmp), out_dir=Path(tmp), synthesize=speech.synthesize, render=slides, theme=THEME)
        folder = OUT / lang
        folder.mkdir(parents=True, exist_ok=True)
        ext = Path(made["file"]).suffix
        small = ["ffmpeg", "-v", "error", "-y", "-i", str(Path(tmp) / made["file"]), "-c:v", "libx264", "-preset", "slow", "-crf", "27", "-g", "750", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(folder / f"{name}{ext}")]
        if not shutil.which("ffmpeg") or subprocess.run(small).returncode:  # a tenth of the size; without ffmpeg the video stays as it is
            shutil.copy(Path(tmp) / made["file"], folder / f"{name}{ext}")
        shutil.copy(Path(tmp) / "manual.vtt", folder / f"{name}.vtt")
    return {"file": f"library/{lang}/{name}{ext}", "duration": round(made["seconds"])}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--voices", type=Path, required=True)
    ap.add_argument("--browser")
    ap.add_argument("--pypdf", type=Path)
    ap.add_argument("--only", choices=("en", "ar"))
    ap.add_argument("--keep", type=Path, help="keep the pictures here")
    args = ap.parse_args()
    sys.path.insert(0, str(ROOT))
    if args.pypdf:
        sys.path.append(str(args.pypdf))
    catalog = []
    old = json.loads((OUT / "catalog.json").read_text("utf-8")) if args.only else []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for lang in [args.only] if args.only else ["en", "ar"]:
            shots = pictures(lang, Path(tmp), args.browser)
            if args.keep:
                shutil.copytree(shots, args.keep / lang, dirs_exist_ok=True)
            pdf, pages = manual(lang, shots, args.browser)
            (OUT / lang).mkdir(parents=True, exist_ok=True)
            (OUT / lang / "user-manual.pdf").write_bytes(pdf)
            catalog.append({"file": f"library/{lang}/user-manual.pdf", "kind": "manual", "language": lang, "pages": pages,
                            "title": {"en": "AAI user manual", "ar": "دليل مستخدم AAI"}[lang],
                            "description": {"en": "Every page of AAI, with AAI Commander first. F1 opens it at the page that you are on.", "ar": "كل صفحات AAI بدءاً من AAI Commander. يفتحه المفتاح F1 عند الصفحة التي أنت فيها."}[lang]})
            for name, module, words, parts in VIDEOS:
                made = video(lang, name, words[lang][0], parts, shots, args.voices, args.browser)
                catalog.append({**made, "kind": "video", "language": lang, "module": module, "title": words[lang][0], "description": words[lang][1]})
                print(made)
    catalog += [{"file": file, "kind": "document", "language": "en", "module": module, "title": title, "description": text} for file, title, text, module in DOCUMENTS]
    if args.only:
        catalog += [i for i in old if i["kind"] != "document" and i["language"] != args.only]
    (OUT / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
