"""Lavori lunghi: registro degli handler, coda, avanzamento, annullamento.

Gli handler sono funzioni sincrone eseguite in un thread. Quelli `heavy` girano uno alla volta.
"""
from __future__ import annotations

import inspect
import logging
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import wait as wait_for
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from . import events, paths
from .errors import NotFound, PlakError, detail_of, readable
from .files import append_line, json_line, read_json, write_atomic
from .lang import mark, t
from .models import Job

log = logging.getLogger("plak.jobs")
KEEP = 60             # lavori finiti ricordati
EVENT_GAP = 0.1       # al massimo 10 eventi al secondo per lavoro
INTERRUPTED = mark("Interrupted: Plak closed while this was running")


class JobError(PlakError):
    """Errore atteso di un lavoro, con testo per l'utente."""


class JobCancelled(Exception):
    pass


@dataclass(frozen=True)
class Handler:
    fn: Callable[..., dict[str, Any] | None]
    heavy: bool


REGISTRY: dict[str, Handler] = {}


def job(name: str, heavy: bool = False):
    """Registra un handler: `fn(ctx, **params) -> dict`."""
    def register(fn: Callable[..., dict[str, Any] | None]):
        REGISTRY[name] = Handler(fn, heavy)
        return fn
    return register


class JobContext:
    """Quello che un handler può fare mentre lavora."""

    def __init__(self, job: Job, store: Any, manager: "JobManager | None" = None):
        self.job, self.store, self._manager = job, store, manager
        self._stop = threading.Event()

    @property
    def project_id(self) -> str | None:
        return self.job.project_id

    @project_id.setter
    def project_id(self, value: str) -> None:
        """Per i lavori che creano il progetto: da qui in poi la dashboard sa a chi appartengono."""
        self.job.project_id = value
        if self._manager:  # su disco subito: dopo una chiusura brusca si sa quale progetto è rimasto a metà
            self._manager._changed(self.job, force=True, save=True)

    def progress(self, value: float, message: str | None = None) -> None:
        """0..1 e testo per l'utente. Non torna mai indietro. Solleva se il lavoro è annullato."""
        self.check()
        value = min(1.0, max(self.job.progress, float(value)))
        said = message is not None and message != self.job.message
        self.job.progress = value
        if message is not None:
            self.job.message = message
        if self._manager:
            self._manager._changed(self.job, force=said)

    def cancelled(self) -> bool:
        return self._stop.is_set()

    def check(self) -> None:
        if self._stop.is_set():
            raise JobCancelled

    def alone(self, work: Callable[[], Any], stop: Callable[[], bool] | None = None) -> Any:
        """For a light job that needs a large model once: `work` runs in the queue of the heavy jobs, so two models never compute together.
        No heavy job waits for a light one, so this cannot lock up. `stop`: give up if it has not started yet."""
        return self._manager.alone(work, lambda: self.cancelled() or bool(stop and stop())) if self._manager else work()


class JobManager:
    def __init__(self, store: Any):
        self.store = store
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._contexts: dict[str, JobContext] = {}
        self._lock = threading.RLock()
        self._sent: dict[str, float] = {}
        self._late: dict[str, threading.Timer] = {}
        self._file, self._lines = paths.home() / "jobs.jsonl", 0
        self._closing = False
        self._heavy = ThreadPoolExecutor(1, thread_name_prefix="job-heavy")
        self._light = ThreadPoolExecutor(4, thread_name_prefix="job")
        self._restore()

    # --- API -----------------------------------------------------------------

    def submit(self, kind: str, params: dict[str, Any] | None = None, project_id: str | None = None, chat: str | None = None) -> Job:
        handler = REGISTRY.get(kind)
        if handler is None:
            raise JobError(t("This feature is not available yet"),
                           detail=f"unknown job “{kind}”; available: {', '.join(sorted(REGISTRY)) or 'none'}")
        params = dict(params or {})
        if project_id is None and isinstance(params.get("projectId"), str):
            project_id = params["projectId"]
        arguments = _bind(kind, handler.fn, params)
        if project_id is not None:
            self.store.get_json(project_id)  # 404 subito se non esiste
        item = Job(type=kind, project_id=project_id, chat=chat, params=params, message=t("Queued"))
        ctx = JobContext(item, self.store, self)
        with self._lock:
            self._jobs[item.id] = item
            self._contexts[item.id] = ctx
            self._forget()
        self._changed(item, force=True, save=True)
        (self._heavy if handler.heavy else self._light).submit(self._run, ctx, handler, arguments)
        return item.model_copy()

    def list(self) -> list[Job]:
        with self._lock:
            return [j.model_copy() for j in reversed(self._jobs.values())]

    def get(self, job_id: str) -> Job:
        with self._lock:
            if job_id not in self._jobs:
                raise NotFound(t("Job “{id}” does not exist", id=job_id))
            return self._jobs[job_id].model_copy()

    def cancel(self, job_id: str) -> Job:
        with self._lock:
            item = self._jobs.get(job_id)
            if item is None:
                raise NotFound(t("Job “{id}” does not exist", id=job_id))
            ctx = self._contexts.get(job_id)
            if ctx and item.status in ("queued", "running"):
                ctx._stop.set()
                if item.status == "queued":
                    self._finish(item, "cancelled", message=t("Cancelled##job"))
                else:
                    item.message = t("Canceling…")
                    self._changed(item, force=True)
            return item.model_copy()

    def cancel_project(self, project_id: str) -> None:
        for item in self.list():
            if item.project_id == project_id and item.status in ("queued", "running"):
                self.cancel(item.id)

    def busy(self) -> bool:
        with self._lock:
            return any(j.status in ("queued", "running") for j in self._jobs.values())

    def wait(self, job_id: str, timeout: float = 60) -> Job:
        end = time.monotonic() + timeout
        while (item := self.get(job_id)).status in ("queued", "running") and time.monotonic() < end:
            time.sleep(0.01)
        return item

    def alone(self, work: Callable[[], Any], stop: Callable[[], bool]) -> Any:
        future = self._heavy.submit(work)
        while not wait_for([future], timeout=0.2).done:
            if stop() and future.cancel():
                raise JobCancelled
        return future.result()

    def shutdown(self) -> None:
        with self._lock:
            self._closing = True
            for ctx in self._contexts.values():
                ctx._stop.set()
            for timer in self._late.values():
                timer.cancel()
        self._heavy.shutdown(wait=False, cancel_futures=True)
        self._light.shutdown(wait=False, cancel_futures=True)

    def settle(self, timeout: float) -> None:
        """Dopo `shutdown`: dà a chi stava lavorando il tempo di togliere ciò che aveva lasciato a metà e di chiudere i suoi processi."""
        end = time.monotonic() + timeout
        while any(c.job.status == "running" for c in list(self._contexts.values())) and time.monotonic() < end:
            time.sleep(0.02)

    # --- esecuzione -------------------------------------------------------------

    def _run(self, ctx: JobContext, handler: Handler, arguments: dict[str, Any]) -> None:
        item = ctx.job
        with self._lock:
            if item.status != "queued":
                return
            item.status, item.message = "running", t("Starting")
        self._changed(item, force=True)  # su disco vale come «in coda»: dopo una chiusura brusca è comunque interrotto
        try:
            result = handler.fn(ctx, **arguments)
            # un annullamento arrivato a lavoro finito non butta via il risultato
            self._finish(item, "done", result=result or {}, progress=1.0, message=t("Done##job"))
        except JobCancelled:
            self._finish(item, "cancelled", message=t("Cancelled##job"))
        except Exception as exc:
            if ctx.cancelled():
                self._finish(item, "cancelled", message=t("Cancelled##job"))
                return
            log.exception("job %s (%s) failed", item.type, item.id)
            self._finish(item, "error", error=readable(exc), detail=detail_of(exc), message=t("Failed##job"))

    def _finish(self, item: Job, status: str, **fields: Any) -> None:
        with self._lock:
            for name, value in fields.items():
                setattr(item, name, value)
            item.status = status
            self._contexts.pop(item.id, None)
        # fermato dallo spegnimento, non da chi lo usa: al prossimo avvio risulta interrotto
        self._changed(item, force=True, save=status == "done" or not self._closing)

    # --- eventi e disco -----------------------------------------------------------

    def _changed(self, item: Job, *, force: bool = False, save: bool = False) -> None:
        with self._lock:
            now = time.monotonic()
            wait = EVENT_GAP - (now - self._sent.get(item.id, 0))
            if not force and wait > 0:
                # l'ultimo valore arriva comunque, anche se il lavoro poi tace
                if item.id not in self._late:
                    timer = threading.Timer(wait, self._flush, (item,))
                    timer.daemon = True
                    self._late[item.id] = timer
                    timer.start()
                return
            self._sent[item.id] = now
            if timer := self._late.pop(item.id, None):
                timer.cancel()
            events.publish({"type": "job", "job": item.json_dict()})
            if save:
                try:
                    append_line(self._file, item.json_dict())
                    self._lines += 1
                    if self._lines > 5 * KEEP:
                        self._rewrite()
                except OSError as exc:  # disco pieno: il lavoro va avanti (o finisce in errore), non resta appeso
                    log.warning("job list not saved: %s", exc)

    def _flush(self, item: Job) -> None:
        with self._lock:
            if self._late.pop(item.id, None):
                self._changed(item, force=True)

    def _forget(self) -> None:
        done = [i for i, j in self._jobs.items() if j.status not in ("queued", "running")]
        for job_id in done[:max(0, len(self._jobs) - KEEP)]:
            del self._jobs[job_id]
            self._sent.pop(job_id, None)

    def _restore(self) -> None:
        """`jobs.jsonl` ha una riga per ogni volta che un lavoro nasce o finisce: vale l'ultima di ognuno."""
        old = paths.home() / "jobs.json"    # fino a dicembre 2026 era un elenco solo, riscritto intero ogni volta
        lines = read_json(old, []) or []
        with suppress(FileNotFoundError):
            lines += self._file.read_bytes().split(b"\n")
        for raw in lines:
            try:
                item = Job.model_validate(raw) if isinstance(raw, dict) else Job.model_validate_json(raw)
            except ValueError:
                continue
            if item.status in ("queued", "running"):
                item.status, item.error, item.message = "error", t(INTERRUPTED), t("Failed##job")
            self._jobs[item.id] = item
        self._forget()
        if not lines:
            return
        try:
            self._rewrite()
            old.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("job list not rewritten: %s", exc)

    def _rewrite(self) -> None:
        write_atomic(self._file, b"".join(json_line(j.json_dict()) for j in self._jobs.values()))
        self._lines = len(self._jobs)


def _bind(kind: str, fn: Callable[..., Any], params: dict[str, Any]) -> dict[str, Any]:
    """Accoppia i parametri JSON (camelCase) alla firma dell'handler, che può usare camelCase o snake_case."""
    signature = list(inspect.signature(fn).parameters.values())[1:]
    names = {p.name: p for p in signature if p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)}
    free = any(p.kind is p.VAR_KEYWORD for p in signature)
    out: dict[str, Any] = {}
    for key, value in params.items():
        snake = re.sub(r"(?<!^)([A-Z])", r"_\1", key).lower()
        if key in names:
            out[key] = value
        elif snake in names:
            out[snake] = value
        elif free:
            out[key] = value
        elif key != "projectId":  # sta già in ctx.project_id
            raise JobError(t("{kind}: unknown parameter “{name}”. Allowed: {names}", kind=kind, name=key, names=", ".join(map(_camel, names)) or t("none##parameters")))
    missing = [_camel(n) for n, p in names.items() if p.default is p.empty and n not in out]
    if missing:
        raise JobError(t("{kind}: missing {names}", kind=kind, names=", ".join(missing)))
    return out


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(w.title() for w in rest)
