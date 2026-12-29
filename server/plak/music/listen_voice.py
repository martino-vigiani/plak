"""Vocals against everything else, and the moments when everything else goes away.

Levels are K-weighted power in steps of 100 ms, added track by track: `masking` looks for one culprit, here the sum counts.
Nothing here is a verdict: how loud a voice sits is taste, so the original recording is put next to it when there is one.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from . import listen_meter as meter
from .listen_tracks import DRUMS, Track

WINDOW, HOP = 40, 10            # 4 s, every second
SUNG = 0.25                     # share of a window that must be sung
LONG, PIECE = 64.0, 32.0        # a section longer than this is told in pieces
UNDER = 3.0                     # dB further down than the original (or than the rest of the song) that a listener notices
BURIED, LOST = -6.0, -9.0       # with no original: low enough to say so, and low whatever the rest of the song does
FALL, ENTRY = 8.0, 6.0          # dB the backing drops by to be told; less when a voice comes in there
LOW = {*DRUMS, "bass"}
BEFORE = 80                     # what "before" is: 8 s


@dataclass
class Balance:
    """`db[i]`: vocals minus backing in the 4 s that start at `at[i]`, only while they sing (NaN: nobody does)."""
    at: np.ndarray
    db: np.ndarray
    mid: np.ndarray           # the middle of what is sung in there: which section it belongs to


def _db(power: np.ndarray | float) -> np.ndarray:
    return meter._lufs(np.asarray(power, float) / meter.HOP)


def total(tracks: list[Track], n: int) -> np.ndarray:
    out = np.zeros(n)
    for t in tracks:
        m = min(n, len(t.steps))
        out[:m] += t.steps[:m]
    return out


def singing(voice: np.ndarray) -> np.ndarray:
    """Steps where somebody sings: within 26 dB of the loud ones, so breaths and what the separation leaves behind do not count."""
    loud = voice[_db(voice) > -50]
    return voice > max(np.percentile(loud, 90) * 0.0025, 1e-12) if len(loud) else np.zeros(len(voice), bool)


def balance(voice: np.ndarray, backing: np.ndarray) -> Balance:
    n = min(len(voice), len(backing))
    size = min(WINDOW, n)
    starts = np.arange(0, max(1, n - size + 1), HOP)
    on = singing(voice[:n])
    out, mid = np.full(len(starts), np.nan), starts / 10 + size / 20
    for i, a in enumerate(starts):
        here = on[a:a + size]
        if here.sum() >= max(3, SUNG * size):
            below = backing[a:a + size][here].mean()
            if _db(below) > -60:
                mid[i] = (a + np.flatnonzero(here).mean()) / 10
                out[i] = float(_db(voice[a:a + size][here].mean()) - _db(below))
    return Balance(starts / 10, out, mid)


def comparable(then: Balance, sung: list[Track], known: dict[str, list[tuple[float, float]]], n: int) -> Balance:
    """`then` only where who sings now is who sang in the recording."""
    strange, every = np.zeros(n), total(sung, n)
    for t in sung:
        steps = total([t], n)
        for a, b in known.get(t.id, []):
            steps[max(0, round(a * 10)):max(0, round(b * 10))] = 0
        strange += steps
    db = then.db.copy()
    for i, a in enumerate((then.at * 10).astype(int)):
        if strange[a:a + WINDOW].sum() > 0.2 * every[a:a + WINDOW].sum():
            db[i] = np.nan
    return Balance(then.at, db, then.mid)


def _median(x: np.ndarray) -> float | None:
    x = x[np.isfinite(x)]
    return float(np.median(x)) if len(x) else None


def by_section(now: Balance, then: Balance | None, sections: list[dict[str, Any]], length: float) -> list[dict[str, Any]]:
    """One row per section where somebody sings: median, worst 4 s and when, and the median of the original there."""
    parts = [(s["label"], max(0.0, s["start"]), min(length, s["end"])) for s in sections] or [("", 0.0, length)]
    pieces = []
    for label, a, b in parts:
        count = max(1, round((b - a) / PIECE)) if b - a > LONG else 1
        pieces += [(label, a + (b - a) * i / count, a + (b - a) * (i + 1) / count) for i in range(count)]
    rows = []
    for label, a, b in pieces:
        inside = (now.mid >= a) & (now.mid < b) & np.isfinite(now.db)
        if not inside.any():
            continue
        values = now.db[inside]
        worst = int(np.argmin(values))
        was = then.db[inside] if then is not None and len(then.db) == len(now.db) else np.zeros(0)
        rows.append({"label": label, "start": a, "db": float(np.median(values)), "worst": float(values[worst]), "at": float(now.at[inside][worst]),
                     "original": _median(was) if np.isfinite(was).sum() > 0.5 * len(values) else None})
    return rows


@dataclass
class Covered:
    start: float
    end: float
    db: float
    usual: float | None       # the original there, or the rest of the song
    original: bool
    by: list[Track]


def covered(now: Balance, then: Balance | None, backing: list[Track]) -> list[Covered]:
    """Stretches where the sum of the backing sits on the vocals much more than it did in the original, or than it does elsewhere."""
    usual = _median(now.db)
    if usual is None:
        return []
    known = then.db if then is not None and len(then.db) == len(now.db) else np.full(len(now.db), np.nan)
    limit = np.where(np.isfinite(known), known - UNDER, max(LOST, min(usual - UNDER, BURIED)) if np.isfinite(now.db).sum() >= 8 else BURIED)
    low = np.isfinite(now.db) & (now.db <= np.minimum(limit, -UNDER))
    out = []
    for a, b in _runs(low, 4):
        i, j = int(now.at[a] * 10), int(now.at[b - 1] * 10) + WINDOW
        loud = sorted(backing, key=lambda t: -float(t.steps[i:j].sum()))
        most = float(sum(t.steps[i:j].sum() for t in backing))
        by = [t for t in loud[:3] if float(t.steps[i:j].sum()) > 0.15 * most]
        there = _median(known[a:b])
        out.append(Covered(i / 10, min(j, max((len(t.steps) for t in backing), default=j)) / 10, float(np.nanmedian(now.db[a:b])),
                           usual if there is None else there, there is not None, by))
    return sorted(out, key=lambda c: (c.db - (c.usual or 0)) * (c.end - c.start))


def _runs(on: np.ndarray, bridge: int) -> list[tuple[int, int]]:
    """[start, end) of the true stretches, joined across gaps of up to `bridge`."""
    at = np.flatnonzero(on)
    if not len(at):
        return []
    cuts = np.flatnonzero(np.diff(at) > bridge + 1)
    return [(int(x[0]), int(x[-1]) + 1) for x in np.split(at, cuts + 1)]


@dataclass
class Hole:
    start: float
    end: float
    db: float                 # how far the backing falls
    gone: list[Track]         # who stops
    enters: Track | None      # who starts singing right there


def _smooth(power: np.ndarray, size: int) -> np.ndarray:
    return np.convolve(power, np.ones(size) / size, "same") if len(power) >= size else power


def _drop(power: np.ndarray, at: int) -> float:
    """dB between what comes before `at` and what comes after; NaN if part of it is unknown."""
    return float(np.median(_db(_smooth(power, 10))[:at]) - _db(power[at:].mean())) if np.isfinite(power).all() else np.nan


def opens_low(backing: list[Track], n: int) -> bool:
    """The backing is down at some point of the first seconds: whether it has just stopped, only what comes before can say."""
    level = _db(_smooth(total(backing, n), 10))
    return bool(level[5:BEFORE + 20].min(initial=np.inf) < np.percentile(level, 80) - ENTRY + 2)


def holes(backing: list[Track], vocals: list[Track], n: int, bar: float, before: np.ndarray | None, whole: bool) -> list[Hole]:
    """Where the backing goes away for a while, unless the original does the same there (NaN: unknown). The end of a song is not a hole."""
    bed = total(backing, n)
    level = _db(_smooth(bed, 10))
    then = None if before is None else before[:n]
    out, i, least = [], 20, max(15, int(bar * 9))
    while i < n:
        base = float(np.median(level[max(0, i - BEFORE):i]))
        if base < -45 or level[i] > base - ENTRY:
            i += 1
            continue
        j = i
        while j < n and level[j] <= base - ENTRY + 1.5:
            j += 1
        if j - i >= least and j - i <= max(160, bar * 80) and not (whole and j >= n - 20):
            fall = base - float(_db(bed[i:j].mean()))
            enters = next((v for v in vocals if _enters(v, i, j)), None)
            # measured in the same way, and past 20 dB it is silence in both
            same = then is not None and j <= len(then) and _drop(then[max(0, i - BEFORE):j], i - max(0, i - BEFORE)) >= min(fall, 20) - 3
            if fall >= (ENTRY if enters else FALL) and not same:
                a = max(0, i - BEFORE)
                gone = [t for t in backing if t.steps[a:i].mean() > 0.05 * bed[a:i].mean() and t.steps[i:j].mean() < 0.05 * t.steps[a:i].mean()]
                if len(gone) > 1 or any(t.role in LOW and not t.struck for t in gone):       # a pause in a piano solo is no hole
                    out.append(Hole(i / 10, j / 10, fall, gone, enters))
        i = j + 1
    return sorted(out, key=lambda h: (h.enters is None, -h.db))


def _enters(voice: Track, a: int, b: int) -> bool:
    on = singing(voice.steps)
    return bool(on[max(0, a - 10):b].mean() > 0.3 and on[max(0, a - 60):max(0, a - 10)].mean() < 0.05) if a >= 20 else False
