"""Notes written all at the same force get the light accents a player gives. Force only: played or quantised, listeners rate the timing alike,
and exaggerated delays worse."""
from __future__ import annotations

import random
from collections import Counter

from plak.core.models import Note

# force against the average of the instrument, on the four sixteenths of a beat: hi-hats of 491 takes by 10 drummers (Groove MIDI Dataset)
HATS = (1.19, 0.76, 0.94, 0.84)
TIMEKEEPERS = (42, 44, 46, 51, 53, 54, 59, 69, 70, 82)
TOUCHLESS = ("organ", "harpsichord", "accordion", "bass.808", "bass.sub", "synth", "lead", "pluck", "pad", "bell", "fx")     # their notes do not get louder, or are machines


def _flat(notes: list[Note]) -> bool:
    return len(notes) >= 8 and Counter(n.velocity for n in notes).most_common(1)[0][1] >= 0.8 * len(notes)


def _with(n: Note, factor: float) -> Note:
    return n.model_copy(update={"velocity": round(min(1.0, max(0.05, n.velocity * factor)), 3)})


def drums(notes: list[Note], beat_of) -> list[Note]:
    """Only a hi-hat, ride or shaker line written without accents. `beat_of`: seconds → beats."""
    rng, out = random.Random(len(notes)), {id(n): n for n in notes}
    for pitch in TIMEKEEPERS:
        row = [n for n in notes if n.pitch == pitch]
        if not _flat(row):
            continue
        ratios = [HATS[round(beat_of(n.start) * 4) % 4] for n in row]
        mean = sum(ratios) / len(ratios)
        for n, ratio in zip(row, ratios):
            out[id(n)] = _with(n, ratio / mean * rng.uniform(0.96, 1.04))
    return [out[id(n)] for n in notes]


def pitched(notes: list[Note], beat_of, meter: int, instrument: str) -> list[Note]:
    """The bar's downbeat leans, the offbeats lighten, the line swells going up, the top note of a chord sings."""
    if instrument.startswith(TOUCHLESS) or not _flat(notes):
        return notes
    rng, middle = random.Random(len(notes)), sum(n.pitch for n in notes) / len(notes)
    top: dict[float, int] = {}
    size: Counter[float] = Counter()
    for n in notes:
        at = round(n.start, 2)
        top[at], size[at] = max(top.get(at, 0), n.pitch), size[at] + 1
    out = []
    for n in notes:
        beat, at = round(beat_of(n.start) * 4) / 4, round(n.start, 2)
        place = 1.07 if beat % meter == 0 else 1.0 if beat % 1 == 0 else 0.93 if beat % 1 == 0.5 else 0.88
        voice = 1.0 if size[at] < 2 else 1.05 if n.pitch == top[at] else 0.93
        swell = 1.0 if size[at] > 1 else 1 + max(-0.06, min(0.06, 0.01 * (n.pitch - middle)))
        out.append(_with(n, place * voice * swell * rng.uniform(0.97, 1.03)))
    return out
