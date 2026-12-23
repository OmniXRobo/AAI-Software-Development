"""The web application. Start it with: python -m uvicorn app.main:app --port 8000"""
from __future__ import annotations

import os
from typing import Any

from aai_security import AccessDenied, Security
from aai_security.fastapi_integration import access_denied_handler
from fastapi import Body, FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import items
from .database import ROOT, connect, folder, migrate

PERMISSIONS = {"editor": ["items.view", "items.edit"], "viewer": ["items.view"]}


def create_app() -> FastAPI:
    migrate()
    sec = Security(str(folder() / "security.db"), PERMISSIONS)
    if os.environ.get("APP_ENV") in ("dev", "test"):  # test accounts never exist in production
        for name, role in (("erin", "editor"), ("victor", "viewer")):
            if sec.users.authenticate(name, f"{name}-test-1") is None:
                sec.users.create(name, f"{name}-test-1", role=role)
    app = FastAPI(title="Items")
    app.state.security = sec
    app.include_router(sec.auth_router())
    app.add_exception_handler(AccessDenied, access_denied_handler)
    app.add_exception_handler(items.Refused, lambda _request, e: JSONResponse({"error": str(e)}, e.status))

    @app.middleware("http")
    async def protect(request: Request, call_next: Any) -> Response:
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/health")
    def health() -> dict[str, str]:
        with connect() as db:
            db.execute("SELECT 1")
        return {"status": "ok"}

    @app.get("/api/me")
    def me(user=sec.current_user()) -> dict[str, Any]:
        return {"username": user.username, "role": user.role, "can_edit": "items.edit" in PERMISSIONS[user.role]}

    @app.get("/api/items")
    def list_items(q: str = "", user=sec.require("items.view")) -> list[dict[str, Any]]:
        return items.search(q)

    @app.post("/api/items", status_code=201)
    def add_item(user=sec.require("items.edit"), data: Any = Body(None)) -> dict[str, Any]:
        item = items.save(data)
        sec.audit.log(user.username, "item.add", f"item:{item['id']}")
        return item

    @app.put("/api/items/{item_id}")
    def change_item(item_id: int, user=sec.require("items.edit"), data: Any = Body(None)) -> dict[str, Any]:
        item = items.save(data, item_id)
        sec.audit.log(user.username, "item.change", f"item:{item_id}")
        return item

    @app.delete("/api/items/{item_id}", status_code=204)
    def delete_item(item_id: int, user=sec.require("items.edit")) -> None:
        items.delete(item_id)
        sec.audit.log(user.username, "item.delete", f"item:{item_id}")

    app.mount("/", StaticFiles(directory=ROOT / "web", html=True))
    return app


app = create_app()
