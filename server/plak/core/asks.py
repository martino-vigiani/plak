"""Una domanda di Claude a chi ascolta: si sente un tratto e si sceglie una risposta.

La richiesta resta aperta finché qualcuno risponde, scade il tempo o chi l'ha fatta se ne va (la risposta di Claude è stata
fermata). In tutti i casi la scheda sparisce. Una sola domanda aperta per conversazione.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from . import events
from .errors import NotFound, PlakError
from .lang import t
from .models import new_id

WAIT = 240.0  # meno del tempo morto della chat (agent/runner.py, 300 s)


class Occupied(PlakError):
    status = 409


class Asks:
    def __init__(self) -> None:
        self._open: dict[str, tuple[dict[str, Any], asyncio.Future[str]]] = {}

    def current(self, room: str) -> dict[str, Any] | None:
        return self._open[room][0] if room in self._open else None

    async def put(self, chat: str, ask: dict[str, Any], gone: Callable[[], Awaitable[None]], room: str | None = None) -> str | None:
        """La risposta scelta, o None se non è arrivata. `gone` finisce quando chi ha chiesto non aspetta più."""
        room = room or chat  # brano e varianti hanno una conversazione sola
        if room in self._open:
            raise Occupied(t("There is already an open question: one at a time, wait for the answer"))
        ask = {"id": new_id("ask"), **ask, "time": time.time()}
        answer: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self._open[room] = ask, answer
        leaving = asyncio.ensure_future(gone())
        try:
            events.publish({"type": "ask", "projectId": chat, "room": room, "ask": ask})
            await asyncio.wait({answer, leaving}, timeout=WAIT, return_when=asyncio.FIRST_COMPLETED)
            return answer.result() if answer.done() else None
        finally:
            leaving.cancel()
            del self._open[room]
            events.publish({"type": "ask", "projectId": chat, "room": room, "ask": None})

    def answer(self, ask_id: str, choice: int) -> None:
        for ask, answer in self._open.values():
            if ask["id"] == ask_id and not answer.done():
                if not 0 <= choice < len(ask["options"]):
                    raise PlakError(t("This answer is not one of the choices"))
                answer.set_result(ask["options"][choice])
                return
        raise NotFound(t("Claude is no longer waiting for this answer"))
