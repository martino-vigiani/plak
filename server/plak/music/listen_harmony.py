"""Altezze: chroma dall'audio, note fuori tonalità e urti tra tracce dalle note MIDI."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy.fft import rfft
from scipy.ndimage import uniform_filter1d

from . import theory

RATE, SIZE, HOP = 24_000, 8192, 4096


def chroma(mono24: np.ndarray) -> np.ndarray:
    """(12, finestre da 0,17 s): energia per classe d'altezza, solo dai picchi stretti (le note, non i colpi)."""
    return pitches(mono24)[0]


def pitches(mono24: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The chroma, and the same energies as vectors that say where each pitch falls between two semitones: a whole turn is 100 cents.
    Down low a peak is wider than a semitone, so the harmonics higher up say it better."""
    x = mono24 if len(mono24) >= SIZE else np.pad(mono24, (0, SIZE - len(mono24)))
    count = 1 + (len(x) - SIZE) // HOP
    window = np.hanning(SIZE).astype(np.float32)
    hz = np.arange(SIZE // 2 + 1) * RATE / SIZE
    band = np.flatnonzero((hz >= 55) & (hz <= 2000))
    lo, hi = band[0], band[-1] + 1
    size = 12 * count
    out, east, north, sure = np.zeros((4, size))
    for at in range(0, count, 256):
        idx = np.arange(at, min(at + 256, count))[:, None] * HOP + np.arange(SIZE)
        mag = np.abs(rfft(x[idx] * window, axis=1))[:, lo - 1:hi + 1].astype(np.float32)
        mid = mag[:, 1:-1]
        base = uniform_filter1d(mid, 31, axis=1)
        peak = (mid > mag[:, :-2]) & (mid >= mag[:, 2:]) & (mid > 3 * base)
        rows, cols = np.nonzero(peak)
        if not len(rows):
            continue
        value = mid[rows, cols]
        a, b, c = np.log(mag[rows, cols] + 1e-12), np.log(value + 1e-12), np.log(mag[rows, cols + 2] + 1e-12)
        bend = a - 2 * b + c
        shift = np.divide(0.5 * (a - c), bend, out=np.zeros_like(bend), where=np.abs(bend) > 1e-9)
        freq = (cols + lo + np.clip(shift, -0.5, 0.5)) * RATE / SIZE
        pitch = 69 + 12 * np.log2(freq / 440)
        weight = value ** 2 / np.sqrt(np.maximum(1, freq / 220))    # gli armonici alti pesano meno
        nearest = np.rint(pitch)
        where, turn = (nearest.astype(int) % 12) * count + at + rows, 2 * np.pi * (pitch - nearest)
        trust = weight * np.minimum(1, (freq / 250) ** 2)
        for total, what in ((out, weight), (east, trust * np.cos(turn)), (north, trust * np.sin(turn)), (sure, trust)):
            total += np.bincount(where, what, size)
    bent = (east + 1j * north) * (out / np.maximum(sure, 1e-20))
    return out.reshape(12, count).astype(np.float32), bent.reshape(12, count).astype(np.complex64)


def profile(c: np.ndarray) -> np.ndarray | None:
    """Quanto si sente ogni classe d'altezza sull'intero tratto (somma 1). None se non ci sono note."""
    per_frame = np.sqrt(c)                       # così un momento forte non decide per tutti
    total = per_frame.sum(axis=1)
    s = total.sum()
    return total / s if s > 1e-6 and np.mean(c.sum(axis=0) > 0) > 0.1 else None


def in_scale(prof: np.ndarray, key: str, shift: int = 0) -> float:
    scale = theory.scale_pcs(key)
    if theory.is_minor(key):      # sesta e settima alzate: minore armonica e melodica sono normali
        tonic = theory.parse_key(key)[0]
        scale = (*scale, (tonic + 9) % 12, (tonic + 11) % 12)
    return float(sum(prof[(pc - shift) % 12] for pc in set(scale)))


def best_shift(prof: np.ndarray, key: str) -> tuple[int, float, float]:
    """(semitoni da aggiungere, quota in scala dopo, quota in scala ora)."""
    now = in_scale(prof, key)
    shift = max((1, -1, 2, -2), key=lambda s: in_scale(prof, key, s))
    return shift, in_scale(prof, key, shift), now


def held(c: np.ndarray) -> tuple[float, float]:
    """(seconds in which one note stays, their share of what sounds). Rap glides, and three notes say nothing about a key."""
    level = c.sum(axis=0)
    sounds = level > max(float(level.max(initial=0)) * 1e-3, 1e-9)
    top = c.argmax(axis=0)
    still = sounds & (c.max(axis=0) > 0.5 * level)
    still[1:] &= top[1:] == top[:-1]
    still[:1] = False
    return float(still.sum()) * HOP / RATE, float(still.sum()) / max(1, int(sounds.sum()))


@dataclass
class Wrong:
    track: dict[str, Any]
    notes: list[dict[str, Any]]      # quelle fuori, con la correzione
    share: float                     # quota di durata fuori


def _chord_at(chords: list[dict[str, Any]], t: float) -> set[int]:
    for c in chords:
        if c["start"] <= t < c["end"]:
            h = theory.loose_chord(c["name"])
            return set(h.pcs) | {h.bass} if h else set()
    return set()


def outside(track: dict[str, Any], key: str, chords: list[dict[str, Any]]) -> Wrong | None:
    """Note MIDI che non stanno né nella scala né nell'accordo del momento."""
    notes = track.get("notes") or []
    scale = set(theory.scale_pcs(key))
    if not notes or not scale:
        return None
    if theory.is_minor(key):
        tonic = theory.parse_key(key)[0]
        scale |= {(tonic + 9) % 12, (tonic + 11) % 12}
    flats = theory.uses_flats(key)
    bad, total, out = [], 0.0, 0.0
    for n in notes:
        length = max(0.0, n["end"] - n["start"])
        total += length
        pc = n["pitch"] % 12
        if pc in scale or length < 0.15 or pc in _chord_at(chords, (n["start"] + n["end"]) / 2):
            continue
        out += length
        fixed = min((p for p in (n["pitch"] - 1, n["pitch"] + 1, n["pitch"] - 2, n["pitch"] + 2) if p % 12 in scale),
                    key=lambda p: abs(p - n["pitch"]))
        bad.append({**n, "name": theory.note_name(n["pitch"], flats), "to": fixed,
                    "toName": theory.note_name(fixed, flats)})
    return Wrong(track, bad, out / total) if bad and total else None


@dataclass
class Clash:
    first: dict[str, Any]
    second: dict[str, Any]
    seconds: float      # how much it weighs: between two notes of the scale it counts half
    lasting: float      # how long it is heard, each moment once: an octave doubling does not make it longer
    examples: list[tuple[float, str, str, float]]     # (secondo, nota di first, nota di second, seconds together)
    moves: list[tuple[dict[str, Any], dict[str, Any], int, str]] = field(default_factory=list)   # (traccia, nota, nuova altezza, «A#4→A4»)


def _resolve(n: dict[str, Any], m: dict[str, Any], chord: set[int], others: list[dict[str, Any]]) -> tuple[bool, int] | None:
    """Quale nota spostare (True = la prima) e dove. Solo se una sola delle due è estranea all'accordo e la nuova altezza
    non urta nient'altro di ciò che suona insieme: altrimenti non si indovina."""
    inside = n["pitch"] % 12 in chord, m["pitch"] % 12 in chord
    if inside[0] == inside[1]:
        return None
    wrong = m if inside[0] else n
    if not wrong.get("id") or not wrong.get("clipId"):
        return None
    together = [o["pitch"] for o in others if o is not wrong and min(o["end"], wrong["end"]) - max(o["start"], wrong["start"]) > 0.05]
    for step in (-1, 1, -2, 2):
        to = wrong["pitch"] + step
        if to % 12 in chord and all(abs(to - p) not in (1, 11, 13) for p in together):
            return wrong is n, to
    return None


def _union(spans: list[tuple[float, float]]) -> float:
    total, reached = 0.0, float("-inf")
    for a, b in sorted(spans):
        total += max(0.0, b - max(a, reached))
        reached = max(reached, b)
    return total


def clashes(tracks: list[dict[str, Any]], key: str, chords: list[dict[str, Any]]) -> list[Clash]:
    """Coppie di tracce che tengono a lungo note a un semitono (o nona minore) fuori dall'accordo.

    Tra due note della scala un urto può essere di passaggio: ne serve il doppio per parlarne.
    """
    flats = theory.uses_flats(key)
    scale = set(theory.scale_pcs(key))
    found = []
    everything = [n for t in tracks for n in t.get("notes") or []]
    for i, one in enumerate(tracks):
        for two in tracks[i + 1:]:
            a = sorted(one.get("notes") or [], key=lambda n: n["start"])
            b = sorted(two.get("notes") or [], key=lambda n: n["start"])
            if not a or not b:
                continue
            starts = np.array([n["start"] for n in b])
            longest = max(n["end"] - n["start"] for n in b)
            hard, soft, examples, moves, stuck = [], [], [], {}, False
            for n in a:
                lo, hi = np.searchsorted(starts, (n["start"] - longest, n["end"]))
                for m in b[lo:hi]:
                    both = min(n["end"], m["end"]) - max(n["start"], m["start"])
                    if both < 0.25 or abs(n["pitch"] - m["pitch"]) not in (1, 13):
                        continue
                    t = max(n["start"], m["start"])
                    chord = _chord_at(chords, t + both / 2)
                    if n["pitch"] % 12 in chord and m["pitch"] % 12 in chord:
                        continue
                    (soft if {n["pitch"] % 12, m["pitch"] % 12} <= scale else hard).append((t, t + both))
                    examples.append((t, theory.note_name(n["pitch"], flats), theory.note_name(m["pitch"], flats), both))
                    way = _resolve(n, m, chord, everything)
                    if way is None:
                        stuck = True
                        continue
                    note, to = n if way[0] else m, way[1]
                    moves[id(note)] = (one if way[0] else two, note, to,
                                       f"{theory.note_name(note['pitch'], flats)}→{theory.note_name(to, flats)}")
            lasting = _union(hard + soft)
            seconds = (lasting + _union(hard)) / 2
            if seconds >= 1.0:
                found.append(Clash(one, two, seconds, lasting, sorted(examples), [] if stuck else list(moves.values())))
    return sorted(found, key=lambda c: -c.seconds)
