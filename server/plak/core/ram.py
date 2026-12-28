"""Un solo modello grande alla volta in memoria.

Separazione, analisi e generazione stanno in processi che restano caldi dopo il lavoro. Chi sta per
caricarne uno chiude prima gli altri: insieme non ci starebbero. Si chiude solo chi è a riposo: un lavoro leggero
che ascolta le parole può capitare mentre uno pesante sta calcolando, e non lo deve né uccidere né aspettare.
"""
from __future__ import annotations

import logging
from collections.abc import Callable

log = logging.getLogger("plak.ram")
_close: dict[str, Callable[[], None]] = {}


def register(name: str, close: Callable[[], None]) -> None:
    _close[name] = close


def only(name: str) -> None:
    """Chiude i processi di tutti i modelli tranne `name`."""
    for other, close in list(_close.items()):
        if other != name:
            try:
                close()
            except Exception:
                log.warning("il modello «%s» non si è chiuso", other, exc_info=True)
