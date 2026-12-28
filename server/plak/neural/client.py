"""Il lato del demone: avvia il processo del modello quando serve e gli parla."""
from __future__ import annotations

import atexit
import json
import os
import queue
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from plak.core import paths, ram
from plak.core.lang import mark, t

HERE = Path(__file__).parent
STALL = 420  # secondi senza un segno di vita: il passo più lungo misurato ne prende molti meno


class NeuralError(RuntimeError):
    """Errore atteso, con testo per l'utente."""


class NeuralCancelled(Exception):
    pass


def root() -> Path:
    return paths.models_dir() / "neural"


def missing() -> str | None:
    """None se tutto è installato, altrimenti cosa manca (in inglese: chi lo mostra all'utente lo passa a `t`)."""
    base = root()
    if not (base / "venv/bin/python").exists() or not (base / "src/acestep").exists():
        return mark("the model environment")
    if not (base / "ace/xl-turbo/ok").exists():
        return mark("the model weights")
    return None


def not_here(what: str) -> str:
    from .install import DOWNLOAD

    return t("Missing {what}: it can be downloaded from “Disk space” ({size} GB)", what=t(what), size=round(DOWNLOAD / 1e9))


def available() -> bool:
    return missing() is None


class NeuralClient:
    """Un solo processo, un lavoro alla volta."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._events: queue.Queue[dict[str, Any] | None] = queue.Queue()

    def generate(self, runs: list[dict[str, Any]],
                 progress: Callable[[float, str], None] = lambda value, message: None,
                 cancelled: Callable[[], bool] = lambda: False) -> list[np.ndarray]:
        """`runs`: argomenti di Engine.run; `source` e `reference` sono array (frames, 2)."""
        if what := missing():
            raise NeuralError(not_here(what))
        ram.only("neurale")
        with self._lock, tempfile.TemporaryDirectory(prefix="neural-", dir=paths.cache_dir()) as folder:
            ident = uuid.uuid4().hex
            sent = []
            for i, run in enumerate(runs):
                run = dict(run)
                for name in ("source", "reference"):
                    if run.get(name) is not None:
                        path = Path(folder) / f"{name}-{i}.npy"
                        np.save(path, np.ascontiguousarray(run[name], dtype=np.float32))
                        run[name] = str(path)
                sent.append(run)
            for again in (True, False):
                self._send({"op": "generate", "id": ident, "runs": sent, "out": folder})
                try:
                    files = self._follow(ident, progress, cancelled)
                    break
                except BaseException as error:
                    if again and isinstance(error, NeuralError) and self._process and self._process.poll() == 0:
                        continue        # si stava spegnendo per inattività e la richiesta non l'ha letta nessuno
                    self._settle(ident)
                    raise
            return [np.load(f) for f in files]

    def _follow(self, ident: str, progress, cancelled) -> list[str]:
        alive = time.monotonic()
        while True:
            if cancelled():
                raise NeuralCancelled
            try:
                event = self._events.get(timeout=0.2)
            except queue.Empty:
                if time.monotonic() - alive > STALL:
                    raise NeuralError(t("The model stopped responding")) from None
                continue
            if event is None:
                self._process.wait(5)
                raise NeuralError(t("The model quit unexpectedly, perhaps for lack of memory: close some apps or shorten the length"))
            if event.get("id") != ident:
                continue
            alive = time.monotonic()
            kind = event["event"]
            if kind == "progress":
                progress(event["value"], event["message"])
            elif kind == "done":
                self._busy = None
                return event["files"]
            elif kind == "cancelled":
                self._busy = None
                raise NeuralCancelled
            elif kind == "error":
                self._busy = None
                raise NeuralError(t("The model failed: {error}", error=event["error"]))

    def _settle(self, ident: str) -> None:
        """Dopo un annullamento il processo resta caldo se smette subito, sennò si chiude."""
        if self._busy != ident:
            return
        try:
            self._write({"op": "cancel", "id": ident})
            end = time.monotonic() + 15
            while time.monotonic() < end:
                try:
                    event = self._events.get(timeout=0.5)
                except queue.Empty:
                    continue
                if event is None:
                    return
                if event.get("id") == ident and event["event"] in ("done", "cancelled", "error"):
                    self._busy = None
                    return
        except OSError:
            pass
        self.close()

    # --- processo ---

    _busy: str | None = None

    def _send(self, message: dict[str, Any]) -> None:
        for attempt in (0, 1):  # può essersi spento per inattività proprio adesso
            if self._process is None or self._process.poll() is not None:
                self._start()
            try:
                self._write(message)
                self._busy = message["id"]
                return
            except OSError:
                self.close()
        raise NeuralError(t("The model process does not start"))

    def _write(self, message: dict[str, Any]) -> None:
        self._process.stdin.write(json.dumps(message) + "\n")
        self._process.stdin.flush()

    def _start(self) -> None:
        base = root()
        log_file = paths.cache_dir() / "neural-worker.log"
        if log_file.exists() and log_file.stat().st_size > 5_000_000:
            log_file.unlink()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV"))}
        env |= {"PYTHONPATH": str(base / "src"), "PLAK_NEURAL_MODELS": str(base / "ace"), "PYTHONUNBUFFERED": "1",
                "PLAK_THREADS": os.environ.get("PLAK_THREADS", "4"),
                "PLAK_SERVER": str(Path(__file__).resolve().parents[2])}      # for the worker’s texts
        with open(log_file, "a") as log:
            self._process = subprocess.Popen(
                [str(base / "venv/bin/python"), str(HERE / "worker.py")], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=log, text=True, env=env, cwd=base)
        self._events = events = queue.Queue()

        def read(stream) -> None:
            for line in stream:
                try:
                    events.put(json.loads(line))
                except ValueError:
                    pass
            events.put(None)

        threading.Thread(target=read, args=(self._process.stdout,), daemon=True, name="neural-reader").start()

    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def rest(self) -> None:
        """Chiude il processo solo se non sta generando."""
        if self._lock.acquire(blocking=False):
            try:
                self.close()
            finally:
                self._lock.release()

    def close(self) -> None:
        process, self._process, self._busy = self._process, None, None
        if process and process.poll() is None:
            process.kill()
            process.wait(5)


client = NeuralClient()
atexit.register(client.close)
ram.register("neurale", client.rest)
