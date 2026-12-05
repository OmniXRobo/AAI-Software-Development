"""AAI security foundation kit for Python (FastAPI) applications. Security-reviewed; do not copy parts of it.

Use it for every sign-in, password, session, permission and audit decision of the application:

    from aai_security import Security
    sec = Security("app.db", permissions={"admin": {"*"}, "requester": {"trip.create", "trip.view"},
                                          "approver": {"trip.view", "trip.approve"}})
    sec.users.create("admin", "a-long-test-password", role="admin")        # test data only
    app.include_router(sec.auth_router())                                  # POST /auth/login, POST /auth/logout
    @app.post("/trips/{tid}/approve")
    def approve(tid: int, user=Depends(sec.require("trip.approve"))):
        trip = load(tid)
        sec.policy.check_not_creator(user, trip["created_by"], "approve")  # separation of duties
        sec.audit.log(user.username, "trip.approve", f"trip:{tid}")

See README.md for record-level and group permissions.
"""

from .audit import AuditLog
from .passwords import hash_password, verify_password
from .policy import AccessDenied, Policy, User
from .sessions import SessionStore
from .users import UserStore

__all__ = ["AccessDenied", "AuditLog", "Policy", "Security", "SessionStore", "User", "UserStore", "hash_password",
           "verify_password"]
__version__ = "1.0"


class Security:
    """One object wiring users, sessions, the permission policy and the audit log on one SQLite database."""

    def __init__(self, db_path: str, permissions: dict[str, set[str]], *, session_minutes: int = 30) -> None:
        self.users = UserStore(db_path)
        self.sessions = SessionStore(db_path, minutes=session_minutes)
        self.policy = Policy(permissions)
        self.audit = AuditLog(db_path)

    def login(self, username: str, password: str) -> str | None:
        user = self.users.authenticate(username, password)
        if user is None:
            self.audit.log(username, "auth.login_failed", "")
            return None
        self.audit.log(username, "auth.login", "")
        return self.sessions.create(user)

    def logout(self, token: str) -> None:
        user = self.sessions.get(token)
        self.sessions.revoke(token)
        if user:
            self.audit.log(user.username, "auth.logout", "")

    # FastAPI integration is imported lazily so the core works without FastAPI.
    def current_user(self):  # noqa: ANN201
        from .fastapi_integration import current_user_dependency
        return current_user_dependency(self)

    def require(self, permission: str):  # noqa: ANN201
        from .fastapi_integration import require_dependency
        return require_dependency(self, permission)

    def auth_router(self, prefix: str = "/auth"):  # noqa: ANN201
        from .fastapi_integration import auth_router
        return auth_router(self, prefix)
