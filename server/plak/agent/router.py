"""Rotte `/api/agent/*` del contratto. Gli eventi escono dal WebSocket come `{type:"agent", ...}`."""
from __future__ import annotations

import asyncio
import atexit
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from plak.core import events
from plak.core.lang import t

from . import claude, context, images, quota, store
from .runner import Busy, Chat, reap_orphans


def _emit(project_id: str | None, event: dict[str, Any]) -> None:
    events.publish({"type": "agent", "projectId": project_id or None, "room": chat.room(project_id), "event": event})


chat = Chat(_emit)
atexit.register(chat.kill_all)


@asynccontextmanager
async def _lifespan(app: Any):
    await asyncio.to_thread(reap_orphans)
    await asyncio.to_thread(quota.read, set())     # la prima volta legge i registri: meglio adesso che a metà di una risposta
    yield
    await chat.cancel(everything=True)  # il demone si chiude: niente processi `claude` orfani. I lavori li ferma l'app


router = APIRouter(prefix="/api/agent", tags=["agent"], lifespan=_lifespan)


HANDS = ("attrezzo", "attrezzo.codice", "attrezzo.prova", "dissolve", "join", "request.check", "seam")  # it


def _halt(jobs: Any, project_id: str | None) -> None:
    """I ritocchi e le prove che Claude aveva in corso si fermano con lui: se no il brano cambierebbe dopo «Annulla».
    Importazioni, separazioni e tracce nuove vanno avanti: si annullano dalla loro scheda."""
    for j in jobs.list():
        if j.type in HANDS and j.status in ("queued", "running") and j.chat and (not project_id or store.room(j.chat) == store.room(project_id)):
            jobs.cancel(j.id)


def available() -> bool:
    """Per `capabilities.agent` di /api/health: c'è `claude` (il login si scopre alla prima richiesta)."""
    return claude.executable() is not None


class Tag(BaseModel):
    kind: str = Field(max_length=20)
    id: str = Field(max_length=80)
    name: str = Field(min_length=1, max_length=80)


class Message(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    project_id: str | None = Field(None, alias="projectId")
    text: str = Field("", max_length=20_000)
    model: str | None = None
    effort: str | None = None
    web: bool = True
    helpers: bool = Field(True, description="Claude may call its helpers on its own")
    images: list[str] = Field(default_factory=list, description="base64")
    tags: list[Tag] = Field(default_factory=list, max_length=40, description="what is pointed at with “@”")


class Target(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    project_id: str | None = Field(None, alias="projectId")


class Withdrawal(Target):
    id: str = Field(max_length=60)


def _error(status: int, text: str) -> JSONResponse:
    return JSONResponse({"error": text}, status_code=status)


@router.post("/message")
async def message(body: Message, request: Request):
    if not available():
        return _error(503, t("Can’t find the “claude” program on this Mac: install Claude Code."))
    port = request.url.port or 4888
    try:
        screen, names = await context.build(port, body.project_id)
        about, tags = context.tagged(body.text, [t.model_dump() for t in body.tags], body.project_id)
        seen = "\n".join(x for x in (screen, context.asked(body.project_id), about) if x)
        if chat.busy(body.project_id) and await chat.steer(body.project_id, body.text, seen, body.images, tags):
            return {"ok": True, "waiting": True}
        chat.send(body.project_id, body.text, body.model or "opus", seen, port, names, body.images, tags, body.effort or "medium", body.web, body.helpers)
    except Busy as exc:
        return _error(409, str(exc))
    except ValueError as exc:
        return _error(400, str(exc))
    return {"ok": True}


@router.get("/quota")
def limits(projectId: str | None = None):
    """Le quote del conto e la parte usata da questo brano, varianti comprese."""
    from plak.core.errors import PlakError
    from plak.core.store import store

    try:
        mine = {p["id"] for p in store.family(projectId)} if projectId else set()
    except PlakError:
        mine = set()
    return quota.read(mine)


@router.post("/withdraw")
async def withdraw(body: Withdrawal):
    """Riprende un messaggio in attesa, per cambiarlo. `message` nullo: Claude l'ha già letto."""
    try:
        return {"message": await chat.withdraw(body.project_id, body.id)}
    except ValueError as exc:
        return _error(400, str(exc))


@router.get("/image/{name}")
def image(name: str):
    if not (found := images.find(name)):
        return _error(404, t("This image is gone."))
    return FileResponse(found[0], media_type=found[1], headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=31536000, immutable"})


@router.post("/cancel")
async def cancel(body: Target, request: Request):
    """Senza `projectId` ferma tutto quello che è in corso."""
    try:
        if cancelled := await chat.cancel(body.project_id, everything=body.project_id is None):
            await asyncio.to_thread(_halt, request.app.state.jobs, body.project_id)
    except ValueError as exc:
        return _error(400, str(exc))
    return {"ok": True, "cancelled": cancelled}


@router.post("/reset")
async def reset(body: Target, request: Request):
    try:
        await chat.reset(body.project_id)
        if body.project_id:
            await asyncio.to_thread(_halt, request.app.state.jobs, body.project_id)
    except ValueError as exc:
        return _error(400, str(exc))
    return {"ok": True}


@router.get("/active")
async def active():
    return chat.active()


@router.get("/history")
async def history(projectId: str | None = None):  # noqa: N803 (nome del contratto)
    try:
        return chat.history(projectId)
    except ValueError as exc:
        return _error(400, str(exc))
