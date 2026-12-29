"""What a change does to the ear: the tracks touched, before and after, against everything else, on a few seconds where they play."""
from __future__ import annotations

from typing import Any

import numpy as np

from plak.core import lang
from plak.core.jobs import JobContext, JobError, job
from plak.core.models import SAMPLE_RATE, Project

from .seam import audible

WINDOW, WINDOWS = 5.0, 3        # seconds heard at a time, and how many times
BANDS = {"low": (30, 200), "mid": (200, 2000), "high": (2000, 8000), "air": (8000, 16000)}
FLOOR = -70.0
PATIENCE = 2.0      # s for clips still being rendered


def spots(p: Project, folder, ids: list[str], start: float, end: float) -> list[tuple[float, float]]:
    """Where to listen: the fullest moments of these tracks, spread over the stretch."""
    from .mixture import level

    step = 0.5
    power = level(p, folder, [t for t in p.tracks if t.id in ids], step, max(1, int(p.duration / step)))
    out, size = [], min(WINDOW, end - start)
    for i in range(WINDOWS):
        a, b = (start + (end - start) * k / WINDOWS for k in (i, i + 1))
        at = [x for x in np.arange(int(a / step), int(b / step)) if x * step >= start and x * step + size <= end + 0.01]
        full = [power[x:x + max(1, int(size / step))].mean() for x in at]
        if full and max(full) > 1e-8:
            out.append((float(at[int(np.argmax(full))] * step), size))
    return out or [(start, size)]


def _db(audio: np.ndarray) -> float:
    from plak.core.assets import loudness

    return max(FLOOR, loudness(audio) or FLOOR) if len(audio) else FLOOR


def _bands(audio: np.ndarray) -> dict[str, float]:
    power = np.abs(np.fft.rfft(audio.mean(1))) ** 2
    freq = np.fft.rfftfreq(len(audio), 1 / SAMPLE_RATE)
    return {k: 10 * float(np.log10(power[(freq >= a) & (freq < b)].sum() / max(1, len(audio)) ** 2 + 1e-12)) for k, (a, b) in BANDS.items()}


def _gaps(audio: np.ndarray) -> float:
    """How loud it is when it is quietest: a reverb or an echo fills it."""
    n = SAMPLE_RATE // 20
    x = audio[:len(audio) // n * n].reshape(-1, n, audio.shape[1])
    return 10 * float(np.log10(np.percentile((x ** 2).mean((1, 2)), 15) + 1e-8)) if len(x) else -80.0


def compare(old: Project, new: Project, folder, ids: list[str], start: float, end: float, render) -> list[dict[str, Any]]:
    """For each track (or “master”): its level before and after, against the rest, and what changed in its tone."""
    heard = spots(new, folder, ids, start, end) if ids != ["master"] else spots(new, folder, [t.id for t in new.tracks], start, end)

    def sound(p: Project, one: str | None) -> np.ndarray:
        if one and not any(t.id == one for t in audible(p)):
            return np.zeros((round(sum(n for _, n in heard) * SAMPLE_RATE), 2), np.float32)
        q = p if one is None else p.model_copy(update={"tracks": [t.model_copy(update={"solo": False}) for t in p.tracks]})
        return np.concatenate([render(q, a, a + n, track_ids=None if one is None else [one], apply_master=one is None and ids == ["master"]) for a, n in heard])

    whole = [sound(p, None) for p in (old, new)]
    out = []
    for i in ids:
        mine = whole if i == "master" else [sound(p, i) for p in (old, new)]
        level, bands, gaps = [_db(x) for x in mine], [_bands(x) for x in mine], [_gaps(x) for x in mine]
        moved = level[1] - level[0]
        both = min(level) > FLOOR + 5
        size = min(map(len, (*whole, *mine)))
        rest = None if i == "master" else [_db(w[:size] - m[:size]) for w, m in zip(whole, mine)]
        out.append({"id": i, "level": [round(x, 1) for x in level],
                    "rest": [round(a - b, 1) for a, b in zip(level, rest)] if rest and min(rest) > FLOOR + 5 else None,     # playing alone: nothing to compare with
                    "tone": {k: round(v, 1) for k in BANDS if both and abs(v := bands[1][k] - bands[0][k] - moved) >= 1 and max(bands[0][k], bands[1][k]) > max(max(b.values()) for b in bands) - 30},
                    # true silence stays silence at any volume: it did not get emptier
                    "gaps": round(gaps[1] - gaps[0] - moved, 1) if both and max(gaps) > -75 else 0.0})
    return [{**x, "at": [round(a, 2) for a, _ in heard]} for x in out]


@job("change.heard")
def heard_job(ctx: JobContext, parts: list[tuple[str, float, float | None]], since: int) -> dict[str, Any]:
    """`parts`: (track or “master”, start, end), each measured where it changed. `since`: the revision before the change."""
    from plak.core import mixdown
    from plak.core.history import patched

    if not ctx.project_id:
        raise JobError(lang.t("No project"))
    if (renderer := ctx.store.renderer) and not renderer.wait(ctx.project_id, PATIENCE, ctx.cancelled):
        return {"rows": [], "pending": True}        # the change is made: no reason to keep anyone waiting, nor an error
    with ctx.store._open(ctx.project_id) as e:
        new, h = e.project, e.history
        old = patched(new, [x["undo"] for x in reversed(h.entries[:h.position]) if x["revision"] > since])
    places: dict[tuple[float, float, bool], list[str]] = {}
    for i, start, end in parts:
        places.setdefault((start, min(new.duration, old.duration if end is None else end), i == "master"), []).append(i)
    rows = {(i, *where): row for where, ids in places.items() if where[1] - where[0] >= 0.5
            for i, row in zip(ids, compare(old, new, ctx.store.asset_folder(ctx.project_id), ids, *where[:2], mixdown.render))}
    return {"rows": list(rows.values())}
