# Authorization

## In AAI itself

Roles with permissions (`aai/security/rbac.py`), own roles, access to single projects, record and field policies (`aai/security/access.py`), stage approvers,
stand-ins with an end date. Whoever starts a delivery cannot approve its production release. See [SECURITY_GUIDE.md](SECURITY_GUIDE.md).

## In generated applications

Everything is decided on the server; the user interface only hides what would be refused. Nothing is permitted unless the blueprint says so.

| Level | In the blueprint |
|---|---|
| Role, with inheritance | `roles[].inherits` |
| Screen and menu | `screens`, `modules` |
| Action (create, read, change, delete, export) | `entities.<name>` with roles for each action |
| Field | `fields.<table>.<field>.read_roles` / `write_roles` |
| Record | own records, organization level (company, branch, department, team) |
| Attribute | conditions of rules and transitions (`when`) |
| Maker and checker | `not_by`: whoever did one step cannot do the other |
| Separation of duties | approvals in several steps, each with its role; the requester never approves |
| For a time | role with an end date, delegation with an end date |

The matrix of the finished application is in its `docs/ACCESS.md` and `docs/aai/access_matrix.json`.

## Tests

Every generated application has unit tests with every role in every workflow state, permitted and refused. The black-box checks try to read, change and approve
as people who must not. AAI's own routes are tried by `test_route_security.py`.
