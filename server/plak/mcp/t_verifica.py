"""Il controllo di un passaggio: si capisce la frase, si pestano le voci, tornano i colpi."""
from __future__ import annotations

import re
from typing import Any

import anyio.to_thread

from . import fmt
from .app import tool
from .stdio import Context
from .studio import check, pending, studio
from .t_parole import stamp


@tool("check_transition", read=True)
async def verifica(ctx: Context, project: str = "", at: str = "", seconds: float = 6, listen_again: bool = True) -> str:
    """Checks a transition or a vocal cut on the finished result: clipped words, voices on top of each other, holes, doubled or off-time hits, and reads the sung words again to see whether the sentence makes sense. After a `remix_songs` whose answer has no joints in it, and after changing one.

    at: “all” = every joint of the song in one go; or points separated by commas (“0:41, 1:08, bar 29”): always one call, never one for each. A joint that has not changed is answered at once. Empty = where the two songs meet, or the cursor. seconds: how much to look at before and after. listen_again=false: faster, without the words."""
    def start() -> dict[str, Any]:
        studio.demone.ensure()
        found = studio.project(project)
        playhead = studio.ui().get("playhead")
        params: dict[str, Any] = {"around": max(2.0, min(seconds, 20.0)), "read": listen_again}
        if at.strip().lower() in ("all", "tutti", "tutte", "every"):  # it
            params["every"] = True
        elif len(points := _points(at)) > 1:
            params["points"] = [studio.grid(found).time(x, playhead) for x in points]
        elif at:
            params["at"] = studio.grid(found).time(at, playhead)
        elif playhead is not None:
            params["cursor"] = playhead
        return studio.start_job("seam", params, found["id"])

    job = await anyio.to_thread.run_sync(start)
    job = await studio.follow(ctx, job["id"])
    check(job)
    return await anyio.to_thread.run_sync(show, job) if job["status"] == "done" else pending(job)


def _points(at: str) -> list[str]:
    """“0:41,1:08”, “bars 5, 13”: a comma parts two points unless it is a decimal one (“0:41,5”), and a number after a bar is a bar."""
    out: list[str] = []
    for x in (x.strip() for x in re.split(r",(?=\s|\d+:\d|[^\W\d])|;|\n", at)):
        if x:
            unit = re.match(r"(bars?|battut[ae]|batt\.?|b)\s*\d", out[-1], re.I) if out else None  # it
            out.append(f"bar {x}" if unit and re.fullmatch(r"\d+(\.\d+)?", x) else re.sub(r"^bars\b", "bar", x, flags=re.I))
    return out


def told(project: dict[str, Any], joints: list[dict[str, Any]], left: list[float] | None = None) -> str:
    """Many joints in few lines: what is wrong and where; of the good ones, only the times."""
    grid, lines, small, good = studio.grid(project), [], [], []
    when = lambda f: f"{stamp(f['start'])} (b{grid.label(f['start'])})"  # noqa: E731
    seen: set[tuple[str, int]] = set()
    for r in joints:
        bad = [f for f in r["faults"] if f["severity"] != "lieve"]  # it
        for f in bad:
            if (key := (f["kind"], round(f["start"]))) not in seen:
                seen.add(key)
                lines.append(f"- [{fmt.SEVERITY.get(f['severity'], f['severity'])}] {when(f)}: {fmt.clean(f['text'], 200, quotes=True)}. Fix: {f['remedy']}.")
        small += [when(f) + (f" {fmt.clean(f['text'], 60)}" if f["kind"] == "buco" else "") for f in r["faults"] if f["severity"] == "lieve"]  # it
        if not bad:
            good.append(stamp(r["at"]))
        elif (words := r.get("reading")) and words["like"] < 0.7:
            lines.append(f"  words expected {fmt.clean(words['expected'], 160, quotes=True)}, heard {fmt.clean(words['heard'] or 'nothing', 160, quotes=True)}")
    head = f"Joints listened to, words included: {len(joints)}." + (f" They hold up at {', '.join(good)}." if good else "")
    if left:
        head += f" NOT listened to yet, too many for one call: {', '.join(map(stamp, left))}; give those as `at`."
    return "\n".join([head, *lines, *(["Fix the severe and medium ones; any that stays, on purpose or not, is told to the user."] if lines else []),
                      *([f"Minor, fine to leave: {', '.join(dict.fromkeys(small[:8]))}."] if small else [])])


def show(job: dict[str, Any]) -> str:
    result, project = job["result"], studio.project(job["projectId"])
    if "joints" in result:
        return f"{fmt.quote(project['name'], 60)}. {told(project, result['joints'], result.get('left')) if result['joints'] else 'It has no joints: nothing is cut or handed over.'}"
    grid = studio.grid(project)

    def when(start: float, end: float = 0) -> str:
        return f"{stamp(start)}{f'-{stamp(end)}' if end - start > 0.05 else ''} (b{grid.label(start)})"

    lines = [f"{fmt.quote(project['name'], 60)}, {when(result['at'])}. {result['verdict']}."]
    minor = [f for f in result["faults"] if f["severity"] == "lieve"]  # it
    for f in [f for f in result["faults"] if f not in minor[2:]][:12]:
        lines.append(f"- [{fmt.SEVERITY.get(f['severity'], f['severity'])}] {when(f['start'], f['end'])}: {fmt.clean(f['text'], 260, quotes=True)}. Fix: {f['remedy']}.")
    if len(minor) < len(result["faults"]):
        lines.append("Fix the severe and medium ones; any that stays, on purpose or not, is told to the user.")
    if len(minor) > 2:
        lines.append(f"- {len(minor) - 2} more minor ones: {', '.join(when(f['start']) for f in minor[2:8])}")
    lines += [f"Note: {fmt.clean(n, 240, quotes=True)}." for n in list(dict.fromkeys(result["notes"]))[:6]]
    if reading := result.get("reading"):
        lines += [f"Expected words: {fmt.clean(reading['expected'], 700, quotes=True)}", f"Words heard ({round(reading['like'] * 100)}% the same): {fmt.clean(reading['heard'] or 'nothing', 700, quotes=True)}",
                  "Read the words heard: if the sentence makes no sense, change the words you switch on."]
    return "\n".join(lines)
