"""Who does not agree with the others: a part on the wrong notes for a bar or two, a part out of tune, a click in one track.

An average over the song hides all three, so they are looked for bar by bar and against the other tracks, never against 440 Hz or a list of chords.
Voices are left out: they glide, and nobody sings exactly on the chord."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.ndimage import maximum_filter1d

from plak.core.models import SAMPLE_RATE

from . import theory
from .listen_harmony import HOP, RATE

FRAME = HOP / RATE                   # seconds of a column of the chroma
NEAR, FAR = 0.35, 1.0                # how much better, added up bar by bar, before a part is said to be 1-2 semitones off, or more
TIE = 0.3                            # what a bar must gain to speak for a mistake
HOME = 0.12                          # how much more of it must belong to the key once mended
CENTS = 22.0                         # beyond this the ear hears two pitches and not one

SOFT = {"vocals", "drums", "kick", "snare", "toms", "hihat", "cymbals", "fx", "mix"}


@dataclass
class Off:
    track: Any
    start: float
    end: float
    shift: float         # semitones to add
    always: bool = False # wherever it plays


# --- bars -----------------------------------------------------------------------------------------------------------

def bars(downbeats: list[float], length: float, count: int) -> tuple[list[tuple[float, float]], np.ndarray]:
    """(seconds of each bar, first column of each and the end of the last). Bars under 1.4 s go two by two: a note alone says nothing."""
    lines = [d for d in downbeats if -0.05 <= d <= length + 0.05]
    size = float(np.median(np.diff(lines))) if len(lines) > 2 else 0.0
    if not size:
        lines, size = list(np.arange(0, length + 0.05, 2.0)), 2.0
    if size < 1.4:
        lines, size = lines[::2], 2 * size
    if lines and lines[0] > 0.5 * size:
        lines = [max(0.0, lines[0] - size), *lines]
    if lines and length - lines[-1] > 0.5 * size:
        lines.append(length)
    spans = [(max(0.0, a), min(length, b)) for a, b in zip(lines, lines[1:], strict=False) if b - a > 0.3]
    # a column hears two steps: the last one would already hear the bar after
    return spans, np.array([[min(count, round(a / FRAME)), min(count, round(b / FRAME) - 1)] for a, b in spans], int).reshape(-1, 2)


def _tonal(track: Any) -> bool:
    """It plays notes: a shaker has a loudest frequency too, but nearly all of its sound is elsewhere."""
    if track.role in SOFT or track.struck or track.chroma is None or track.bend is None or track.lufs is None:
        return False
    whole = track.energy.sum(axis=0)
    return float(whole[:17].sum()) > (0.5 if track.role == "other" else 0.3) * float(whole.sum())      # below 2 kHz, where the chroma listens


@dataclass
class _Song:
    tracks: list[Any]
    spans: list[tuple[float, float]]
    notes: np.ndarray        # (tracks, bars, 12) share of each pitch class
    level: np.ndarray        # (tracks, bars) amplitude
    plays: np.ndarray        # (tracks, bars)
    bend: np.ndarray         # (tracks, bars, 12) where each pitch class falls between two semitones: a turn is 100 cents. Added up, the length is how much they agree


def gather(parts: list[Any], downbeats: list[float], length: float) -> _Song | None:
    """What the two searches need, bar by bar. None: nobody to compare with."""
    tracks = [t for t in parts if _tonal(t)]
    if len(tracks) < 2:
        return None
    count = min(t.chroma.shape[1] for t in tracks)
    spans, edges = bars(downbeats, length, count)
    if not spans:
        return None
    notes, level, bend = np.zeros((len(tracks), len(spans), 12)), np.zeros((len(tracks), len(spans))), np.zeros((len(tracks), len(spans), 12), complex)
    plays = np.zeros(level.shape, bool)
    for i, t in enumerate(tracks):
        amp, loud = np.sqrt(t.chroma[:, :count]), t.chroma[:, :count].sum(axis=0)
        turn = t.bend[:, :count] / np.maximum(t.chroma[:, :count], 1e-20) * amp
        usual = float(np.percentile(loud, 95))
        for k, (a, b) in enumerate(edges):
            if b - a < 5 or not (total := float(amp[:, a:b].sum())):
                continue
            notes[i, k], bend[i, k] = amp[:, a:b].sum(axis=1) / total, turn[:, a:b].sum(axis=1) / total
            level[i, k] = np.sqrt(loud[a:b].mean())
            plays[i, k] = usual > 0 and (loud[a:b] >= 0.05 * usual).mean() >= 0.3      # 13 dB down it is a tail, or what a separation leaves behind
    return _Song(tracks, spans, notes, level, plays, bend)


def _always(song: _Song, i: int, stretches: list[tuple[int, int]]) -> bool:
    inside = np.zeros(len(song.spans), bool)
    for a, b in stretches:
        inside[a:b] = True
    return bool(song.plays[i][inside].sum() >= 0.85 * song.plays[i].sum())


# --- wrong notes ----------------------------------------------------------------------------------------------------

def _fits(notes: np.ndarray, rest: np.ndarray) -> np.ndarray:
    """(…, 12): how well `notes`, moved by 0…11 semitones, sit on `rest`: +1 all on its strongest notes, -1 all a semitone away from them."""
    top = rest / np.maximum(rest.max(axis=-1, keepdims=True), 1e-12)
    value = top - np.maximum(np.roll(top, 1, -1), np.roll(top, -1, -1)) * (1 - top)
    return np.stack([(np.roll(notes, s, -1) * value).sum(axis=-1) for s in range(12)], axis=-1)


def _others(song: _Song, i: int, weighed: np.ndarray) -> np.ndarray:
    return weighed.sum(axis=0) - weighed[i]


def _signed(s: int) -> int:
    return (s + 5) % 12 - 5


def _label(chords: list[dict[str, Any]], a: float, b: float) -> np.ndarray:
    out = np.zeros(12)
    for c in chords:
        both = min(b, c["end"]) - max(a, c["start"])
        if both > 0.1 and (h := theory.loose_chord(c["name"])):
            out[list(set(h.pcs) | {h.bass})] += both
    return out


def _around(rest: np.ndarray, key: str | None, bars: int = 4) -> np.ndarray:
    """(bars, 12), 0 to 1: how much each pitch class belongs there, from what the others play in the bars nearby and from the key."""
    out = np.zeros_like(rest)
    for k in range(len(rest)):
        heard = rest[max(0, k - bars):k + bars + 1].sum(axis=0)
        out[k] = np.minimum(1.0, 6 * heard / max(float(heard.max()), 1e-12))
    if key and (scale := theory.scale_pcs(key)):
        out[:, list(scale)] = np.maximum(out[:, list(scale)], 0.7)
    return out


@dataclass
class _Guess:
    gain: float
    i: int
    a: int
    b: int
    s: int
    now: float
    after: float


def _runs(song: _Song, i: int, fits: np.ndarray) -> list[_Guess]:
    """For each shift the run of bars it mends best, if any."""
    at = np.flatnonzero(song.plays[i] & np.isfinite(fits[:, 0]))
    if not len(at):
        return []
    usual, out = float(np.median(fits[at, 0])), []
    for s in range(1, 12):
        near, total, first = abs(_signed(s)) <= 2, 0.0, 0
        best: _Guess | None = None
        for q, k in enumerate(at):
            if q and (k - at[q - 1] > 1 or total <= 0):
                total, first = 0.0, q
            total += fits[k, s] - fits[k, 0] - TIE
            inside = at[first:q + 1]
            if total > (NEAR if near else FAR) and (near or len(inside) >= 3) and (best is None or total > best.gain):
                now, after = float(fits[inside, 0].mean()), float(fits[inside, s].mean())
                rare = len(inside) < 0.6 * len(at)      # what it does nearly everywhere is no yardstick
                if now < min(-0.05 if near else 0.1, usual - 0.3 if rare else 1.0) and after > 0.2:
                    best = _Guess(total, i, int(inside[0]), int(k) + 1, s, now, after)
        if best:
            out.append(best)
    return out


def _mended(song: _Song, weighed: np.ndarray, g: _Guess, label: np.ndarray) -> float:
    """How much better everybody sits together once `g` is moved: the part that is right gains nothing by following the wrong one."""
    total = 0.0
    for k in range(g.a, g.b):
        after = weighed[:, k].copy()
        after[g.i] = np.roll(after[g.i], g.s)
        who = np.flatnonzero(song.plays[:, k])
        for j in who:
            old, new = weighed[:, k].sum(axis=0) - weighed[j, k], after.sum(axis=0) - after[j]
            if old.max() > 0 and new.max() > 0:
                total += float(_fits(after[j] / after[j].sum(), new)[0] - _fits(song.notes[j, k], old)[0])
        moved = np.roll(song.notes[g.i, k], g.s)
        if label[k].any():
            total += float(_fits(moved, label[k])[0] - _fits(song.notes[g.i, k], label[k])[0])
    return total


def _edges(song: _Song, g: _Guess, weighed: np.ndarray, beat: float) -> tuple[float, float]:
    """Seconds, inside those bars, where the shift really mends: a single long note is not a whole bar."""
    a, b = song.spans[g.a][0], song.spans[g.b - 1][1]
    if g.b - g.a > 2 or beat <= 0:
        return a, b
    gain = []
    for k in range(g.a, g.b):
        x, y = round(song.spans[k][0] / FRAME), round(song.spans[k][1] / FRAME)
        notes, rest = np.sqrt(song.tracks[g.i].chroma[:, x:y]).T, _others(song, g.i, weighed)[k]
        fits = _fits(notes, np.broadcast_to(rest, notes.shape))
        gain += list(fits[:, g.s] - fits[:, 0])
    ends = np.concatenate([[0.0], np.cumsum(gain)])
    low = np.minimum.accumulate(ends)
    last = int(np.argmax(ends - low))
    first = int(np.argmin(ends[:last + 1]))
    if last <= first:
        return a, b
    # a column hears a third of a second from where it starts: the first one that hears a note starts before it
    start, end = a + beat * round((first + 0.7) * FRAME / beat), a + beat * round((last + 0.7) * FRAME / beat)
    return (start if start - a > 0.8 * beat else a), (end if b - end > 0.8 * beat and end - start > 0.8 * beat else b)


def wrong_notes(song: _Song, key: str | None, chords: list[dict[str, Any]], beat: float = 0.0) -> list[Off]:
    """Parts that for a bar or more play a semitone off the others, or for a few bars in another key. One reason for each moment."""
    weighed = song.notes * song.level[:, :, None]
    label = np.array([_label(chords, a, b) for a, b in song.spans])
    guesses = []
    for i, t in enumerate(song.tracks):
        if t.settled:
            continue
        rest = _others(song, i, weighed)
        fits = _fits(song.notes[i], rest)
        fits[rest.max(axis=-1) <= 0] = np.nan
        home = _around(rest, key)
        for g in _runs(song, i, fits):
            # a tension of the chord belongs to the key; a part moved by mistake leaves it, and comes back once mended
            notes, there = song.notes[i, g.a:g.b], home[g.a:g.b]
            inside, moved = float((notes * there).sum(axis=1).mean()), float((np.roll(notes, g.s, 1) * there).sum(axis=1).mean())
            if moved - inside > (HOME if g.b - g.a < 4 else HOME / 3):
                guesses.append(g)
    ranked = sorted(((_mended(song, weighed, g, label), g) for g in guesses), key=lambda x: -x[0])
    out: list[_Guess] = []
    for total, g in ranked:
        if total > 0.8 and not any(g.a < o.b and o.a < g.b for o in out):
            out.append(g)
    return [Off(song.tracks[g.i], *_edges(song, g, weighed, beat), _signed(g.s), _always(song, g.i, [(g.a, g.b)])) for g in out]


# --- tuning ---------------------------------------------------------------------------------------------------------

def _angle(x: complex) -> float:
    return float(np.angle(x)) * 50 / np.pi


def _apart(song: _Song, i: int, whole: np.ndarray) -> list[tuple[int, int, float, float]]:
    """(from bar, to bar, cents away from the others, how steady) where a part keeps the same distance from the others."""
    voice = np.sqrt(song.level) * song.plays      # how many say it counts more than who is louder
    weighed = whole * voice
    rest, loud = weighed.sum(axis=0) - weighed[i], voice.sum(axis=0) - voice[i]
    rest, loud = rest + 0.4 * loud / np.maximum(1, song.plays.sum(axis=0) - 1), loud * (1 + 0.4 / np.maximum(1, song.plays.sum(axis=0) - 1))      # between two parts alone, 440 Hz has the casting vote
    agree = np.abs(rest) > 0.7 * np.maximum(loud, 1e-12)
    at = np.flatnonzero(song.plays[i] & agree & (loud > 0))
    away = whole[i, at] * np.conj(rest[at] / np.abs(rest[at])) if len(at) else np.zeros(0, complex)
    # a bar is weighed by how steady it is: the slides of a bass count little
    off = (np.abs(away) > 0.6) & (np.abs([_angle(x) for x in away]) > 0.8 * CENTS)
    out, q = [], 0
    while q < len(at):
        if not off[q]:
            q += 1
            continue
        end = q + 1
        while end < len(at) and (off[end] or end + 1 < len(at) and off[end + 1]) and abs(_angle(away[end] * np.conj(away[q:end].sum()))) < CENTS:
            end += 1
        while not off[end - 1]:
            end -= 1
        mean, seconds = away[q:end].mean(), sum(song.spans[k][1] - song.spans[k][0] for k in at[q:end])
        if end - q >= 2 and seconds >= 3.5 and abs(mean) > 0.7 and abs(_angle(mean)) >= CENTS:
            out.append((int(at[q]), int(at[end - 1]) + 1, _angle(mean), float(abs(mean))))
        q = end
    return out


def _retuned(song: _Song, i: int, a: int, b: int, cents: float) -> np.ndarray:
    """(bars, 12): the notes of a part once it is moved by `cents`."""
    out = np.zeros((b - a, 12))
    for k in range(a, b):
        where = np.arange(12) + np.angle(song.bend[i, k]) / (2 * np.pi) + cents / 100
        np.add.at(out[k - a], np.rint(where).astype(int) % 12, song.notes[i, k])
    return out


def untuned(song: _Song) -> list[Off]:
    """Parts 22-60 cents away from the others, for two bars or more. What is mended is put right in `song` too, so that the wrong notes are looked for in tune."""
    out: list[Off] = []
    skip = {i for i, t in enumerate(song.tracks) if t.settled}
    while True:
        whole = song.bend.sum(axis=2)
        found = [(b - a, steady, i, a, b, cents) for i in range(len(song.tracks)) if i not in skip for a, b, cents, steady in _apart(song, i, whole)]
        if not found:
            return sorted(out, key=lambda o: o.start - o.end)
        i = max(found, key=lambda f: f[0] * f[1])[2]
        skip.add(i)
        stretches = [f for f in found if f[2] == i]
        mended: list[Off] = []
        for *_, a, b, cents in stretches:
            weighed = song.notes * song.level[:, :, None]
            rest = (weighed.sum(axis=0) - weighed[i])[a:b]
            ways = [c for c in (-cents, 100 - cents, -100 - cents) if abs(c) <= 65]
            fix = max(ways, key=lambda c: float(np.nansum(_fits(_retuned(song, i, a, b, c), rest)[:, 0])) - abs(c) / 1000)
            song.notes[i, a:b] = _retuned(song, i, a, b, fix)
            song.bend[i, a:b] = song.notes[i, a:b]
            played = np.flatnonzero(song.plays[i, a:b]) + a
            mended.append(Off(song.tracks[i], song.spans[played[0]][0], song.spans[played[-1]][1], fix / 100))
        # one instrument is out of tune in one way: the same distance everywhere is one fault, and it is mended everywhere
        if max(o.shift for o in mended) - min(o.shift for o in mended) < 0.12 and _always(song, i, [f[3:5] for f in stretches]):
            weights = [o.end - o.start for o in mended]
            mended = [Off(song.tracks[i], min(o.start for o in mended), max(o.end for o in mended), float(np.average([o.shift for o in mended], weights=weights)), True)]
        out += mended


# --- clicks ---------------------------------------------------------------------------------------------------------

def ticks(audio: np.ndarray, jump: float = 0.04, times: float = 8.0) -> np.ndarray:
    """(clicks, 2): second and size of what jumps for a couple of milliseconds and has nothing like it in the 50 ms before and after.

    In the mix a hi-hat nearby is enough to hide a click; alone, the track shows it."""
    size, best = SAMPLE_RATE // 1000, {}
    for c in range(audio.shape[1]):
        bend = np.abs(np.diff(audio[:, c], 2))
        n = len(bend) // size
        if n < 60:
            continue
        peak = bend[:n * size].reshape(n, size).max(axis=1)
        if peak.max() < jump:
            continue
        beside = maximum_filter1d(np.pad(peak, 56), 49)      # of the 24 ms on each side of its place
        at = np.arange(n) + 56
        near = np.maximum(beside[at - 27], beside[at + 27])      # from 3 to 51 ms away: some clicks are two jumps, one right after the other
        for k in np.flatnonzero((peak > jump) & (peak > times * near)):
            best[int(k)] = max(best.get(int(k), 0.0), float(peak[k]))
    groups: list[list[int]] = []
    for k in sorted(best):
        if groups and k - groups[-1][-1] < 5:
            groups[-1].append(k)
        else:
            groups.append([k])
    return np.array([((g[0] + g[-1] + 1) / 2 * size / SAMPLE_RATE, max(best[k] for k in g)) for g in groups], float).reshape(-1, 2)
