"""Enterprise sign-in: Active Directory / LDAP and OpenID Connect single sign-on (Keycloak, AD FS) (spec 29).

Local accounts keep working; a directory account is created in AAI on the first sign-in and updated at every
sign-in from the directory (display name, e-mail, roles and projects from group membership). A directory user
without a mapped group gets no access. Directory passwords are never stored: the local record holds an unusable
password hash and sign-in always goes back to the directory.

LDAP: the service account (password in the Windows Credential Manager) finds the user's entry with an escaped
filter, then AAI binds as that entry with the password the user typed. Empty passwords are refused before any
bind (an empty-password bind is an "unauthenticated bind" that many servers accept). LDAPS or StartTLS is required
unless ``allow_plain`` is set for a lab.

OpenID Connect: authorization code flow with PKCE and a ``state``/``nonce`` pair. The ID token is received
directly from the token endpoint over TLS and its issuer, audience, expiry and nonce are checked (OIDC Core
3.1.3.7); the user's groups or roles come from the configured claim.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from typing import Any, Callable
from urllib.parse import urlencode

import httpx

from ..storage.db import Database, dumps, loads, now_iso
from .auth import AuthError, User, UserStore
from .rbac import ROLE_PERMISSIONS

UNUSABLE = "directory$0$00$00"


class DirectoryError(AuthError):
    pass


def map_groups(groups: list[str], role_map: dict[str, list[str]], project_map: dict[str, list[Any]]
               ) -> tuple[list[str], list[Any]]:
    low = {g.lower() for g in groups}
    roles: set[str] = set()
    projects: list[Any] = []
    for g, rs in (role_map or {}).items():
        if g.lower() in low:
            roles |= {r for r in rs if r in ROLE_PERMISSIONS}
    for g, ps in (project_map or {}).items():
        if g.lower() in low:
            projects += [p for p in ps if p not in projects]
    return sorted(roles), projects


def sync_user(db: Database, users: UserStore, *, source: str, username: str, display_name: str, email: str | None,
              roles: list[str], projects: list[Any], audit: Any, groups: list[str] | None = None) -> User:
    if not roles:
        audit.record(actor=username, action="auth.login", result="denied", details={"source": source,
                                                                                    "reason": "no mapped group"})
        raise DirectoryError("Your directory account is not in any group that has access to AAI. Ask an"
                             " administrator to add you to an AAI group.")
    row = db.one("SELECT * FROM users WHERE username=?", (username,))
    if row and row["auth_source"] == "local":
        raise DirectoryError("A local AAI account with this name exists; sign in with the local password.")
    if not row:
        db.execute("INSERT INTO users (username, display_name, email, password_hash, roles, projects, created_at,"
                   " auth_source) VALUES (?,?,?,?,?,?,?,?)", (username, display_name or username, email, UNUSABLE,
                                                              dumps(roles), dumps(projects), now_iso(), source))
        audit.record(actor="system", actor_type="system", action="user.create", target=username,
                     details={"source": source, "roles": roles})
        row = db.one("SELECT * FROM users WHERE username=?", (username,))
    if not row["active"]:
        raise DirectoryError("This account is disabled in AAI.")
    if loads(row["roles"], []) != roles or loads(row["projects"], []) != projects:
        audit.record(actor="system", actor_type="system", action="user.directory_sync", target=username,
                     details={"roles": roles, "projects": projects})
    db.execute("UPDATE users SET display_name=?, email=?, roles=?, projects=?, last_login_at=?, failed_logins=0"
               " WHERE id=?", (display_name or username, email, dumps(roles), dumps(projects), now_iso(), row["id"]))
    if groups is not None:  # directory groups as short names (CN=Fleet Ops,OU=... -> Fleet Ops) for record policies
        short = sorted({(g.split(",", 1)[0].split("=", 1)[-1] if "=" in g.split(",", 1)[0] else g).strip()
                        for g in groups if str(g).strip()})
        db.execute("UPDATE users SET groups=? WHERE id=?", (dumps(short), row["id"]))
    return users.get(row["id"])


# ---------------------------------------------------------------- LDAP / Active Directory
class LdapAuth:
    def __init__(self, cfg: dict[str, Any], *, bind_password: Callable[[], str | None],
                 server_factory: Callable[..., Any] | None = None, connection_factory: Callable[..., Any] | None = None):
        self.cfg = cfg
        self.bind_password = bind_password
        self.server_factory, self.connection_factory = server_factory, connection_factory

    @staticmethod
    def validate(cfg: dict[str, Any]) -> list[str]:
        errs = []
        url = str(cfg.get("server_url", ""))
        if not url.startswith(("ldap://", "ldaps://")):
            errs.append("auth.ldap.server_url must start with ldaps:// (or ldap:// with use_starttls)")
        if url.startswith("ldap://") and not cfg.get("use_starttls") and not cfg.get("allow_plain"):
            errs.append("Use ldaps:// or set use_starttls; plain LDAP would send passwords unencrypted")
        if not cfg.get("user_search_base"):
            errs.append("auth.ldap.user_search_base is required")
        if "{username}" not in str(cfg.get("user_filter", "(sAMAccountName={username})")):
            errs.append("auth.ldap.user_filter must contain {username}")
        return errs

    def _conn(self, user: str | None, password: str | None) -> Any:
        import ldap3
        from ldap3.core.exceptions import LDAPException
        url = self.cfg["server_url"]
        tls = None
        if url.startswith("ldaps://") or self.cfg.get("use_starttls"):
            import ssl
            tls = ldap3.Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=self.cfg.get("ca_bundle") or None)
        make_server = self.server_factory or ldap3.Server
        server = make_server(url, use_ssl=url.startswith("ldaps://"), tls=tls, get_info=ldap3.NONE,
                             connect_timeout=10)
        make_conn = self.connection_factory or ldap3.Connection
        try:
            conn = make_conn(server, user=user, password=password, auto_bind=False, receive_timeout=15,
                             raise_exceptions=False)
            conn.open()
            if self.cfg.get("use_starttls") and not url.startswith("ldaps://"):
                conn.start_tls()
            return conn
        except LDAPException as e:
            raise DirectoryError(f"The directory server is not reachable: {e}") from None

    def authenticate(self, username: str, password: str) -> dict[str, Any]:
        from ldap3.utils.conv import escape_filter_chars
        if not password:
            raise DirectoryError("Invalid user name or password.")
        svc = self._conn(self.cfg.get("bind_dn") or None, self.bind_password() if self.cfg.get("bind_dn") else None)
        if not svc.bind():
            raise DirectoryError("AAI could not sign in to the directory with its service account. Ask an"
                                 " administrator to check the LDAP settings.")
        flt = str(self.cfg.get("user_filter", "(sAMAccountName={username})")).replace(
            "{username}", escape_filter_chars(username))
        attrs = ["displayName", "cn", "mail", "memberOf"]
        svc.search(self.cfg["user_search_base"], flt, attributes=attrs, size_limit=2)
        entries = list(svc.entries)
        svc.unbind()
        if len(entries) != 1:
            raise DirectoryError("Invalid user name or password.")
        e = entries[0]
        user_conn = self._conn(e.entry_dn, password)
        ok = user_conn.bind()
        user_conn.unbind()
        if not ok:
            raise DirectoryError("Invalid user name or password.")

        def val(name: str) -> Any:
            try:
                v = e[name].value
            except (KeyError, IndexError, Exception):  # attribute not present
                return None
            return v

        groups = val("memberOf") or []
        if isinstance(groups, str):
            groups = [groups]
        return {"dn": e.entry_dn, "display_name": val("displayName") or val("cn") or username,
                "email": val("mail"), "groups": list(groups)}


# ---------------------------------------------------------------- OpenID Connect
def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _jwt_claims(token: str) -> dict[str, Any]:
    try:
        payload = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError) as e:
        raise DirectoryError(f"The sign-in service returned an unreadable ID token ({e})") from None


class OidcAuth:
    def __init__(self, cfg: dict[str, Any], *, client_secret: Callable[[], str | None],
                 transport: httpx.BaseTransport | None = None) -> None:
        self.cfg, self.client_secret, self.transport = cfg, client_secret, transport
        self.pending: dict[str, dict[str, Any]] = {}
        self._meta: dict[str, Any] | None = None

    @staticmethod
    def validate(cfg: dict[str, Any]) -> list[str]:
        errs = []
        if not str(cfg.get("issuer", "")).startswith("https://"):
            errs.append("auth.oidc.issuer must be an https:// address (e.g. https://keycloak.company.local/realms/aai)")
        if not cfg.get("client_id"):
            errs.append("auth.oidc.client_id is required")
        if not str(cfg.get("redirect_uri", "")).startswith(("https://", "http://127.0.0.1", "http://localhost")):
            errs.append("auth.oidc.redirect_uri must be the AAI address + /api/auth/sso/callback (https)")
        return errs

    def _http(self) -> httpx.Client:
        verify: Any = self.cfg.get("ca_bundle") or True
        return httpx.Client(timeout=15, trust_env=False, verify=verify, transport=self.transport)

    def metadata(self) -> dict[str, Any]:
        if self._meta is None:
            with self._http() as c:
                r = c.get(self.cfg["issuer"].rstrip("/") + "/.well-known/openid-configuration")
                if r.status_code != 200:
                    raise DirectoryError(f"The sign-in service did not answer (HTTP {r.status_code})")
                meta = r.json()
            if meta.get("issuer") != self.cfg["issuer"]:
                raise DirectoryError("The sign-in service reports a different issuer than configured")
            self._meta = meta
        return self._meta

    def start(self) -> str:
        meta = self.metadata()
        state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        now = time.time()
        self.pending = {k: v for k, v in self.pending.items() if v["at"] > now - 600}
        self.pending[state] = {"nonce": nonce, "verifier": verifier, "at": now}
        q = {"response_type": "code", "client_id": self.cfg["client_id"], "redirect_uri": self.cfg["redirect_uri"],
             "scope": self.cfg.get("scope", "openid profile email"), "state": state, "nonce": nonce,
             "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256"}
        return meta["authorization_endpoint"] + "?" + urlencode(q)

    def finish(self, code: str, state: str) -> dict[str, Any]:
        p = self.pending.pop(state, None)
        if not p or p["at"] < time.time() - 600:
            raise DirectoryError("The sign-in attempt expired or was not started here. Try again.")
        meta = self.metadata()
        data = {"grant_type": "authorization_code", "code": code, "redirect_uri": self.cfg["redirect_uri"],
                "client_id": self.cfg["client_id"], "code_verifier": p["verifier"]}
        secret = self.client_secret()
        if secret:
            data["client_secret"] = secret
        with self._http() as c:
            r = c.post(meta["token_endpoint"], data=data)
        if r.status_code != 200:
            raise DirectoryError(f"The sign-in service refused the code (HTTP {r.status_code})")
        claims = _jwt_claims(r.json().get("id_token", ""))
        aud = claims.get("aud")
        auds = aud if isinstance(aud, list) else [aud]
        if claims.get("iss") != self.cfg["issuer"] or self.cfg["client_id"] not in auds:
            raise DirectoryError("The ID token is for another issuer or application")
        if float(claims.get("exp", 0)) < time.time() - 60:
            raise DirectoryError("The ID token has expired")
        if claims.get("nonce") != p["nonce"]:
            raise DirectoryError("The ID token does not match this sign-in attempt")
        claim = self.cfg.get("groups_claim", "groups")
        groups: Any = claims
        for part in claim.split("."):
            groups = groups.get(part, []) if isinstance(groups, dict) else []
        username = str(claims.get(self.cfg.get("username_claim", "preferred_username")) or "").strip()
        if not username:
            raise DirectoryError("The ID token has no user name")
        return {"username": username, "display_name": claims.get("name") or username, "email": claims.get("email"),
                "groups": [str(g) for g in groups] if isinstance(groups, list) else []}


class EnterpriseAuth:
    """Chooses local, LDAP or OIDC sign-in from settings ``auth``."""

    def __init__(self, db: Database, users: UserStore, *, settings: Any, secrets_get: Callable[[str], str | None],
                 audit: Any) -> None:
        self.db, self.users, self.settings, self.audit = db, users, settings, audit
        self.cfg = settings.get("auth") or {}
        self.ldap = LdapAuth(self.cfg["ldap"], bind_password=lambda: secrets_get("auth.ldap.bind_password")) \
            if (self.cfg.get("ldap") or {}).get("enabled") else None
        self.oidc = OidcAuth(self.cfg["oidc"], client_secret=lambda: secrets_get("auth.oidc.client_secret")) \
            if (self.cfg.get("oidc") or {}).get("enabled") else None

    def problems(self) -> list[str]:
        out = []
        if self.ldap:
            out += LdapAuth.validate(self.cfg["ldap"])
        if self.oidc:
            out += OidcAuth.validate(self.cfg["oidc"])
        return out

    def methods(self) -> dict[str, Any]:
        return {"local": True, "ldap": bool(self.ldap), "sso": bool(self.oidc),
                "sso_label": (self.cfg.get("oidc") or {}).get("label", "Single sign-on")}

    def authenticate(self, username: str, password: str) -> User:
        username = username.strip()
        row = self.db.one("SELECT auth_source FROM users WHERE username=?", (username,))
        if self.ldap is None or (row and row["auth_source"] == "local"):
            return self.users.authenticate(username, password)
        if row and row["auth_source"] == "oidc":
            raise DirectoryError("This account signs in with single sign-on.")
        info = self.ldap.authenticate(username, password)
        c = self.cfg["ldap"]
        roles, projects = map_groups(info["groups"], c.get("group_roles", {}), c.get("group_projects", {}))
        return sync_user(self.db, self.users, source="ldap", username=username, display_name=info["display_name"],
                         email=info["email"], roles=roles, projects=projects, audit=self.audit,
                         groups=info["groups"])

    def sso_finish(self, code: str, state: str) -> User:
        if self.oidc is None:
            raise DirectoryError("Single sign-on is not configured")
        info = self.oidc.finish(code, state)
        c = self.cfg["oidc"]
        roles, projects = map_groups(info["groups"], c.get("group_roles", {}), c.get("group_projects", {}))
        return sync_user(self.db, self.users, source="oidc", username=info["username"],
                         display_name=info["display_name"], email=info["email"], roles=roles, projects=projects,
                         audit=self.audit, groups=info["groups"])
