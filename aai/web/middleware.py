"""Request size limit and response compression, as plain ASGI layers."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import JSONResponse

MB = 1024 * 1024
# Uploads with a limit of their own (each needs a signed-in user with the permission for it). None: the route counts
# the bytes itself while it writes them to disk.
OWN_LIMITS: dict[str, int | None] = {"/api/voice/packages": None, "/api/project-import": None, "/api/patches": 500 * MB + 1,
                                     "/api/maps/layers": 2048 * MB, "/api/requirements-package": 50 * MB}
# Reachable without signing in, so nothing large is ever read.
PUBLIC = ("/api/auth/", "/api/public/", "/mcp")
PUBLIC_LIMIT = 1 * MB
# Text that compresses well; pictures, video, audio and zip files are sent as they are.
COMPRESSIBLE = ("application/json", "text/", "application/javascript", "image/svg+xml")


class BodyLimit:
    def __init__(self, app: Any, limit: int) -> None:
        self.app, self.limit = app, limit

    def limit_for(self, path: str) -> int | None:
        if path in OWN_LIMITS:
            return OWN_LIMITS[path]
        return min(self.limit, PUBLIC_LIMIT) if path.startswith(PUBLIC) else self.limit

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = self.limit_for(scope["path"])
        if limit is None:
            return await self.app(scope, receive, send)
        message = f"The request is larger than {limit // MB} MB."
        try:
            stated = int(dict(scope["headers"]).get(b"content-length") or 0)
        except ValueError:
            stated = 0
        if stated > limit:
            return await JSONResponse({"detail": message}, status_code=413)(scope, receive, send)
        got = 0

        async def counted() -> Any:
            nonlocal got
            part = await receive()
            if part["type"] == "http.request":
                got += len(part.get("body", b""))
                if got > limit:  # a chunked request states no length
                    raise HTTPException(413, message)
            return part

        await self.app(scope, counted, send)


class Compress:
    """gzip for text answers of 1 KB and more; the stream of anything else is not touched."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or b"gzip" not in dict(scope["headers"]).get(b"accept-encoding", b""):
            return await self.app(scope, receive, send)

        async def marked(inner_scope: Any, inner_receive: Any, inner_send: Any) -> None:
            async def tell(message: Any) -> None:
                if message["type"] == "http.response.start":
                    headers = {k.lower(): v for k, v in message["headers"]}
                    kind = headers.get(b"content-type", b"").decode("latin-1").lower()
                    if (b"content-encoding" not in headers and not kind.startswith(COMPRESSIBLE)) \
                            or b"content-range" in headers:
                        message["headers"] = [*message["headers"], (b"content-encoding", b"identity")]
                await inner_send(message)
            await self.app(inner_scope, inner_receive, tell)

        async def plain(message: Any) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [(k, v) for k, v in message["headers"]
                                      if not (k.lower() == b"content-encoding" and v == b"identity")]
            await send(message)

        await GZipMiddleware(marked, minimum_size=1024, compresslevel=5)(scope, receive, plain)
