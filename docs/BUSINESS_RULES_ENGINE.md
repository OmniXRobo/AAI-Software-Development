# Business Rules Engine (V1.0 dev)

Storage: table `business_rules` (`project_id, rule_key, version, name, description, body JSON, source, status,
owner, created_by, created_at`), unique on `(project_id, rule_key, version)`.

## Lifecycle

`draft → approved → retired | superseded`, `draft → rejected → draft`

- Agents (Business Rules Discovery, Requirements, Reverse Engineering) save rules only as **drafts** through the
  `propose_business_rule` tool, with the source (file/line or document) recorded.
- Only `business_analyst` or `product_owner` may approve or retire a rule, and not a version they wrote (API enforces `STAGE_APPROVERS["business_rules"]`).
- An approved rule is never edited in place: a change creates a new draft version; the approved version stays
  in effect until the new one is approved; then it becomes `superseded`. `effective_rules()` is what the agents get.
- Every change is written to the audit log.

## Checks

- Duplicate detection: rules with the same name under different keys are flagged as possible duplicates
  (`GET /api/projects/{id}/rules` returns `conflicts`).

## Not yet built

- Semantic conflict detection (overlapping conditions/thresholds).
- Executable rule format and validation of rules against real data.
- Traceability matrix from rule → code → test case (rule ids can already be referenced in task descriptions).
