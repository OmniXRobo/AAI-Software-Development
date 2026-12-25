# Business Rules Engine

A business rule has words that people read and, since 1.4.0, optional logic that AAI runs. The words are what a person writes;
the logic is what makes the rule testable. A rule without logic stays valid: agents read it, but AAI cannot test it.

Storage: table `business_rules`, unique on `(project_id, rule_key, version)`. The logic is in `body.logic`.
Program: `aai/engineering/rules.py` (checks, decision, test cases, contradictions), `rule_runtime.py` (how values are compared),
`rule_code.py` (program code), `aai/knowledge/engine.py` (versions and approval).

## Lifecycle

`draft → approved → superseded | retired`, `draft → rejected → draft`

- Agents save rules only as **drafts** with `propose_business_rule`, with their source.
- Only a business analyst or product owner approves or retires a rule, and never a version they wrote.
- An approved rule is never changed in place. A change is a new draft; the approved version stays in effect until the draft is approved.
- Logic with a mistake cannot be approved. A rule that depends on another one can only be approved after it, and the other one
  cannot be retired while it is needed.

## Logic

```json
{"inputs": {"passengers": {"type": "number"}, "seats": {"type": "number"}},
 "when": {"field": "passengers", "op": ">", "other": "seats"},
 "then": {"decision": "deny", "message": "Not enough seats"},
 "trigger": "submit", "roles": ["employee"], "priority": 10,
 "effective_from": "2027-01-01", "depends_on": ["BR-1"]}
```

`GET` a rule on the Business Rules page and choose "Edit as JSON" to see every part of an existing one. The page explains each
mistake in words; `POST /api/rules/check` does the same for a program.

## What AAI makes from it

- **Test cases**: below, at and above each limit, with the expected decision. Read them before you approve: they show what the rule does.
- **Contradictions and doubles** between rules, with an example that shows both rules at work.
- **A decision for example data**, on the page or with `POST /api/projects/{id}/rules/try`.
- **Program code with tests** in Python, JavaScript and Java. The tests of AAI compare it with the engine: both must give the same
  answer for the same data (`tests/test_rules_engine.py`).

## Limits

- AAI looks for contradictions by trying values around the limits. When it could not try every combination, it says so.
- Code to copy is generated for the three languages above. Generated applications in PHP, Java and C# run the approved rules themselves, on the server, and test every limit (2.0.0).
