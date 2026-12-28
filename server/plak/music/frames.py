"""The song instant by instant: every kind of measure on the same steps, so they can be compared and combined.

One row per step (a beat, part of a beat, a bar, a section or so many seconds). For the mix and for each track: how loud, where
the energy is, how wide, whether something strikes and when, which notes. Next to them what is known of the song: bar, section,
chord, words. `o.timeline` gives it to programs as arrays, `listen_back` with `every` as a table."""
from __future__ import annotations

import hashlib
import json
import re
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np

from plak.core import paths
from plak.core.errors import PlakError
from plak.core.lang import t
from plak.core.models import SAMPLE_RATE, Project

HOP, FFT, TONAL = 480, 2048, 8192
BANDS = (("sub", 20, 60), ("low", 60, 250), ("mid", 250, 2000), ("high", 2000, 8000), ("air", 8000, 20000))
MEASURES = ("level", "peak", *(b[0] for b in BANDS), "width", "onset", "onset_at", "pitch", "sure", *(f"chroma{i}" for i in range(12)))
STEPS, SILENT = 20_000, -90.0
UNPITCHED = ("drums", "kick", "snare", "toms", "hihat", "cymbals", "fx")
_EVERY = re.compile(r"(?:(\d+)\s*/\s*(\d+)\s*(beat|bar)s?|(\d+)?\s*(beat|bar)s?(?:\s*/\s*(\d+))?|(section))")


def edges(project: Project, start: float, end: float, every: str | float) -> np.ndarray:
    """Where each step begins, and the end of the last. `every`: "beat", "1/2 beat", "beat/4", "2 bars", "section", or seconds."""
    beats = np.array(project.beats or np.arange(0, project.duration + 60 / project.bpm, 60 / project.bpm), float)
    bars = np.array(project.downbeats or beats[::project.time_signature[0]], float)
    try:
        step = float(every)
    except (TypeError, ValueError):
        found = _EVERY.fullmatch(str(every).strip().lower())
        if not found:
            raise PlakError(t("“{every}” isn’t a step: write “beat”, “1/2 beat”, “bar”, “section” or seconds", every=str(every)[:40])) from None
        if found[7]:
            points = np.array([s.start for s in project.sections] or bars, float)
        else:
            points = bars if "bar" in (found[3], found[5]) else beats
            many, parts = (int(found[1]), int(found[2])) if found[1] else (int(found[4] or 1), int(found[6] or 1))
            if not (0 < many <= 64 and 0 < parts <= 32):
                raise PlakError(t("“{every}” isn’t a step: write “beat”, “1/2 beat”, “bar”, “section” or seconds", every=str(every)[:40])) from None
            if len(points) > 1:
                at = np.arange(0, (len(points) - 1) * parts + 1, many) / parts
                points = np.interp(at, np.arange(len(points)), points)
    else:
        if not 0.01 <= step <= 600:
            raise PlakError(t("A step goes from 0.01 to 600 seconds"))
        points = np.arange(start, end, step)
    points = points[(points > start + 0.005) & (points < end - 0.005)]
    if len(points) >= STEPS:
        raise PlakError(t("Too many steps: at most {n}. Take a shorter stretch or a longer step", n=STEPS))
    return np.concatenate([[start], points, [end]])


def _db(power: np.ndarray) -> np.ndarray:
    return np.maximum(10 * np.log10(np.maximum(power, 1e-12)), SILENT)


def _spectra(z: np.ndarray, size: int, hop: int, count: int) -> Any:
    """Power of both channels together, in pieces that fit in memory."""
    from scipy import fft

    window = np.hanning(size).astype(np.float32)
    padded = np.concatenate([np.zeros(size // 2, np.complex64), z, np.zeros(size, np.complex64)])
    frames = np.lib.stride_tricks.sliding_window_view(padded, size)[::hop][:count]
    for at in range(0, count, 1024):
        X = fft.fft(frames[at:at + 1024] * window, axis=1, overwrite_x=True)
        power = X.real ** 2 + X.imag ** 2
        half = power[:, :size // 2 + 1].copy()
        half[:, 1:size // 2] += power[:, :size // 2:-1]
        yield at, half * (0.5 / float(np.sum(window ** 2)) / size)


def measure(audio: np.ndarray, marks: np.ndarray, tonal: bool = True) -> np.ndarray:
    """[steps, MEASURES] of a sound that begins at marks[0]. `pitch` is the strongest note (MIDI, nan if none), `sure` how much it stands out, chroma how much of each pitch class (0 = C)."""
    steps, at = len(marks) - 1, np.clip(np.round((marks - marks[0]) * SAMPLE_RATE).astype(int), 0, len(audio))
    out = np.full((steps, len(MEASURES)), np.nan, np.float32)
    column = {name: i for i, name in enumerate(MEASURES)}
    out[:, 0:2], out[:, column["sub"]:column["air"] + 1] = SILENT, SILENT
    out[:, column["width"]] = out[:, column["onset"]] = out[:, column["sure"]] = 0
    out[:, column["chroma0"]:] = 0
    if not len(audio) or not np.any(audio):
        return out
    size = np.maximum(np.diff(at), 1)
    left, right = audio[:, 0].astype(np.float64), audio[:, 1].astype(np.float64)
    total = lambda x: np.diff(np.concatenate([[0.0], np.cumsum(x)])[at])
    power = total((left ** 2 + right ** 2) / 2)
    out[:, 0] = _db(power / size)
    side = total(((left - right) / 2) ** 2)
    out[:, column["width"]] = np.where(power > 1e-9 * size, side / np.maximum(power, 1e-12), 0)
    loud = np.abs(audio).max(1)
    out[:, 1] = [20 * np.log10(max(1e-6, loud[a:b].max())) if b > a else SILENT for a, b in zip(at[:-1], at[1:])]
    z = np.ascontiguousarray(audio, np.float32).view(np.complex64)[:, 0]

    count = len(audio) // HOP + 1
    where = lambda n, hop: np.clip(np.searchsorted(at, np.arange(n) * hop, "right") - 1, 0, steps - 1)
    owner, freqs = where(count, HOP), np.arange(FFT // 2 + 1) * SAMPLE_RATE / FFT
    cuts = [np.searchsorted(freqs, (lo, hi)) for _, lo, hi in BANDS]
    energy, flux, last = np.zeros((count, len(BANDS))), np.zeros(count), None
    for i, p in _spectra(z, FFT, HOP, count):
        energy[i:i + len(p)] = np.stack([p[:, a:b].sum(1) for a, b in cuts], 1)
        shape = np.log1p(1e6 * p[:, 1:])
        before = np.concatenate([last if last is not None else np.zeros((1, shape.shape[1])), shape[:-1]])
        flux[i:i + len(p)], last = np.maximum(shape - before, 0).mean(1), shape[-1:]
    held = np.maximum(np.bincount(owner, minlength=steps), 1)
    # a step shorter than a window has the frame it falls in
    near = np.clip(np.round((at[:-1] + at[1:]) / 2 / HOP).astype(int), 0, count - 1)
    empty = np.bincount(owner, minlength=steps) == 0
    for k, (name, _, _) in enumerate(BANDS):
        mean = np.bincount(owner, energy[:, k], steps) / held
        out[:, column[name]] = _db(np.where(empty, energy[near, k], mean))
    base = np.median(np.lib.stride_tricks.sliding_window_view(np.pad(flux, 10, "edge"), 21), axis=1)
    sharp = np.maximum(flux - base, 0)
    order = np.lexsort((-sharp, owner))
    first = np.unique(owner[order], return_index=True)
    best = order[first[1]]
    out[first[0], column["onset"]] = sharp[best]
    out[first[0], column["onset_at"]] = marks[0] + best * HOP / SAMPLE_RATE

    if tonal:
        hop = 2048
        n = len(audio) // hop + 1
        owner, fr = where(n, hop), np.arange(TONAL // 2 + 1) * SAMPLE_RATE / TONAL
        low, high = np.searchsorted(fr, (40, 4200))
        notes = np.zeros((steps, 128))
        near = np.clip(np.round((at[:-1] + at[1:]) / 2 / hop).astype(int), 0, n - 1)
        empty = np.bincount(owner, minlength=steps) == 0
        for i, p in _spectra(z, TONAL, hop, n):
            q, below, above = p[:, low:high], p[:, low - 1:high - 1], p[:, low + 1:high + 1]
            row, col = np.nonzero((q >= below) & (q > above) & (q > 1e-6 * q.max(1, keepdims=True)) & (q > 0))
            # the true frequency of a peak lies between the bins: down low a bin is wider than a semitone
            a, b, c = (np.log(np.maximum(x[row, col], 1e-30)) for x in (below, q, above))
            true = (low + col + np.clip(0.5 * (a - c) / np.minimum(a - 2 * b + c, -1e-9), -0.5, 0.5)) * SAMPLE_RATE / TONAL
            cell = np.round(69 + 12 * np.log2(true / 440)).astype(int)
            heard = np.bincount(row * 128 + cell, np.sqrt(q[row, col]), len(q) * 128).reshape(-1, 128)
            mine, since = np.unique(owner[i:i + len(q)], return_index=True)
            notes[mine] += np.add.reduceat(heard, since, axis=0)
            for s in np.flatnonzero(empty & (near >= i) & (near < i + len(q))):
                notes[s] += heard[near[s] - i]
        whole = notes.sum(1)
        chroma = np.stack([notes[:, i::12].sum(1) for i in range(12)], 1)
        # a note is as strong as its harmonics are: the octave and the fifth above it
        voice = notes.copy()
        for up, share in ((12, 0.6), (19, 0.4), (24, 0.3)):
            voice[:, :-up] += share * notes[:, up:] * (notes[:, :-up] > 0.1 * notes.max(1, keepdims=True))
        top = voice.argmax(1)
        real = (whole > 0) & (out[:, 0] > -60)
        out[real, column["pitch"]] = top[real]
        out[real, column["sure"]] = (voice.max(1) / np.maximum(voice.sum(1), 1e-12))[real]
        out[:, column["chroma0"]:] = np.where(real[:, None], chroma / np.maximum(whole, 1e-12)[:, None], 0)
    return out


_kept: OrderedDict[str, dict[str, Any]] = OrderedDict()       # the last ones: a program is tried many times on the same song
_one = threading.Lock()
LONGEST = 20 * 60.0      # seconds, for whoever asks: a program or the page


def read(project: Project, start: float, end: float, every: str | float = "beat", track_ids: list[str] | None = None, **call: Any) -> dict[str, Any]:
    """`timeline`, computed in a worker unless the same song was just asked for. A copy of a song is the same song."""
    from plak.core.workers import workers
    from plak.music import lyrics

    if end - start > LONGEST:
        raise PlakError(t("Too much audio at once: at most 20 minutes"))
    same = {k: v for k, v in project.json_dict().items() if k in ("bpm", "timeSignature", "duration", "beats", "downbeats", "sections", "chords", "tracks", "master")}
    key = hashlib.sha256(json.dumps([same, start, end, str(every), track_ids, len(lyrics.sheet(project, None))], sort_keys=True).encode()).hexdigest()
    with _one:
        found = _kept.get(key)
    if not found:
        found = workers.call("plak.music.frames:timeline", {"project": project.json_dict(), "start": start, "end": end, "every": every, "track_ids": track_ids}, **call)
        with _one:
            _kept[key] = found
            while len(_kept) > 4:
                _kept.popitem(last=False)
    return found


def timeline(project: dict[str, Any], start: float, end: float, every: str | float = "beat", track_ids: list[str] | None = None) -> dict[str, Any]:
    """{steps, tracks: [{id, name, role}], data: [1 + tracks, steps, MEASURES]}: the mix first."""
    from plak.core import mixdown
    from plak.music import lyrics

    p = Project.model_validate(project)
    end = min(end, p.duration)
    if not 0 <= start < end:
        raise PlakError(t("Invalid range: the project runs from 0 to {end} s", end=f"{p.duration:.1f}"))
    marks = edges(p, start, end, every)
    solo = any(x.solo for x in p.tracks)
    chosen = [x for x in p.tracks if x.clips and (x.id in track_ids if track_ids is not None else not x.mute and (x.solo or not solo))]

    def one(x: Any) -> np.ndarray:
        if x is None:
            return measure(mixdown.render(p, start, end), marks)
        alone = p.model_copy(update={"tracks": [y.model_copy(update={"mute": False, "solo": False}) if y.id == x.id else y for y in p.tracks]})
        return measure(mixdown.render(alone, start, end, track_ids=[x.id], apply_master=False), marks, x.role not in UNPITCHED)


    with ThreadPoolExecutor(max(1, min(4, paths.threads()))) as pool:
        data = list(pool.map(one, [None, *chosen]))
    bars = np.array(p.downbeats or np.arange(0, p.duration, 60 / p.bpm * p.time_signature[0]), float)
    beats = np.array(p.beats or np.arange(0, p.duration, 60 / p.bpm), float)
    words = [w for line in lyrics.sheet(p, None) for w in line["words"]]
    rows = []
    for a, b in zip(marks[:-1], marks[1:]):
        middle, bar = (a + b) / 2, int(np.searchsorted(bars, a + 0.02, "right"))
        rows.append({"start": round(float(a), 4), "end": round(float(b), 4), "bar": bar,
                     "beat": int(np.sum((beats >= bars[bar - 1] - 0.02) & (beats <= a + 0.02))) if bar else 0,
                     "section": next((s.label for s in p.sections if s.start <= middle < s.end), ""),
                     "chord": next((c.name for c in p.chords if c.start <= middle < c.end), ""),
                     "words": " ".join(w["text"] for w in words if a <= w["start"] < b)})
    return {"steps": rows, "tracks": [{"id": x.id, "name": x.name, "role": x.role} for x in chosen], "data": np.stack(data)}
