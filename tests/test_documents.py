"""The documents say what the program is: generated ones are current, links lead somewhere, named files exist."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))


def test_the_agent_document_is_the_catalogue():
    from agent_document import document
    assert (ROOT / "docs/AGENT_SPECIFICATIONS.md").read_text(encoding="utf-8") == document()


def test_links_between_documents_lead_somewhere():
    broken = []
    for doc in [ROOT / "README.md", *(ROOT / "docs").rglob("*.md")]:
        for target in re.findall(r"\]\(([^)#\s]+\.md)(?:#[^)]*)?\)", doc.read_text(encoding="utf-8")):
            if "://" not in target and not (doc.parent / target).exists():
                broken.append(f"{doc.relative_to(ROOT)}: {target}")
    assert broken == []


def test_files_named_in_the_traceability_exist():
    text = (ROOT / "docs/IMPLEMENTATION_TRACEABILITY.md").read_text(encoding="utf-8")
    missing = {p for p in re.findall(r"`((?:aai|tests|tools|installer|docs)/[\w./-]+)`", text) if not (ROOT / p).exists()}
    missing |= {t for t in re.findall(r"`(test_\w+\.py)`", text) if not (ROOT / "tests" / t).exists()}
    assert missing == set()
