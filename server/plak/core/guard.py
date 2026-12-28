"""Solo pagine locali: ferma il DNS rebinding (Host) e le richieste partite da altri siti (Origin)."""
from __future__ import annotations

import json

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from .lang import t

HOSTS = ("127.0.0.1", "localhost")


class LocalOnly:
    def __init__(self, app: ASGIApp, ports: tuple[int, ...] = (4888, 5188)):
        self.app = app
        self.hosts = {f"{h}:{p}" for h in HOSTS for p in ports}
        self.origins = {f"http://{h}" for h in self.hosts}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        reason = self._refuse(scope, headers)
        if reason is None:
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            await receive()
            return await send({"type": "websocket.close", "code": 1008})
        body = json.dumps({"error": reason}, ensure_ascii=False).encode()
        await send({"type": "http.response.start", "status": 403, "headers": [
            (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
        ]})
        await send({"type": "http.response.body", "body": body})

    def _refuse(self, scope: Scope, headers: Headers) -> str | None:
        if headers.getlist("host") != [host := headers.get("host", "")] or host.lower() not in self.hosts:
            return t("Plak only answers on this Mac")
        origin = headers.get("origin")
        if origin is not None and origin.lower() not in self.origins:
            return t("Request from another site: refused")
        # Senza Origin (un <img> o un <script> altrui) il browser dice comunque da dove viene.
        private = scope["type"] == "websocket" or scope["path"].startswith("/api")
        if private and headers.get("sec-fetch-site") == "cross-site":
            return t("Request from another site: refused")
        return None
