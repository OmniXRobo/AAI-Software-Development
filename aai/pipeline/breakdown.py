"""Does the story breakdown cover what the requirements ask for?

Found on the intranet PC (pipeline #2): for "a complete public transport management system" the agent saved two user
stories, and nothing said so before the approval. This check names the functional areas of the requirements that no
story mentions. It compares words, so it is a warning for the agent and the approver, never a verdict.
"""

from __future__ import annotations

import json
import re
from typing import Any

_ID = re.compile(r"\b(?:FR|REQ|UC|BR|F|R)[-_ ]?\d{1,4}(?:\.\d+)*\b", re.I)
_FUNCTIONAL = re.compile(r"function|module|feature|screen|use case|process|workflow|capabilit|report|وظيف|وحد|شاش|تقارير", re.I)
_OTHER = re.compile(r"non[- ]?functional|out of scope|exclu|assumption|constraint|glossary|architecture|deployment|"
                    r"performance|quality|risk|stakeholder|acceptance|introduction|purpose|overview|appendix|open question|"
                    r"technolog|غير وظيف|خارج النطاق", re.I)
_BROAD = re.compile(r"\b(complete|full|entire|whole|end[- ]to[- ]end|enterprise|erp)\b|management system|كامل|متكامل", re.I)
_STOP = {"management", "module", "modules", "screen", "screens", "system", "feature", "features", "functional",
         "requirement", "requirements", "function", "functions", "shall", "should", "must", "user", "users", "with",
         "from", "that", "this", "their", "have", "allow", "provide", "support", "manage", "data", "using", "each",
         "process", "processes", "workflow", "application", "information", "and", "the", "for", "all"}
MIN_FOR_BROAD = 6


def _stems(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[^\W\d_]{3,}", text.lower()) if w not in _STOP}


def areas(requirements: str) -> list[str]:
    """The named functional areas: sub-headings, bold bullets and numbered requirements of the functional sections."""
    found: list[str] = []
    functional, level = False, 0
    for line in requirements.splitlines():
        head = re.match(r"^(#{1,6})\s+(.*)$", line)
        if head:
            depth, name = len(head[1]), re.sub(r"^[\d.)\s]+", "", head[2]).strip(" :*#")
            if functional and depth > level:
                if not _OTHER.search(name):
                    found.append(name)
                continue
            functional = bool(_FUNCTIONAL.search(name)) and not _OTHER.search(name)
            level = depth
            continue
        if not functional:
            continue
        item = re.match(r"^\s{0,3}(?:[-*+]|\d+[.)])\s+(.*)$", line) or re.match(r"^\s*\|\s*(.*)$", line)
        if not item:
            continue
        bold = re.match(r"^\*\*(.+?)\*\*", item[1])
        numbered = _ID.match(item[1].lstrip("*| "))
        if bold and not _ID.fullmatch(bold[1].strip(" :")):
            found.append(_ID.sub("", bold[1]).strip(" :.-"))
        elif numbered:
            found.append(re.split(r"[.;|]", item[1].lstrip("*| ")[numbered.end():].strip(" :*|-"))[0][:120])
    out, seen = [], set()
    for a in found:
        key = frozenset(_stems(a))
        if key and key not in seen:
            seen.add(key)
            out.append(a.strip()[:120])
    return out


def check(request: str, requirements: str, stories: list[dict[str, Any]]) -> dict[str, Any] | None:
    """None when the breakdown looks complete; else {"missing": [...], "stories": n, "areas": n, "message": str}."""
    told = _stems(json.dumps(stories, ensure_ascii=False))
    named = areas(requirements)
    missing = []
    for a in named:
        words = _stems(a)
        if len(words & told) * 2 < len(words):  # fewer than half of its words appear in any story
            missing.append(a)
    few = len(stories) < MIN_FOR_BROAD and bool(_BROAD.search(request))
    if len(missing) < 2 and len(missing) * 4 < max(len(named), 1) and not few:
        return None
    n = f"{len(stories)} user {'story' if len(stories) == 1 else 'stories'}"
    msg = f"Only {n} for a request this broad." if few else f"{n} for {len(named)} areas in the requirements."
    if missing:
        msg += " No story mentions: " + "; ".join(missing[:12]) + (f" and {len(missing) - 12} more" if len(missing) > 12
                                                                  else "") + "."
    return {"missing": missing[:40], "stories": len(stories), "areas": len(named), "message": msg}
