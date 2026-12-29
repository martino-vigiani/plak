"""Progetti su disco, operazioni atomiche, annullamento, eventi.

Ogni progetto è una cartella: `history.jsonl` (il giornale: ogni modifica ci finisce subito), `project.json` (lo stato,
riscritto ogni tanto), `assets/`. Lo stato in memoria è immutabile: ogni modifica ne produce uno nuovo che condivide i pezzi
non toccati. Un lock per progetto mette in fila utente, Claude e rese in background.
"""
from __future__ import annotations

import gc
import json
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any, Literal, Protocol

import numpy as np
from pydantic import ValidationError

from . import assets, events, files, lang, paths
from .cover import allowed, is_web_page
from .errors import NotFound, OpError, explain
from .files import write_atomic
from .history import History, patched
from .lang import mark
from .models import Asset, Clip, Parent, Project, new_id
from .ops import apply_ops
from .rendering import RenderSpec, needs_render, spec_for

log = logging.getLogger("plak.store")
Author = Literal["utente", "claude", "sistema"]

_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_ASSET_REF = re.compile(rb'"(ast_[A-Za-z0-9_-]+)"')
HIDDEN = "prova_"           # progetti finti su cui si provano gli attrezzi: esistono per qualche secondo e non si elencano
KEEP_LOADED = 6             # progetti tenuti in memoria
IDLE = 600                  # quelli che nessuno guarda da tanto se ne vanno
FLUSH = 60                  # secondi fra una modifica e la riscrittura di project.json: intanto vale il giornale
ORPHAN_AGE = 3600           # un asset appena scritto può non essere ancora in una clip


class RenderQueue(Protocol):
    def request(self, project_id: str, wanted: list[tuple[str, RenderSpec, int]]) -> None: ...


class _Entry:
    """Un progetto caricato."""

    def __init__(self, folder: Path, project: Project, history: History):
        self.folder, self.project, self.history = folder, project, history
        self.lock = threading.RLock()
        self.dead = False
        self.dirty = False      # project.json è indietro rispetto al giornale
        self.used = time.monotonic()
        self.brief: tuple[int, dict[str, Any]] | None = None
        self.json = b""
        self.durations: dict[str, float | None] = {}
        self.specs: dict[int, tuple[Clip, str, RenderSpec | None]] = {}
        self.failed: dict[str, str] = {}


def renders_dir() -> Path:
    folder = paths.cache_dir() / "renders"
    folder.mkdir(exist_ok=True)
    return folder


def trash_dir() -> Path:
    folder = paths.projects_dir() / ".trash"
    if folder.is_symlink():
        raise OpError(lang.t("The Plak trash is a link to another folder: not using it"))
    folder.mkdir(exist_ok=True)
    return folder


class Store:
    def __init__(self) -> None:
        self._entries: OrderedDict[str, _Entry] = OrderedDict()
        self._lock = threading.RLock()
        self.renderer: RenderQueue | None = None
        self.busy: Callable[[], bool] = lambda: False   # c'è un lavoro in corso: l'audio che ha appena fatto può non essere ancora in una clip
        self._timer: threading.Timer | None = None
        self._due = 0.0
        self._swept: dict[str, tuple[int, int]] = {}    # com'erano i progetti chiusi già guardati
        self.watched: Callable[[], str | None] = lambda: None       # the project on the screen right now, even if nobody touches it

    # --- lettura ---------------------------------------------------------------

    def list_projects(self) -> list[dict[str, Any]]:
        from .summary import summary, with_songs

        out = []
        for folder in paths.projects_dir().iterdir():
            if not folder.name.startswith(HIDDEN) and (folder / "project.json").exists():
                try:
                    out.append(self._unsaved(folder) or summary(folder))
                except Exception:
                    log.exception("unreadable project: %s", folder)
        return sorted(with_songs(out), key=lambda s: s["updated"], reverse=True)

    def _unsaved(self, folder: Path) -> dict[str, Any] | None:
        """Il riassunto di un progetto il cui `project.json` è indietro. None se è a posto."""
        from .summary import describe

        entry = self._entries.get(str(folder))
        if entry is None and _ahead(folder):     # chiuso di colpo: si riapplica il giornale
            with self._open(folder.name) as entry:
                pass
        if entry is None or not entry.dirty:
            return None
        project = entry.project     # immutabile: non serve il lucchetto
        if entry.brief is None or entry.brief[0] != project.revision:
            entry.brief = project.revision, describe(folder, project)
        return entry.brief[1]

    def get(self, project_id: str) -> Project:
        """Una copia: si può modificare senza toccare lo store."""
        return Project.model_validate_json(self.get_json(project_id))

    def get_json(self, project_id: str) -> bytes:
        with self._open(project_id) as e:
            return e.json

    def history(self, project_id: str) -> list[dict[str, Any]]:
        with self._open(project_id) as e:
            return e.history.public()

    def steps(self, project_id: str, since: int) -> list[tuple[str, Project, Project]]:
        """The changes made after revision `since` and not undone, newest first: who made each, the project before and after it."""
        with self._open(project_id) as e:
            out, after = [], e.project
            for x in reversed(e.history.entries[:e.history.position]):
                if x["revision"] <= since:
                    break
                before = patched(after, [x["undo"]])
                out.append((x["author"], before, after))
                after = before
        return out

    # --- scrittura -------------------------------------------------------------

    def create(self, name: str, bpm: float = 120, key: str = "", **fields: Any) -> Project:
        try:
            project = Project.model_validate({"name": (name or "").strip() or lang.t("Untitled"), "bpm": bpm, "key": key, **fields})
        except ValidationError as exc:
            raise OpError(explain(exc, lang.t("Project"))) from None
        cover = project.source.thumbnail
        if cover and not allowed(cover):
            log.warning("thumbnail not allowed, project created without it: %s", project.id)
            project.source.thumbnail = None
        if project.source.url and not is_web_page(project.source.url):
            raise OpError(lang.t("“source.url” must be an http or https address"))
        folder = paths.projects_dir() / _safe(project.id)
        if folder.exists():
            raise OpError(lang.t("Project “{id}” already exists", id=project.id))
        (folder / "assets").mkdir(parents=True)
        entry = _Entry(folder, project, History(folder / "history.jsonl"))
        with entry.lock:
            self._commit(entry, project, author="sistema", label=lang.t("New project"))
        with self._lock:
            self._entries[str(folder)] = entry
            self._evict(keep=entry)
        events.publish({"type": "projects"})
        return self.get(project.id)

    def apply(
        self, project_id: str, ops: list[dict[str, Any]], *, label: str = "", author: Author = "utente", record: bool = True,
    ) -> Project:
        """`record=False`: la modifica entra nel progetto ma non nell'annullamento. Serve a chi costruisce il progetto
        (l'importazione): un ⌘Z appena dopo non deve smontarlo."""
        self.apply_json(project_id, ops, label=label, author=author, record=record)
        return self.get(project_id)

    def apply_json(
        self, project_id: str, ops: list[dict[str, Any]], *, label: str = "", author: Author = "utente", record: bool = True,
    ) -> bytes:
        """Come `apply`, ma restituisce il JSON già pronto (per l'API)."""
        if author not in ("utente", "claude", "sistema"):
            raise OpError(lang.t("Unknown author “{author}”: utente, claude or sistema", author=author))
        with self._open(project_id) as e:
            new = apply_ops(e.project, ops, lambda a: self._asset_duration(e, a))
            old = e.project
            self._retry_failed(e, new)
            self._commit(e, new, author=author, label=label or _default_label(ops), record=record)
            data = e.json
        if (old.name, old.bpm, old.key, old.source) != (new.name, new.bpm, new.key, new.source):
            events.publish({"type": "projects"})
        return data

    def undo(self, project_id: str) -> Project:
        self._travel(project_id, "undo")
        return self.get(project_id)

    def redo(self, project_id: str) -> Project:
        self._travel(project_id, "redo")
        return self.get(project_id)

    def _travel(self, project_id: str, way: Literal["undo", "redo"]) -> None:
        with self._open(project_id) as e:
            entry = e.history.peek(way)
            if entry is None:
                raise OpError(lang.t("Nothing to undo") if way == "undo" else lang.t("Nothing to redo"))
            new = patched(e.project, [entry[way]])
            said = mark("Undone: {label}") if way == "undo" else mark("Redone: {label}")
            self._commit(e, new, author=entry["author"], label=lang.t(said, label=entry["label"]), move=way)

    def retract(self, project_id: str, revisions: list[int], label: str) -> bool:
        """Toglie le modifiche `revisions`, lasciate da un lavoro che si è fermato a metà. Se sono le ultime si torna al punto di
        prima; se nel frattempo ne sono arrivate altre, quelle restano e il passo indietro è una voce sua."""
        with self._open(project_id) as e:
            done, wanted = e.history.entries[:e.history.position], set(revisions)
            mine = [i for i, x in enumerate(done) if x["revision"] in wanted]
            if not mine:
                return False
            new, last = patched(e.project, [done[i]["undo"] for i in reversed(mine)]), mine == list(range(mine[0], len(done)))
            self._commit(e, new, author="sistema", label=label, record=not last, jump=mine[0] if last else None)
        return True

    def delete(self, project_id: str) -> None:
        """Sposta il progetto nel cestino di Plak, da cui `restore` lo riporta per qualche giorno."""
        with self._open(project_id) as e:
            if not project_id.startswith(HIDDEN):   # quelli finti spariscono anche dal cestino
                self._save(e)
            target = trash_dir() / project_id
            if os.path.lexists(target) and not files.remove(target, paths.projects_dir()):
                raise OpError(lang.t("The project cannot be deleted: the Plak trash is not accessible"))
            os.utime(e.folder, follow_symlinks=False)   # da adesso contano i giorni; prima di spostarlo, o chiudendosi qui in mezzo arriverebbe nel cestino già scaduto
            e.folder.rename(target)
            e.dead = True
            with self._lock:
                self._entries.pop(str(e.folder), None)
        if self.renderer:
            self.renderer.request(project_id, [])
        events.publish({"type": "project.removed", "id": project_id})
        events.publish({"type": "projects"})

    def restore(self, project_id: str) -> Project:
        source = trash_dir() / _safe(project_id)
        target = paths.projects_dir() / project_id
        if not source.exists() or target.exists():
            raise NotFound(lang.t("Project “{id}” is not in the trash", id=project_id))
        source.rename(target)
        events.publish({"type": "projects"})
        return self.get(project_id)

    def duplicate(self, project_id: str, name: str | None = None) -> Project:
        with self._open(project_id) as e:
            fresh = e.project.model_copy(update={
                "id": new_id("prj"), "name": name or lang.t("{name} (copy)", name=e.project.name),
                "created": time.time(), "updated": time.time(), "revision": 0, "parent": None,
            })
            self._branch(e, fresh)
        events.publish({"type": "projects"})
        return self.get(fresh.id)

    # --- varianti -----------------------------------------------------------------

    def fork(
        self, project_id: str, *, name: str = "", revision: int | None = None, move: bool = False, author: Author = "utente",
    ) -> Project:
        """Apre una variante: un progetto nuovo che ricorda da dove parte.

        `move=False`: parte da com'è adesso, o da com'era subito dopo la modifica `revision` (0 = prima di tutte).
        `move=True`: la modifica `revision` (se manca, l'ultima) e quelle dopo passano nella variante, che parte
        dal punto prima; il progetto di partenza torna a quel punto. Lì ⇧⌘Z le riporta, nella variante ⌘Z le toglie.
        Una modifica già annullata si può spostare lo stesso: il progetto di partenza non cambia."""
        # prima del lock del progetto: l'elenco ne apre altri
        family = self.family(project_id)
        with self._open(project_id) as e:
            entries, now = e.history.entries, e.history.position
            if move:
                if revision is None:
                    base = now - 1
                    if base < 0:
                        raise OpError(lang.t("There is no change to move into a new variant"))
                else:
                    base = self._place(e, revision)
                last = now if base < now else base + 1
                if base > now:
                    raise OpError(lang.t("This change builds on others undone before it: start from the first of those"))
            elif revision is None:
                base = last = now
            else:
                base = last = 0 if revision == 0 else self._place(e, revision) + 1
            state = e.project
            if last < now:
                state = patched(state, [x["undo"] for x in reversed(entries[last:now])])
            elif last > now:
                state = patched(state, [x["redo"] for x in entries[now:last]])
            before = entries[base - 1] if base else None
            at = time.time()
            fresh = state.model_copy(update={
                "id": new_id("prj"), "name": name.strip()[:200] or _variant_name(entries[base:last] if move else [], family),
                "created": at, "updated": at, "revision": last - base,
                "parent": Parent(
                    id=e.project.id, revision=before["revision"] if before else 0, label=before["label"] if before else "",
                    song=e.project.parent.song if e.project.parent else e.project.name, time=at),
            })
            folder = self._branch(e, fresh, e.history.renumbered(base, last))
            if move and base < now:
                try:
                    self._commit(e, patched(e.project, [x["undo"] for x in reversed(entries[base:now])]),
                                 author=author, label=lang.t("Moved to “{name}”", name=fresh.name), jump=base)
                except BaseException:
                    files.remove(folder, paths.projects_dir())  # o tutto o niente: la modifica non resta in due posti
                    raise
        events.publish({"type": "projects"})
        return self.get(fresh.id)

    def family(self, project_id: str) -> list[dict[str, Any]]:
        """I riassunti del progetto, della sua radice e di tutte le varianti, dalla più vecchia. Una variante
        la cui madre non c'è più fa da radice."""
        known = {p["id"]: p for p in self.list_projects()}
        if project_id not in known:
            raise NotFound(lang.t("Project “{id}” does not exist", id=project_id))
        root, seen = project_id, {project_id}
        while (parent := known[root].get("parent")) and parent["id"] in known and parent["id"] not in seen:
            root = parent["id"]
            seen.add(root)
        out, todo = [], [root]
        while todo:
            current = todo.pop()
            out.append(known.pop(current))
            todo += [p["id"] for p in known.values() if (p.get("parent") or {}).get("id") == current and p["id"] not in todo]
        return sorted(out, key=lambda p: ((p.get("parent") or {}).get("time", 0) if p["id"] != root else -1))

    def tree(self, project_id: str) -> list[dict[str, Any]]:
        """L'albero: ogni strada con le sue modifiche."""
        out = []
        for p in self.family(project_id):
            try:
                steps = self.history(p["id"])
            except (NotFound, OpError):
                continue  # eliminata o rovinata nel frattempo
            out.append({"id": p["id"], "name": p["name"], "parent": p.get("parent"), "updated": p["updated"], "steps": steps})
        return out

    def _place(self, e: _Entry, revision: int) -> int:
        place = e.history.find(revision)
        if place is None:
            raise OpError(lang.t("This change is no longer in the history"))
        return place

    def _branch(self, e: _Entry, fresh: Project, journal: bytes = b"") -> Path:
        """Scrive `fresh` come progetto nuovo, con l'audio che serve a lui e al suo giornale."""
        folder = paths.projects_dir() / fresh.id
        data = fresh.model_dump_json(by_alias=True).encode()
        try:
            (folder / "assets").mkdir(parents=True)
            for asset_id in _refs(data) | _refs(journal):
                if assets.exists(e.folder / "assets", asset_id):
                    assets.link(e.folder / "assets", folder / "assets", asset_id)
            if journal:
                write_atomic(folder / "history.jsonl", journal)
            write_atomic(folder / "project.json", data)  # per ultimo: finché manca, il progetto non esiste
        except BaseException:
            files.remove(folder, paths.projects_dir())
            raise
        return folder

    # --- asset -------------------------------------------------------------------

    def add_asset(self, project_id: str, audio: np.ndarray) -> Asset:
        folder = self.asset_folder(project_id)
        try:
            return assets.write_asset(folder, new_id("ast"), audio)
        except FileNotFoundError:  # eliminato mentre si scriveva: la sua cartella non si ricrea
            raise NotFound(lang.t("Project “{id}” does not exist", id=project_id)) from None

    def asset_folder(self, project_id: str) -> Path:
        folder = paths.projects_dir() / _safe(project_id)
        if not (folder / "project.json").exists():
            raise NotFound(lang.t("Project “{id}” does not exist", id=project_id))
        return folder / "assets"

    def asset_path(self, project_id: str, asset_id: str, suffix: str = ".json") -> Path:
        """Un file dell'asset; l'audio si apre da lì (`assets.Sound`, `parent`). Le rese tolte dal progetto si trovano ancora nella cache.
        A render put aside with its project (`rest`) still has its waveform."""
        if not _ID.match(asset_id):
            raise NotFound(lang.t("Audio “{id}” does not exist", id=asset_id))
        for folder in (self.asset_folder(project_id), renders_dir()):
            if assets.exists(folder, asset_id) or suffix == ".peaks" and (folder / (asset_id + suffix)).exists():
                return folder / (asset_id + suffix)
        raise NotFound(lang.t("Audio “{id}” does not exist in project “{project}”", id=asset_id, project=project_id))

    def asset_info(self, project_id: str, asset_id: str) -> Asset:
        path = self.asset_path(project_id, asset_id, ".json")
        info = assets.load_info(path.parent, asset_id)
        if info is None:
            raise NotFound(lang.t("Audio “{id}” is damaged", id=asset_id))
        return info

    def read_asset(self, project_id: str, asset_id: str, start: int = 0, frames: int | None = None) -> np.ndarray:
        """PCM in sola lettura, `start` e `frames` in frame: si legge e si tiene in memoria solo quel tratto."""
        return assets.read_pcm(self.asset_path(project_id, asset_id).parent, asset_id, start, frames)

    def _asset_duration(self, e: _Entry, asset_id: str) -> float | None:
        if asset_id not in e.durations:
            info = assets.load_info(e.folder / "assets", asset_id) if _ID.match(asset_id) else None
            if info is None or info.id != asset_id:     # il disco trova «AST_1» anche se si chiama «ast_1», la pulizia no
                return None
            e.durations[asset_id] = info.duration
        return e.durations[asset_id]

    # --- rese in background --------------------------------------------------------

    def finish_render(self, project_id: str, asset_id: str, error: str | None = None) -> None:
        """La resa `asset_id` è in cache (o è fallita): aggiorna le clip che la aspettano, senza voce di undo."""
        try:
            with self._open(project_id) as e:
                if error:
                    e.failed[asset_id] = error
                if any(self._spec_id(e, t, c) == asset_id for t in e.project.tracks for c in t.clips):
                    self._commit(e, e.project.model_copy(), author="sistema", label="", quiet=True)
        except NotFound:
            pass  # progetto cancellato mentre si rendeva

    def pending(self, project_id: str) -> list[str]:
        with self._open(project_id) as e:
            return [c.id for t in e.project.tracks for c in t.clips if c.render_status == "pending"]

    def awaited(self, project_id: str) -> set[str]:
        """The renders on their way. A project left alone for days gives its own back when it is opened, which is what happens here."""
        with self._open(project_id) as e:
            return {i for t in e.project.tracks for c in t.clips if c.render_status == "pending"
                    for i in (c.render_asset_id, self._spec_id(e, t, c)) if i}

    def render_errors(self, project_id: str) -> dict[str, str]:
        with self._open(project_id) as e:
            return {
                c.id: e.failed.get(self._spec_id(e, t, c) or "", lang.t("rendering failed"))
                for t in e.project.tracks for c in t.clips if c.render_status == "error"
            }

    def _retry_failed(self, e: _Entry, new: Project) -> None:
        """Una resa fallita si ritenta quando qualcuno tocca di nuovo la clip."""
        if e.failed:
            same = {id(c) for t in e.project.tracks for c in t.clips}
            for t in new.tracks:
                for c in t.clips:
                    if id(c) not in same and c.render_status == "error":
                        e.failed.pop(self._spec_id(e, t, c) or "", None)

    def _spec_id(self, e: _Entry, track, clip) -> str | None:
        spec = self._spec(e, track, clip)
        return spec.asset_id if spec else None

    def _spec(self, e: _Entry, track, clip) -> RenderSpec | None:
        if not needs_render(track, clip):
            return None
        context = f"{track.instrument}|{track.role}|{json.dumps(track.instrument_params, sort_keys=True)}"
        known = e.specs.get(id(clip))
        if known and known[0] is clip and known[1] == context:
            return known[2]
        spec = spec_for(track, clip)
        e.specs[id(clip)] = (clip, context, spec)
        return spec

    def _derive(self, e: _Entry, project: Project) -> list[tuple[str, RenderSpec, int]]:
        """Allinea renderAssetId/renderStatus al contenuto. Restituisce le rese che mancano."""
        folder = e.folder / "assets"
        missing: list[tuple[str, RenderSpec, int]] = []
        specs: dict[int, tuple[Clip, str, RenderSpec | None]] = {}
        tracks = []
        for track in project.tracks:
            clips = []
            for clip in track.clips:
                spec = self._spec(e, track, clip)
                asset_id, status = clip.render_asset_id, "ready"
                if spec is None:
                    asset_id = None
                elif self._available(folder, spec.asset_id):
                    asset_id = spec.asset_id
                elif spec.asset_id in e.failed:
                    status = "error"
                else:
                    status = "pending"
                    missing.append((clip.id, spec, 1 if track.mute or clip.muted else 0))
                if (asset_id, status) != (clip.render_asset_id, clip.render_status):
                    known = e.specs.get(id(clip))
                    clip = clip.model_copy(update={"render_asset_id": asset_id, "render_status": status})
                    if known:
                        specs[id(clip)] = (clip, known[1], known[2])
                elif id(clip) in e.specs:
                    specs[id(clip)] = e.specs[id(clip)]
                clips.append(clip)
            changed = any(a is not b for a, b in zip(clips, track.clips))
            tracks.append(track.model_copy(update={"clips": clips}) if changed else track)
        project.tracks = tracks
        e.specs = specs
        return missing

    def _available(self, folder: Path, asset_id: str) -> bool:
        if assets.exists(folder, asset_id):
            return True
        if assets.exists(renders_dir(), asset_id):
            try:
                assets.link(renders_dir(), folder, asset_id)
            except FileNotFoundError:
                return False    # tolta dalla cache in questo istante: si rifà
            if used := assets.audio_path(folder, asset_id):
                os.utime(used)      # usata adesso: per ultima fuori dalla cache
            return True
        return False

    # --- interno ---------------------------------------------------------------------

    def _commit(
        self, e: _Entry, new: Project, *, author: Author, label: str,
        record: bool = False, move: Literal["undo", "redo"] | None = None, jump: int | None = None, quiet: bool = False,
    ) -> None:
        """Unico punto in cui lo stato cambia. La modifica è salva quando la sua riga è nel giornale; ciò che il giornale
        non racconta (`record=False`) riscrive subito `project.json`."""
        missing = self._derive(e, new)
        new.revision = e.project.revision + 1
        if not quiet:
            new.updated = time.time()
        data = new.model_dump_json(by_alias=True).encode()
        if record:
            e.history.append(e.project, new, label=label, author=author)
        elif move:
            e.history.move(move, new)
        elif jump is not None:
            e.history.jump(jump, new)
        elif quiet:
            with suppress(OSError):     # disco pieno: si ricalcola al prossimo caricamento
                e.history.mark(new)
        else:
            write_atomic(e.folder / "project.json", data, sync=True)
        e.project, e.json, e.dirty = new, data, bool(record or move or jump is not None or quiet)
        if e.dirty:
            _outrun(e.folder)
        if e.history.full():
            self._save(e)
        self._arm()
        # `travel`: si è tornati indietro o avanti nello storico, non è una modifica nuova da poter annullare
        about = {"type": "project", "author": author, "label": label, "travel": bool(move) or jump is not None}
        message = {**about, "id": new.id, "revision": new.revision}
        head = json.dumps(about, ensure_ascii=False).encode()
        events.publish({**message, "_json": head[:-1] + b',"project":' + data + b"}"})
        if self.renderer:
            self.renderer.request(new.id, missing)

    def _save(self, e: _Entry) -> None:
        """Porta `project.json` al passo col giornale. Se non riesce non si perde niente: si riproverà."""
        if not e.dirty and not e.history.broken:
            return
        try:
            write_atomic(e.folder / "project.json", e.json, sync=True)
            e.dirty = False
            e.history.compact(e.project.revision)
            _align(e.folder)
        except OSError as exc:
            log.warning("%s: project.json not rewritten, the journal holds: %s", e.folder.name, exc)

    def flush(self) -> None:
        """Riscrive i `project.json` rimasti indietro: prima di spegnersi, e per chi legge i file da fuori."""
        for e in list(self._entries.values()):
            with e.lock:
                if not e.dead:
                    self._save(e)

    def _arm(self) -> None:
        """Un timer solo, che c'è finché c'è qualcosa in memoria."""
        with self._lock:
            if not self._entries:
                return
            due = time.monotonic() + FLUSH
            if not any(e.dirty for e in self._entries.values()):
                due = max(due, min(e.used for e in self._entries.values()) + IDLE)
            if self._timer:
                if self._due <= due:
                    return
                self._timer.cancel()
            self._due, self._timer = due, threading.Timer(due - time.monotonic(), self._tidy)
            self._timer.daemon = True
            self._timer.start()

    def _tidy(self) -> None:
        with self._lock:
            self._timer = None
        self.flush()
        with self._lock:
            before = len(self._entries)
            self._evict(idle=True)
            left = before - len(self._entries)
        if left:
            gc.collect()    # senza, Python tiene per sé quasi tutta la memoria appena liberata
        self._arm()

    @contextmanager
    def _open(self, project_id: str):
        """Il progetto caricato, con il suo lock preso."""
        folder = paths.projects_dir() / _safe(project_id)
        while True:
            with self._lock:
                entry = self._entries.get(str(folder))
                if entry is None:
                    entry = self._load(folder)
                    self._entries[str(folder)] = entry
                    self._evict(keep=entry)
                    self._arm()
                self._entries.move_to_end(str(folder))
                entry.used = time.monotonic()
            with entry.lock:
                if entry.dead:
                    continue
                yield entry
                return

    def _evict(self, keep: _Entry | None = None, idle: bool = False) -> None:
        for key, entry in list(self._entries.items()):
            if idle and time.monotonic() - entry.used < IDLE:
                continue
            if not idle and len(self._entries) <= KEEP_LOADED:
                return
            if entry is keep or not entry.lock.acquire(blocking=False):
                continue
            try:
                if not any(c.render_status == "pending" for t in entry.project.tracks for c in t.clips):
                    self._save(entry)
                    _opened(entry.folder)
                    entry.dead = True
                    del self._entries[key]
            finally:
                entry.lock.release()

    def _load(self, folder: Path) -> _Entry:
        path = folder / "project.json"
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise NotFound(lang.t("Project “{id}” does not exist", id=folder.name)) from None
        try:
            project = Project.model_validate_json(data)
        except ValidationError as exc:
            raise OpError(lang.t("Project “{name}” is damaged: {error}", name=folder.name, error=explain(exc))) from None
        history = History(folder / "history.jsonl")
        saved, project = project.revision, history.load(project)
        entry = _Entry(folder, project, history)
        # un progetto di prima dei segnaposti esce intero lo stesso
        entry.json = data if project.revision == saved and b'"markers":' in data else project.model_dump_json(by_alias=True).encode()
        entry.dirty = project.revision != saved
        (folder / "assets").mkdir(exist_ok=True)
        if history.broken:
            with suppress(OSError):     # chi volesse recuperarlo a mano trova le righe com'erano, e il loro audio
                os.link(history.path, folder / f"history.{history.path.stat().st_mtime_ns}.jsonl")
        self._sweep(entry)
        # Rese interrotte da una chiusura brusca: si rimettono in coda adesso.
        entry.project = fresh = project.model_copy()
        missing = self._derive(entry, fresh)
        if fresh.tracks != project.tracks:      # non è una modifica: a ogni caricamento si ricalcola
            entry.json = fresh.model_dump_json(by_alias=True).encode()
        if history.broken:
            self._save(entry)
        elif not entry.dirty and _ahead(folder):
            _align(folder)
        if self.renderer and missing:
            self.renderer.request(project.id, missing)
        _opened(folder)
        return entry

    def _sweep(self, e: _Entry) -> None:
        if not self.busy():
            _orphans(e.folder / "assets", _refs(e.json) | e.history.refs(_ASSET_REF) | _named(e.folder, "history.*.jsonl"), time.time())

    def sweep_closed(self, now: float, dry: bool = False) -> list[os.stat_result]:
        """L'audio orfano dei progetti che non sono in memoria: gli altri si guardano a ogni caricamento. Restituisce com'era ciò che ha tolto."""
        gone: list[os.stat_result] = []
        for folder in paths.projects_dir().iterdir():
            if folder.is_symlink() or folder.name.startswith((HIDDEN, ".")):
                continue
            with self._lock:        # nessuno lo carica mentre si guarda
                try:
                    if str(folder) in self._entries or _ahead(folder):
                        continue
                    seen = (folder / "assets").stat().st_mtime_ns, (folder / "project.json").stat().st_mtime_ns
                    if self._swept.get(folder.name) == seen:
                        continue
                    data = (folder / "project.json").read_bytes()
                    Project.model_validate_json(data)       # rovinato: non può dire quale audio serve
                    # nel giornale ci sono anche le voci più vecchie dell'annullamento: nel dubbio si tiene
                    found, young = _orphans(folder / "assets", _refs(data) | _named(folder, "history*.jsonl"), now, dry)
                    gone += found
                    if not young and not dry:
                        self._swept[folder.name] = (folder / "assets").stat().st_mtime_ns, seen[1]
                except (OSError, ValidationError):
                    continue
        return gone


    def rest(self, now: float, age: float, dry: bool = False) -> list[os.stat_result]:
        """Puts aside the played notes of the projects nobody has opened for `age` seconds, and of the saved items of that age: opening
        the project makes them again, bit for bit, in a few seconds. The waveforms stay, so meanwhile everything looks as it was.
        Stretched or transposed audio stays too: it takes 10 s per song, for 25 MB a project. Returns what the files were like."""
        gone: list[os.stat_result] = []
        saved = paths.home() / "salvati"
        for base, state in ((paths.projects_dir(), "project.json"), (saved, "salvato.json")):
            if base.is_symlink() or not base.is_dir():
                continue
            for folder in base.iterdir():
                if folder.is_symlink() or folder.name.startswith((HIDDEN, ".")) or folder.name == self.watched():
                    continue
                with self._lock:        # nessuno lo carica mentre si guarda
                    try:
                        if now - folder.stat().st_mtime < age or str(folder) in self._entries or _ahead(folder):
                            continue
                        here = {p.stem for p in (folder / "assets").glob("ast_r*") if p.suffix in assets.AUDIO}
                        if not here:
                            continue
                        data = json.loads((folder / state).read_bytes())
                        project = Project.model_validate(data if state == "project.json" else data["project"])
                        for asset_id in here & _remade(project):
                            for path in (folder / "assets" / (asset_id + s) for s in assets.AUDIO):
                                if path.exists():
                                    s = path.lstat()
                                    if dry or files.remove(path, base):
                                        gone.append(s)
                    except (OSError, ValueError, KeyError):
                        continue        # rovinato: non può dire che cosa si rifà
        return gone


def _remade(project: Project) -> set[str]:
    """The played notes that come out identical today: the recipe gives the same id, and the instrument is there."""
    from plak.instruments import catalog

    out = set()
    for track in project.tracks:
        if track.kind == "midi" and track.instrument and catalog.installato(track.instrument):
            out |= {c.render_asset_id for c in track.clips if (spec := spec_for(track, c)) and spec.asset_id == c.render_asset_id}
    return out


def _opened(folder: Path) -> None:
    """The date of the folder says when the project was last in use, even if nothing changed."""
    with suppress(OSError):
        os.utime(folder)


def _orphans(folder: Path, reachable: set[str], now: float, dry: bool = False) -> tuple[list[os.stat_result], bool]:
    """Toglie gli asset che né lo stato né l'annullamento possono più raggiungere. Le rese superate non sono nel giornale, e si rifanno.
    Restituisce com'erano, e se ne ha lasciato qualcuno perché è troppo recente per giudicare."""
    gone, young = [], False
    for path in folder.iterdir():
        try:
            if not path.name.startswith(("ast_", ".ast_")):
                continue
            if not path.name.endswith(".tmp") and path.stem in reachable:
                continue
            if now - files.changed(path) < ORPHAN_AGE:
                young = True
            else:
                s = path.lstat()
                if dry or files.remove(path, paths.projects_dir()):
                    gone.append(s)
        except OSError:
            log.warning("could not clean up %s", path)
    return gone, young


def _ahead(folder: Path) -> bool:
    """Il giornale ha righe più nuove di `project.json`."""
    try:
        return (folder / "history.jsonl").stat().st_mtime_ns > (folder / "project.json").stat().st_mtime_ns
    except FileNotFoundError:
        return False


def _outrun(folder: Path) -> None:
    """Riga nuova: il giornale deve sembrare più avanti anche se nel frattempo l'orologio è tornato indietro."""
    if not _ahead(folder):
        with suppress(OSError):
            when = (folder / "project.json").stat().st_mtime_ns + 1
            os.utime(folder / "history.jsonl", ns=(when, when))


def _align(folder: Path) -> None:
    """Giornale riscritto o senza novità: non deve sembrare più avanti dello stato."""
    if _ahead(folder):
        when = (folder / "project.json").stat().st_mtime_ns
        os.utime(folder / "history.jsonl", ns=(when, when))


def _variant_name(moved: list[dict[str, Any]], family: list[dict[str, Any]]) -> str:
    """Una modifica sola dà il suo nome alla variante; se no si conta."""
    taken = {p["name"] for p in family}
    if len(moved) == 1 and (label := moved[0]["label"].strip()) and len(label) <= 60 and label not in taken:
        return label
    n = 1
    while {lang.t("Variant {n}", n=n), f"Variante {n}", f"Variant {n}"} & taken:    # it
        n += 1
    return lang.t("Variant {n}", n=n)


def _safe(project_id: str) -> str:
    if not isinstance(project_id, str) or not _ID.match(project_id):
        raise NotFound(lang.t("Project “{id}” does not exist", id=project_id))
    return project_id


def _refs(data: bytes) -> set[str]:
    return {m.decode() for m in _ASSET_REF.findall(data)}


def _named(folder: Path, journals: str) -> set[str]:
    return {i for path in folder.glob(journals) for i in _refs(path.read_bytes())}


_LABELS = {
    "project.setTempo": mark("Tempo"), "project.transpose": mark("Transpose"), "track.add": mark("New track"),
    "marker.add": mark("Marker"), "marker.update": mark("Marker"), "marker.remove": mark("Marker removed"),
    "track.remove": mark("Track removed"), "track.update": mark("Track"), "clip.split": mark("Split"), "notes.set": mark("Notes"),
    "notes.edit": mark("Notes"), "effect.add": mark("New effect"), "effect.update": mark("Effect"), "effect.remove": mark("Effect removed"),
    "master.update": mark("Master"), "automation.set": mark("Automation"),
}


def _default_label(ops: list[dict[str, Any]]) -> str:
    return lang.t(_LABELS.get(ops[0].get("op", ""), mark("Change")))


store = Store()
