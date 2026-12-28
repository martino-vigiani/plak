"""Risposte HTTP per l'audio e per i file della dashboard."""
from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import Request, Response
from starlette.datastructures import MutableHeaders
from starlette.responses import FileResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .lang import language

mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("font/woff2", ".woff2")

DIST = Path(__file__).resolve().parents[3] / "web" / "dist"


class PcmResponse(FileResponse):
    chunk_size = 1 << 20  # sul loopback conviene leggere a pezzi grandi


def immutable(request: Request, path: Path, tag: str, media_type: str) -> Response:
    """Un file che non cambia mai: Range, If-Range e 304 li decide l'ETag, che è l'id dell'asset.

    `no-store` perché è già su questo disco: il browser ne scriverebbe una seconda copia nella sua cache."""
    etag = f'"{tag}"'
    headers = {"ETag": etag, "Cache-Control": "no-store"}
    known = request.headers.get("if-none-match", "")
    if etag in (t.strip().removeprefix("W/") for t in known.split(",")):
        return Response(status_code=304, headers=headers)
    return PcmResponse(path, media_type=media_type, headers=headers)


class NoStore:
    """Le risposte dell'API non finiscono nella cache del browser: sarebbero centinaia di KB sul disco a ogni lettura, mai riusati."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api"):
            return await self.app(scope, receive, send)

        async def fresh(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).setdefault("cache-control", "no-store")
            await send(message)

        await self.app(scope, receive, fresh)


def dashboard(path: str) -> Response | None:
    """Un file di web/dist, o index.html per le rotte della dashboard. None se non c'è."""
    root = DIST.resolve()
    target = (root / path).resolve() if "\x00" not in path else root
    if path and target.is_relative_to(root) and target.is_file():
        forever = path.startswith("assets/")
        cache = "public, max-age=31536000, immutable" if forever else "no-cache"
        return FileResponse(target, headers={"Cache-Control": cache})
    index = root / "index.html"
    if "." in path.rsplit("/", 1)[-1] or not index.is_file():
        return None
    page = index.read_text().replace('<html lang="en">', f'<html lang="{language()}">', 1)
    return Response(page, headers={"Cache-Control": "no-cache"}, media_type="text/html")
