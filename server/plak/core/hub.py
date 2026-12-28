"""Le finestre collegate via WebSocket.

Ogni finestra ha la sua coda. I messaggi che descrivono uno stato (progetto, lavoro, elenco) si
sostituiscono: una finestra lenta riceve solo l'ultimo, non tutta la storia.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import OrderedDict
from typing import Any

from starlette.websockets import WebSocket, WebSocketDisconnect

from . import events

log = logging.getLogger("plak.hub")


class _Client:
    def __init__(self) -> None:
        self.queue: OrderedDict[Any, dict[str, Any]] = OrderedDict()
        self.wake = asyncio.Event()

    def push(self, message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "project":
            key: Any = ("project", message["id"])
        elif kind == "job":
            key = ("job", message["job"]["id"])
        elif kind == "projects":
            key = "projects"
        else:
            key = object()  # comandi e testo della chat: contano tutti, in ordine
        self.queue.pop(key, None)
        self.queue[key] = message
        self.wake.set()


class Hub:
    def __init__(self) -> None:
        self.clients: set[_Client] = set()
        self.ui: dict[str, Any] = {}
        self.ui_time = 0.0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._unsubscribe = lambda: None

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._unsubscribe = events.subscribe(self._deliver)

    def stop(self) -> None:
        self._unsubscribe()

    def _deliver(self, message: dict[str, Any]) -> None:
        """Da qualsiasi thread, nell'ordine in cui gli eventi sono pubblicati."""
        if self.clients and self._loop and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._push, message)

    def _push(self, message: dict[str, Any]) -> None:
        for client in self.clients:
            client.push(message)

    def set_ui(self, state: dict[str, Any]) -> None:
        self.ui, self.ui_time = state, time.time()

    def get_ui(self) -> dict[str, Any]:
        """Lo stato dell'ultima finestra attiva. `connected` dice se ce n'è una aperta adesso."""
        return {**self.ui, "connected": bool(self.clients), "updated": self.ui_time}

    async def serve(self, ws: WebSocket) -> None:
        await ws.accept()
        client = _Client()
        self.clients.add(client)
        sender = asyncio.create_task(self._send(ws, client))
        try:
            while True:
                text = await ws.receive_text()
                try:
                    message = json.loads(text)
                except ValueError:
                    continue
                if isinstance(message, dict) and message.pop("type", None) == "ui":
                    self.set_ui(message)
        except WebSocketDisconnect:
            pass
        finally:
            self.clients.discard(client)
            sender.cancel()

    async def _send(self, ws: WebSocket, client: _Client) -> None:
        try:
            while True:
                await client.wake.wait()
                client.wake.clear()
                while client.queue:
                    _, message = client.queue.popitem(last=False)
                    raw = message.get("_json")
                    await ws.send_text(raw.decode() if raw else json.dumps(message, ensure_ascii=False))
        except (WebSocketDisconnect, RuntimeError):
            pass  # finestra chiusa mentre si scriveva
