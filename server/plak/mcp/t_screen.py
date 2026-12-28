"""Claude's arrow on the page: points at things, and presses what no tool covers. What it may touch is decided in the page (web/src/pointer)."""
from __future__ import annotations

import os
from typing import Any, Literal

import anyio.to_thread
from pydantic import BaseModel, Field

from . import fmt, tracks
from .app import tool
from .daemon import _message
from .stdio import ToolError
from .studio import studio

PATIENCE = 118.0    # the daemon stops earlier (core/screen.py)
WHY = {
    "none": "The dashboard is not open ({base}).",
    "hidden": "Plak is open but not in front of the user (another tab or window): nothing was shown.",
    "elsewhere": "The user is looking at another song right now: nothing was shown.",
    "off": "The user turned your arrow off: nothing was shown. Explain in words, and don't try again.",
    "slow": "The arrow did not finish in time.",
}


class Step(BaseModel):
    do: Literal["point", "click", "type", "set", "close"] = "point"
    target: str = Field("", description="A ref from the look (“e12”) or the name on screen (“Export”)")
    track: str = Field("", description="Only inside this track; alone, the track")
    time: str = Field("", description="A spot of the song: “1:23”, “bar 9”, “chorus”")
    until: str = Field("", description="End of the stretch that starts at `time`")
    text: str = Field("", description="For type: replaces what is there; ending in a new line, it confirms")
    value: str = Field("", description="For set: a number for a slider, the name of a choice, on/off")
    note: str = Field("", description="A few words next to the arrow, in the user's language")


@tool("use_screen")
async def use_screen(steps: list[Step] | None = None, project: str = "") -> str:
    """Your own arrow on the user's Plak page, only there. Without `steps` it reads what can be pressed, with refs. With steps it goes to each in order, stops at the first that fails and says what changed.

    Use it to show: “where is…?”, “how do I…?”, the exact spots you are talking about (`time`, `until`, `track`, with a `note` each; up to 12 in one call). Click only what no other tool does, such as opening a panel: for changing music the other tools are faster and can be undone. It can't touch the chat, files, disk space, links outside Plak or deletions: those are the user's. Don't use it for work the user didn't ask to see."""
    def prepare() -> dict[str, Any]:
        chat = os.environ.get("PLAK_CHAT_PROGETTO")
        wants = any(s.time or s.track for s in steps or [])
        found = studio.project(project) if project or wants else None
        if project and not chat and studio.ui().get("projectId") != found["id"]:
            studio.open(found["id"])
        return {"projectId": found["id"] if found else chat, "steps": [_step(s, found) for s in steps or []]}

    if len(steps or []) > 12:
        raise ToolError("At most 12 steps in one call.")
    got = await _run(await anyio.to_thread.run_sync(prepare))
    if why := got.get("why"):
        return WHY.get(why, WHY["none"]).format(base=studio.demone.base)
    return "\n".join(fmt.clean(line, 2400) for line in got.get("lines") or []) or "Nothing to press on this page."


def _step(step: Step, found: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {"do": step.do, "target": step.target.strip(), "text": step.text, "value": step.value.strip(), "note": fmt.clean(step.note, 120, quotes=True)}
    if not (out["target"] or step.time or step.track) and step.do != "close":
        raise ToolError("Every step needs a `target`, a `track` or a `time`.")
    if found and step.track:
        out["trackId"] = tracks.find(found, step.track, studio.selected())["id"]
    if found and step.time:
        start, end = studio.grid(found).span(step.time, step.until, studio.ui().get("playhead"))
        out |= {"time": start, "until": end if step.until or (end or 0) > (start or 0) else None}
    return out


async def _run(body: dict[str, Any]) -> dict[str, Any]:
    """One request that stays open: if Claude is stopped it closes, and the arrow leaves with it."""
    import httpx

    async with httpx.AsyncClient(base_url=studio.demone.base, trust_env=False, timeout=httpx.Timeout(PATIENCE, connect=2.0)) as client:
        try:
            response = await client.post("/api/ui/screen", json=body)
        except httpx.HTTPError as exc:
            raise ToolError(f"The page did not answer ({type(exc).__name__}).") from None
    if response.status_code >= 400:
        raise ToolError(_message(response))
    return response.json()
