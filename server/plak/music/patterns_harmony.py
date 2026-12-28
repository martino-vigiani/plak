"""Giri di accordi per grado, note ammesse, disposizioni e accompagnamento ritmico."""
from __future__ import annotations

import random
import re
from dataclasses import dataclass

from .patterns_genres import Genre, Hit
from .theory import FLATS, SHARPS, Harmony, parse_chord, scale_pcs, uses_flats
from .voicing import lead

_DEGREE = {"i": 0, "ii": 2, "iii": 4, "iv": 5, "v": 7, "vi": 9, "vii": 11}
_ROMAN = re.compile(r"^([b#]?)(vii|vi|v|iv|iii|ii|i|VII|VI|V|IV|III|II|I)(.*)$")
_MINOR_QUALITY = {"": "m", "6": "m6", "7": "m7", "9": "m9", "11": "m11", "13": "m13", "add9": "madd9",
                  "7b5": "m7b5", "maj7": "mmaj7"}


@dataclass
class ChordEvent:
    beat: float
    beats: float
    chord: Harmony


def roman(token: str, key: str) -> Harmony:
    """«bVImaj7» nella tonalità data → accordo col nome vero (es. Fmaj7)."""
    m = _ROMAN.match(token)
    pcs = scale_pcs(key)
    if not m or not pcs:
        raise ValueError(f"Grado «{token}» o tonalità «{key}» non validi. Esempio: bVImaj7 in «A minor»")
    root = (pcs[0] + _DEGREE[m[2].lower()] + {"b": -1, "#": 1, "": 0}[m[1]]) % 12
    quality = _MINOR_QUALITY.get(m[3], m[3]) if m[2].islower() else m[3]
    name = (FLATS if uses_flats(key) else SHARPS)[root] + quality
    chord = parse_chord(name)
    if not chord:
        raise ValueError(f"Qualità «{quality}» sconosciuta nel grado «{token}»")
    return chord


def events(progression: str, key: str, first_beat: float, bars: int, chord_bars: int) -> list[ChordEvent]:
    """Il giro ripetuto per `bars` battute."""
    tokens = progression.split("_")
    out: list[ChordEvent] = []
    for i, bar in enumerate(range(0, bars, chord_bars)):
        chord = roman(tokens[i % len(tokens)], key)
        length = 4.0 * min(chord_bars, bars - bar)
        if out and out[-1].chord.name == chord.name and chord_bars > 1:
            out[-1].beats += length
        else:
            out.append(ChordEvent(first_beat + 4 * bar, length, chord))
    return out


def allowed(key: str, chord: Harmony) -> set[int]:
    """Classi d'altezza che suonano bene: la scala, corretta dall'accordo (es. il Sol# sul Mi7 in La minore)."""
    scale, tones = set(scale_pcs(key)), set(chord.pcs)
    clash = {s for s in scale - tones if any((s - t) % 12 in (1, 11) and t not in scale for t in tones)}
    return (scale - clash) | tones


def voicings(genre: Genre, chords: list[Harmony], low: int | None = None, high: int | None = None,
             voices: int | None = None) -> list[list[int]]:
    g_low, g_high, g_voices, rootless = genre.voicing
    if genre.power and low is None:
        roots = [g_low + (h.bass - g_low) % 12 for h in chords]
        return [[r, r + 7, r + 12] for r in roots]
    return lead(chords, voices=voices or g_voices, low=low or g_low, high=high or g_high, rootless=rootless)


def _at(chords: list[ChordEvent], beat: float) -> int:
    for i in range(len(chords) - 1, -1, -1):
        if chords[i].beat <= beat + 1e-6:
            return i
    return 0


def comp(genre: Genre, pattern: str, chords: list[ChordEvent], shapes: list[list[int]], first_bar: int, bars: int,
         rng: random.Random, velocity: float = 0.66) -> list[Hit]:
    """L'accompagnamento sul ritmo scelto, per `bars` battute a partire da `first_bar`."""
    def strum(beat: float, dur: float, index: int, vel: float) -> list[Hit]:
        notes = shapes[index]
        up = genre.strum_ms and int(round(beat * 2)) % 2  # le chitarre alternano pennata giù e su
        out = []
        for i, pitch in enumerate(reversed(notes) if up else notes):
            v = min(1.0, max(0.1, vel + rng.gauss(0, 0.035) - (0.04 if i not in (0, len(notes) - 1) else 0)))
            out.append(Hit(beat, dur, pitch, v, ms=i * genre.strum_ms + genre.timing.get("chords", (0, 0))[0]
                           + rng.gauss(0, genre.timing.get("chords", (0, 0))[1] / 2)))
        return out

    start, end = 4.0 * first_bar, 4.0 * (first_bar + bars)
    out: list[Hit] = []
    if pattern == "hold":
        for i, e in enumerate(chords):
            if start <= e.beat < end:
                out += strum(e.beat, e.beats - 0.06, i, velocity)
        return out
    segments = [s for s in pattern.split("|") if s]
    for bar in range(bars):
        cells = segments[bar % len(segments)]
        for step, ch in enumerate(cells):
            if ch not in "x^":
                continue
            beat = start + 4 * bar + step / 4
            length = 1
            while step + length < len(cells) and cells[step + length] == "-":
                length += 1
            index = _at(chords, beat)
            dur = length / 4
            if ch == "^" and index + 1 < len(chords) and chords[index + 1].beat < end:
                index += 1
            else:
                dur = min(dur, chords[index].beat + chords[index].beats - beat)
            out += strum(beat, max(0.12, dur - 0.04), index, velocity + (0.07 if step % 4 == 0 else 0.0))
    return out
