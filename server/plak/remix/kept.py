"""What changed between two versions of a project in a stretch: the musical data first, then the sound, only of the tracks that differ.

Notes and clips are compared where they are heard, not how they are written: joining, splitting or lengthening clips, or playing them again, is no change."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any, NamedTuple

import numpy as np

from plak.core import lang
from plak.core.models import SAMPLE_RATE, Clip, Project, Track

TICK = 0.004        # s: under this two notes start together
RING = 0.25         # s: a note that began earlier counts if it holds this long inside the stretch
EDGE = 0.1          # s: a crossfade over the border, or a hit just before it, belongs to whoever is next door
DB = 0.05
MICRO = 0.0025     # s: a little more than the fade the engine gives to a cut edge
LINEAR = {"eq", "filter", "reverb", "delay", "chorus", "tremolo", "width"}      # effects that give the same on a part whole or in pieces


class Note(NamedTuple):
    pitch: float
    start: float
    end: float
    velocity: float
    gain: float


class Piece(NamedTuple):
    start: float
    end: float
    source: tuple[Any, ...]     # recording, speed, pitch
    phase: float                # where the recording would begin on the timeline
    gain: float


def pairs(old: Project, new: Project) -> list[tuple[Track | None, Track | None]]:
    """Each track with itself in the other version; one that was made again is recognised by its name."""
    was = {t.id: t for t in old.tracks}
    here = {t.id for t in new.tracks}
    spare = {t.name: t for t in old.tracks if t.id not in here}
    out = [(was.get(t.id) or spare.pop(t.name, None), t) for t in new.tracks]
    used = {id(x) for x, _ in out if x}
    return out + [(t, None) for t in old.tracks if id(t) not in used]


def changes(old: Project, new: Project, a: float, b: float, render: Callable[..., np.ndarray], ids: list[str] | None = None) -> list[str]:
    """One line for each track that is not what it was between `a` and `b`; `ids` are of the new version, None is everything."""
    rows = [(x, y, told) for x, y in pairs(old, new) if (told := _track(old, x, new, y, a, b))]
    out, moved = [], {}
    for k, (x, y, told) in enumerate(rows):
        if ids is not None and not (y and y.id in ids) or not (where := _heard(old, [x], new, [y], a, b, render)):
            continue
        if k not in moved:      # a part split over more tracks, or moved to another one: together they may still be what it was
            family = _family(old, new, rows, k, a, b)
            xs, ys = ([rows[i][side] for i in family] for side in (0, 1))
            moved |= dict.fromkeys(family, len(family) > 1 and (_shared(old, xs, new, ys, a, b) or not _heard(old, xs, new, ys, a, b, render)))
        if not moved[k]:
            out.append(f"{(y or x).name}: {', '.join(told)} ({where})")
    if ids is None and (told := _master(old, new)):
        out.append(told)
    if out and abs(old.bpm - new.bpm) > 0.01:
        out.insert(0, lang.t("the tempo went from {old} to {new} bpm", old=f"{old.bpm:g}", new=f"{new.bpm:g}"))
    return out


def on(p: Project, t: Track | None) -> bool:
    return bool(t) and not t.mute and (t.solo or not any(x.solo for x in p.tracks))


def _track(old: Project, x: Track | None, new: Project, y: Track | None, a: float, b: float, deep: bool = True) -> list[str]:
    was, now = (bool(t) and on(p, t) and _plays(t, a, b) for p, t in ((old, x), (new, y)))
    if not was and not now:
        return []
    if was != now:
        return [lang.t("it plays there now##change") if now else lang.t("it no longer plays there##change")]
    out = [*_music(x, y, a, b)]
    if (x.instrument, x.instrument_params) != (y.instrument, y.instrument_params):
        out.append(lang.t("another instrument##change"))
    if move := _moved(_lane(x, "gainDb"), _lane(y, "gainDb"), a, b, DB, -60):
        out.append(lang.t("volume {db} dB##change", db=f"{move:+.1f}"))
    if _moved(_lane(x, "pan"), _lane(y, "pan"), a, b, 0.01):
        out.append(lang.t("left-right position##change"))
    if kinds := _effects(x, y, a, b):
        out.append(lang.t("effects: {list}##change", list=", ".join(kinds)))
    if deep:        # what ducks under a track changes with it
        for source in {str(e.params.get("source")) for e in y.effects if e.enabled and e.type == "duck"}:
            pair = next((p for p in pairs(old, new) if p[1] and p[1].id == source), None)
            if pair and _track(old, pair[0], new, pair[1], a, b, deep=False):
                out.append(lang.t("it ducks under “{name}”, which changed##change", name=pair[1].name))
    return out


def _family(old: Project, new: Project, rows: list[tuple[Track | None, Track | None, list[str]]], k: int, a: float, b: float) -> list[int]:
    """The changed tracks that passed notes or recordings to each other, `k` included."""
    def matter(p: Project, t: Track | None) -> set[Any]:
        if not on(p, t):
            return set()
        return {(n.pitch, round(n.start, 2)) for n in _inside(_notes(t), a, b)} if t.kind == "midi" else {q.source[0] for q in _pieces(t) if q.start < b and q.end > a}

    was, now = [matter(old, x) for x, _, _ in rows], [matter(new, y) for _, y, _ in rows]
    out = [k]
    for i in out:       # it grows while it is read
        out += [j for j in range(len(rows)) if j not in out and (was[i] & now[j] or was[j] & now[i])]
    return out


def _shared(old: Project, xs: list[Track | None], new: Project, ys: list[Track | None], a: float, b: float) -> bool:
    """The same notes on tracks that all sound the same, whoever plays them: no render, because two takes of a sampled hit differ a little."""
    xs, ys = [t for t in xs if on(old, t)], [t for t in ys if on(new, t)]
    if not xs or not ys or any(t.kind != "midi" or any(e.enabled and e.type not in LINEAR for e in t.effects) for t in (*xs, *ys)):
        return False
    one = xs[0]
    if any((t.instrument, t.instrument_params) != (one.instrument, one.instrument_params) or _effects(one, t, a, b) or _moved(_lane(one, "gainDb"), _lane(t, "gainDb"), a, b, DB, -60)
           or _moved(_lane(one, "pan"), _lane(t, "pan"), a, b, 0.01) for t in (*xs[1:], *ys)):
        return False
    return not _music(*(one.model_copy(update={"clips": [c for t in side for c in t.clips]}) for side in (xs, ys)), a, b)


def _plays(t: Track, a: float, b: float) -> bool:
    return bool(_inside(_notes(t), a, b)) if t.kind == "midi" else any(q.start < b - EDGE and q.end > a + EDGE for q in _pieces(t))


def _inside(notes: list[Note], a: float, b: float) -> list[Note]:
    last = b - (EDGE / 2 if b - a > 1 else TICK)
    return [n for n in notes if n.start < last and n.end > a and (n.start >= a - TICK or n.end > a + RING)]


# --- notes and clips ---

def _notes(t: Track) -> list[Note]:
    out: list[Note] = []
    cut = []
    for c in t.clips:
        if c.muted:
            continue
        for n in c.notes or []:
            start, end = c.start + n.start - c.offset, min(c.start + n.start - c.offset + n.duration, c.start + c.duration)
            if end > c.start + TICK and start < c.start + c.duration - TICK:
                (out if start >= c.start - TICK else cut).append(Note(n.pitch + int(c.transpose), max(start, c.start), end, n.velocity, c.gain_db))
    for n in sorted(cut, key=lambda n: n.start):        # the rest of a note held across a split: one note
        k = next((i for i, m in enumerate(out) if m.pitch == n.pitch and abs(m.end - n.start) < 0.01 and abs(m.gain - n.gain) < DB), None)
        if k is None:
            out.append(n)
        else:
            out[k] = out[k]._replace(end=n.end)
    return sorted(out, key=lambda n: (n.start, n.pitch))


def _pieces(t: Track) -> list[Piece]:
    return [Piece(c.start, c.start + c.duration, (c.asset_id, round(c.stretch, 6), round(c.transpose, 3)), c.start - c.offset, c.gain_db) for c in t.clips if c.asset_id and not c.muted]


def _music(x: Track, y: Track, a: float, b: float) -> list[str]:
    out = []
    if x.kind != y.kind:
        return [lang.t("notes turned into audio, or the other way round##change")]
    if y.kind == "midi":
        one, two = _notes(x), _notes(y)
        lost = sorted([*_odd(_inside(one, a, b), two, a, b), *_odd(_inside(two, a, b), one, a, b)], key=lambda n: n.start)
        if lost:
            out.append(lang.t("notes, the first at {time}##change", time=clock(max(a, lost[0].start))))
    else:
        one, two = _pieces(x), _pieces(y)
        edges = sorted({a, b, *(t for q in (*one, *two) for t in (q.start, q.end) if a < t < b)})
        for s, e in zip(edges, edges[1:]):
            if e - s < 0.005 or (b - a > 4 * EDGE and (e <= a + EDGE or s >= b - EDGE)):
                continue
            here = [sorted(q for q in side if q.start < (s + e) / 2 < q.end) for side in (one, two)]
            if len(here[0]) != len(here[1]) or any(p.source != q.source or abs(p.phase - q.phase) > 0.002 or abs(p.gain - q.gain) > DB for p, q in zip(*(sorted(h, key=lambda q: (str(q.source), q.phase)) for h in here))):
                out.append(lang.t("clips, from {time}##change", time=clock(s)))
                break
    if _fades(x, a, b) != _fades(y, a, b):
        out.append(lang.t("fades##change"))
    return out


def _odd(some: list[Note], others: list[Note], a: float, b: float) -> list[Note]:
    """The notes of `some` that `others` does not play the same way, one for one: a note doubled is louder. One already ringing at `a` only has to be there."""
    by: dict[float, list[Note]] = {}
    for n in others:
        by.setdefault(n.pitch, []).append(n)

    def same(n: Note, m: Note) -> bool:
        begins = n.start < a - TICK and m.start < a - TICK or abs(n.start - m.start) <= TICK
        return begins and abs(min(n.end, b) - min(m.end, b)) <= 0.02 and abs(n.velocity - m.velocity) <= 0.02 and abs(n.gain - m.gain) <= DB

    out = []
    for n in some:
        left = by.get(n.pitch, [])
        k = next((i for i, m in enumerate(left) if same(n, m)), None)
        if k is None:
            out.append(n)
        else:
            left.pop(k)
    return out


def _fades(t: Track, a: float, b: float) -> list[tuple[float, float]]:
    def spans(c: Clip) -> list[tuple[float, float]]:
        return [(c.start, c.start + c.fade_in), (c.start + c.duration, c.start + c.duration - c.fade_out)]

    return sorted((round(x, 2), round(y, 2)) for c in t.clips if not c.muted and (c.notes or c.asset_id) for x, y in spans(c) if abs(x - y) > 0.02 and min(x, y) < b - EDGE and max(x, y) > a + EDGE)


# --- settings ---

def _lane(t: Track, name: str) -> tuple[np.ndarray, np.ndarray]:
    """(times, values): the drawn line, which replaces the fixed value (docs/CONTRACT.md)."""
    points = t.automation.get(name) or []
    fixed = {"gainDb": t.gain_db, "pan": t.pan}
    if not points:
        head, _, key = name.partition(".")
        value = fixed[name] if name in fixed else next((e.params.get(key) for e in t.effects if e.id == head), None)
        return np.zeros(1), np.array([float(value) if isinstance(value, (int, float)) else np.nan])
    return np.array([p.time for p in points]), np.array([p.value for p in points])


def _moved(x: tuple[np.ndarray, np.ndarray], y: tuple[np.ndarray, np.ndarray], a: float, b: float, least: float, floor: float = -np.inf) -> float:
    """How far the second line is from the first at its farthest point in the stretch, 0 if they agree."""
    at = np.unique(np.clip([*np.linspace(a, b, 9), *(t + d for line in (x, y) for t in line[0] if a < t < b for d in (-0.002, 0.002))], a, b))
    gap = np.nan_to_num(np.maximum(np.interp(at, *y), floor) - np.maximum(np.interp(at, *x), floor), nan=0.0 if np.isnan(x[1]).all() and np.isnan(y[1]).all() else 99.0)
    far = float(gap[np.argmax(np.abs(gap))])
    return far if abs(far) > least else 0.0


def _effects(x: Track, y: Track, a: float, b: float) -> list[str]:
    one, two = ([e for e in t.effects if e.enabled] for t in (x, y))
    if [e.type for e in one] != [e.type for e in two]:
        kinds = [e.type for e in one], [e.type for e in two]
        return sorted(set(kinds[0]) ^ set(kinds[1])) or sorted(set(kinds[1]))
    out = []
    for e, f in zip(one, two):
        drawn = {k.partition(".")[2] for t, fx in ((x, e), (y, f)) for k in t.automation if k.partition(".")[0] == fx.id}
        fixed = [{k: v for k, v in fx.params.items() if k not in drawn} for fx in (e, f)]
        if fixed[0] != fixed[1] or any(_moved(_lane(x, f"{e.id}.{k}"), _lane(y, f"{f.id}.{k}"), a, b, 1e-3) for k in drawn):
            out.append(e.type)
    return out


def _master(old: Project, new: Project) -> str:
    def settings(p: Project) -> list[Any]:
        return [p.master.limiter, p.master.ceiling_db, [(e.type, e.params) for e in p.master.effects if e.enabled]]

    if abs(db := new.master.gain_db - old.master.gain_db) > DB:
        return lang.t("master: volume {db} dB##change", db=f"{db:+.1f}")
    return lang.t("master: effects or limiter##change") if settings(old) != settings(new) else ""


# --- the sound ---

def _heard(old: Project, xs: list[Track | None], new: Project, ys: list[Track | None], a: float, b: float, render: Callable[..., np.ndarray]) -> str:
    """Where the difference can be heard, empty if nowhere."""
    def play(p: Project, tracks: list[Track | None]) -> np.ndarray:
        end, ids = min(b, p.duration), [t.id for t in tracks if on(p, t)]
        return render(p, a, end, track_ids=ids, apply_master=False) if ids and end > a else np.zeros((0, 2), np.float32)

    one, two = play(old, xs), play(new, ys)
    n, block = max(len(one), len(two)), SAMPLE_RATE // 4
    one, two = (np.pad(v, ((0, n - len(v)), (0, 0))) for v in (one, two))
    if len(ys) > 1:     # a part cut over two tracks: each edge gets that fade, which on one track it would not
        for t in (c.start + d for q in (*xs, *ys) if q for c in q.clips if c.asset_id for d in (0, c.duration)):
            i, j = (max(0, round((t - a + d) * SAMPLE_RATE)) for d in (-MICRO, MICRO))
            two[i:j] = one[i:j]
    size = lambda v: float(np.sqrt(np.mean(np.square(v, dtype=np.float64)))) if len(v) else 0.0  # noqa: E731
    least = max(3e-4, 0.01 * (size(one) or size(two)))      # what is written already differs: this only drops what nobody hears
    moved = [a + i / SAMPLE_RATE for i in range(0, n, block) if size(one[i:i + block] - two[i:i + block]) > least]
    return lang.t("{seconds} s, from {start} to {end}##change", seconds=f"{len(moved) / 4:.1f}", start=clock(moved[0]), end=clock(min(b, moved[-1] + 0.25))) if moved else ""


def clock(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:05.2f}"
