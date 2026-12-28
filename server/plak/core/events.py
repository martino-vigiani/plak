"""Diffusione degli eventi dentro il demone: lo store e i job pubblicano, il WebSocket ascolta.

`publish` si può chiamare da qualsiasi thread e non aspetta nessuno: chi ascolta deve solo accodare.
I messaggi sono quelli del contratto (`{"type": ...}`). Per i progetti c'è anche `_json`, il testo
già serializzato, così non si riscrive lo stesso JSON per ogni finestra aperta.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

log = logging.getLogger("plak.events")
Listener = Callable[[dict[str, Any]], None]

_listeners: list[Listener] = []
_lock = threading.Lock()


def subscribe(listener: Listener) -> Callable[[], None]:
    with _lock:
        _listeners.append(listener)

    def unsubscribe() -> None:
        with _lock:
            if listener in _listeners:
                _listeners.remove(listener)

    return unsubscribe


def publish(message: dict[str, Any]) -> None:
    for listener in list(_listeners):
        try:
            listener(message)
        except Exception:
            log.exception("evento %s non consegnato", message.get("type"))
