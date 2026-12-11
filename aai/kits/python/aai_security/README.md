# AAI security foundation kit (Python / FastAPI) — V1.0

Security-reviewed building blocks. The application must use them instead of writing its own; AAI's
verification checks that the application imports `aai_security` and tests every permission with every role.

Set up once: `sec = Security("data/security.db", PERMISSIONS)` with a database **file** (`:memory:` is refused:
every connection would get a new, empty database). In tests, point it at a temporary file.

| Need | Use |
|---|---|
| Password storage | `hash_password` / `verify_password` (scrypt, random salt, constant-time) |
| Accounts | `sec.users.create(username, password, role=..., group_id=...)` |
| Sign-in / sign-out | `app.include_router(sec.auth_router())` → `POST /auth/login` (JSON or form), `POST /auth/logout` |
| Sessions | random opaque tokens, stored hashed, 30-minute sliding expiry, revoked at logout (`Authorization: Bearer` or HttpOnly cookie) |
| Role permissions (backend) | `user=Depends(sec.require("trip.approve"))`, `user=sec.require(...)` or `include_router(r, dependencies=[sec.require(...)])` → 401 without sign-in, 403 without permission |
| Current user | `Depends(sec.current_user())` |
| Record-level | `sec.policy.check_owner(user, record_owner, "trip.view_all")` |
| Group-based | `sec.policy.check_group(user, record_group, "trip.view_all")` |
| Separation of duties | `sec.policy.check_not_creator(user, creator, "approve")`, `check_not_same(user, approver, "authorise")` |
| Audit | `sec.audit.log(actor, action, target, details)`; `sec.audit.verify()` checks the hash chain |

Register `app.add_exception_handler(AccessDenied, access_denied_handler)` so policy checks inside handlers answer 403.
Test accounts are test data: create them at start-up only when `APP_ENV` is `dev` or `test`.
