"""API HTTP e WebSocket del demone. Le rotte sono quelle di docs/CONTRACT.md."""
from __future__ import annotations

import hashlib
import importlib
import logging
import os
import secrets
import shutil
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, FastAPI, File, Query, Request, Response, UploadFile, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat
from pydantic.alias_generators import to_camel
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from .agent import helpers
from .attrezzi import proposte, scaffale
from .core import handlers as core_handlers
from .core import assets, files, jobs, lang, paths, pulizia, saved
from .core.asks import Asks
from .core.screen import Screen
from .core.errors import NotFound, PlakError, detail_of, readable, unavailable
from .core.guard import LocalOnly
from .core.hub import Hub
from .core.lang import mark
from .core.mixdown import clean_name
from .core.renderer import Renderer
from .core.store import store
from .core.web import NoStore, dashboard, immutable, sound
from .core.workers import workers

log = logging.getLogger("plak.app")
VERSION = "0.1.0"

# capability → modulo che la registra
MODULES = {
    "separation": "plak.media.handlers",
    "music": "plak.music.handlers",
    "remix": "plak.remix.handlers",
    "songs": "plak.songs.handlers",
    "neural": "plak.neural.handlers",
    "instruments": "plak.instruments.catalog",
    "attrezzi": "plak.attrezzi.handlers",
    "models": "plak.downloads",
}


class Body(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class NewProject(Body):
    model_config = ConfigDict(extra="allow", alias_generator=to_camel, populate_by_name=True)
    name: str = ""                # senza, «Untitled» nella lingua di chi usa (store.create)
    bpm: float = 120
    key: str = ""


class OpsBody(Body):
    ops: list[dict[str, Any]]
    label: str = ""
    author: Literal["utente", "claude", "sistema"] = "utente"


class NameBody(Body):
    name: str | None = None


class ForkBody(Body):
    name: str = ""
    revision: int | None = None   # la modifica da cui si parte; se manca, l'ultima
    move: bool = False            # le modifiche da `revision` in poi passano nella variante
    author: Literal["utente", "claude"] = "utente"


class JobBody(Body):
    type: str
    project_id: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    chat: str | None = Field(None, max_length=80)


class ListenBody(Body):
    start: float | None = None
    end: float | None = None
    track_ids: list[str] | None = None
    # "original" = la traccia mix, l'id di una traccia, o {projectId?, trackIds?}
    compare_to: str | dict[str, Any] | None = None


class LoudnessBody(Body):
    start: float
    end: float
    groups: list[Annotated[list[str], Field(min_length=1)]] = Field(min_length=1, max_length=16)     # each one heard together, without the master


class SaveBody(Body):
    """Una traccia (`trackId`), o un insieme: `pieces` (traccia → cosa fa lì), nome, testo e tratto."""
    project_id: str
    track_id: str | None = None
    name: str = ""
    note: str | None = None
    pieces: dict[str, str] | None = None
    start: FiniteFloat = 0
    end: FiniteFloat = 0


class AskBody(Body):
    project_id: str               # il brano da far sentire
    chat_id: str | None = None    # la conversazione in cui chiedere, se è quella di un altro progetto
    question: str = Field(min_length=1, max_length=200)
    start: FiniteFloat = Field(ge=0)
    end: FiniteFloat
    point: FiniteFloat = Field(ge=0)
    options: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(min_length=2, max_length=4)


class AnswerBody(Body):
    choice: int


class ScreenBody(Body):
    project_id: str | None = None     # the page must be showing this song, or one of its variants
    steps: list[dict[str, Any]] = Field(max_length=12)


class ScreenClaim(Body):
    why: Literal["hidden", "elsewhere", "off"] | None = None


class ScreenResult(Body):
    lines: list[str] = Field(max_length=400)


class RetractBody(Body):
    revisions: list[int] = Field(min_length=1, max_length=1000)
    label: str = Field(min_length=1, max_length=200)


class TimelineBody(Body):
    every: str = "beat"
    start: FiniteFloat | None = Field(None, ge=0)
    end: FiniteFloat | None = Field(None, gt=0)
    track_ids: list[str] | None = None


class ToolBody(Body):
    nome: str
    codice: str | None = None     # senza, torna l'ultima versione che funzionava
    changes: dict[str, str] | None = None     # {what is there: what goes there}, instead of the whole code


class IdeaBody(Body):
    titolo: str
    dati: dict[str, Any] = Field(default_factory=dict)


class IdeaState(Body):
    stato: str


class HelperBody(Body):
    name: str
    description: str = ""
    instructions: str = ""
    can: str = "listen"
    model: str = ""
    author: Literal["user", "claude"] = "user"


class UseBody(Body):
    """Da dove (un salvato, o una traccia di un altro progetto), come, e su cosa. Di un insieme `fromTrack` è il pezzo, e `at` dove portare il suo tratto."""
    project_id: str
    how: Literal["copy", "sound"] = "copy"
    saved_id: str | None = None
    from_project: str | None = None
    from_track: str | None = None
    onto: str | None = None
    at: FiniteFloat | None = Field(None, ge=0)
    name: str = ""
    author: Literal["utente", "claude"] = "utente"


def _raw(data: bytes, status: int = 200) -> Response:
    return Response(data, status, media_type="application/json")


api = APIRouter(prefix="/api")


# --- progetti --------------------------------------------------------------------

@api.get("/projects")
def list_projects():
    return store.list_projects()


@api.post("/projects")
def create_project(body: NewProject):
    extra = {k: v for k, v in (body.model_extra or {}).items()}
    if forbidden := set(extra) & {"id", "parent", "tracks", "revision", "created", "updated", "duration"}:
        raise PlakError(lang.t("These cannot be set: {names}", names=", ".join(sorted(forbidden))))
    project = store.create(body.name, bpm=body.bpm, key=body.key, **extra)
    return _raw(store.get_json(project.id), 201)


@api.get("/projects/{project_id}")
def get_project(project_id: str):
    return _raw(store.get_json(project_id))


@api.delete("/projects/{project_id}")
def delete_project(project_id: str, request: Request):
    request.app.state.jobs.cancel_project(project_id)
    store.delete(project_id)
    return {"ok": True}


@api.post("/projects/{project_id}/restore")
def restore_project(project_id: str):
    return _raw(store.get_json(store.restore(project_id).id))


@api.post("/projects/{project_id}/duplicate")
def duplicate_project(project_id: str, body: NameBody | None = None):
    return _raw(store.get_json(store.duplicate(project_id, body.name if body else None).id), 201)


@api.post("/projects/{project_id}/fork")
def fork_project(project_id: str, body: ForkBody):
    fresh = store.fork(project_id, name=body.name, revision=body.revision, move=body.move, author=body.author)
    return _raw(store.get_json(fresh.id), 201)


@api.get("/projects/{project_id}/tree")
def tree(project_id: str):
    return store.tree(project_id)


@api.post("/projects/{project_id}/ops")
def apply_ops(project_id: str, body: OpsBody):
    return _raw(store.apply_json(project_id, body.ops, label=body.label, author=body.author))


@api.post("/projects/{project_id}/undo")
def undo(project_id: str):
    store.undo(project_id)
    return _raw(store.get_json(project_id))


@api.post("/projects/{project_id}/retract")
def retract(project_id: str, body: RetractBody):
    """Takes back only these changes, wherever they are in the history: what came after them stays."""
    if not store.retract(project_id, body.revisions, body.label):
        raise PlakError(lang.t("Those changes are no longer in the history"))
    return _raw(store.get_json(project_id))


@api.post("/projects/{project_id}/redo")
def redo(project_id: str):
    store.redo(project_id)
    return _raw(store.get_json(project_id))


@api.get("/projects/{project_id}/history")
def history(project_id: str):
    return store.history(project_id)


@api.get("/projects/{project_id}/assets/{asset_id}/pcm")
def pcm(project_id: str, asset_id: str, request: Request):
    """The bare float32 the engine reads. On disk it is FLAC: only the range asked for is decoded."""
    try:
        path = store.asset_path(project_id, asset_id)
    except NotFound:
        if asset_id in store.awaited(project_id):
            return JSONResponse({"error": lang.t("The tracks are not ready yet: rendering is taking too long")}, 503)
        raise
    return sound(request, assets.Sound(path.parent, asset_id), asset_id)


@api.get("/projects/{project_id}/assets/{asset_id}/peaks")
def peaks(project_id: str, asset_id: str, request: Request):
    path = store.asset_path(project_id, asset_id, ".peaks")
    return immutable(request, path, f"{asset_id}-peaks", "application/octet-stream")


@api.get("/projects/{project_id}/assets/{asset_id}")
def asset(project_id: str, asset_id: str):
    return store.asset_info(project_id, asset_id).json_dict()


@api.get("/projects/{project_id}/words")
def words(project_id: str, track: str | None = None, find: str = "") -> dict[str, Any]:
    """I versi cantati, se qualcuno li ha già ascoltati (lavoro `words`). `find`: dove si dicono parole simili; `cut`: dove la registrazione le dice ma il montaggio le ha tagliate."""
    from plak.music import lyrics
    from plak.remix import hear, joined

    project = store.get(project_id)
    known = [d for t in lyrics.singers(project, track) for c in t.clips if c.asset_id and (d := lyrics.known(c.asset_id))]
    verses = lyrics.sheet(project, track)
    return {"known": bool(known) and all(d.get("version") == lyrics.VERSION for d in known), "language": known[0]["language"] if known else "", "lines": verses, **({"found": lyrics.find(verses, find), "cut": [
        {"start": h["start"], "end": h["end"], "text": h["text"], "like": h["like"], "track": h["track"].name}
        for h in joined.sources(project, find, track) if not h["used"] and h["like"] >= hear.SAME][:3]} if find else {})}


@api.post("/projects/{project_id}/listen")
def listen(project_id: str, body: ListenBody):
    core_handlers.settle(store, project_id, timeout=300)
    project = store.get(project_id)
    known = {t.id for t in project.tracks}
    if missing := set(body.track_ids or ()) - known:
        raise NotFound(lang.t("Tracks not found: {missing}. Available: {tracks}", missing=", ".join(sorted(missing)),
                              tracks=", ".join(t.id + " (" + t.name + ")" for t in project.tracks)))
    end = project.duration if body.end is None else min(body.end, project.duration)
    if not 0 <= (body.start or 0) < end:
        raise PlakError(lang.t("Invalid range: the project runs from 0 to {end} s", end=f"{project.duration:.1f}"))
    return workers.call("plak.core.mixdown:listen", {
        "project": project.json_dict(), "start": body.start, "end": end, "track_ids": body.track_ids,
        "reference": _reference(project, body.compare_to),
    })


@api.post("/projects/{project_id}/loudness")
def loudness(project_id: str, body: LoudnessBody):
    """How loud some groups of tracks are together, and nothing else: a whole `listen` of a song with many tracks takes ten times as long."""
    core_handlers.settle(store, project_id, timeout=300)
    project = store.get(project_id)
    known, end = {t.id for t in project.tracks}, min(body.end, project.duration)
    if missing := {i for g in body.groups for i in g} - known:
        raise NotFound(lang.t("Tracks not found: {missing}. Available: {tracks}", missing=", ".join(sorted(missing)),
                              tracks=", ".join(t.id + " (" + t.name + ")" for t in project.tracks)))
    if not 0 <= body.start < end:
        raise PlakError(lang.t("Invalid range: the project runs from 0 to {end} s", end=f"{project.duration:.1f}"))
    return {"lufs": workers.call("plak.core.mixdown:loudness", {"project": project.json_dict(), "start": body.start, "end": end, "groups": body.groups})}


@api.post("/projects/{project_id}/timeline")
def timeline(project_id: str, body: TimelineBody):
    """The song step by step, every measure on the same steps: what `listen_back` shows with `every`."""
    import numpy as np

    from plak.music import frames

    core_handlers.settle(store, project_id, timeout=300)
    project = store.get(project_id)
    found = frames.read(project, body.start or 0.0, project.duration if body.end is None else min(body.end, project.duration), body.every, body.track_ids)
    if len(found["steps"]) > 200:
        raise PlakError(lang.t("Too many steps: at most {n}. Take a shorter stretch or a longer step", n=200))
    data = np.where(np.isnan(found["data"]), -1, found["data"]).round(2)
    return {"steps": found["steps"], "measures": frames.MEASURES, "mix": data[0].tolist(), "tracks": [{**x, "data": d.tolist()} for x, d in zip(found["tracks"], data[1:])]}


@api.get("/projects/{project_id}/piece")
def piece(project_id: str, start: FiniteFloat, end: FiniteFloat):
    """Un tratto breve del mix in wav: si fa sentire anche se sullo schermo c'è un altro progetto."""
    core_handlers.settle(store, project_id, timeout=300)
    project = store.get(project_id)
    end = min(end, project.duration)
    if not 0 <= start < end or end - start > 30:
        raise PlakError(lang.t("A range goes from 0 to {end} s and is at most 30 s long", end=f"{project.duration:.1f}"))
    path = paths.cache_dir() / f"export-{secrets.token_hex(8)}.wav"
    try:
        workers.call("plak.core.mixdown:write_piece", {"project": project.json_dict(), "start": start, "end": end, "path": str(path)})
        return Response(path.read_bytes(), media_type="audio/wav", headers={"Cache-Control": "private, max-age=600"})
    finally:
        path.unlink(missing_ok=True)


def _reference(project, wanted: str | dict[str, Any] | None) -> dict[str, Any] | None:
    if not wanted:
        return None
    if isinstance(wanted, dict):
        other = store.get(wanted["projectId"]) if wanted.get("projectId") else project
        return {"project": other.json_dict(), "trackIds": wanted.get("trackIds")}
    track = next((t for t in project.tracks if t.id == wanted or (wanted in ("original", "originale", "mix") and t.role == "mix")), None)
    if track is None:
        raise NotFound(lang.t("Cannot find “{name}” to compare with: give a track id or \"original\"", name=wanted))
    # il confronto si ascolta anche se la traccia è muta nel progetto
    copy = project.model_copy(update={"tracks": [t.model_copy(update={"mute": False}) if t is track else t for t in project.tracks]})
    return {"project": copy.json_dict(), "trackIds": [track.id]}


# --- salvati ---------------------------------------------------------------------

@api.get("/youtube")
def search_youtube(q: str = Query(min_length=1, max_length=200), limit: int = Query(8, ge=1, le=20)):
    from .media import importer

    return importer.cerca(q, limit)


@api.get("/saved")
def list_saved():
    return saved.listing()


@api.post("/saved")
def save_track(body: SaveBody):
    if body.pieces is not None:
        core_handlers.settle(store, body.project_id, timeout=300)
        return JSONResponse(saved.save_together(body.project_id, body.pieces, body.name, body.note or "", body.start, body.end), 201)
    if not body.track_id:
        raise PlakError(lang.t("Say which track to save, or the parts of a set"))
    return JSONResponse(saved.save(body.project_id, body.track_id, body.name, body.note), 201)


@api.post("/saved/use")
def use_saved(body: UseBody):
    return saved.use(body.project_id, body.how, body.saved_id, body.from_project, body.from_track, body.onto, body.name, body.author, body.at)


@api.get("/saved/{saved_id}")
def get_saved(saved_id: str):
    return saved.get(saved_id)


@api.get("/saved/{saved_id}/heard")
def hear_saved(saved_id: str):
    """Il momento di un insieme, com'era quando è stato salvato."""
    return FileResponse(saved.heard(saved_id), media_type="audio/mp4", headers={"Cache-Control": "private, no-cache"})


@api.delete("/saved/{saved_id}")
def remove_saved(saved_id: str):
    saved.remove(saved_id)
    return {"ok": True}


@api.post("/saved/{saved_id}/restore")
def restore_saved(saved_id: str):
    return saved.restore(saved_id)


# --- attrezzi e proposte -----------------------------------------------------------

@api.get("/attrezzi")
def list_tools():
    return scaffale.elenco()


@api.post("/attrezzi")
def save_tool(body: ToolBody):
    if body.changes is not None:
        return JSONResponse(scaffale.change(body.nome, body.changes), 201)
    return JSONResponse(scaffale.indietro(body.nome) if body.codice is None else scaffale.salva(body.nome, body.codice), 201)


@api.get("/attrezzi/{nome}")
def get_tool(nome: str):
    return scaffale.leggi(nome)


@api.delete("/attrezzi/{nome}")
def remove_tool(nome: str):
    scaffale.elimina(nome)
    return {"ok": True}


@api.post("/attrezzi/{nome}/restore")
def restore_tool(nome: str):
    return scaffale.ripristina(nome)


@api.get("/proposte")
def list_ideas():
    return proposte.elenco()


@api.post("/proposte")
def add_idea(body: IdeaBody):
    return JSONResponse(proposte.aggiungi(body.titolo, body.dati), 201)


@api.patch("/proposte/{quale}")
def mark_idea(quale: str, body: IdeaState):
    return proposte.segna(quale, body.stato)


@api.delete("/proposte/{quale}")
def remove_idea(quale: str):
    proposte.togli(quale)
    return {"ok": True}


# --- helpers ---------------------------------------------------------------------

@api.get("/helpers")
def list_helpers():
    return helpers.listing()


@api.post("/helpers")
def save_helper(body: HelperBody):
    return JSONResponse(helpers.save(**body.model_dump()), 201)


@api.delete("/helpers/{name}")
def remove_helper(name: str):
    return helpers.remove(name)


# --- spartito ---------------------------------------------------------------------

def _sheet(project_id: str, track_id: str, hands: str):
    from .music import sheet

    project = store.get(project_id)
    track = next((t for t in project.tracks if t.id == track_id), None)
    if track is None:
        raise NotFound(lang.t("Track “{id}” does not exist", id=track_id))
    return sheet, sheet.build(project, track, hands)


@api.get("/projects/{project_id}/tracks/{track_id}/sheet")
def get_sheet(project_id: str, track_id: str, hands: str = "both", small: bool = False):
    sheet, score = _sheet(project_id, track_id, hands)
    return {"title": score.title, "hands": score.hands, "pages": sheet.pages(score, small=small), "notes": score.notes, "bars": score.bars}


@api.get("/projects/{project_id}/tracks/{track_id}/sheet.musicxml")
def get_musicxml(project_id: str, track_id: str, hands: str = "both"):
    _, score = _sheet(project_id, track_id, hands)
    name = quote(f"{clean_name(score.title)}.musicxml")
    return Response(score.xml, media_type="application/vnd.recordare.musicxml+xml", headers={"content-disposition": f"attachment; filename*=UTF-8''{name}"})


# --- lavori ----------------------------------------------------------------------

@api.post("/jobs")
def submit_job(body: JobBody, request: Request):
    return JSONResponse(request.app.state.jobs.submit(body.type, body.params, body.project_id, body.chat).json_dict(), 202)


@api.get("/jobs")
def list_jobs(request: Request):
    return [j.json_dict() for j in request.app.state.jobs.list()]


@api.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request):
    return request.app.state.jobs.get(job_id).json_dict()


@api.delete("/jobs/{job_id}")
def cancel_job(job_id: str, request: Request):
    return request.app.state.jobs.cancel(job_id).json_dict()


# --- file --------------------------------------------------------------------------

@api.post("/upload")
def upload(file: UploadFile = File(...)):
    # solo l'ultimo pezzo del nome, mai un percorso
    name = Path((file.filename or "audio").replace("\\", "/")).name
    stem, suffix = clean_name(Path(name).stem, "audio"), Path(name).suffix[:12]
    folder = paths.cache_dir() / "uploads" / f"{time.time_ns():x}"
    folder.mkdir(parents=True)
    target = folder / (stem + (suffix if suffix[1:].isalnum() else ""))
    try:
        with open(target, "wb") as f:
            shutil.copyfileobj(file.file, f, 1 << 20)
    except BaseException:
        files.remove(folder, paths.cache_dir())
        raise
    if target.stat().st_size == 0:
        files.remove(folder, paths.cache_dir())
        raise PlakError(lang.t("The file is empty"))
    return {"path": str(target), "name": name, "size": target.stat().st_size}


def _export(file: str) -> Path:
    root = paths.exports_dir().resolve()
    path = (root / file).resolve() if "\x00" not in file else root
    if path == root or not path.is_relative_to(root) or not path.exists():
        raise NotFound(lang.t("“{file}” is not among the exports", file=file))
    return path


@api.post("/exports/{file:path}/reveal")
def reveal_export(file: str):
    subprocess.run(["/usr/bin/open", "-R", str(_export(file))], check=False, timeout=10)
    return {"ok": True}


@api.get("/exports/{file:path}")
def get_export(file: str):
    path = _export(file)
    if path.is_dir():
        raise PlakError(lang.t("This is a folder: open it from Finder"))
    return FileResponse(path, filename=path.name)


# --- strumenti -----------------------------------------------------------------------

@api.get("/instruments")
def list_instruments():
    catalog = _need("plak.instruments.catalog")
    return [i.json_dict() if hasattr(i, "json_dict") else i for i in catalog.list_instruments()]


@api.get("/instruments/{instrument_id}/preview")
def preview_instrument(instrument_id: str, request: Request, pitch: int = 60, phrase: int = 0):
    catalog = _need("plak.instruments.catalog")
    if not 0 <= pitch <= 127:
        raise PlakError(lang.t("“pitch” must be between 0 and 127"))
    try:
        found = catalog.get(instrument_id)
    except Exception:
        found = None
    if found is None:
        raise NotFound(lang.t("Instrument “{id}” does not exist", id=instrument_id))
    tag = hashlib.sha256(f"{instrument_id}|{pitch}|{bool(phrase)}|{core_render_version()}".encode()).hexdigest()[:24]
    path = paths.cache_dir() / "previews" / f"{tag}.wav"
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        workers.call("plak.core.preview:write_preview", {
            "instrument": instrument_id, "pitch": pitch, "phrase": bool(phrase), "path": str(path),
        }, affinity=instrument_id)
    return immutable(request, path, tag, "audio/wav")


def core_render_version() -> int:
    from .core.rendering import RENDER_VERSION

    return RENDER_VERSION


def _need(module: str):
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise Unavailable(unavailable(module), detail=detail_of(exc)) from None


class Unavailable(PlakError):
    status = 503


# --- dashboard ------------------------------------------------------------------------

@api.get("/ui")
async def get_ui(request: Request):
    return request.app.state.hub.get_ui()


@api.put("/ui")
async def put_ui(request: Request, state: dict[str, Any]):
    request.app.state.hub.set_ui(state)
    return {"ok": True}


COMMANDS = ("open", "play", "pause", "seek", "select", "loop", "sheet")


@api.post("/ui/command")
async def ui_command(request: Request, body: dict[str, Any]):
    if body.get("command") not in COMMANDS:
        raise PlakError(lang.t("Unknown command: {command}. Allowed: {names}", command=repr(body.get("command")), names=", ".join(COMMANDS)))
    hub: Hub = request.app.state.hub
    hub._push({**body, "type": "ui.command"})
    return {"ok": bool(hub.clients), "delivered": len(hub.clients)}


@api.post("/ui/screen")
async def ui_screen(request: Request, body: ScreenBody):
    """Moves Claude's arrow in the window in front, and answers with what it found. `why` says when no window could."""
    hub: Hub = request.app.state.hub
    if not hub.clients:
        return {"why": "none"}

    async def gone() -> None:
        while (await request.receive())["type"] != "http.disconnect":
            pass

    room = await run_in_threadpool(_room, body.project_id) if body.project_id else None
    return await request.app.state.screen.run(hub._push, {"projectId": body.project_id, "room": room, "steps": body.steps}, gone)


@api.post("/ui/screen/{ident}/claim")
async def claim_screen(request: Request, ident: str, body: ScreenClaim):
    return {"go": request.app.state.screen.claim(ident, body.why)}


@api.post("/ui/screen/{ident}")
async def answer_screen(request: Request, ident: str, body: ScreenResult):
    return {"ok": request.app.state.screen.answer(ident, body.model_dump())}


def _room(project_id: str) -> str:
    from plak.agent import store as talks

    return talks.room(project_id)


@api.post("/ask")
async def ask(request: Request, body: AskBody):
    """Fa una domanda a chi ascolta e aspetta. `answer` è null se non arriva; `open` è falso se non c'è nessuna finestra."""
    if body.end <= body.start or body.end - body.start > 30:
        raise PlakError(lang.t("The range to play is at most 30 s long and ends after it starts"))
    chat = body.chat_id or body.project_id
    for wanted in {chat, body.project_id}:
        await run_in_threadpool(store.get_json, wanted)     # se non esiste lo dice
    if not request.app.state.hub.clients:
        return {"open": False, "answer": None}

    async def gone() -> None:
        while (await request.receive())["type"] != "http.disconnect":
            pass

    shown = body.model_dump(by_alias=True, exclude={"chat_id"})
    return {"open": True, "answer": await request.app.state.asks.put(chat, shown, gone, await run_in_threadpool(_room, chat))}


@api.get("/ask")
async def current_ask(request: Request, projectId: str):  # noqa: N803 (nome del contratto)
    return {"ask": request.app.state.asks.current(await run_in_threadpool(_room, projectId))}


@api.post("/ask/{ask_id}")
async def answer_ask(request: Request, ask_id: str, body: AnswerBody):
    request.app.state.asks.answer(ask_id, body.choice)
    return {"ok": True}


@api.get("/disk")
def disk(request: Request):
    return pulizia.spazio(store, occupato=request.app.state.jobs.busy())


@api.post("/disk/clean")
def clean_disk(request: Request):
    """La pulizia chiesta da qualcuno: le stesse regole, con una scorta di rese più piccola."""
    return {"liberati": request.app.state.pulizia.fai(tieni=pulizia.RESE_POCHE, occupato=request.app.state.jobs.busy())}


@api.delete("/disk/trash")
def empty_trash():
    """Only from the dashboard, after the user has confirmed: Claude has no tool that gets here."""
    return {"freed": pulizia.svuota(store)}


@api.get("/models")
def list_models():
    from . import downloads

    return downloads.listing()


@api.delete("/models/{model}")
def remove_model(request: Request, model: str):
    from . import downloads

    if request.app.state.jobs.busy():
        raise PlakError(lang.t("Plak is working and may need this model: try again when it is done"))
    return {"freed": downloads.remove(model)}


@api.get("/health")
async def health(request: Request):
    gaps = dict(request.app.state.missing)      # capability → (modulo che manca, dettaglio tecnico)
    if "neural" not in gaps:  # il modulo c'è sempre, il modello si installa a parte
        from plak.neural import client

        if lack := client.missing():
            gaps["neural"] = ("plak.neural.handlers", f"missing {lack}")
    return {
        "ok": True, "version": VERSION, "pid": os.getpid(), "language": lang.language(),
        "capabilities": {name: name not in gaps for name in (*MODULES, "agent", "engine")},
        "missing": {name: unavailable(module) for name, (module, _) in gaps.items()},      # la lingua può cambiare a demone acceso
        "detail": {name: detail for name, (_, detail) in gaps.items()}, "jobs": sorted(jobs.REGISTRY),
    }


@api.get("/settings")
def get_settings():
    return {"language": lang.language(), "languages": lang.LANGUAGES}


@api.put("/settings")
def put_settings(body: dict[str, Any]):
    if body.get("language") not in lang.LANGUAGES:
        raise PlakError(lang.t("Unknown language. Choose one of: {names}", names=", ".join(lang.LANGUAGES)))
    lang.choose(body["language"])
    return get_settings()


@api.api_route("/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
async def unknown(rest: str):
    raise NotFound(lang.t("{path} does not exist", path=f"/api/{rest}"))


# --- montaggio ----------------------------------------------------------------------------

def _load_modules(app: FastAPI) -> dict[str, tuple[str, str | None]]:
    """Importa i pezzi degli altri moduli. Chi manca non ferma l'avvio: lo dice /api/health."""
    missing: dict[str, tuple[str, str | None]] = {}  # (modulo, tecnico)
    for capability, module in MODULES.items():
        try:
            importlib.import_module(module)
        except Exception as exc:
            missing[capability] = (module, detail_of(exc))
            log.warning("%s not available: %s", module, exc)
    try:
        module = importlib.import_module("plak.agent.router")
        app.include_router(module.router)
    except Exception as exc:
        missing["agent"] = ("plak.agent", detail_of(exc))
        log.warning("chat not available: %s", exc)
    try:
        native = importlib.import_module("plak.core.engine_native")
        ready = getattr(native, "available", None)
        if callable(ready) and not ready():
            missing["engine"] = ("plak.core.engine_native", "native library not built")
    except Exception as exc:
        missing["engine"] = ("plak.core.engine_native", detail_of(exc))
    return missing


def _answering() -> bool:
    """Claude sta rispondendo in una chat."""
    try:
        from .agent.router import chat
    except ImportError:
        return False
    return bool(chat.active())


def _playing(ui: dict[str, Any]) -> bool:
    return bool(ui.get("playing") and ui["connected"])


def create_app(*, port: int | None = None, renderer: Renderer | None = None) -> FastAPI:
    port = port or int(os.environ.get("PLAK_PORT") or 4888)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.hub.start()
        try:
            pulizia.avvio()
        except OSError:
            log.exception("could not clean up work files")
        store.renderer = renderer or Renderer(store)
        app.state.jobs = jobs.JobManager(store)
        store.busy = app.state.jobs.busy
        from . import downloads
        from .instruments.conversion import Conversion

        hub = app.state.hub
        store.watched = lambda: hub.ui.get("projectId") if hub.clients else None
        busy = lambda: app.state.jobs.busy() or _answering() or store.renderer is not None and store.renderer.busy()  # noqa: E731
        playing = lambda: _playing(hub.get_ui())  # noqa: E731
        # Two things are made smaller while Plak is quiet, the audio and the instrument samples: never both at once.
        app.state.pulizia = pulizia.Pulizia(store, lambda: busy() or conversion.working, playing, lambda: downloads.renew(lambda: busy() or playing()))
        conversion = Conversion(lambda: busy() or playing() or app.state.pulizia.al_lavoro)
        threading.Thread(target=app.state.pulizia.avvia, name="pulizia", daemon=True).start()
        try:
            yield
        finally:
            conversion.stop()
            app.state.hub.stop()
            app.state.pulizia.ferma()
            app.state.jobs.shutdown()
            store.renderer.close()
            store.renderer = None
            store.flush()
            if renderer is None:
                await run_in_threadpool(workers.close)
            await run_in_threadpool(app.state.jobs.settle, 2)
            store.flush()       # ciò che i lavori hanno rimesso a posto fermandosi

    app = FastAPI(title="Plak", version=VERSION, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.hub = Hub()
    app.state.asks = Asks()
    app.state.screen = Screen()
    app.state.missing = _load_modules(app)
    app.include_router(api)

    @app.websocket("/ws")
    async def ws(socket: WebSocket):
        await app.state.hub.serve(socket)

    @app.get("/{path:path}", include_in_schema=False)
    def static(path: str):
        found = dashboard(path)
        if found is None:
            if path in ("", "index.html"):
                return Response(lang.t("The dashboard is not built yet: cd web && npm run build"), 503, media_type="text/plain; charset=utf-8")
            raise NotFound(lang.t("{path} does not exist", path=f"/{path}"))
        return found

    _errors(app)
    app.add_middleware(NoStore)     # niente gzip: su questo Mac comprimere costa più che trasmettere
    app.add_middleware(LocalOnly, ports=tuple({4888, 5188, port}))
    return app


def _errors(app: FastAPI) -> None:
    def answer(text: str, status: int, detail: str | None = None) -> JSONResponse:
        return JSONResponse({"error": text, **({"detail": detail} if detail else {})}, status)

    @app.exception_handler(PlakError)
    async def known(_: Request, exc: PlakError):
        if exc.detail:
            log.warning("%s (%s)", exc, exc.detail)
        return answer(readable(exc), exc.status, exc.detail)

    @app.exception_handler(HTTPException)
    async def http(_: Request, exc: HTTPException):
        said = {404: mark("Not found##page"), 405: mark("Method not allowed")}.get(exc.status_code)
        return answer(lang.t(said) if said else str(exc.detail), exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError):
        fields = [".".join(str(p) for p in e["loc"][1:]) or "body" for e in exc.errors()]
        return answer(lang.t("Invalid request"), 422, f"check {', '.join(dict.fromkeys(fields))}")

    @app.exception_handler(Exception)
    async def broken(_: Request, exc: Exception):
        return answer(readable(exc), 500, detail_of(exc))
