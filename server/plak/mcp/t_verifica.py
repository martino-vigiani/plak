"""Il controllo di un passaggio: si capisce la frase, si pestano le voci, tornano i colpi."""
from __future__ import annotations

from typing import Any

import anyio.to_thread

from . import fmt
from .app import tool
from .stdio import Context
from .studio import check, pending, studio
from .t_parole import stamp

SEVERITY = {"grave": "severe", "media": "medium", "lieve": "minor"}  # it


@tool("check_transition", read=True)
async def verifica(ctx: Context, project: str = "", at: str = "", seconds: float = 8, listen_again: bool = True) -> str:
    """Checks a transition or a vocal cut on the finished result: clipped words, voices on top of each other, holes, doubled or off-time hits, and reads the sung words again to see whether the sentence makes sense. After every `remix_songs`.

    at: empty = where the two songs meet, or the cursor. seconds: how much to look at before and after. listen_again=false: faster, without the words."""
    def start() -> dict[str, Any]:
        studio.demone.ensure()
        found = studio.project(project)
        playhead = studio.ui().get("playhead")
        params: dict[str, Any] = {"around": max(2.0, min(seconds, 20.0)), "read": listen_again}
        if at:
            params["at"] = studio.grid(found).time(at, playhead)
        elif playhead is not None:
            params["cursor"] = playhead
        return studio.start_job("seam", params, found["id"])

    job = await anyio.to_thread.run_sync(start)
    job = await studio.follow(ctx, job["id"])
    check(job)
    return await anyio.to_thread.run_sync(show, job) if job["status"] == "done" else pending(job)


def show(job: dict[str, Any]) -> str:
    result, project = job["result"], studio.project(job["projectId"])
    grid = studio.grid(project)

    def when(start: float, end: float = 0) -> str:
        return f"{stamp(start)}{f'-{stamp(end)}' if end - start > 0.05 else ''} (b{grid.label(start)})"

    lines = [f"{fmt.quote(project['name'], 60)}, {when(result['at'])}. {result['verdict']}."]
    minor = [f for f in result["faults"] if f["severity"] == "lieve"]  # it
    for f in [f for f in result["faults"] if f not in minor[2:]][:12]:
        lines.append(f"- [{SEVERITY.get(f['severity'], f['severity'])}] {when(f['start'], f['end'])}: {fmt.clean(f['text'], 260, quotes=True)}. Fix: {f['remedy']}.")
    if len(minor) < len(result["faults"]):
        lines.append("Fix the severe and medium ones; any that stays, on purpose or not, is told to the user.")
    if len(minor) > 2:
        lines.append(f"- {len(minor) - 2} more minor ones: {', '.join(when(f['start']) for f in minor[2:8])}")
    lines += [f"Note: {fmt.clean(n, 240, quotes=True)}." for n in list(dict.fromkeys(result["notes"]))[:6]]
    if reading := result.get("reading"):
        lines += [f"Expected words: {fmt.clean(reading['expected'], 700, quotes=True)}", f"Words heard ({round(reading['like'] * 100)}% the same): {fmt.clean(reading['heard'] or 'nothing', 700, quotes=True)}",
                  "Read the words heard: if the sentence makes no sense, change the words you switch on."]
    return "\n".join(lines)
