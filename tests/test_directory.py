"""Enterprise sign-in: Active Directory/LDAP (against the ldap3 in-memory server) and OpenID Connect (Keycloak)."""

from __future__ import annotations

import base64
import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from aai.security.directory import DirectoryError, LdapAuth, OidcAuth, map_groups


def _mock_ldap():
    import ldap3
    server = ldap3.Server("mock_ad")
    seed = ldap3.Connection(server, user="cn=svc,dc=company,dc=local", password="Svc!Pass", client_strategy=ldap3.MOCK_SYNC)
    seed.strategy.add_entry("cn=svc,dc=company,dc=local", {"userPassword": "Svc!Pass", "objectClass": "person"})
    seed.strategy.add_entry("cn=Dana Ali,ou=staff,dc=company,dc=local", {
        "userPassword": "Dana!Pass2026", "sAMAccountName": "dana", "displayName": "Dana Ali", "mail": "dana@company.local",
        "memberOf": ["CN=AAI-ProjectManagers,OU=Groups,DC=company,DC=local", "CN=Fleet-Team,OU=Groups,DC=company,DC=local"],
        "objectClass": "person"})
    seed.strategy.add_entry("cn=Omar,ou=staff,dc=company,dc=local", {
        "userPassword": "Omar!Pass2026", "sAMAccountName": "omar", "displayName": "Omar", "memberOf": ["CN=Other"],
        "objectClass": "person"})
    return server


def _ldap_factory(factory, monkeypatch):
    import ldap3
    server = _mock_ldap()
    cfg = {"enabled": True, "server_url": "ldaps://dc.company.local", "bind_dn": "cn=svc,dc=company,dc=local",
           "user_search_base": "ou=staff,dc=company,dc=local", "user_filter": "(sAMAccountName={username})",
           "group_roles": {"CN=AAI-ProjectManagers,OU=Groups,DC=company,DC=local": ["project_manager", "bogus"]},
           "group_projects": {"CN=Fleet-Team,OU=Groups,DC=company,DC=local": [1]}}
    assert LdapAuth.validate(cfg) == []
    factory.auth.cfg = {"ldap": cfg}
    factory.auth.ldap = LdapAuth(cfg, bind_password=lambda: "Svc!Pass", server_factory=lambda *a, **k: server,
                                 connection_factory=lambda srv, **k: ldap3.Connection(
                                     srv, user=k.get("user"), password=k.get("password"),
                                     client_strategy=ldap3.MOCK_SYNC))
    return factory


def test_ldap_sign_in_maps_groups_and_never_stores_password(factory, monkeypatch):
    f = _ldap_factory(factory, monkeypatch)
    u = f.auth.authenticate("dana", "Dana!Pass2026")
    assert u.roles == ["project_manager"] and u.projects == [1]
    row = f.db.one("SELECT * FROM users WHERE username='dana'")
    assert row["auth_source"] == "ldap" and "Dana" not in row["password_hash"] and row["email"] == "dana@company.local"
    with pytest.raises(DirectoryError, match="Invalid"):
        f.auth.authenticate("dana", "wrong")
    with pytest.raises(DirectoryError, match="Invalid"):
        f.auth.authenticate("dana", "")  # unauthenticated bind refused
    with pytest.raises(DirectoryError, match="Invalid"):
        f.auth.authenticate("*)(sAMAccountName=*", "x")  # filter injection escaped: no match
    with pytest.raises(DirectoryError, match="not in any group"):
        f.auth.authenticate("omar", "Omar!Pass2026")
    # a local account keeps signing in locally even with LDAP on
    f.users.create("admin2", "Adm!nistrat0r26", roles=["administrator"])
    assert f.auth.authenticate("admin2", "Adm!nistrat0r26").roles == ["administrator"]
    # the local password check can never succeed for a directory account
    with pytest.raises(Exception):
        f.users.authenticate("dana", "Dana!Pass2026")


def test_ldap_settings_validation():
    assert any("unencrypted" in e for e in LdapAuth.validate({"server_url": "ldap://dc", "user_search_base": "x"}))
    assert map_groups(["cn=A"], {"CN=A": ["viewer"]}, {}) == (["viewer"], [])


def _jwt(claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
    return f"{enc({'alg': 'RS256'})}.{enc(claims)}.sig"


def test_oidc_code_flow_with_pkce_and_nonce(factory):
    issuer = "https://keycloak.company.local/realms/aai"
    seen = {}

    def idp(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json={"issuer": issuer, "authorization_endpoint": issuer + "/auth",
                                             "token_endpoint": issuer + "/token"})
        if req.url.path.endswith("/token"):
            form = parse_qs(req.content.decode())
            seen["verifier"] = form["code_verifier"][0]
            return httpx.Response(200, json={"id_token": _jwt({"iss": issuer, "aud": "aai", "exp": time.time() + 300,
                                                                "nonce": seen["nonce"], "preferred_username": "sara",
                                                                "name": "Sara", "email": "sara@company.local",
                                                                "realm_access": {"roles": ["aai-qa"]}})})
        return httpx.Response(404)
    cfg = {"enabled": True, "issuer": issuer, "client_id": "aai", "redirect_uri": "https://aai.company.local/api/auth/sso/callback",
           "groups_claim": "realm_access.roles", "group_roles": {"aai-qa": ["qa_engineer"]}, "group_projects": {"aai-qa": ["*"]}}
    assert OidcAuth.validate(cfg) == []
    f = factory
    f.auth.cfg = {"oidc": cfg}
    f.auth.oidc = OidcAuth(cfg, client_secret=lambda: "s3cret", transport=httpx.MockTransport(idp))
    url = f.auth.oidc.start()
    q = parse_qs(urlparse(url).query)
    assert q["code_challenge_method"] == ["S256"] and q["client_id"] == ["aai"]
    seen["nonce"] = q["nonce"][0]
    with pytest.raises(DirectoryError, match="expired or was not started"):
        f.auth.sso_finish("code", "forged-state")
    u = f.auth.sso_finish("code1", q["state"][0])
    assert u.username == "sara" and u.roles == ["qa_engineer"] and len(seen["verifier"]) > 40
    with pytest.raises(DirectoryError):  # a state is used once
        f.auth.sso_finish("code1", q["state"][0])
    # wrong nonce (replayed token) refused
    url = f.auth.oidc.start()
    seen["nonce"] = "other"
    with pytest.raises(DirectoryError, match="does not match"):
        f.auth.sso_finish("code2", parse_qs(urlparse(url).query)["state"][0])


def test_health_lists_sign_in_methods(factory):
    from fastapi.testclient import TestClient

    from aai.web.server import create_app
    with TestClient(create_app(factory, start_workers=False)) as c:
        assert c.get("/api/health").json()["sign_in"] == {"local": True, "ldap": False, "sso": False,
                                                          "sso_label": "Single sign-on", "remember_days": 30}
        assert c.get("/api/auth/sso/start", follow_redirects=False).status_code == 404
