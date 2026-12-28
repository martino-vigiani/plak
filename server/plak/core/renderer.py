"""Resa in background delle clip midi e dell'audio trasposto o stirato.

Lo store dice quali rese mancano a ogni progetto (`request`); qui si decide l'ordine. Prima ciò che è
stato appena toccato, per ultime le tracce mute. Una resa superata da una modifica più nuova non parte.
"""
from __future__ import annotations

import itertools
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from . import assets, paths, pulizia
from .errors import detail_of, readable
from .models import Note
from .rendering import RenderSpec
from .store import Store, renders_dir
from .workers import workers

log = logging.getLogger("plak.renderer")
TOUCHED = 2        # fino a tante rese nuove insieme sono «la clip che si sta toccando», non un cambio di tempo
BURST = 0.3        # modifiche alla stessa clip più vicine di così sono una raffica…
SETTLE = 0.06      # …e si aspetta questo silenzio prima di rendere

Run = Callable[[RenderSpec, Path, bool], None]  # l'ultimo: priorità bassa


@dataclass(slots=True)
class _Task:
    spec: RenderSpec
    clips: set[str]
    order: tuple[int, int]   # (muta, -turno): il più piccolo passa per primo
    ready_at: float
    low: bool = False


class Renderer:
    def __init__(self, store: Store, run: Run | None = None, threads: int | None = None):
        self.store = store
        self._run = run or run_in_worker
        self._wanted: dict[str, dict[str, _Task]] = {}
        self._running: dict[str, set[str]] = {}
        self._touched: dict[str, float] = {}
        self._turns = itertools.count(1)
        self._cond = threading.Condition()
        self._closed = False
        self._done = 0
        # un posto resta libero per anteprime, ascolti ed esportazioni
        threads = threads or max(1, paths.threads() - 1)
        self._threads = [threading.Thread(target=self._work, name=f"render-{i}", daemon=True) for i in range(threads)]
        for t in self._threads:
            t.start()

    def request(self, project_id: str, wanted: list[tuple[str, RenderSpec, int]]) -> None:
        """Le rese che mancano al progetto adesso. Sostituisce la richiesta precedente."""
        with self._cond:
            old = self._wanted.get(project_id, {})
            now, turn = time.monotonic(), next(self._turns)
            tasks: dict[str, _Task] = {}
            for clip_id, spec, muted in wanted:
                task = tasks.get(spec.asset_id)
                if task:
                    task.clips.add(clip_id)
                    task.order = min(task.order, (muted, task.order[1]))
                    continue
                known = old.get(spec.asset_id)
                if known:
                    tasks[spec.asset_id] = _Task(spec, {clip_id}, (muted, known.order[1]), known.ready_at)
                    continue
                burst = now - self._touched.get(clip_id, -1e9) < BURST
                self._touched[clip_id] = now
                tasks[spec.asset_id] = _Task(spec, {clip_id}, (muted, -turn), now + SETTLE if burst else now)
            fresh = [t for k, t in tasks.items() if k not in old]
            for task in tasks.values():
                if fresh:  # chi aspettava da prima cede il passo a ciò che si tocca ora
                    task.low = task not in fresh or len(fresh) > TOUCHED or bool(task.order[0])
                else:
                    task.low = old[task.spec.asset_id].low
            if tasks:
                self._wanted[project_id] = tasks
            else:
                self._wanted.pop(project_id, None)
            if len(self._touched) > 2000:
                self._touched = {k: v for k, v in self._touched.items() if now - v < BURST}
            self._cond.notify_all()

    def wait(self, project_id: str, timeout: float = 600, cancelled: Callable[[], bool] | None = None) -> bool:
        """Aspetta che il progetto non abbia più rese in corso."""
        end = time.monotonic() + timeout
        with self._cond:
            while project_id in self._wanted:
                left = end - time.monotonic()
                if left <= 0 or self._closed or (cancelled and cancelled()):
                    return False
                self._cond.wait(min(left, 0.2 if cancelled else left))
        return True

    def busy(self) -> bool:
        with self._cond:
            return bool(self._wanted or self._running)

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    # --- interno -----------------------------------------------------------------

    def _next(self) -> tuple[str, _Task] | None:
        """Il prossimo da rendere; aspetta se non c'è nulla. None alla chiusura."""
        while not self._closed:
            now = time.monotonic()
            best: tuple[str, _Task] | None = None
            soonest = None
            for project_id, tasks in self._wanted.items():
                for task in tasks.values():
                    if task.spec.asset_id in self._running:
                        continue
                    if task.ready_at > now:
                        soonest = min(soonest or 1e18, task.ready_at)
                        continue
                    # una clip non occupa più di due posti con versioni superate
                    if any(sum(c in r for r in self._running.values()) >= 2 for c in task.clips):
                        continue
                    if best is None or task.order < best[1].order:
                        best = (project_id, task)
            if best:
                return best
            self._cond.wait(None if soonest is None else max(0.001, soonest - now))
        return None

    def _work(self) -> None:
        while True:
            with self._cond:
                found = self._next()
                if found is None:
                    return
                project_id, task = found
                asset_id = task.spec.asset_id
                self._running[asset_id] = task.clips
            error = None
            try:
                if not assets.exists(renders_dir(), asset_id):
                    self._run(task.spec, self.store.asset_folder(project_id), task.low)
            except Exception as exc:
                if self._closed:
                    return
                log.warning("render %s failed: %s (%s)", asset_id, exc, detail_of(exc))
                error = readable(exc)
            with self._cond:
                owners = [p for p, tasks in self._wanted.items() if asset_id in tasks]
            for owner in owners:
                try:
                    self.store.finish_render(owner, asset_id, error)
                except Exception:
                    log.exception("render %s not recorded in %s", asset_id, owner)
            with self._cond:
                self._running.pop(asset_id, None)
                for owner in owners:
                    # di norma l'ha già tolta finish_render, con la sua nuova request
                    tasks = self._wanted.get(owner)
                    if tasks and tasks.pop(asset_id, None) and not tasks:
                        del self._wanted[owner]
                self._done += 1
                tidy = self._done % 20 == 0
                self._cond.notify_all()
            if tidy:
                pulizia.rese()


def run_in_worker(spec: RenderSpec, source: Path, low: bool) -> None:
    workers.call(
        "plak.core.renderer:render_spec",
        {"kind": spec.kind, "payload": spec.payload, "asset_id": spec.asset_id, "source": str(source)},
        affinity=spec.payload.get("instrument") or "stretch", low=low,
    )


def render_spec(kind: str, payload: dict[str, Any], asset_id: str, source: str) -> None:
    """Gira nel processo di lavoro: produce l'audio e lo mette in cache."""
    if kind == "midi":
        audio = play(payload["instrument"], payload["notes"], payload["params"])
    else:
        from plak.instruments.stretch import process

        original = np.array(assets.read_pcm(Path(source), payload["asset"]))
        audio = process(
            original, semitones=payload["semitones"], ratio=payload["ratio"], preserve_formants=payload["formants"]
        )
        audio = _exact(assets.as_stereo(audio), round(len(original) * payload["ratio"]))
    assets.write_asset(renders_dir(), asset_id, audio)


def play(instrument: str, notes: list[list[float]], params: dict[str, Any] | None = None) -> np.ndarray:
    """`notes`: [[pitch, start, duration, velocity]]. The sound, with the tail after the last note."""
    from plak.instruments.render import render_notes

    written = [Note(pitch=p, start=s, duration=d, velocity=v) for p, s, d, v in notes]
    return render_notes(instrument, written, max(n.start + n.duration for n in written), params or None)


def _exact(audio: np.ndarray, frames: int) -> np.ndarray:
    """La durata deve essere quella promessa, o le tracce si sfasano tra loro."""
    if len(audio) >= frames:
        return audio[:frames]
    return np.concatenate([audio, np.zeros((frames - len(audio), 2), np.float32)])
