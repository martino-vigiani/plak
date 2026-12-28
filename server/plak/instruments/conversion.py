"""The old sample packs become the new ones by themselves, one at a time, while nobody is using Plak. `packfile.convert` does the work, in
a worker process at low priority: as soon as something starts, that process is closed, and at the next quiet moment it goes on from there."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from plak.core import compact, pulizia
from plak.core.workers import WorkerCancelled, workers

from . import packfile

log = logging.getLogger("plak.instruments")
CALM = 60       # seconds without jobs, renders, answers or playback before starting
LOOK = 5


class Conversion:
    """No thread at all when there is nothing to convert."""

    def __init__(self, busy: Callable[[], bool], calm: float = CALM, look: float = LOOK):
        self.busy, self.calm, self.look = busy, calm, look
        self.working = False
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="conversion", daemon=True)
        if compact.allowed() and packfile.old():
            self.thread.start()

    def _run(self) -> None:
        calm = False
        for name in packfile.old():
            while calm or self._quiet():
                try:
                    self.working = True
                    made = workers.call("plak.instruments.packfile:convert", {"name": name}, low=True, cancelled=lambda: self._stop.is_set() or self.busy())
                    log.info("pack %s: %.0f MB -> %.0f MB", name, made["before"] / 1e6, made["after"] / 1e6)
                    pulizia.cambiati()
                    calm = True
                except WorkerCancelled:
                    calm = False
                    continue
                except Exception as exc:        # the old pack still plays: it is tried again at the next start
                    log.warning("pack %s not converted: %s", name, exc)
                finally:
                    self.working = False
                break

    def _quiet(self) -> bool:
        """Waits for a whole stretch of calm. False when Plak is closing."""
        if self._stop.is_set():
            return False
        since = time.monotonic()
        while time.monotonic() - since < self.calm:
            if self._stop.wait(self.look):
                return False
            if self.busy():
                since = time.monotonic()
        return True

    def stop(self) -> None:
        self._stop.set()
