"""Risposte HTTP per l'audio e per i file della dashboard."""
from __future__ import annotations

import mimetypes
import re
from pathlib import Path

from fastapi import Request, Response
from starlette.datastructures import MutableHeaders
from starlette.responses import FileResponse, StreamingResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import assets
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


def sound(request: Request, audio: assets.Sound, tag: str) -> Response:
    """The audio of an asset as bare float32, however it is kept on disk: same answers as `immutable`, one range at a time."""
    etag, size = f'"{tag}"', audio.frames * 8
    headers = {"ETag": etag, "Cache-Control": "no-store", "Accept-Ranges": "bytes"}
    known = request.headers.get("if-none-match", "")
    if etag in (t.strip().removeprefix("W/") for t in known.split(",")):
        audio.close()
        return Response(status_code=304, headers=headers)
    asked = re.fullmatch(r"\s*bytes\s*=\s*(\d*)\s*-\s*(\d*)\s*", request.headers.get("range", ""))
    first, last, status = 0, size, 200
    if asked and any(asked.groups()) and request.headers.get("if-range", etag) == etag:
        a, b = asked.groups()
        first, last = (int(a), min(size, int(b) + 1) if b else size) if a else (max(0, size - int(b)), size)
        if first >= last:
            audio.close()
            return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
        status, headers["Content-Range"] = 206, f"bytes {first}-{last - 1}/{size}"
    kind = "application/octet-stream"
    if last - first <= assets.BLOCK * 8:       # what the player asks for: decoded here, sent in one go
        return Response(b"".join(assets.raw(audio, first, last)), status, headers, kind)
    return StreamingResponse(assets.raw(audio, first, last), status, {**headers, "Content-Length": str(last - first)}, kind)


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
