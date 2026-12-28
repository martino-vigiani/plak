"""Lato processo di lavoro: riceve richieste JSON su stdin, risponde su stdout, resta caldo.

Richiesta {"id","fn","args"}; annullamento {"annulla": id}. Risposte {"id","p","msg"} e poi {"id","ok"|"errore"|"annullato"}.
Si chiude da solo dopo `quiete` secondi senza lavoro, o subito se il demone muore (stdin chiuso).
"""
from __future__ import annotations

import json
import mmap
import os
import queue
import sys
import threading
import traceback
from pathlib import Path

import _posixshmem


def condivisa(nome: str, byte: int, crea: bool = False) -> mmap.mmap:
    """Memoria in comune fra demone e processo: l'audio passa di qui e non dal disco (un brano separato erano 600 MB scritti e buttati).

    Chi la apre ne toglie subito il nome: se poi uno dei due muore non resta niente, e sparisce con l'ultimo che la usa."""
    fd = _posixshmem.shm_open(nome, os.O_RDWR | (os.O_CREAT | os.O_EXCL if crea else 0), mode=0o600)
    try:
        if crea:
            os.ftruncate(fd, byte)
        else:
            _posixshmem.shm_unlink(nome)
        return mmap.mmap(fd, byte)
    finally:
        os.close(fd)


def salva(pesi: dict, dest: Path) -> None:
    """Weights in a file that has its name only when it is complete, on the disk, and reads back the same."""
    import mlx.core as mx

    tmp = dest.with_suffix(".parte.safetensors")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        mx.save_safetensors(str(tmp), pesi)
        with open(tmp, "rb") as f:
            os.fsync(f.fileno())
        scritti = mx.load(str(tmp))
        if scritti.keys() != pesi.keys() or not all(mx.array_equal(v, scritti[k], equal_nan=True).item() for k, v in pesi.items()):
            raise OSError("the weights on the disk are not the ones that were written")
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


class Fermato(Exception):
    pass


class Contesto:
    def __init__(self, scrivi, ident):
        self._scrivi, self._id, self.stop = scrivi, ident, threading.Event()

    def controlla(self) -> None:
        if self.stop.is_set():
            raise Fermato

    def avanza(self, frazione: float, testo: str | None = None) -> None:
        self.controlla()
        self._scrivi({"id": self._id, "p": round(float(frazione), 4), "msg": testo})


def servi(funzioni: dict, quiete: float = 300.0) -> None:
    canale = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)  # quello che le librerie stampano finisce nel registro, non nel canale
    lucchetto = threading.Lock()

    def scrivi(m: dict) -> None:
        with lucchetto:
            canale.write(json.dumps(m, ensure_ascii=False) + "\n")
            canale.flush()

    coda: queue.Queue = queue.Queue()
    aperti: dict[str, Contesto] = {}

    def ascolta() -> None:
        for riga in sys.stdin:
            m = json.loads(riga)
            if "annulla" in m:
                if c := aperti.get(m["annulla"]):
                    c.stop.set()
                continue
            aperti[m["id"]] = Contesto(scrivi, m["id"])
            coda.put(m)
        os._exit(0)

    threading.Thread(target=ascolta, daemon=True).start()
    scrivi({"pronto": True})
    while True:
        try:
            m = coda.get(timeout=quiete)
        except queue.Empty:
            return
        ctx = aperti[m["id"]]
        try:
            ctx.controlla()
            fine = {"ok": funzioni[m["fn"]](ctx, **m["args"])}
        except Fermato:
            fine = {"annullato": True}
        except Exception as e:
            traceback.print_exc()
            fine = {"errore": f"{type(e).__name__}: {e}"}  # it
        aperti.pop(m["id"], None)
        scrivi({"id": m["id"], **fine})
