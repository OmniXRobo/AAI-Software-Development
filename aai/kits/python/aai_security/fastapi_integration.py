"""FastAPI wiring: the token comes from 'Authorization: Bearer ...' or the HttpOnly session cookie.

Unauthenticated -> 401 (HTML pages: redirect to /login); authenticated without permission -> 403. The check runs
as a dependency, before the request body is used, so a missing permission is never hidden behind a 422."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from .policy import AccessDenied, User

COOKIE = "aai_session"


def _token(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(COOKIE)


def current_user_dependency(sec: Any):
    def dep(request: Request) -> User:
        user = sec.sessions.get(_token(request))
        if user is None:
            raise HTTPException(status_code=401, detail="Sign in first")
        return user
    return dep


def require_dependency(sec: Any, permission: str):
    current = current_user_dependency(sec)

    def dep(user: User = Depends(current)) -> User:
        try:
            sec.policy.require(user, permission)
        except AccessDenied as e:
            sec.audit.log(user.username, "access.denied", permission)
            raise HTTPException(status_code=403, detail=str(e)) from e
        return user
    return dep


def auth_router(sec: Any, prefix: str = "/auth") -> APIRouter:
    router = APIRouter(prefix=prefix, tags=["auth"])

    @router.post("/login")
    async def login(request: Request, response: Response) -> dict[str, Any]:
        if "json" in request.headers.get("content-type", ""):
            data = await request.json()
        else:  # an HTML form post; parsed here so the kit needs no python-multipart
            from urllib.parse import parse_qs
            data = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8", "replace")).items()}
        token = sec.login(str(data.get("username", "")), str(data.get("password", "")))
        if token is None:
            raise HTTPException(status_code=401, detail="Wrong username or password")
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", secure=request.url.scheme == "https")
        user = sec.sessions.get(token)
        return {"access_token": token, "token_type": "bearer", "role": user.role if user else None}

    @router.post("/logout")
    def logout(request: Request, response: Response) -> dict[str, bool]:
        token = _token(request)
        if token:
            sec.logout(token)
        response.delete_cookie(COOKIE)
        return {"ok": True}

    return router


def access_denied_handler(request: Request, exc: AccessDenied) -> Any:
    """Register with app.add_exception_handler(AccessDenied, access_denied_handler) for checks inside handlers."""
    from fastapi.responses import JSONResponse
    return JSONResponse({"detail": str(exc)}, status_code=403)
