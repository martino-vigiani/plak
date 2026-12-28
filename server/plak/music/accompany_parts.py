"""Le parti d'accompagnamento, scritte in movimenti. Ogni funzione riceve la scena e restituisce eventi."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import numpy as np

from .patterns_harmony import allowed
from .theory import Harmony, nearest
from .timegrid import Grid
from .voicing import lead


@dataclass
class Ev:
    beat: float
    dur: float
    pitch: int
    vel: float
    ms: float = 0.0


@dataclass
class Span:
    """Un accordo e dove sta. `fresh`: qui comincia una frase, le note si ribattono."""
    beat: float
    beats: float
    chord: Harmony
    energy: float = 1.0
    fresh: bool = False

    @property
    def end(self) -> float:
        return self.beat + self.beats


@dataclass
class Scene:
    spans: list[Span]
    grid: Grid
    key: str
    low: int
    high: int
    density: float
    rng: random.Random
    deep: bool = True                      # lo strumento può fare anche il basso
    floor: int = 28                        # nota più grave dello strumento
    kicks: list[float] = field(default_factory=list)
    melody: list[tuple[float, float, int]] = field(default_factory=list)   # (inizio, fine, altezza) in movimenti

    @property
    def meter(self) -> int:
        return self.grid.beats_per_bar

    def in_bar(self, beat: float) -> float:
        """Posizione dentro la battuta, contando dalle battute vere."""
        starts = self.grid.bars
        i = int(np.searchsorted(starts, beat + 1e-6, "right")) - 1
        return (beat - starts[max(0, i)]) % self.meter

    def full(self, span: Span) -> float:
        return min(1.0, max(0.0, self.density * span.energy))

    def basses(self, low: int = 36, high: int = 50) -> list[int]:
        out, last = [], (low + high) / 2 - 2
        for s in self.spans:
            last = nearest(s.chord.bass, 0.7 * last + 0.3 * (low + high) / 2, low, high)
            out.append(last)
        return out


def _linked(a: Span, b: Span) -> bool:
    return abs(a.end - b.beat) < 0.05


def sustained(s: Scene, voices: int, vel: float, *, pedal: bool, breath: float = 0.05) -> list[Ev]:
    """Accordi tenuti: le note comuni restano legate, si muove solo chi deve."""
    basses = s.basses(max(36, s.floor), max(48, s.floor + 12))
    shapes = lead([x.chord for x in s.spans], voices, s.low, s.high, basses=basses)
    out: list[Ev] = []
    held: dict[int, Ev] = {}
    for i, (span, shape) in enumerate(zip(s.spans, shapes)):
        joined = i > 0 and _linked(s.spans[i - 1], span) and not span.fresh
        chosen = shape if s.full(span) > 0.2 or len(shape) < 4 else shape[1:]
        now: dict[int, Ev] = {}
        for k, pitch in enumerate(chosen):
            if joined and pitch in held and held[pitch].beat > span.beat - 4 * s.meter:
                held[pitch].dur = span.end - held[pitch].beat - breath
                now[pitch] = held[pitch]
                continue
            edge = 0.04 if k in (0, len(chosen) - 1) else 0.0
            now[pitch] = Ev(span.beat, span.beats - breath, pitch, vel * (0.85 + 0.15 * span.energy) + edge, s.rng.uniform(0, 9))
            out.append(now[pitch])
        held = now
    if pedal:
        out += bass_line(s, basses, vel + 0.05, held=True)
    return out


def bass_line(s: Scene, basses: list[int], vel: float, held: bool = False) -> list[Ev]:
    """Pedale: fondamentali tenute; negli accordi lunghi e densi la quinta a metà strada."""
    out: list[Ev] = []
    for i, (span, low) in enumerate(zip(s.spans, basses)):
        if held and out and out[-1].pitch == low and i and _linked(s.spans[i - 1], span) and not span.fresh:
            out[-1].dur = span.end - out[-1].beat - 0.05
            continue
        out.append(Ev(span.beat, span.beats - 0.05, low, vel))
    return out


def _scale_between(a: int, b: int, pcs: set[int]) -> int | None:
    """Nota di passaggio diatonica tra due note a distanza di terza."""
    if not 3 <= abs(a - b) <= 4:
        return None
    inside = [p for p in range(min(a, b) + 1, max(a, b)) if p % 12 in pcs]
    return inside[len(inside) // 2] if inside else None


def chorale(s: Scene, vel: float) -> list[Ev]:
    """Quattro voci, armonia che respira ogni due movimenti e note di passaggio sui deboli."""
    pieces: list[Span] = []
    unit = 2.0 if s.meter % 2 == 0 else float(s.meter)
    for span in s.spans:
        at = span.beat
        while at < span.end - 0.25:
            size = min(unit - (s.in_bar(at) % unit), span.end - at)
            size = size if size >= 0.75 else min(unit, span.end - at)
            pieces.append(Span(at, size, span.chord, span.energy, span.fresh and at == span.beat))
            at += size
    basses = Scene.basses(Scene(pieces, s.grid, s.key, s.low, s.high, s.density, s.rng), max(36, s.floor), max(50, s.floor + 14))
    shapes = lead([p.chord for p in pieces], 3, s.low, s.high, basses=basses)
    lines = [[b] + shape for b, shape in zip(basses, shapes)]
    for i in range(1, len(lines)):  # accordo fermo: il soprano si sposta su un'altra nota dell'accordo, il basso sul rivolto
        if pieces[i].chord == pieces[i - 1].chord and s.full(pieces[i]) > 0.3 and i % 2:
            top, second = lines[i][-1], lines[i][-2]
            options = [p for p in range(second + 1, min(s.high, top + 5) + 1) if p % 12 in pieces[i].chord.pcs and p != top and abs(p - top) <= 5]
            if options:
                lines[i][-1] = min(options, key=lambda p: (abs(p - top), -p))
    out: list[Ev] = []
    voices = min(len(line) for line in lines) if lines else 0
    for v in range(voices):
        line = [x[v] if v == 0 else x[len(x) - voices + v] for x in lines]
        for i, (piece, pitch) in enumerate(zip(pieces, line)):
            linked = i + 1 < len(line) and _linked(piece, pieces[i + 1])
            pcs = set(allowed(s.key, piece.chord)) if s.key else set()
            step = _scale_between(pitch, line[i + 1], pcs) if linked and piece.beats >= 1 and pcs else None
            tail = 0.5 if step is not None and s.full(piece) > 0.3 and (v + i) % 2 == 0 else 0.0
            force = vel * (0.88 + 0.12 * piece.energy) + (0.05 if v == voices - 1 else 0.0)
            if out and out[-1].pitch == pitch and i and _linked(pieces[i - 1], piece) and not piece.fresh and abs(out[-1].beat + out[-1].dur + 0.04 - piece.beat) < 0.02 and out[-1].dur < 4:
                out[-1].dur = piece.beat + piece.beats - tail - out[-1].beat - 0.04
            else:
                out.append(Ev(piece.beat, piece.beats - tail - 0.04, pitch, force, s.rng.uniform(0, 8)))
            if tail:
                out.append(Ev(piece.beat + piece.beats - tail, tail - 0.04, step, force - 0.06))
    return out


def arpeggio(s: Scene, vel: float, *, step: float | None = None, bass: bool = True, short: bool = False) -> list[Ev]:
    basses = s.basses(max(33, s.floor), max(47, s.floor + 14))
    shapes = lead([x.chord for x in s.spans], 4, s.low, s.high, basses=basses)
    style = s.rng.choice(("onda", "su", "salti"))
    out: list[Ev] = []
    for span, shape, low in zip(s.spans, shapes, basses):
        size = step or (0.25 if s.full(span) > 0.65 else 0.5 if s.full(span) > 0.2 else 1.0)
        notes = sorted(set(shape))
        if notes[0] + 12 <= s.high + 5 and notes[0] + 12 not in notes:
            notes = sorted([*notes, notes[0] + 12])
        cycle = {"onda": notes + notes[-2:0:-1], "su": notes, "salti": [notes[i] for i in _skips(len(notes))]}[style]
        if bass and s.deep and short:
            out += [Ev(b, 0.4, low, vel + 0.08) for b in np.arange(span.beat, span.end - 0.5, 2.0)]
        elif bass and s.deep:
            out.append(Ev(span.beat, min(span.beats, s.meter) - 0.05, low, vel + 0.08))
            if span.beats > s.meter:
                out += [Ev(b, min(s.meter, span.end - b) - 0.05, low, vel + 0.03) for b in np.arange(span.beat + s.meter, span.end - 0.5, s.meter)]
        count = int(round(span.beats / size))
        for k in range(count):
            at = span.beat + k * size
            place = s.in_bar(at)
            accent = 0.1 if place < 1e-6 else 0.05 if abs(place - round(place)) < 1e-6 else -0.03
            swell = 0.05 * math.sin(math.pi * k / max(1, count - 1))
            length = size * (0.45 if short else 1.0) if short else min(size * 2.0, span.end - at) - 0.03
            out.append(Ev(at, max(0.1, length), cycle[k % len(cycle)], vel + accent + swell + s.rng.gauss(0, 0.025), s.rng.gauss(0, 4)))
    return _one_voice_per_pitch(out)


def _skips(n: int) -> list[int]:
    order = [i for pair in zip(range(n), range(2, n + 2)) for i in pair]
    return [i % n for i in order]


def _one_voice_per_pitch(events: list[Ev]) -> list[Ev]:
    last: dict[int, Ev] = {}
    for e in sorted(events, key=lambda e: e.beat):
        before = last.get(e.pitch)
        if before and before.beat + before.dur > e.beat - 0.02:
            before.dur = max(0.05, e.beat - before.beat - 0.02)
        last[e.pitch] = e
    return events


def ballad(s: Scene, vel: float) -> list[Ev]:
    """Pianoforte da ballata: la sinistra àncora, la destra respira; più denso = più movimento."""
    basses = s.basses(max(31, s.floor), max(45, s.floor + 14))
    shapes = lead([x.chord for x in s.spans], 3 if s.density < 0.6 else 4, s.low, s.high, basses=basses)
    out: list[Ev] = []
    for span, shape, low in zip(s.spans, shapes, basses):
        full = s.full(span)
        if s.deep:
            fifth = low + (span.chord.fifth - low) % 12
            for at in np.arange(span.beat, span.end - 0.4, s.meter):
                room = min(s.meter, span.end - at)
                out.append(Ev(at, room - 0.05, low, vel + 0.08))
                if full > 0.35 and room >= 2 and fifth != low:
                    out.append(Ev(at + room / 2 if full < 0.6 else at + 1.5, room / 2 - 0.05, fifth if full < 0.6 else low + 12, vel - 0.05))
        if full < 0.3:
            out += [Ev(span.beat, span.beats - 0.06, p, vel - 0.03, 7 * k) for k, p in enumerate(shape)]
            continue
        for at in np.arange(span.beat, span.end - 0.3, 1.0):
            place = s.in_bar(at)
            level = vel + (0.05 if place < 1e-6 else -0.05) + s.rng.gauss(0, 0.025)
            whole = place < 1e-6 or at == span.beat or full > 0.5
            chosen = shape if whole else shape[1:]
            out += [Ev(at, 0.94, p, level + (0.05 if p == shape[-1] else 0), 5 * k + s.rng.gauss(0, 3)) for k, p in enumerate(chosen)]
            if full > 0.75 and place % 2 >= 1:
                out.append(Ev(at + 0.5, 0.45, shape[-1], level - 0.12, s.rng.gauss(0, 4)))
    return _one_voice_per_pitch(out)


def strum(s: Scene, vel: float) -> list[Ev]:
    """Chitarra a pennate: giù sui movimenti, su nei levare."""
    basses = s.basses(max(40, s.floor), 52)
    shapes = lead([x.chord for x in s.spans], 4, max(s.low, 52), max(s.high, 71), basses=basses)
    full_bar = [(0, "D"), (1, "d"), (1.5, "u"), (2.5, "u"), (3, "d"), (3.5, "u")] if s.meter == 4 else \
        [(0, "D")] + [x for b in range(1, s.meter) for x in ((b, "d"), (b + 0.5, "u"))]
    out: list[Ev] = []
    for span, shape, low in zip(s.spans, shapes, basses):
        full = s.full(span)
        strokes = full_bar if full > 0.45 else [x for x in full_bar if x[1] != "u" or x[0] == s.meter - 0.5] if full > 0.2 else [(0, "D")]
        hits = []
        for bar in np.arange(span.beat - s.in_bar(span.beat), span.end, s.meter):
            hits += [(bar + b, way) for b, way in strokes if span.beat - 1e-6 <= bar + b < span.end - 0.2]
        if not hits or hits[0][0] > span.beat + 0.3:
            hits.insert(0, (span.beat, "D"))
        for n, (at, way) in enumerate(hits):
            until = hits[n + 1][0] if n + 1 < len(hits) else span.end
            chosen = [low] + shape if way == "D" or at == span.beat else shape if way == "d" else shape[::-1][:3]
            level = vel + {"D": 0.1, "d": 0.0, "u": -0.12}[way] + s.rng.gauss(0, 0.03)
            gap = 13 if way != "u" else 8
            out += [Ev(at, max(0.12, until - at - 0.04), p, level - 0.015 * k, gap * k + s.rng.gauss(0, 2)) for k, p in enumerate(chosen)]
    return _one_voice_per_pitch(out)


def bass(s: Scene, vel: float) -> list[Ev]:
    """Basso: sta sulla cassa se c'è, altrimenti su un disegno semplice; porta verso l'accordo che viene."""
    low = max(28, s.floor)
    basses = s.basses(low, low + 14)
    scale = lambda c: allowed(s.key, c) if s.key else set(c.pcs)  # noqa: E731
    out: list[Ev] = []
    for i, (span, root) in enumerate(zip(s.spans, basses)):
        full = s.full(span)
        kicks = [round(k * 4) / 4 for k in s.kicks if span.beat - 0.13 <= k < span.end - 0.2]
        if kicks:
            hits = sorted({max(span.beat, k) for k in kicks} | {span.beat})
            if full < 0.35:
                hits = [h for h in hits if h == span.beat or abs(h - round(h)) < 1e-6]
        else:
            size = 2.0 if full < 0.3 else 1.0 if full < 0.6 else 0.5
            hits = list(np.arange(span.beat, span.end - 0.2, size))
        hits = [h for n, h in enumerate(hits) if n == 0 or h - hits[n - 1] >= 0.24]
        target = basses[i + 1] if i + 1 < len(basses) and _linked(span, s.spans[i + 1]) else None
        for n, at in enumerate(hits):
            until = hits[n + 1] if n + 1 < len(hits) else span.end
            pitch, place = root, s.in_bar(at)
            if n and place % 1 > 1e-6 and s.rng.random() < 0.3 * full + 0.05:
                pitch = root + 12 if root + 12 <= low + 24 else root
            elif n and place >= s.meter / 2 and s.rng.random() < 0.3:
                fifth = root + (span.chord.fifth - root) % 12
                pitch = fifth if fifth - root <= 7 and fifth <= low + 20 else fifth - 12 if fifth - 12 >= low else root
            if n and n == len(hits) - 1 and target is not None and target != root and until - at <= 1.01 and full > 0.3:
                near = [p for p in (target - 1, target - 2, target + 2, target + 1) if p % 12 in scale(span.chord) and p >= low]
                pitch = near[0] if near else pitch
            level = vel + (0.08 if at == span.beat else 0.0) + s.rng.gauss(0, 0.03)
            out.append(Ev(at, max(0.12, min(until - at, 2.5 if full > 0.3 else 8) - 0.06), int(pitch), level, s.rng.gauss(2, 3)))
    return out


def counterpoint(s: Scene, vel: float) -> list[Ev]:
    """Una linea che canta contro la melodia: moto contrario, gradi congiunti, note dell'accordo sui forti.
    Il percorso migliore si cerca su tutto il brano (Viterbi), non nota per nota."""
    slots: list[tuple[float, float, Span, bool]] = []
    for span in s.spans:
        at = span.beat
        while at < span.end - 0.2:
            busy = sum(1 for a, b, _ in s.melody if at - 0.1 <= a < at + 2)
            full = s.full(span)
            strong = s.in_bar(at) % 2 < 1e-6 or at == span.beat
            if s.melody and busy == 0 and full > 0.25 and at > span.beat:
                size = 0.5 if full > 0.5 else 1.0          # la melodia tace: la linea risponde
            elif full > 0.65:
                size = 1.0 if strong else s.rng.choice((0.5, 0.5, 1.0))
            else:
                size = 2.0 if full < 0.35 or (strong and s.rng.random() < 0.55) else 1.0
            size = min(size, span.end - at)
            slots.append((at, size, span, strong))
            at += size
    if not slots:
        return []
    pitches = np.arange(s.low, s.high + 1)
    second = pitches[None] - pitches[:, None]                                            # [da, a]
    shape = 3.0 * (pitches[:, None, None] == pitches[None, None, :])                     # avanti e indietro
    leap = np.abs(second)[:, :, None] > 4
    shape = shape + 2.5 * (leap & (np.sign(second)[:, :, None] == np.sign(second)[None]))  # dopo un salto si torna
    shape = shape + 1.5 * (leap & (np.abs(second)[None] > 4))
    center, total, back = (s.low + s.high) / 2, None, []
    bass_now = {id(x): b for x, b in zip(s.spans, s.basses())}
    previous: tuple[int, int | None] | None = None
    for n, (at, size, span, strong) in enumerate(slots):
        tones, scale = set(span.chord.pcs), allowed(s.key, span.chord) if s.key else set(span.chord.pcs)
        chordal = np.isin(pitches % 12, list(tones))
        fits = np.isin(pitches % 12, list(scale | tones))
        own = np.where(chordal, 0.0, np.where(fits, 0.9 if size <= 1 else 40.0, 80.0))
        if strong:
            own = np.where(chordal, 0.0, 80.0)
        if span.chord.third is not None and strong:
            own = own - 0.8 * (pitches % 12 == span.chord.third)
        phrase = s.grid.bar_index(at) % 4 + s.in_bar(at) / s.meter
        own = own + 0.18 * np.abs(pitches - (center + 3.0 * math.sin(math.pi * phrase / 4) - 1))
        sung = next((p for a, b, p in s.melody if a - 0.05 <= at < b), None)
        if sung is not None:
            apart = np.abs(pitches - sung)
            own = own + 9.0 * np.isin(apart % 12, (1, 11)) + 3.0 * (apart < 3) + 1.5 * np.isin(apart % 12, (2, 10))
        if total is None:
            total = np.where(np.eye(len(pitches), dtype=bool), 0.0, 1e6) + own[None]
        else:
            step = pitches[None] - pitches[:, None]
            size_of = np.abs(step)
            move = np.where(size_of == 0, 2.2, np.where(size_of <= 2, 0.0, np.where(size_of <= 4, 2.0, 1.4 + 0.5 * size_of)))
            move = move + 30.0 * (size_of > 12)
            if not was_chordal.all():  # una nota di passaggio si raggiunge e si lascia per grado
                move = move + 12.0 * (~was_chordal[:, None] & (size_of > 2))
            move = move + 6.0 * (~chordal[None] & (size_of > 2))
            low_now, sung_before = bass_now[id(span)], previous[1]
            if low_now != previous[0]:
                for perfect in (0, 7):
                    parallel = ((pitches[:, None] - previous[0]) % 12 == perfect) & ((pitches[None] - low_now) % 12 == perfect)
                    move = move + 5.0 * (parallel & (size_of > 0))
            if sung is not None and sung_before is not None and sung != sung_before:
                move = move + 1.2 * (np.sign(step) == np.sign(sung - sung_before))
            # stato = (nota prima, nota ora): così si vede anche il disegno, non solo il singolo passo
            table = total[:, :, None] + move[None] + shape
            back.append(table.argmin(0))
            total = table.min(0) + own[None]
        was_chordal, previous = chordal, (bass_now[id(span)], sung)
    a, b = divmod(int(total.argmin()), len(pitches))
    path = [b]
    for pointer in reversed(back):
        path.append(a)
        a, b = int(pointer[a, b]), a
    out: list[Ev] = []
    for (at, size, span, strong), k in zip(slots, reversed(path)):
        pitch = int(pitches[k])
        if out and out[-1].pitch == pitch and abs(out[-1].beat + out[-1].dur - at) < 0.1 and out[-1].dur < s.meter:
            out[-1].dur = at + size - out[-1].beat
            continue
        out.append(Ev(at, size, pitch, vel + (0.06 if strong else -0.02) + s.rng.gauss(0, 0.02), s.rng.gauss(6, 4)))
    # respiro: ogni quattro battute circa la linea prende fiato
    since = out[0].beat
    for a, b in zip(out, out[1:]):
        if b.beat - since >= 4 * s.meter - 0.5 and a.dur >= 1:
            a.dur -= 0.35
            since = b.beat
    return out
