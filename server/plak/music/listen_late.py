"""A part out of time for a stretch: how late or early it is, from where to where.

The nearest line of the grid says nothing: a part 130 ms late sits on the next sixteenth. Two witnesses do instead, and both must agree:
the attacks of the others (moved back by that much, the part lands on them again) and the part itself in the rest of the song (moved back, it plays
at the points of the beat where it usually plays). A part late from beginning to end has only the first, and the beats.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

SHIFTS = np.arange(-240, 241, 5) / 1000
_ZERO = len(SHIFTS) // 2
_SMALL = 0.045                       # seconds: below this nobody hears it, and slow attacks are read this late anyway
_STEP = 0.005                        # seconds between two points of a habit
_LEAST, _BARS = 5, 1.4               # attacks and bars that make a stretch
_DROP = 2.0                          # attacks against that end a stretch
_ELSEWHERE = 8                       # attacks outside the stretch that make a habit
_SLOW = {"bass", "strings", "winds", "pad", "other"}     # their attack is read late when it is slow, all along
_DOUBT = 0.4                         # late by one amount or early by another: less than this does not tell which
_SEAM = 0.12                         # what an attack doubled or missing at the edges takes away: all of them (3) do not settle a doubt by themselves
_HOP = 4096 / 24_000                 # seconds between two columns of `listen_harmony.chroma`; the first is centred there too


@dataclass
class Part:
    id: str
    role: str
    hits: np.ndarray                 # (attacks, 2): second, strength from 0 to 1
    exact: bool = False              # played from notes: the attacks are written, not heard
    apart: list[tuple[float, float, float]] | None = None     # a stem: start and end of each clip, and by how many seconds it is off its recording
    chroma: np.ndarray | None = None
    energy: np.ndarray | None = None      # (100 ms steps, bands): what each attack sounds like


@dataclass
class Late:
    id: str
    ms: float                                                        # positive = late
    spans: list[tuple[float, float]]                                 # what to move, cut where nothing begins
    heard: list[tuple[float, float]]                                 # first and last attack out of time
    other: float | None = None                                       # out of time all along: it may be this many ms instead, the other way
    like: tuple[float, float] | None = None                          # where it plays in time, to compare
    guess: _Guess | None = None


def _near(d: np.ndarray) -> np.ndarray:
    """1 within 20 ms, 0 from 45."""
    return np.clip((0.045 - np.abs(d)) / 0.025, 0, 1)


def _from(at: np.ndarray, others: np.ndarray) -> np.ndarray:
    """Seconds from the nearest of `others`, with sign."""
    if not len(others):
        return np.full(at.shape, 9.0)
    i = np.searchsorted(others, at)
    a, b = at - others[np.maximum(i - 1, 0)], at - others[np.minimum(i, len(others) - 1)]
    return np.where(np.abs(a) < np.abs(b), a, b)


class _Habit:
    """How often a part attacks at each point of a stretch of `period` beats: 1 at its favourite."""

    def __init__(self, beats: np.ndarray, weights: np.ndarray, period: int, beat: float):
        grid = np.arange(0, period, _STEP / beat)
        far = np.abs(grid[:, None] - np.mod(beats, period))
        found = (_near(np.minimum(far, period - far) * beat) * weights).sum(1)
        self.values, self.period = found / max(float(found.max()), 1e-9), period

    def __call__(self, beats: np.ndarray) -> np.ndarray:
        n = len(self.values)
        return self.values[np.round(np.mod(beats, self.period) / self.period * n).astype(int) % n]


def _stretches(gain: np.ndarray) -> list[tuple[int, int]]:
    """Where the gain adds up, each stretch closed where it falls `_DROP` below its best."""
    out, first, total, best, end = [], 0, 0.0, 0.0, 0
    for i, g in enumerate(gain.tolist()):
        total += g
        if total > best:
            best, end = total, i + 1
        if total <= 0 or total < best - _DROP:
            if best > 0:
                out.append((first, end))
            total, best, first = 0.0, 0.0, i + 1
    return [*out, (first, end)] if best > 0 else out


class _Pitches:
    """How much the pitches of a part agree with those the others play `shift` seconds before."""

    def __init__(self, part: Part, others: list[Part]):
        rest = [o.chroma for o in others if o.chroma is not None]
        self.known = part.chroma is not None and bool(rest)
        if not self.known:
            return
        n = min(c.shape[1] for c in (part.chroma, *rest))
        unit = lambda c: np.sqrt(c) / np.maximum(1e-9, np.linalg.norm(np.sqrt(c), axis=0))
        self.mine, self.theirs = unit(part.chroma[:, :n]), unit(sum(np.sqrt(unit(c[:, :n])) for c in rest))
        level = part.chroma[:, :n].sum(0)
        self.sounds = level > np.percentile(level, 90) * 0.01
        self.times = (np.arange(n) + 1) * _HOP

    def _agree(self, where: np.ndarray, shift: float) -> float:
        at = np.flatnonzero(where & self.sounds)
        if len(at) < 6:
            return np.nan
        place = np.clip((self.times[at] - shift) / _HOP - 1, 0, len(self.times) - 1.001)
        i = place.astype(int)
        return float((self.mine[:, at] * (self.theirs[:, i] * (1 - place + i) + self.theirs[:, i + 1] * (place - i))).sum(0).mean())

    def prefer(self, spans: list[tuple[float, float]], a: float, b: float) -> float:
        """Above 0 the pitches say `a`, below 0 `b`: 0 when they cannot tell, as over a chord that never changes."""
        if not self.known:
            return 0.0
        inside = np.zeros(len(self.times), bool)
        for x, y in spans:
            inside |= (self.times > x) & (self.times < y + 0.3)
        there = self._agree(inside, a) - self._agree(inside, b)
        if (~inside & self.sounds).sum() < 20:      # late all along
            return float(np.clip(there / 0.03, -1, 1)) if np.isfinite(there) else 0.0
        before, after = self._agree(~inside, b - a), self._agree(~inside, a - b)
        clear = self._agree(~inside, 0.0) - (before + after) / 2
        told = (there - (after - before) / 2) * max(0.0, clear) / 0.05 ** 2      # 0.05: how much the agreement wavers by itself
        return float(np.clip(told, -1, 1)) if np.isfinite(told) else 0.0


def _sounds(energy: np.ndarray, x: np.ndarray) -> np.ndarray:
    """What each attack sounds like next to the others of the part: dB by band, away from the mean."""
    place = np.clip((x + 0.05) * 10 - 0.5, 0, len(energy) - 1.001)
    i = place.astype(int)
    level = np.log10(energy[i] * (1 - place + i)[:, None] + energy[i + 1] * (place - i)[:, None] + 1e-9)
    level = np.maximum(level, level.max() - 5)
    return level - level.mean(0)


def _alike(sounds: np.ndarray, beats: np.ndarray, pick: np.ndarray, shift: float, per_bar: int, beat: float) -> float:
    """From -1 to 1: does each attack, moved back, sound like the ones the part usually plays at that point of the bar? A kick is not a snare."""
    far = np.abs(np.mod(beats[pick] - shift / beat, per_bar)[:, None] - np.mod(beats[~pick], per_bar))
    near = _near(np.minimum(far, per_bar - far) * beat)
    some = near.sum(1) > 0.5
    if some.sum() < 3:
        return 0.0
    usual, here = near[some] @ sounds[~pick] / near[some].sum(1)[:, None], sounds[pick][some]
    return float((usual * here).sum() / np.sqrt((usual ** 2).sum() * (here ** 2).sum() + 1e-12))


@dataclass
class _Guess:
    shift: float
    pick: np.ndarray                  # the attacks out of time
    runs: list[tuple[int, int]]
    with_others: tuple[float, float]  # share of the attacks that meet one of the others: as they are, moved back
    usual: float = 0.0                # the same share in the rest of the song
    habit: tuple[float, float] | None = None
    bar: tuple[float, float] = (0.0, 0.0)
    eighths: tuple[float, float] = (0.0, 0.0)
    seams: int = 0                    # attacks doubled or missing at the edges once moved back
    weight: float = 0.0
    closer: np.ndarray | None = None  # of every attack: how much nearer to its habit it would be moved back
    doubt: bool = False               # late by one amount or early by another: nothing tells which

    @property
    def total(self) -> float:
        gain = lambda x: x[1] - x[0]
        return gain(self.with_others) + (gain(self.habit) + gain(self.bar) if self.habit else gain(self.eighths)) - _SEAM * min(self.seams, 3)

    @property
    def rank(self) -> float:
        return self.total * self.weight ** 0.3


def _seams(x: np.ndarray, beats: np.ndarray, guess: _Guess, habit: _Habit, beat: float) -> int:
    rest, found = np.sort(x[~guess.pick]), int((np.abs(_from(x[guess.pick] - guess.shift, x[~guess.pick])) < 0.05).sum())
    if not len(rest):
        return found
    for a, b in guess.runs:
        for i, j in ((a - 1, a), (b - 1, b)):
            if 0 <= i and j < len(x):
                p, q = beats[i] - guess.pick[i] * guess.shift / beat, beats[j] - guess.pick[j] * guess.shift / beat
                if 0 < q - p < habit.period:
                    between = habit(np.arange(p + 0.1, q - 0.1, 0.02)) > 0.7
                    found += int((between[1:] & ~between[:-1]).sum() + (between[:1].sum()))
    return found


def _look(part: Part, x: np.ndarray, others: list[Part], beats: np.ndarray, per_bar: int, beat: float) -> tuple[_Guess, np.ndarray] | None:
    w = part.hits[:, 1]
    theirs = _loud(others)
    if not theirs:
        return None
    moved = x[:, None] - SHIFTS
    met = np.max([_near(_from(moved, h)) for h in theirs], axis=0)
    usually = _Habit(beats, w, 1, beat)
    own = np.stack([usually(beats - s / beat) for s in SHIFTS], 1)
    closer = met - met[:, [_ZERO]]
    mean = lambda v, m: float((w[m] * v[m]).sum() / max(1e-9, w[m].sum()))
    eighth = lambda v: _near((v * 2 - np.round(v * 2)) / 2 * beat)

    def weigh(s: float, runs: list[tuple[int, int]]) -> _Guess:
        pick = np.zeros(len(x), bool)
        for a, b in runs:
            pick[a:b] = True
        rest, k = ~pick, int(np.argmin(np.abs(SHIFTS - s)))
        g = _Guess(s, pick, runs, (mean(met[:, _ZERO], pick), mean(met[:, k], pick)), weight=float(w[pick].sum()), eighths=(mean(eighth(beats), pick), mean(eighth(beats - s / beat), pick)))
        if rest.sum() >= _ELSEWHERE:
            g.usual = mean(met[:, _ZERO], rest)
            one, bar = _Habit(beats[rest], w[rest], 1, beat), _Habit(beats[rest], w[rest], per_bar, beat)
            now, back = one(beats), one(beats - s / beat)
            g.habit, g.closer = (mean(now, pick), mean(back, pick)), back - now
            g.bar = mean(bar(beats), pick), mean(bar(beats - s / beat), pick)
            g.seams = _seams(x, beats, g, bar, beat)
        return g

    guesses: list[_Guess] = []
    for k in np.flatnonzero(np.abs(SHIFTS) >= _SMALL):
        # with its habit and without: a part late for most of the song has made a habit of it
        for gain in (closer[:, k] + 0.7 * (own[:, k] - own[:, _ZERO]) - 0.6, closer[:, k] - 0.36):
            if runs := [(a, b) for a, b in _stretches(w * gain) if b - a >= _LEAST and beats[b - 1] - beats[a] >= _BARS * per_bar]:
                guesses.append(weigh(float(SHIFTS[k]), runs))
    if not guesses:
        return None
    best = max(guesses, key=lambda g: g.rank)
    pitches = _Pitches(part, others)
    sounds = _sounds(part.energy, part.hits[:, 0]) if part.energy is not None and len(part.energy) > 1 else None

    def ahead(g: _Guess, other: _Guess) -> float:
        """By how much the stretch is better explained by the first: below 0 it is the second."""
        says = pitches.prefer([(x[i], x[j - 1]) for i, j in g.runs], g.shift, other.shift)
        if sounds is not None and (~g.pick).sum() >= _ELSEWHERE:
            says += _alike(sounds, beats, g.pick, g.shift, per_bar, beat) - _alike(sounds, beats, g.pick, other.shift, per_bar, beat)
        return g.total - other.total + says

    # late by one amount or early by another, half a beat apart: a part in eighths meets the others both ways
    for _ in range(2):
        far = [g for g in guesses if abs(g.shift - best.shift) > _SMALL and g.rank > 0.6 * best.rank]
        rivals = [weigh(max(far, key=lambda g: g.rank).shift, best.runs)] if far else []
        turned = float(best.shift - np.sign(best.shift) * beat / 2)
        if _SMALL <= abs(turned) <= SHIFTS[-1] + 0.02:
            rivals.append(weigh(turned, best.runs))
        by, other = min(((ahead(best, g), g) for g in rivals), key=lambda r: r[0], default=(1.0, best))
        best.doubt = by < _DOUBT
        if by >= 0:
            break
        best = max((g for g in guesses if abs(g.shift - other.shift) <= 0.03), key=lambda g: g.rank, default=other)
    return best, np.sort(np.concatenate(theirs))


def _on(phases: np.ndarray, beat: float, *points: float, within: float = 0.02) -> np.ndarray:
    return np.min([np.abs(np.mod(phases + 0.5 - f, 1) - 0.5) for f in points], axis=0) * beat < within


def _placed(shift: float, phases: np.ndarray, beat: float) -> bool:
    """A shift that is also a way of playing: a sixteenth or half a beat before or after, and in a song that swings a third or a sixth of a beat."""
    swings = len(phases) > 0 and np.mean(_on(phases, beat, 1 / 3, 2 / 3, 1 / 6, 5 / 6) & ~_on(phases, beat, 0, 1 / 4, 1 / 2, 3 / 4)) > 0.03
    return min(abs(abs(shift) - f * beat) for f in (1 / 4, 1 / 2, *((1 / 3, 1 / 6) if swings else ()))) < 0.014


def _swung(shift: float, g: _Guess, beats: np.ndarray, phases: np.ndarray, beat: float, moved: bool) -> bool:
    """The stretch may be only the swung notes, played by nobody else: the second of two eighths falls from 50% to 75% of the beat, the second of two
    sixteenths at as much of half a beat. Not where the others play it straight, triplets aside, nor when what is moved is a whole rhythm, on the beat and off it."""
    back = beats[g.pick] - shift / beat
    for whole, straight in ((1.0, (1 / 2,)), (0.5, (1 / 4, 3 / 4))):
        point = np.mod(shift / beat, whole) * beat
        if not whole * beat / 2 - 0.014 < point < whole * beat * 3 / 4 + 0.014:
            continue
        if abs(point - whole * beat * 2 / 3) > 0.014 and len(phases) and np.mean(_on(phases, beat, *straight)) > 0.03:
            continue
        one = np.mean(_on(back / whole, beat * whole, 0, within=0.035)) > 0.8
        gaps = np.concatenate([np.diff(beats[a:b]) for a, b in g.runs])
        uneven = max(np.mean(np.abs(gaps - x) < 0.12) for x in gaps) < 0.8 and min(np.mean(_on(back, beat, p, within=0.035)) for p in (0, 1 / 2)) > 0.2
        if one and not (moved and uneven):
            return True
    return False


def _sure(shift: float, g: _Guess, beats: np.ndarray, phases: np.ndarray, beat: float) -> bool:
    """`shift`: that of the guess, to the millisecond; `phases`: where in the beat all the others attack, and the part itself outside the stretch."""
    if g.doubt or g.habit is None or g.usual < 0.3 or g.habit[1] < 0.7 or g.habit[1] - g.habit[0] < 0.4:
        return False
    dense = g.pick.sum() >= 24 and g.pick.sum() >= 1.5 * sum(beats[b - 1] - beats[a] for a, b in g.runs) and g.bar[1] - g.bar[0] >= 0.85
    # when it is the very same bar as elsewhere, only moved, fewer of the others are needed: drums play much that nobody else does
    moved = min(g.habit[1] - g.habit[0], g.bar[1] - g.bar[0]) >= 0.75
    same = moved and g.pick.sum() >= 12
    if _placed(shift, phases, beat) and not dense or _swung(shift, g, beats, phases, beat, moved):
        return False
    before, after = g.with_others
    # a solo that wanders lands somewhere on the others for a few notes too
    if g.pick.sum() < 16 and (after < 0.8 or after + g.habit[1] < 1.68 or g.usual < 0.7):
        return False
    return before <= (0.6 if same else 0.45) * after and after >= (max(0.25, 0.45 * g.usual) if same else max(0.35, 0.9 * g.usual))


def _fit(part: Part, x: np.ndarray, others: list[Part], beats: np.ndarray, beat: float) -> tuple[np.ndarray, np.ndarray]:
    """For every shift, the share of the attacks that would meet the others, and that would fall on an eighth."""
    w = part.hits[:, 1] / part.hits[:, 1].sum()
    halves = (beats[:, None] - SHIFTS / beat) * 2
    return w @ np.max([_near(_from(x[:, None] - SHIFTS, h)) for h in _loud(others)], axis=0), w @ _near((halves - np.round(halves)) / 2 * beat)


def likely(part: Part, parts: list[Part], marks: np.ndarray, first: float, ms: float) -> bool:
    """Whether being off by `ms` explains the part as well as any other shift: a guitar 120 ms late is also 40 ms before the next sixteenth."""
    others = [o for o in parts if o is not part and len(o.hits)]
    if not len(part.hits) or not _loud(others):
        return True
    count, beat = np.arange(len(marks), dtype=float), float(np.median(np.diff(marks)))
    both = np.add(*_fit(part, part.hits[:, 0], others, np.interp(part.hits[:, 0], marks, count) - np.interp(first, marks, count), beat))
    return bool(both[int(np.argmin(np.abs(SHIFTS - ms / 1000)))] >= 0.85 * both.max())


def _all_along(part: Part, x: np.ndarray, others: list[Part], beats: np.ndarray, phases: np.ndarray, beat: float) -> tuple[float, float] | None:
    """(ms, the other ms it could be) of a part out of time from beginning to end. Nothing of its own to compare it with: the others and the beats
    say by how much it misses them, and half a beat apart they say the same, so whether it is late or early stays open."""
    if part.apart is not None or len(x) < 12 or not _loud(others):
        return None
    met, on = _fit(part, x, others, beats, beat)
    both = np.where(np.abs(SHIFTS) < _SMALL, 0, met + on)
    k = int(np.argmax(both))
    ms, other = 1000 * SHIFTS[k], 1000 * (SHIFTS[k] - np.sign(SHIFTS[k]) * beat / 2)
    if (met[k] < 0.45 or both[k] < 1.4 or met[_ZERO] > 0.2 or on[k] < 0.7 or on[_ZERO] > 0.25 or _placed(ms / 1000, phases, beat) or _placed(other / 1000, phases, beat) or abs(other) < 1000 * _SMALL
            or not part.exact and min(abs(ms), abs(other)) < (80 if part.role in _SLOW else 55)):
        return None
    return (float(ms), float(other)) if abs(ms) <= abs(other) else (float(other), float(ms))


def _wider(g: _Guess) -> list[tuple[int, int]]:
    """Where the others are silent only its habit says that the part is still out of time: the stretch goes on as long as it does."""
    out: list[tuple[int, int]] = []
    for i, (a, b) in enumerate(g.runs):
        first, last = out[-1][1] if out else 0, g.runs[i + 1][0] if i + 1 < len(g.runs) else len(g.pick)
        while a > first and g.closer[a - 1] > 0.5:
            a -= 1
        while b < last and g.closer[b] > 0.5:
            b += 1
        out.append((a, b))
    return out


def _loud(others: list[Part]) -> list[np.ndarray]:
    """The clear attacks of each of the others."""
    return [h for o in others if len(h := o.hits[o.hits[:, 1] >= 0.4, 0]) > 3]


def find(parts: Iterable[Part], marks: np.ndarray, first: float, per_bar: int, end: float) -> list[Late]:
    """`marks`: the beats, from before the first attack to after the last; `first`: the beginning of a bar; `end`: of what is heard."""
    parts = [p for p in parts if len(p.hits)]
    count = np.arange(len(marks), dtype=float)
    beat, origin = float(np.median(np.diff(marks))), float(np.interp(first, marks, count))
    out = []
    for part in parts:
        others = [o for o in parts if o is not part]
        if len(part.hits) < _LEAST or not others:
            continue
        x = part.hits[:, 0]
        apart = None if part.apart is None else _apart(part.apart, x)
        if apart is not None and not (np.abs(apart) >= _SMALL).any():
            continue      # as it was recorded, together with the rest of the recording
        lag = 0.0 if apart is None else _lag(part, others, np.abs(apart) < 0.02)
        beats = np.interp(x - lag, marks, count) - origin
        looked = _look(part, x - lag, others, beats, per_bar, beat)
        phases = np.interp(np.concatenate(_loud(others) or [x[:0]]), marks, count) - origin
        shift = _exact(*looked, x - lag) if looked else 0.0
        if looked is None or not _sure(shift, looked[0], beats, np.concatenate([phases, beats[~looked[0].pick]]), beat):
            if all_along := _all_along(part, x - lag, others, beats, phases, beat):
                out.append(Late(part.id, all_along[0], [(0.0, end)], [(float(x[0]), float(x[-1]))], other=all_along[1]))
            continue
        g, ms = looked[0], 1000 * shift
        if apart is not None and not (abs(np.nanmedian(apart[g.pick]) - shift) < 0.03 and abs(np.nanmedian(apart[~g.pick])) < 0.02):
            continue      # its clips say otherwise
        if abs(ms) < 1000 * _SMALL + 8:
            continue
        if apart is None:
            runs = _wider(g)
            spans = [_cut(x, a, b, ms / 1000, end) for a, b in runs]
        else:      # the clips say from where to where, and by how much
            clips = [c for c in sorted(part.apart) if abs(c[2] - shift) < 0.03 and ((x[g.pick] >= c[0]) & (x[g.pick] < c[1])).any()]
            if not clips:
                continue
            ms, spans = 1000 * float(np.median([c[2] for c in clips])), []
            for a, b, _ in clips:
                if spans and a - spans[-1][1] < 0.02:      # one piece, cut in two
                    a = spans.pop()[0]
                spans.append((max(0.0, a), min(end, b)))
            runs = [(int(np.searchsorted(x, a)), int(np.searchsorted(x, b))) for a, b in spans]
        out.append(Late(part.id, ms, spans, [(float(x[a]), float(x[b - 1])) for a, b in runs], like=_like(x, runs), guess=g))
    return sorted(out, key=lambda f: -abs(f.ms) * sum(b - a for a, b in f.heard))


def _exact(g: _Guess, theirs: np.ndarray, x: np.ndarray) -> float:
    """The shift to the millisecond: by how much the attacks miss the others, next to how much they do in the rest of the song."""
    off, base = _from(x[g.pick] - g.shift, theirs), _from(x[~g.pick], theirs)
    off, base = off[np.abs(off) < 0.045], base[np.abs(base) < 0.045]
    return g.shift + (float(np.median(off)) if len(off) else 0.0) - (float(np.median(base)) if len(base) >= 5 else 0.0)


def _apart(clips: list[tuple[float, float, float]], x: np.ndarray) -> np.ndarray:
    """By how many seconds the clip each attack belongs to is off its recording; nan: nobody knows."""
    out = np.full(len(x), np.nan)
    for a, b, by in clips:
        out[(x >= a) & (x < b)] = by
    return out


def _lag(part: Part, others: list[Part], still: np.ndarray) -> float:
    """How late the attacks of a separated instrument are read all along, up to 80 ms: that is how it was recorded, not a fault.
    Told by the clips that are where they were (`still`) alone: a fault that lasts most of the song would pass for the way it was recorded."""
    if still.sum() < 10:
        return 0.0
    theirs = _loud(others)
    if not theirs:
        return 0.0
    tried = SHIFTS[np.abs(SHIFTS) <= 0.0801]
    met = np.max([_near(_from(part.hits[still, :1] - tried, h)) for h in theirs], axis=0).mean(0)
    best = int(np.argmax(met))
    return float(tried[best]) if met[best] > met[len(tried) // 2] + 0.1 else 0.0


def _cut(x: np.ndarray, a: int, b: int, shift: float, end: float) -> tuple[float, float]:
    """The stretch to move: from just before its first attack to just before the next one in time, which a part brought back later must not cover."""
    start = max(0.0, x[a] - 0.03, x[a - 1] + 0.01 if a else 0.0)
    stop = (x[b] - 0.03 if b < len(x) else end) - max(0.0, -shift)
    return float(start), float(max(stop, x[b - 1] + 0.03))


def _like(x: np.ndarray, runs: list[tuple[int, int]]) -> tuple[float, float] | None:
    """The longest stretch it plays in time."""
    edges = [0, *(i for run in runs for i in run), len(x)]
    free = [(a, b) for a, b in zip(edges[::2], edges[1::2]) if b - a >= _ELSEWHERE // 2]
    if not free:
        return None
    a, b = max(free, key=lambda r: r[1] - r[0])
    return float(x[a]), float(x[b - 1])
