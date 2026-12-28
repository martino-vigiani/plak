"""Processi di lavoro per il calcolo audio, così il demone resta leggero e reattivo.

`workers.call("modulo:funzione", {...})` esegue la funzione in un processo a parte e ne restituisce il
risultato. I processi restano caldi (campioni già in memoria) e si chiudono da soli dopo un po' di quiete.
Se il demone muore, il canale si chiude e il processo esce.
"""
from __future__ import annotations

import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from multiprocessing.connection import Connection
from typing import Any

from . import paths
from .errors import PlakError
from .lang import t

log = logging.getLogger("plak.workers")
# Il parallelismo è tra processi: dentro ognuno le librerie numeriche usano un core solo.
ONE_CORE = {name: "1" for name in (
    "PLAK_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
    "NUMBA_NUM_THREADS", "RAYON_NUM_THREADS", "ORT_NUM_THREADS",
)}
IDLE_SECONDS = 60.0
MAX_RSS = 3 << 30  # oltre questa memoria il processo non si riusa


class WorkerError(PlakError):
    status = 500


class WorkerCancelled(Exception):
    pass


class _Worker:
    def __init__(self) -> None:
        ours, theirs = socket.socketpair()
        os.set_inheritable(theirs.fileno(), True)
        self.process = subprocess.Popen(
            [sys.executable, "-m", "plak.core.worker_main", str(theirs.fileno())],
            pass_fds=(theirs.fileno(),), stdin=subprocess.DEVNULL, env={**os.environ, **ONE_CORE},
            start_new_session=True,
        )
        theirs.close()
        self.pipe = Connection(ours.detach())
        self.affinity: str | None = None
        self.free_since = time.monotonic()

    def kill(self) -> None:
        """Il processo e ciò che ha avviato (l'ffmpeg di un'esportazione)."""
        if self.process.poll() is None:
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(self.process.pid, signal.SIGKILL)

    def close(self, kill: bool = False) -> None:
        self.pipe.close()  # il processo vede la fine del canale ed esce
        if kill:
            self.kill()
        try:
            self.process.wait(3)
        except subprocess.TimeoutExpired:
            self.kill()
            self.process.wait()


class Workers:
    def __init__(self, limit: int | None = None, idle: float = IDLE_SECONDS):
        self.limit, self.idle = limit or paths.threads(), idle
        self._free: list[_Worker] = []
        self._busy: set[_Worker] = set()
        self._count = 0
        self._cond = threading.Condition()
        self._timer: threading.Timer | None = None
        self._closed = False

    def call(
        self, target: str, arguments: dict[str, Any] | None = None, *, affinity: str | None = None, low: bool = False,
        progress: Callable[[float, str | None], None] | None = None, cancelled: Callable[[], bool] | None = None,
    ) -> Any:
        """Esegue `target` ("modulo:funzione") in un processo. Se la funzione ha il parametro `progress`,
        le chiamate tornano qui. Se `cancelled()` diventa vero il processo viene chiuso subito.
        `low` lo fa girare a bassa priorità: per ciò che l'utente non sta aspettando."""
        worker = self._take(affinity)
        healthy = False
        try:
            worker.pipe.send((target, arguments or {}, progress is not None, low))
            while True:
                if cancelled and cancelled():
                    raise WorkerCancelled
                if not worker.pipe.poll(0.1 if cancelled else None):
                    continue
                kind, value = worker.pipe.recv()
                if kind == "progress":
                    if progress:
                        progress(*value)
                    continue
                healthy = value["rss"] < MAX_RSS
                if kind == "error":
                    raise WorkerError(value["message"], detail=value["detail"])
                return value["result"]
        except (EOFError, ConnectionError, BrokenPipeError):
            code = worker.process.poll()
            raise WorkerError(t("Audio processing stopped unexpectedly"), detail=f"process exited, code {code}") from None
        finally:
            self._give(worker, healthy)

    def _take(self, affinity: str | None) -> _Worker:
        with self._cond:
            while True:
                if self._closed:
                    raise WorkerError(t("Plak is closing"))
                if self._free:
                    # meglio chi ha già caricato lo stesso strumento, altrimenti l'ultimo usato
                    same = [w for w in self._free if affinity and w.affinity == affinity]
                    worker = same[-1] if same else self._free[-1]
                    if same or self._count >= self.limit or worker.affinity is None or affinity is None:
                        self._free.remove(worker)
                        break
                if self._count < self.limit:
                    worker = None
                    self._count += 1
                    break
                self._cond.wait()
        if worker is None:
            try:
                worker = _Worker()
            except BaseException:
                with self._cond:
                    self._count -= 1
                    self._cond.notify()
                raise
        if affinity:
            worker.affinity = affinity
        with self._cond:
            self._busy.add(worker)
            if self._closed:  # chiusura arrivata mentre il processo partiva
                worker.kill()
        return worker

    def _give(self, worker: _Worker, healthy: bool) -> None:
        with self._cond:
            self._busy.discard(worker)
            if healthy and not self._closed:
                worker.free_since = time.monotonic()
                self._free.append(worker)
                self._cond.notify()
                self._arm()
                return
        worker.close(kill=True)
        with self._cond:
            self._count -= 1
            self._cond.notify()

    def _arm(self) -> None:
        if self._timer is None and self._free:
            wait = max(0.05, self.idle - (time.monotonic() - min(w.free_since for w in self._free)))
            self._timer = threading.Timer(wait, self._reap)
            self._timer.daemon = True
            self._timer.start()

    def _reap(self) -> None:
        with self._cond:
            self._timer = None
            now = time.monotonic()
            old = [w for w in self._free if now - w.free_since >= self.idle]
            for w in old:
                self._free.remove(w)
            self._count -= len(old)
            self._cond.notify_all()
            self._arm()
        for w in old:
            w.close()

    def close(self) -> None:
        with self._cond:
            self._closed = True
            free, self._free = self._free, []
            self._count -= len(free)
            for w in self._busy:
                w.kill()  # chi aspettava riceve un errore, e nessun processo resta orfano
            if self._timer:
                self._timer.cancel()
            self._cond.notify_all()
        for w in free:
            w.close()


workers = Workers()
