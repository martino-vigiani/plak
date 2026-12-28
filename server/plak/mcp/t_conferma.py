"""Far decidere a orecchio: un tratto da sentire, una domanda, una risposta con un tasto."""
from __future__ import annotations

import os
from typing import Any

import anyio.to_thread

from . import fmt
from .app import tool
from .daemon import _message
from .stdio import ToolError
from .studio import studio

OPTIONS = ("Giusto", "Prima", "Dopo")
PATIENCE = 270.0  # il demone smette prima (core/asks.py)


@tool("ask_user", read=True)
async def conferma(domanda: str, punto: str, secondi: float = 5, opzioni: list[str] | None = None, progetto: str = "") -> str:
    """Fa sentire all'utente un punto e aspetta che scelga: per ciò che si giudica solo a orecchio (un incastro, una rima). Suona i `secondi` attorno a `punto`; risponde «Giusto», «Prima» o «Dopo» (il punto va anticipato o ritardato), o una delle tue `opzioni` (2-4, brevi). Una domanda alla volta. Se non risponde decidi tu."""
    chosen = [c for o in opzioni or OPTIONS if (c := fmt.clean(o, 40))]
    if not 2 <= len(chosen) <= 4 or len(set(chosen)) < len(chosen):
        raise ToolError("Servono da 2 a 4 opzioni diverse.")
    if not (question := fmt.clean(domanda, 200, quotes=True)):
        raise ToolError("Manca la domanda.")

    def prepare() -> dict[str, Any] | None:
        project = studio.project(progetto)
        ui, pid, length = studio.ui(), project["id"], float(project.get("duration") or 0)
        at = studio.grid(project).time(punto, ui.get("playhead"))
        if at > length:
            raise ToolError(f"Il punto ({fmt.clock(at)}) è oltre la fine del brano ({fmt.clock(length)}).")
        if not ui:
            return None
        half = max(2.0, min(20.0, secondi)) / 2
        start, end = max(0.0, at - half), min(length, at + half)
        if end - start < 0.5:
            raise ToolError("In quel punto non c'è audio da far sentire.")
        studio.wait_renders(pid)
        body = {"projectId": pid, "question": question, "start": round(start, 3), "end": round(end, 3), "point": round(at, 3), "options": chosen}
        if chat := os.environ.get("PLAK_CHAT_PROGETTO"):
            body["chatId"] = chat       # la scheda sta dove si sta parlando, anche se il brano è un altro
        elif ui.get("projectId") != pid:
            studio.open(pid)
        return body

    body = await anyio.to_thread.run_sync(prepare)
    got = await _ask(body) if body else {"open": False}
    if not got.get("open"):
        return f"La dashboard non è aperta ({studio.demone.base}): nessuno può ascoltare e rispondere. Scegli tu e dillo."
    if not got.get("answer"):
        return "Nessuna risposta in 4 minuti: scegli tu e dillo."
    return f"Ha scelto «{got['answer']}»."


async def _ask(body: dict[str, Any]) -> dict[str, Any]:
    """Una richiesta sola che resta aperta. Se Claude viene fermato si chiude, e con lei la scheda."""
    import httpx

    async with httpx.AsyncClient(base_url=studio.demone.base, trust_env=False, timeout=httpx.Timeout(PATIENCE, connect=2.0)) as client:
        try:
            response = await client.post("/api/ask", json=body)
        except httpx.HTTPError as exc:
            raise ToolError(f"La domanda si è interrotta ({type(exc).__name__}): scegli tu e dillo.") from None
    if response.status_code >= 400:
        raise ToolError(_message(response))
    return response.json()
