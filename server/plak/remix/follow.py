"""One song's melody over the other one's chords: half bar by half bar, the piece of it that sits best there, moved as few semitones as possible.

Everything is read from what `phrases` heard, so it also works where the chord names are missing or wrong."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .phrases import FINE, PHRASE, SLOTS, Map

HALF = SLOTS // 2
MOVES = (0, -1, 1, -2, 2)       # further than this a recording starts to sound like another instrument
FAITHFUL = 0.1                  # what a semitone costs, against a fit that goes from 0 to 1
CUT = 0.22                      # what a jump to another point of the song costs: whole phrases first
SOFT = 0.22                     # of the group's loud moments: below, that piece is a pause


@dataclass(slots=True)
class Run:
    """`n` bars of the melody from bar `a` of its song, at bar `at` of the scene, moved by `shift` semitones."""
    a: float
    n: float
    at: float
    shift: int = 0


def _halves(x: np.ndarray) -> np.ndarray:
    return x[:len(x) // HALF * HALF].reshape(-1, HALF, 12).sum(1)


def _fits(tune: np.ndarray, bed: np.ndarray) -> np.ndarray:
    """(half bars of the bed, of the tune): the notes they share, less those that rub a semitone away from a note that is really playing."""
    b = np.sqrt(bed / np.maximum(bed.max(1, keepdims=True), 1e-9))
    c = tune / np.maximum(tune.sum(1, keepdims=True), 1e-9)
    beside = np.maximum(np.roll(b, 1, axis=1), np.roll(b, -1, axis=1))
    out = b @ c.T - np.maximum(0, beside - b) @ c.T
    out[bed.sum(1) <= 0] = 0.5          # nothing playing: anything goes
    return out


def follow(bed: np.ndarray, m: Map, g: str = "music") -> tuple[list[Run], float]:
    """The melody of `m` (or its bass, `g`, by the chords it plays under) for a bed of (bars * SLOTS, 12), and how well it sits (0-1). A path through the song: staying on it is free, leaving it is not."""
    if not m.has("music") or "music" not in m.notes:
        return [], 0.0
    bed, first = _halves(bed), max(0, m.song.first)
    tune = _halves(m.chroma(first, m.song.last - first, "music"))
    if not len(bed) or len(tune) < 2:
        return [], 0.0
    level = np.array([m.loud(g, first + j / 2, 0.5) for j in range(len(tune))])
    plain = np.stack([_fits(np.roll(tune, s, axis=1), bed) for s in MOVES], axis=2)        # (bed, tune, move)
    score = plain - FAITHFUL * np.abs(np.array(MOVES)) - (0.8 * (level < SOFT))[None, :, None]
    t, j = np.arange(len(bed))[:, None], np.arange(len(tune))[None, :]
    score[(t + j) % 2 == 1] = -9.0                              # a second half stays a second half
    score += 0.06 * ((t - j) % (2 * PHRASE) == 0)[:, :, None]   # and the first bar of a phrase, the first
    best, back = score[0].copy(), []
    for x in range(1, len(bed)):
        jump = np.unravel_index(int(np.argmax(best)), best.shape)
        stay = np.full_like(best, -np.inf)
        stay[1:] = best[:-1]
        cut = best[jump] - CUT
        back.append((stay >= cut, jump))
        best = np.maximum(stay, cut) + score[x]
    at = tuple(int(v) for v in np.unravel_index(int(np.argmax(best)), best.shape))
    path = [at]
    for keep, jump in reversed(back):
        at = (at[0] - 1, at[1]) if keep[at] else tuple(int(v) for v in jump)
        path.append(at)
    path.reverse()
    runs: list[Run] = []
    for x, (j0, s) in enumerate(path):
        last = runs[-1] if runs else None
        if last and last.shift == MOVES[s] and abs(last.a + last.n - first - j0 / 2) < 1e-6:
            last.n += 0.5
        else:
            runs.append(Run(first + j0 / 2, 0.5, x / 2, MOVES[s]))
    if level.max(initial=0) < SOFT:
        return [], 0.0
    return runs, float(np.mean([plain[x][p] for x, p in enumerate(path)]))
