"""Lato demone: un processo di lavoro caldo, con avanzamento e annullamento. Vedi servizio.py."""
from __future__ import annotations

import json
import logging
import math
import os
import select
import signal
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import contextmanager, suppress
from pathlib import Path

import _posixshmem
import numpy as np

from plak.core import lang, paths

from .servizio import condivisa
from .weights import Annullato, ErroreModello

log = logging.getLogger("plak.media")
PAZIENZA = 1.5  # secondi concessi al processo per fermarsi da solo; poi viene chiuso


class _Chiuso(Exception):
    pass


@contextmanager
def scambio(*forma: int):
    """Un vettore float32 in memoria comune, col nome da dare al processo (`servizio.condivisa`): resta valido anche dopo."""
    nome = f"/ott-{os.getpid():x}-{uuid.uuid4().hex[:16]}"
    segno = paths.cache_dir() / f"comune{nome}"
    segno.parent.mkdir(exist_ok=True)
    segno.touch()  # questi nomi non si possono elencare: se il processo viene ucciso, da qui li ritrova `pulizia`
    try:
        yield nome, np.frombuffer(condivisa(nome, 4 * math.prod(forma), crea=True), np.float32).reshape(forma)
    finally:
        with suppress(FileNotFoundError):  # di norma l'ha già tolto chi l'ha aperta
            _posixshmem.shm_unlink(nome)
        segno.unlink(missing_ok=True)


class Processo:
    """`chiama` è sicura da più thread: le richieste si mettono in fila."""

    def __init__(self, nome: str, comando: Callable[[], list[str]], env: dict[str, str] | None = None):
        self.nome, self._comando, self._env = nome, comando, env or {}
        self._p: subprocess.Popen | None = None
        self._resto = b""
        self._fila = threading.Lock()

    @property
    def registro(self) -> Path:
        return paths.cache_dir() / f"media-{self.nome}.log"

    def _avvia(self) -> None:
        if self._p and self._p.poll() is None:
            return
        self._pulisci()
        self._resto = b""
        with open(self.registro, "wb") as err:
            self._p = subprocess.Popen(self._comando(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                       env={**os.environ, **self._env}, bufsize=0, start_new_session=True)
        # quando esce per inattività non resta uno zombie fino al lavoro successivo
        threading.Thread(target=self._p.wait, name=f"attesa-{self.nome}", daemon=True).start()

    def _pulisci(self) -> None:
        if self._p:
            for f in (self._p.stdin, self._p.stdout):
                try:
                    f.close()
                except OSError:
                    pass
            if self._p.poll() is None:
                try:
                    self._p.wait(1)
                except subprocess.TimeoutExpired:
                    self._uccidi()
            self._p.wait()
            self._p = None

    def _uccidi(self) -> None:
        """Il processo e quelli che ha avviato (ffmpeg, deno): stanno nel suo gruppo."""
        if self._p.poll() is None:
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(self._p.pid, signal.SIGKILL)

    def _manda(self, m: dict) -> None:
        try:
            self._p.stdin.write((json.dumps(m) + "\n").encode())
        except (BrokenPipeError, OSError) as e:
            raise _Chiuso from e

    def _leggi(self, attesa: float) -> dict | None:
        """Il prossimo messaggio, o None se non arriva entro `attesa`."""
        fine = time.monotonic() + attesa
        while b"\n" not in self._resto:
            resta = fine - time.monotonic()
            if resta <= 0 or not select.select([self._p.stdout], [], [], resta)[0]:
                return None
            pezzo = os.read(self._p.stdout.fileno(), 65536)
            if not pezzo:
                raise _Chiuso
            self._resto += pezzo
        riga, self._resto = self._resto.split(b"\n", 1)
        return json.loads(riga)

    def _ferma(self, ident: str) -> None:
        try:
            self._manda({"annulla": ident})
            fine = time.monotonic() + PAZIENZA
            while (resta := fine - time.monotonic()) > 0:
                m = self._leggi(resta)
                if m and m.get("id") == ident and "p" not in m:
                    return
        except _Chiuso:
            pass
        self._uccidi()
        self._pulisci()

    def chiama(self, fn: str, args: dict, progress=None, cancelled=None):
        while not self._fila.acquire(timeout=0.1):
            if cancelled and cancelled():
                raise Annullato
        try:
            for tentativo in (0, 1):
                try:
                    return self._una(fn, args, progress, cancelled)
                except _Chiuso:
                    codice = self._p.wait() if self._p else None
                    # Il processo può essersi appena chiuso per inattività: si riprova una volta.
                    if tentativo or codice != 0:
                        self._pulisci()
                        log.error("processo %s chiuso (codice %s), registro in %s", self.nome, codice, self.registro)
                        raise ErroreModello(lang.t("The computation stopped suddenly, perhaps for lack of memory. Try again.")) from None
        finally:
            self._fila.release()

    def _una(self, fn, args, progress, cancelled):
        self._avvia()
        ident = uuid.uuid4().hex
        self._manda({"id": ident, "fn": fn, "args": args})
        finito = False
        try:
            while True:
                if cancelled and cancelled():
                    raise Annullato
                m = self._leggi(0.1)
                if m is None or m.get("id") != ident:
                    continue
                finito = "p" not in m
                if "p" in m:
                    if progress:
                        progress(m["p"], m["msg"])
                elif "ok" in m:
                    return m["ok"]
                elif "annullato" in m:
                    raise Annullato
                else:
                    detto = m["errore"]  # it
                    log.error("%s.%s: %s", self.nome, fn, detto)
                    if "No space left" in detto or ("requested and" in detto and "written" in detto):
                        raise ErroreModello(lang.t("The disk is full. Free up space and try again."))
                    if "emory" in detto:
                        raise ErroreModello(lang.t("Not enough memory for this song. Close other apps and try again."))
                    raise ErroreModello(lang.t("The computation failed ({error})", error=detto[:160]))
        except (_Chiuso, ErroreModello):
            raise
        except BaseException:  # annullato, o `progress` ha sollevato: il processo deve smettere di lavorare
            if not finito:
                self._ferma(ident)
            raise

    @property
    def pid(self) -> int | None:
        return self._p.pid if self._p and self._p.poll() is None else None

    def chiudi(self) -> None:
        """Se sta lavorando resta aperto, e chi chiama non aspetta."""
        if self._fila.acquire(blocking=False):
            try:
                self._pulisci()
            finally:
                self._fila.release()
