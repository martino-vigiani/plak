"""Far decidere a orecchio: un tratto da sentire, una domanda, una risposta con un tasto."""
from __future__ import annotations

import os
from typing import Any

import anyio.to_thread

from plak.core.lang import mark, t

from . import fmt
from .app import tool
from .daemon import _message
from .stdio import ToolError
from .studio import studio

# I tasti pronti, nella lingua dell'utente, e ciò che vogliono dire per Claude.
OPTIONS = {mark("Just right"): "just right", mark("Earlier"): "earlier", mark("Later"): "later"}
PATIENCE = 270.0  # il demone smette prima (core/asks.py)


@tool("ask_user", read=True)
async def conferma(question: str, at: str, seconds: float = 5, options: list[str] | None = None, project: str = "") -> str:
    """Plays a spot to the user and waits for them to choose: for what can only be judged by ear (a fit, a rhyme). Plays the `seconds` around `at`; answers “Just right”, “Earlier” or “Later” (the spot must move earlier or later), shown in the user's language, or one of your `options` (2-4, short, in the user's language). Write `question` in their language. One question at a time. If they do not answer, you decide."""
    chosen = [c for o in options or [t(x) for x in OPTIONS] if (c := fmt.clean(o, 40))]
    if not 2 <= len(chosen) <= 4 or len(set(chosen)) < len(chosen):
        raise ToolError("Give 2 to 4 different options.")
    if not (asked := fmt.clean(question, 200, quotes=True)):
        raise ToolError("The question is missing.")

    def prepare() -> dict[str, Any] | None:
        found = studio.project(project)
        ui, pid, length = studio.ui(), found["id"], float(found.get("duration") or 0)
        point = studio.grid(found).time(at, ui.get("playhead"))
        if point > length:
            raise ToolError(f"The spot ({fmt.clock(point)}) is past the end of the song ({fmt.clock(length)}).")
        if not ui:
            return None
        half = max(2.0, min(20.0, seconds)) / 2
        start, end = max(0.0, point - half), min(length, point + half)
        if end - start < 0.5:
            raise ToolError("There is no audio to play at that spot.")
        studio.wait_renders(pid)
        body = {"projectId": pid, "question": asked, "start": round(start, 3), "end": round(end, 3), "point": round(point, 3), "options": chosen}
        if chat := os.environ.get("PLAK_CHAT_PROGETTO"):
            body["chatId"] = chat       # la scheda sta dove si sta parlando, anche se il brano è un altro
        elif ui.get("projectId") != pid:
            studio.open(pid)
        return body

    body = await anyio.to_thread.run_sync(prepare)
    got = await _ask(body) if body else {"open": False}
    if not got.get("open"):
        return f"The dashboard is not open ({studio.demone.base}): nobody can listen and answer. Choose yourself and say so."
    if not (answer := got.get("answer")):
        return "No answer in 4 minutes: choose yourself and say so."
    meaning = next((said for x, said in OPTIONS.items() if not options and t(x) == answer and answer.lower() != said), "")
    return f"The user chose “{answer}”{f' ({meaning})' if meaning else ''}."


async def _ask(body: dict[str, Any]) -> dict[str, Any]:
    """Una richiesta sola che resta aperta. Se Claude viene fermato si chiude, e con lei la scheda."""
    import httpx

    async with httpx.AsyncClient(base_url=studio.demone.base, trust_env=False, timeout=httpx.Timeout(PATIENCE, connect=2.0)) as client:
        try:
            response = await client.post("/api/ask", json=body)
        except httpx.HTTPError as exc:
            raise ToolError(f"The question was interrupted ({type(exc).__name__}): choose yourself and say so.") from None
    if response.status_code >= 400:
        raise ToolError(_message(response))
    return response.json()
