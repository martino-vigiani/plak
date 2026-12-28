"""I segnaposti lasciati ascoltando, detti a Claude: quando, in che battuta e cosa si canta lì."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import fmt
from .timeline import Grid

NEAR = 0.4  # chi preme un tasto arriva un attimo dopo la parola
Clean = Callable[[object, int], str]


def stamp(seconds: float) -> str:
    minutes, rest = divmod(round(max(0.0, seconds) * 100), 6000)
    return f"{minutes}:{rest / 100:05.2f}"


def spoken(verses: list[dict[str, Any]], start: float, end: float | None = None, clean: Clean = fmt.clean) -> str:
    """Le parole in quel punto: «fine di “…dito”». Vuoto se non si conoscono o se lì non si canta."""
    def say(words: list[dict[str, Any]]) -> str:
        return clean(" ".join(str(w["text"]) for w in words).replace("“", "").replace("”", ""), 90)

    if end is not None:
        inside = [w for v in verses for w in v["words"] if start - 0.05 <= (w["start"] + w["end"]) / 2 <= end + 0.05]
        if inside:
            return f"si dice “{say(inside[:5])}…{say(inside[-4:])}”" if len(inside) > 10 else f"si dice “{say(inside)}”"
    far = {i: max(v["start"] - start, start - v["end"], 0.0) for i, v in enumerate(verses)}
    if not far or far[near := min(far, key=far.__getitem__)] > NEAR:
        return ""
    words = verses[near]["words"]
    if len(words) == 1:
        return f"su “{say(words)}”"
    if start >= words[-1]["start"]:
        return f"fine di “{'…' if len(words) > 3 else ''}{say(words[-3:])}”"
    if start < words[0]["end"]:
        return f"inizio di “{say(words[:4])}{'…' if len(words) > 4 else ''}”"
    at = max(i for i, w in enumerate(words) if w["start"] <= start)
    return f"su “{say(words[at:at + 1])}” in “{say(words[max(0, at - 2):at + 3])}”"


def line(number: int, mark: dict[str, Any], grid: Grid, verses: list[dict[str, Any]], clean: Clean = fmt.clean) -> str:
    start, end = mark["start"], mark.get("end")
    when = stamp(start) + (f"→{stamp(end)}" if end is not None else "")
    bars = grid.label(start) + (f"→{grid.label(end)}" if end is not None else "")
    text = f"«{clean(mark['text'], 120)}» " if mark.get("text") else ""
    words = spoken(verses, start, end, clean)
    return (f"{number}) {text}{when} (battuta {bars})" + (f", {words}" if words else "")
            + (" [messo da te]" if mark.get("by") == "claude" else ""))


def nearest(marks: list[dict[str, Any]], head: float, most: int) -> list[tuple[int, dict[str, Any]]]:
    """I più vicini al cursore, in ordine di tempo e col loro numero."""
    ranked = sorted(enumerate(marks, 1), key=lambda m: abs(m[1]["start"] - head))
    return sorted(ranked[:most], key=lambda m: m[0])
