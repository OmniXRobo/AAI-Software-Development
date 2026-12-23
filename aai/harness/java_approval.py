"""Real Approve and Reject actions for the approval screens of a scaffolded Spring Boot app (fix v29).

Found on the intranet PC: the Trip Approval screen created and listed records that all stayed DRAFT. Nothing in the
application could approve one, because the plan had no approve item, and Trip Recording ("Trip must be approved")
could only be satisfied by ticking a box on its own form.

Now, for every approved screen that is an approval screen (its id says approval or authorization, or its approved
mock-up has Approve and Reject buttons) and whose entity is built, AAI adds the two decisions, with no model involved:
- POST <api>/{id}/approve and POST <api>/{id}/reject (scaffold-style service, controller and tests, plan items
  <screen>-approve and <screen>-reject). Only a pending record (DRAFT, NEW, PENDING, SUBMITTED, IN_REVIEW) can be
  decided; any other answers 409.
- only the roles whose user stories speak of approving or rejecting may decide (access rules in SecurityConfig and
  docs/aai/access_matrix.json); admin always may. With no such story, only admin decides.
- an entity that needs an approved record (a Boolean field such as approved or tripApproved, and a key such as tripId
  that the approval entity has too) gets that field filled from the approvals when a record is created
  (ApprovalLink): a trip can be recorded once its approval is APPROVED, and the user cannot tick it themselves.
Files AAI wrote before are not overwritten when they exist; ApprovalLink is rewritten while it carries AAI's mark.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..pipeline import criteria
from .java_scaffold import MARK, base_package, controller, controller_test, service, service_test, shape

DECISIONS = ("approve", "reject")
PENDING = ("DRAFT", "NEW", "PENDING", "SUBMITTED", "IN_REVIEW")
APPROVAL_ID = re.compile(r"(^|-)(approval|approvals|authorization|authorisation|authorize|approve)(-|$)")
DECIDE_WORDS = re.compile(r"approv|reject|authori[sz]|موافق|اعتماد|رفض", re.I)
APPROVED_FIELD = re.compile(r"approv", re.I)
KEY_FIELD = re.compile(r"(Id|Number|No|Code|Ref|Reference)$")
LINK_MARK = f"// {MARK}: approval link"


def _buttons(page: str) -> bool:
    texts = " ".join(re.sub(r"<[^>]+>", " ", b) for b in re.findall(r"<button\b.*?</button>", page, re.I | re.S))
    return bool(re.search(r"approve|موافقة|اعتماد", texts, re.I) and re.search(r"reject|رفض", texts, re.I))


def approval_screens(ws: Path, ents: dict[str, dict[str, Any]]) -> list[tuple[str, str]]:
    """(screen id, entity) of the approval screens whose entity has scaffolded endpoints."""
    mock = ws / "docs/aai/mockups"
    out = []
    for m in sorted(mock.glob("*.html")) if mock.is_dir() else []:
        if m.stem.endswith("-ar") or not re.fullmatch(r"[a-z0-9-]+", m.stem):
            continue
        ent = shape(m.stem)["entity"]
        if ent not in ents or not {"create", "list"} & set(ents[ent]["ops"]):
            continue
        if APPROVAL_ID.search(m.stem) or _buttons(m.read_text(encoding="utf-8", errors="replace")):
            out.append((m.stem, ent))
    return out


def approver_roles(ws: Path) -> list[str]:
    """The roles of the stories that speak of approving or rejecting, and admin; admin alone when there are none."""
    from .java_app import _load, role_id, roles
    every = roles(ws)
    found = set()
    for s in _load(ws / "docs/aai/user_stories.json", []):
        if not isinstance(s, dict):
            continue
        text = " ".join(str(s.get(k) or "") for k in ("title", "i_want", "so_that", "description"))
        text += " " + " ".join(criteria.titles(s))
        r = role_id(s.get("as_a") or "")
        if r in every and DECIDE_WORDS.search(text):
            found.add(r)
    return sorted(found | {"admin"})


def _decision_service(text: str, var: str, verb: str) -> str:
    guard = (f"        if ({var}.getStatus() != null && !PENDING.contains({var}.getStatus())) {{\n"
             f"            throw new IllegalStateException(\"Only a pending record can be {verb}d; this one is \" + {var}.getStatus());\n"
             "        }\n")
    text = re.sub(rf"(    public \w+ {verb}\(Long id\) \{{\n        \w+ {var} = get\(id\);\n)", lambda m: m.group(1) + guard,
                  text, count=1)
    pending = ", ".join(f'"{p}"' for p in PENDING)
    return text.replace("    private final ", f"    private static final java.util.Set<String> PENDING = java.util.Set.of({pending});\n\n"
                                               "    private final ", 1)


def _decision_controller(text: str, root: str, verb: str) -> str:
    text = re.sub(r'@RequestMapping\("[^"]*"\)', f'@RequestMapping("{root}")', text, count=1)
    text = re.sub(rf"public ResponseEntity<\w+> {verb}\(", f"public ResponseEntity<?> {verb}(", text, count=1)
    return text.replace("        } catch (NoSuchElementException missing) {\n            return ResponseEntity.notFound().build();\n        }\n",
                        "        } catch (NoSuchElementException missing) {\n            return ResponseEntity.notFound().build();\n"
                        "        } catch (IllegalStateException decided) {\n"
                        "            return ResponseEntity.status(HttpStatus.CONFLICT).body(java.util.Map.of(\"problems\", String.valueOf(decided.getMessage())));\n"
                        "        }\n", 1)


def links(ws: Path, ents: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """By entity: the approval it needs ({field, key, approval entity}) when it has an approved flag and a key that
    an approval entity has too (same name and type)."""
    out: dict[str, dict[str, Any]] = {}
    approvals = [e for _, e in approval_screens(ws, ents)]
    for name, e in ents.items():
        if name in approvals:
            continue
        flag = next((f for f in e["fields"] if f["type"] == "Boolean" and APPROVED_FIELD.search(f["name"])), None)
        if not flag:
            continue
        for a in approvals:
            keys = {(f["name"], f["type"]) for f in ents[a]["fields"] if KEY_FIELD.search(f["name"])
                    and not APPROVED_FIELD.search(f["name"])}
            key = next((f for f in e["fields"] if (f["name"], f["type"]) in keys), None)
            if key:
                out[name] = {"field": flag["name"], "key": key["name"], "approval": a}
                break
    return out


def _cap(n: str) -> str:
    return n[:1].upper() + n[1:]


def _link_class(base: str, found: dict[str, dict[str, Any]]) -> str:
    imports = sorted({f"import {base}.model.{x};" for x in found} | {f"import {base}.model.{v['approval']};" for v in found.values()}
                     | {f"import {base}.repository.{v['approval']}Repository;" for v in found.values()})
    repos = sorted({v["approval"] for v in found.values()})
    fields = "".join(f"    private final {a}Repository {a[:1].lower() + a[1:]}s;\n" for a in repos)
    params = ", ".join(f"{a}Repository {a[:1].lower() + a[1:]}s" for a in repos)
    sets = "".join(f"        this.{a[:1].lower() + a[1:]}s = {a[:1].lower() + a[1:]}s;\n" for a in repos)
    methods = ""
    for x, v in sorted(found.items()):
        a, k = v["approval"], _cap(v["key"])
        methods += (f"\n    /** {v['field']} is true only when an approval of the same {v['key']} is APPROVED. */\n"
                    f"    public void apply({x} record) {{\n"
                    f"        record.set{_cap(v['field'])}(record.get{k}() != null && {a[:1].lower() + a[1:]}s.findAll().stream()\n"
                    f"                .anyMatch(a -> record.get{k}().equals(a.get{k}()) && \"APPROVED\".equals(a.getStatus())));\n"
                    "    }\n")
    return (f"package {base}.service;\n\n" + "\n".join(imports) + "\nimport org.springframework.stereotype.Component;\n\n"
            f"{LINK_MARK}. A record that needs an approved trip gets it from the approvals, not from the form.\n"
            f"@Component\npublic class ApprovalLink {{\n\n{fields}\n    public ApprovalLink({params}) {{\n{sets}    }}\n"
            + methods + "}\n")


def _patch_create(text: str, var: str) -> str:
    if "approvalLink" in text:
        return text
    m = re.search(r"(    private final \w+Repository repository;\n)", text)
    call = re.search(rf"(\n        )requireValid\({var}\);\n        {var}\.setId\(null\);", text)
    if not m or not call:
        return text
    text = text.replace(m.group(1), m.group(1) + "\n    @org.springframework.beans.factory.annotation.Autowired(required = false)\n"
                        "    private ApprovalLink approvalLink;\n", 1)
    return text.replace(call.group(0), f"{call.group(1)}if (approvalLink != null) {{\n            approvalLink.apply({var});\n"
                        f"        }}{call.group(1)}requireValid({var});\n        {var}.setId(null);", 1)


def ensure(ws: Path) -> list[str]:
    """Write the decisions and the approval link. Returns the files written."""
    from .java_ui import entity_ops
    ws = Path(ws)
    main = ws / "src/main/java"
    if not main.is_dir():
        return []
    ents = entity_ops(ws, link=False)
    base = base_package(ws)
    root, test = "src/main/java/" + base.replace(".", "/"), "src/test/java/" + base.replace(".", "/")
    written = []

    def put(rel: str, text: str, overwrite: bool = False) -> None:
        p = ws / rel
        if p.exists() and not overwrite:
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        written.append(rel)

    for screen, ent in approval_screens(ws, ents):
        e = ents[ent]
        var = ent[:1].lower() + ent[1:]
        for verb in DECISIONS:
            if verb in e["verbs"]:
                continue
            sh = {**shape(f"{screen}-{verb}", ent), "item": f"{screen}-{verb}"}
            if sh["kind"] != "transition":
                continue
            f = sh["feature"]
            put(f"{root}/service/{f}Service.java", _decision_service(service(base, sh, e["fields"]), var, verb))
            put(f"{root}/controller/{f}Controller.java", _decision_controller(controller(base, sh), e["root"], verb))
            put(f"{test}/service/{f}ServiceTest.java", service_test(base, sh, e["fields"]))
            put(f"{test}/controller/{f}ControllerTest.java", controller_test(base, sh))
    found = links(ws, ents)
    link_file = ws / root / "service/ApprovalLink.java"
    if found and (not link_file.exists() or LINK_MARK in link_file.read_text(encoding="utf-8", errors="replace")):
        text = _link_class(base, found)
        if not link_file.exists() or link_file.read_text(encoding="utf-8", errors="replace") != text:
            put(f"{root}/service/ApprovalLink.java", text, overwrite=True)
        for x in found:
            var = x[:1].lower() + x[1:]
            for item in ents[x]["items"]:
                sh = shape(item, x)
                if sh["kind"] != "create":
                    continue
                p = ws / root / "service" / f"{sh['feature']}Service.java"
                if p.is_file():
                    old = p.read_text(encoding="utf-8", errors="replace")
                    new = _patch_create(old, var)
                    if new != old:
                        p.write_text(new, encoding="utf-8")
                        written.append(p.relative_to(ws).as_posix())
    return written
