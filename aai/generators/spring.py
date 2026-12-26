"""The server part in Java with Spring Boot and JDBC."""

from __future__ import annotations

import json
from typing import Any

from ..engineering import rule_code, workflow_code
from .definition import flow_cases, merged_rules, rule_cases
from .laravel import camel, small

PACKAGE = "application.rules"
MAIN, TEST = "src/main/java/application", "src/test/java/application"
PUBLIC = "src/main/resources/static"  # where the built user interface goes
OWN = ("backend/src/main/java/application/custom/Hooks.java",)


def _book(entities: list[str], flows: dict[str, str]) -> str:
    asks = "".join(f'            case "{n}" -> BusinessRules.{small(n)}(data, trigger, roles, today);\n' for n in entities)
    made = "".join(f'            case "{n}" -> {camel(k)}Workflow.ENGINE;\n' for n, k in flows.items())
    return f"""// {rule_code.NOTE}
package {PACKAGE};

import java.util.List;
import java.util.Map;

/** Finds the rules and the workflow of an entity. */
public final class RuleBook {{
    private RuleBook() {{ }}

    public static BusinessRules.Result decide(String entity, Map<String, ?> data, String trigger, List<String> roles, String today) {{
        return switch (entity) {{
{asks}            default -> new BusinessRules.Run(data, trigger, roles, today).result();
        }};
    }}

    public static WorkflowEngine workflow(String entity) {{
        return switch (entity) {{
{made}            default -> null;
        }};
    }}
}}
"""


def files(bp: dict[str, Any], app: dict[str, Any], steps: list[dict[str, str]]) -> dict[str, str]:
    entities = [n for n, e in app["entities"].items() if e["rules"]]
    flows = bp.get("workflows", {})
    out = {f"{MAIN}/rules/BusinessRules.java": rule_code.java_rules({small(n): rule_code.blocks(merged_rules(bp, n), "java") for n in entities}, PACKAGE),
           f"{MAIN}/rules/WorkflowEngine.java": workflow_code.JAVA.replace("NOTE", workflow_code.NOTE).replace("PACKAGE", PACKAGE),
           f"{MAIN}/rules/RuleBook.java": _book(entities, {w["entity"]: k for k, w in flows.items()}),
           f"{TEST}/RulesTest.java": _tests(app)}
    out |= {f"{MAIN}/rules/{camel(k)}Workflow.java": workflow_code.java_flow(f"{camel(k)}Workflow", w, PACKAGE) for k, w in flows.items()}
    out["src/test/resources/rule-cases.json"] = cases(bp, entities)
    for i, step in enumerate(steps, 1):
        out[f"src/main/resources/database/{i:04d}.pgsql.sql"], out[f"src/main/resources/database/{i:04d}.sqlite.sql"] = step["postgresql"], step["sqlite"]
    out["src/main/resources/definition.json"] = json.dumps(app, ensure_ascii=False, indent=1) + "\n"
    out[".gitignore"] = "target/\nstorage/\n*.sqlite\n*.sqlite-*\nsrc/main/resources/static/\n"
    return out


def cases(bp: dict[str, Any], entities: list[str]) -> str:
    """The cases of all rules and workflows as data: thousands of lines are too much for one Java or C# method."""
    owner = {k: w["entity"] for k, w in bp.get("workflows", {}).items()}
    return json.dumps({
        "rules": [[n, c["name"], c["given"], c["trigger"], c["roles"], c["today"], c["expected"]] for n in entities for c in rule_cases(bp, n)],
        "workflows": [[owner[k], c["name"], c["steps"], c["expected"]] for k, found in flow_cases(bp).items() for c in found]}, ensure_ascii=False, indent=0) + "\n"


def _tests(app: dict[str, Any]) -> str:
    return f"""// {rule_code.NOTE}
package application;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import application.rules.RuleBook;
import application.rules.WorkflowEngine;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

/** The limits of every rule, and every role in every state of the workflows: what is permitted and what is not. */
class RulesTest {{
    private static final ObjectMapper JSON = new ObjectMapper();
    private final JsonNode cases = JSON.readTree(RulesTest.class.getResourceAsStream("/rule-cases.json"));

    RulesTest() throws IOException {{ }}

    private static Map<String, Object> data(JsonNode n) {{
        Map<String, Object> out = new HashMap<>();
        n.properties().forEach(p -> out.put(p.getKey(), p.getValue().isNull() ? null : p.getValue().asString()));
        return out;
    }}

    private static List<String> roles(JsonNode n) {{
        return JSON.convertValue(n, JSON.getTypeFactory().constructCollectionType(List.class, String.class));
    }}

    @Test
    void rules() {{
        for (JsonNode c : cases.get("rules")) {{
            assertEquals(c.get(6).asString(), RuleBook.decide(c.get(0).asString(), data(c.get(2)), c.get(3).asString(), roles(c.get(4)), c.get(5).asString()).summary(), c.get(1).asString());
        }}
        assertTrue(cases.get("rules").size() >= {sum(e["rules"] for e in app["entities"].values())});
    }}

    @Test
    void workflows() {{
        for (JsonNode c : cases.get("workflows")) assertEquals(c.get(3).asString(), play(RuleBook.workflow(c.get(0).asString()), c.get(2)), c.get(1).asString());
        assertTrue(cases.get("workflows").size() >= {sum(bool(e["workflow"]) for e in app["entities"].values())});
    }}

    private static String play(WorkflowEngine workflow, JsonNode steps) {{
        WorkflowEngine.Rec r = workflow.start("creator", "2026-06-15T09:00:00");
        for (int i = 0; i < steps.size(); i++) {{
            JsonNode s = steps.get(i);
            try {{
                r = workflow.act(r, s.get(0).asString(), s.get(1).asString(), roles(s.get(2)), data(s.get(3)), s.get(4).asString(), s.get(5).asString(), s.get(6).asString());
            }} catch (WorkflowEngine.Refused e) {{
                return i + 1 == steps.size() ? e.code : "step " + (i + 1) + ": " + e.code;
            }}
        }}
        return r.summary();
    }}
}}
"""
