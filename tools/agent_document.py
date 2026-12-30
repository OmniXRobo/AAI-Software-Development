"""Writes docs/AGENT_SPECIFICATIONS.md from the agent catalogue, so that the document is always the program.

    python tools/agent_document.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aai.agents.catalog import PROFILES, AgentCatalog  # noqa: E402
from aai.agents.contracts import DELEGATION, role_text  # noqa: E402

# Section 5 of the enterprise specification: the agents it asks for, and the agents of AAI that do this work.
TEAM = [("Orchestrator", ["master_orchestrator"]),
        ("1. Business analyst", ["business_requirements", "business_rules_discovery", "product_planning"]),
        ("2. Requirements validator", ["business_rules_validation", "change_impact"]),
        ("3. Solution architect", ["enterprise_architecture", "technology_selection", "technology_compatibility"]),
        ("4. UI/UX designer", ["ui_ux_design"]), ("5. Database architect", ["database_development", "data_matrix", "data_migration"]),
        ("6. Backend developer", ["backend_development", "enterprise_integration"]), ("7. Frontend developer", ["frontend_development"]),
        ("8. Security engineer", ["security_testing", "enterprise_authorization"]),
        ("9. Functional QA", ["test_case_generation", "playwright_automation", "api_testing", "regression_testing", "demo_data", "enterprise_qa"]),
        ("10. Performance engineer", ["performance_load_testing"]), ("11. Deployment engineer", ["deployment", "ci_cd", "build_compilation"]),
        ("12. Documentation", ["documentation"]), ("Review and repair", ["code_review", "debugging_self_healing", "technical_recovery"]),
        ("Support", ["production_support", "production_chatbot"])]


def document() -> str:
    agents = {a["id"]: a for a in AgentCatalog().list()}
    out = ["# Agent specifications and instructions", "",
           "Written by `tools/agent_document.py` from `aai/agents/catalog.py` and `contracts.py`. Do not edit by hand; a test compares it with the program.", "",
           "Agents share one loop, one tool registry and one policy ([AGENT_ARCHITECTURE.md](AGENT_ARCHITECTURE.md)). An administrator can change instructions, tools, model",
           "and limits in `<AAI_HOME>/config/agents.json`. No agent can approve anything or release to production.", "",
           "## The team that builds an application", "", "| Role | Agents |", "|---|---|"]
    out += [f"| {role} | {', '.join(agents[a]['name'] for a in ids)} |" for role, ids in TEAM]
    out += ["", f"Only orchestrators give tasks to other agents: at most {DELEGATION['max_children']} for each task, {DELEGATION['max_depth']} levels, {DELEGATION['max_total']} in total.", "",
            "## Instructions of each profile", ""]
    for name, p in PROFILES.items():
        out += [f"**{name}** ({'reads only' if p['read_only'] else 'may change files in the project folder'}): {p['instructions'].split(' agent_id is one of:')[0]}", ""]
    out += ["## Every agent", ""]
    for a in agents.values():
        c = a["contract"]
        out += [f"### {a['name']}", "", f"`{a['id']}` · {c['group_name']} · profile {a['profile']}" + (f" · needs {', '.join(a['needs'])}" if a["needs"] else ""), "",
                role_text(a).strip(), "", f"* May: {'; '.join(c['permissions'])}.", f"* Done when: {c['succeeds_with']}",
                f"* Result approved by: {', '.join(c['approved_by']) or 'no separate approval'}.", ""]
    return "\n".join(out).rstrip() + "\n"


if __name__ == "__main__":
    (ROOT / "docs" / "AGENT_SPECIFICATIONS.md").write_text(document(), encoding="utf-8", newline="\n")
