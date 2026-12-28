"""Da una traccia a note allo spartito: quantizzazione, mano destra e sinistra, voci, MusicXML e pagine disegnate.

L'esecuzione vera non è scritta a griglia: qui si cerca la scrittura più semplice che la rispetta. Il segno conta
in dodicesimi di movimento ×2 (`DIV` = 24 per semiminima): ci stanno sedicesimi, trentaduesimi e terzine.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple
from xml.sax.saxutils import escape, unescape

from plak.core.errors import PlakError
from plak.core.lang import mark, t
from plak.core.models import Project, Track

from .theory import is_minor, parse_key
from .timegrid import Grid

DIV = 24
DRUMS = ("drums", "kick", "snare", "toms", "hihat", "cymbals")
BOTH = ("piano", "keys")                       # ruoli scritti su due righi
TYPES = ("breve", "whole", "half", "quarter", "eighth", "16th", "32nd", "64th", "128th")
BASES = {96: 1, 48: 2, 24: 3, 12: 4, 6: 5, 3: 6}   # posto in TYPES quando il movimento è una semiminima
UNITS = {1: "whole", 2: "half", 4: "quarter", 8: "eighth", 16: "16th"}
STEPS = "FCGDAEB"                              # la linea delle quinte
MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
HANDS = {"both": mark("Both hands"), "right": mark("Right hand"), "left": mark("Left hand")}


class SheetError(PlakError, ValueError):
    pass


@dataclass
class Tone:
    pitch: int
    start: float                               # secondi sulla timeline
    end: float
    velocity: float
    a: int = 0                                 # inizio e fine in DIV, dall'inizio della griglia
    b: int = 0
    hand: int = 0                              # 0 destra, 1 sinistra


@dataclass
class Chunk:
    """Un accordo o una nota di una voce: stesso inizio, stessa fine."""
    a: int
    b: int
    tones: list[Tone] = field(default_factory=list)

    @property
    def short(self) -> bool:
        return self.b - self.a <= DIV and max(t.b - t.a for t in self.tones) < 0.45 * (self.b - self.a)


class Run(NamedTuple):
    """Un gruppo irregolare: `n` note uguali nello spazio di `span` (11 in due movimenti, come nelle volatine di Chopin)."""
    a: int
    span: int
    n: int

    @property
    def shape(self) -> tuple[int, int]:
        """Quante ne starebbero di regola, e di che valore."""
        beats = self.span // DIV
        return (4, 6 * beats) if self.n < 8 else (8, 3 * beats)

    def slot(self, k: int) -> int:
        return self.a + round(k * self.span / self.n)

    def end(self, a: int) -> int:
        return next(self.slot(k + 1) for k in range(self.n) if self.slot(k + 1) > a)


@dataclass
class Metre:
    """Come una mano divide i movimenti: quali in terzina, quali in gruppi irregolari."""
    triple: set[int] = field(default_factory=set)
    runs: list[Run] = field(default_factory=list)
    group: int = 1                             # movimenti che si leggono insieme: 3 nei tempi composti (6/8, 9/8, 12/8)

    def run(self, a: int) -> Run | None:
        return next((r for r in self.runs if r.a <= a < r.a + r.span), None)


@dataclass
class Bar:
    a: int
    b: int
    number: int


# --- dalle clip alle note --------------------------------------------------------

def collect(track: Track) -> list[Tone]:
    out = []
    for clip in track.clips:
        if clip.muted:
            continue
        end = clip.start + clip.duration
        for n in clip.notes or []:
            a = clip.start + n.start - clip.offset
            b = min(a + n.duration, end)
            if a < clip.start - 0.02 or b - a < 0.02 or a >= end - 0.01:
                continue
            out.append(Tone(min(127, max(0, n.pitch + round(clip.transpose))), a, b, n.velocity))
    return sorted(out, key=lambda t: (t.a, t.start, t.pitch))


def steady(project: Project) -> Grid:
    """La griglia con un movimento solo: l'analisi a volte conta a metà velocità per un tratto, e sulla carta si vedrebbe."""
    beats, per_bar = sorted(set(project.beats)), max(1, project.time_signature[0])
    if len(beats) < 3 or project.bpm <= 0:
        return Grid.of(project)
    gaps = [b - a for a, b in zip(beats, beats[1:])]
    unit = 60 / project.bpm
    if sum(0.4 < g / unit < 0.6 for g in gaps) > 0.1 * len(gaps):
        unit /= 2
    marks, added = [beats[0]], False
    for a, g in zip(beats, gaps):
        parts = round(g / unit)
        if parts < 2 or parts > 4 or abs(g / parts / unit - 1) > 0.15:
            parts = 1
        added = added or parts > 1
        marks += [a + g * k / parts for k in range(1, parts + 1)]
    if not added:
        return Grid.of(project)
    index = [min(range(len(marks)), key=lambda i: abs(marks[i] - d)) for d in project.downbeats]
    bars: list[int] = []
    for i, k in enumerate(index):
        after = index[i + 1] if i + 1 < len(index) else k + per_bar
        bars += range(k, after, per_bar) if (after - k) % per_bar == 0 else [k]
    return Grid(60 / unit, marks, [marks[i] for i in bars], project.time_signature)


def _runs(beats: dict[int, list[float]], miss: dict[int, float], grid: Grid) -> list[Run]:
    out: list[Run] = []
    for beat in sorted(beats):
        if out and out[-1].a + out[-1].span > beat * DIV or miss[beat] < 0.018 and miss.get(beat + 1, 0.0) < 0.018:
            continue
        for long in (1, 2):
            if long == 2 and (beat + 1 not in beats or grid.bar_index(beat) != grid.bar_index(beat + 1)):
                continue
            xs: list[float] = []
            for x in sorted(beats[beat] + (beats[beat + 1] if long == 2 else [])):
                if not xs or x - xs[-1] > 0.04:
                    xs.append(x)
            n = len(xs)
            if n in (5, 7, 9, 10, 11, 13, 14, 15) and max(abs(x - beat - k * long / n) for k, x in enumerate(xs)) < 0.2 * long / n:
                out.append(Run(beat * DIV, long * DIV, n))
                break
    return out


def quantize(tones: list[Tone], grid: Grid) -> Metre:
    """Assegna `a` e `b` a ogni nota; restituisce come sono divisi i movimenti."""
    where = [(grid.beat(t.start), grid.beat(t.end)) for t in tones]
    beats: dict[int, list[float]] = {}
    for x, _ in where:
        beats.setdefault(math.floor(x + 1 / 16), []).append(x)
    step: dict[int, int] = {}
    left: dict[int, float] = {}
    for beat, xs in beats.items():
        def miss(unit: float) -> float:
            return math.sqrt(sum((((x - beat) / unit - round((x - beat) / unit)) * unit) ** 2 for x in xs) / len(xs))
        # la griglia più fitta sbaglia sempre meno: si paga, così vince solo se serve davvero
        choices = [(miss(1 / 2) + 0.0, 12), (miss(1 / 4) + 0.012, 6), (miss(1 / 3) + 0.030, 8), (miss(1 / 6) + 0.045, 4), (miss(1 / 8) + 0.045, 3)]
        step[beat] = min(choices)[1]
        left[beat] = miss(step[beat] / DIV)
    metre = Metre(runs=_runs(beats, left, grid))
    for t, (x, y) in zip(tones, where):
        beat = math.floor(x + 1 / 16)
        unit = step[beat]
        if run := metre.run(beat * DIV):
            k = min(run.n - 1, max(0, round((x * DIV - run.a) * run.n / run.span)))
            t.a = run.slot(k)
            t.b = run.slot(k + 1) if k < run.n - 1 or y * DIV < run.a + run.span + 6 else round(y * 4) * 6
            continue
        t.a = beat * DIV + round((x - beat) * DIV / unit) * unit
        last = math.floor(y - 1e-6)
        grain = step.get(last, 6)
        grain = max(grain, 4) if grain in (4, 8) else 6 if grain > 3 else 3
        t.b = max(t.a + (unit if unit < 12 else 6), last * DIV + round((y - last) * DIV / grain) * grain)
    metre.triple = {b for b, s in step.items() if s in (4, 8) and not metre.run(b * DIV)}
    return metre


# --- le due mani ------------------------------------------------------------------

def split_hands(tones: list[Tone]) -> None:
    """Sceglie, attacco per attacco, l'altezza che divide le mani: gruppi compatti, pochi salti, mano mai troppo larga."""
    if not tones:
        return
    onsets = sorted({t.a for t in tones})
    cuts = range(40, 85)
    index = {a: [] for a in onsets}
    for t in tones:
        index[t.a].append(t)
    near: list[list[tuple[int, float]]] = []
    held: list[list[int]] = []
    lo = 0
    ordered = sorted(tones, key=lambda t: t.a)
    for a in onsets:
        while lo < len(ordered) and ordered[lo].a < a - 4 * DIV:
            lo += 1
        seen = []
        for t in ordered[lo:]:
            if t.a > a + DIV:
                break
            if t.a >= a - DIV or t.b > a:
                seen.append((t.pitch, 1.0 if t.a == a or t.b > a >= t.a or abs(t.a - a) <= DIV // 2 else 0.45))
        near.append(seen)
        held.append([t.pitch for t in ordered[lo:] if t.a < a and t.b > a + 6])

    def cost(i: int, cut: int) -> float:
        total = abs(cut - 60) * 0.10
        now = [t.pitch for t in index[onsets[i]]]
        for side in ([p for p in now if p >= cut], [p for p in now if p < cut]):
            if side:
                total += 1.6 * max(0, side[-1] - side[0] - 14) if len(side) > 1 else 0
                total += 2.0 * max(0, len(side) - 5)
        for new, kept in ((any(p >= cut for p in now), any(p >= cut for p in held[i])), (any(p < cut for p in now), any(p < cut for p in held[i]))):
            total += 3.0 if new and kept else 0     # chi sta tenendo un accordo lascia muovere l'altra mano
        for side in ([x for x in near[i] if x[0] >= cut], [x for x in near[i] if x[0] < cut]):
            weight = sum(w for _, w in side)
            if weight:
                mean = sum(p * w for p, w in side) / weight
                total += 0.55 * sum(w * abs(p - mean) for p, w in side) / math.sqrt(len(near[i]))
        return total

    best = [cost(0, c) for c in cuts]
    back: list[list[int]] = []
    move = 0.55
    for i in range(1, len(onsets)):
        # distanza |c − c'| in due passate, invece di provarle tutte
        reach, came = best[:], list(range(len(cuts)))
        for k in range(1, len(cuts)):
            if reach[k - 1] + move < reach[k]:
                reach[k], came[k] = reach[k - 1] + move, came[k - 1]
        for k in range(len(cuts) - 2, -1, -1):
            if reach[k + 1] + move < reach[k]:
                reach[k], came[k] = reach[k + 1] + move, came[k + 1]
        back.append(came)
        best = [reach[k] + cost(i, c) for k, c in enumerate(cuts)]
    k = min(range(len(cuts)), key=best.__getitem__)
    for i in range(len(onsets) - 1, -1, -1):
        for t in index[onsets[i]]:
            t.hand = 0 if t.pitch >= cuts[k] else 1
        if i:
            k = back[i - 1][k]


# --- voci -------------------------------------------------------------------------

def voices(tones: list[Tone], metre: Metre) -> list[list[Chunk]]:
    """Al massimo due voci per rigo: ciò che si tiene sotto (o sopra) a note che si muovono va nella seconda."""
    groups: dict[int, list[Tone]] = {}
    for t in tones:
        same = [x for x in groups.setdefault(t.a, []) if x.pitch == t.pitch]
        if same:                                # due clip sovrapposte: la stessa nota una volta sola
            same[0].b = max(same[0].b, t.b)
        else:
            groups[t.a].append(t)
    starts = sorted(groups)
    lanes: list[list[Chunk]] = [[], []]
    kept: tuple[Run | None, int] = (None, 0)    # un gruppo irregolare resta tutto nella stessa voce
    for i, a in enumerate(starts):
        after = starts[i + 1] if i + 1 < len(starts) else None
        chunks: dict[int, Chunk] = {}
        for t in sorted(groups[a], key=lambda t: t.pitch):
            b = t.b
            # un attimo prima o dopo la nota seguente è legato: si scrive fino a lì
            if after is not None and abs(b - after) <= 9 or after is not None and b < after and b - a >= 0.6 * (after - a) and after - a <= 2 * DIV:
                b = after
            # dentro il movimento niente pausette: la nota arriva in fondo, e se era corta prende il punto di staccato
            edge = (a // DIV + 1) * DIV
            b = max(b, min(edge, after if after is not None else edge))
            chunks.setdefault(b, Chunk(a, b)).tones.append(t)
        rows = sorted(chunks.values(), key=lambda c: -c.b)
        run = metre.run(a)
        if run:
            long = max(c.b for c in rows) if run.end(a) == run.a + run.span else 0
            rows = [Chunk(a, max(run.end(a), long), [t for c in rows for t in c.tones])]
        if len(rows) > 2:
            for extra in rows[2:]:
                rows[1].tones += extra.tones
            rows = rows[:2]
        if len(rows) == 2 and rows[0].b - rows[1].b < DIV / 2:
            rows[0].tones += rows[1].tones
            rows = rows[:1]
        free = [not lane or lane[-1].b <= a for lane in lanes]
        for row in rows:
            if run and kept[0] is run:
                lane = kept[1]
                if lanes[lane][-1].b > a:
                    lanes[lane][-1].b = a
            elif free[0]:
                lane = 0
            elif free[1] and lanes[0][-1].b - a >= DIV / 2 and lanes[0][-1].a < a:
                lane = 1
            elif lanes[0][-1].a < a:
                lanes[0][-1].b = a
                lane = 0
            elif free[1]:
                lane = 1
            elif lanes[1][-1].a < a:
                lanes[1][-1].b = a
                lane = 1
            else:
                lanes[0][-1].tones += row.tones
                continue
            lanes[lane].append(row)
            free[lane] = False
            kept = (run, lane)
    for lane in lanes:
        for c in lane:
            c.tones.sort(key=lambda t: t.pitch)
    return [lane for lane in lanes if lane]


# --- tonalità e nomi --------------------------------------------------------------

def key_of(tones: list[Tone], hint: str) -> tuple[int, bool]:
    """Alterazioni in chiave (diesis positivi, bemolli negativi) e modo. Vale quella del progetto se le note ci stanno."""
    weight = [0.0] * 12
    for t in tones:
        weight[t.pitch % 12] += min(1.0, t.end - t.start) + 0.1
    total = sum(weight) or 1.0

    def inside(fifths: int) -> float:
        return sum(weight[(fifths * 7 + s) % 12] for s in (0, 2, 4, 5, 7, 9, 11)) / total

    parsed = parse_key(hint) if hint else None
    if parsed:
        major = (parsed[0] + (3 if is_minor(hint) else 0)) % 12
        fifths = (major * 7 + 5) % 12 - 5
        if fifths == 6 and "b" in hint.split(" ")[0][1:]:
            fifths = -6
        if inside(fifths) > 0.72:
            return fifths, is_minor(hint)
    best = max(range(-5, 7), key=lambda f: sum(weight[(f * 7 + s) % 12] * MAJOR[s] for s in range(12)))
    return best, False


def spell(pitch: int, fifths: int) -> tuple[str, int, int]:
    """Lettera, alterazione, ottava: il nome più vicino alla tonalità sulla linea delle quinte."""
    place = (pitch % 12 * 7) % 12              # do = 0, sol = 1, fa = 11 → −1
    while place > fifths + 8:
        place -= 12
    while place < fifths - 3:
        place += 12
    letter, alter = STEPS[(place + 1) % 7], (place + 1) // 7
    return letter, alter, (pitch - alter) // 12 - 1


# --- valori delle note ------------------------------------------------------------

class Value(NamedTuple):
    a: int
    size: int
    base: int                                  # il valore scritto, in DIV
    dot: bool = False
    tuplet: tuple[int, int] | None = None      # 3 al posto di 2, 11 al posto di 8
    run: Run | None = None


def _compound(inside: int, left: int) -> tuple[int, int, bool] | None:
    """Nei tempi composti: la semiminima col punto è un gruppo intero, e un valore non lo scavalca. (durata, base, punto)"""
    if inside % DIV:
        return None
    place = inside % (3 * DIV)
    for size, base, dot in ((144, 96, True), (72, 48, True), (48, 48, False), (24, 24, False)):
        if size <= left and (inside % 144 == 0 if size == 144 else place == 0 if size == 72 else place + size <= 72):
            return size, base, dot
    return None


def values(a: int, b: int, bar: int, metre: Metre) -> list[Value]:
    """Divide [a, b) nei valori che si scrivono. `bar` = inizio della battuta."""
    out, triple = [], metre.triple
    while a < b:
        if run := metre.run(a):
            size = min(b, run.end(a)) - a
            normal, base = run.shape
            out.append(Value(a, size, base, False, (run.n, normal), run))
            a += size
            continue
        beat, place = a // DIV, a - a // DIV * DIV
        if beat in triple and (place or b - a < DIV):
            left = min(b, (beat + 1) * DIV) - a
            size = next(s for s in (16, 8, 4, 2, 1) if s <= left and (s != 16 or place in (0, 8)))
            if size < 4:                        # resto troppo piccolo per scriverlo: chiude il movimento
                size = left
            out.append(Value(a, size, {16: 24, 8: 12, 4: 6}.get(size, 6), False, (3, 2)))
            a += size
            continue
        inside, left = a - bar, b - a
        if metre.group == 3 and (big := _compound(inside, left)) and not any(
                k in triple or metre.run(k * DIV) for k in range(beat, (a + big[0] - 1) // DIV + 1)):
            out.append(Value(a, *big))
            a += big[0]
            continue
        for size, base, dot in ((96, 96, 0), (72, 48, 1), (48, 48, 0), (36, 24, 1), (24, 24, 0), (18, 12, 1), (12, 12, 0), (9, 6, 1), (6, 6, 0), (3, 3, 0)):
            if size > left:
                continue
            fits = (inside % 96 == 0 if size == 96 else inside % DIV == 0 and inside % 96 in (0, 24) if size == 72 else inside % DIV == 0 and inside % 96 != 72 if size == 48
                    else inside % DIV == 0 if size == 36 else inside % 12 == 0 and (inside % DIV == 0 or inside % 48 == 12) if size == 24
                    else inside % DIV in (0, 6) if size == 18 else inside % 6 == 0 and inside % DIV <= 12 if size == 12
                    else inside % 12 in (0, 3) if size == 9 else inside % 6 == 0 if size == 6 else True)
            # niente valori lunghi sopra un movimento scritto in terzina
            if fits and not any(k in triple or metre.run(k * DIV) for k in range(beat + (place > 0), (a + size - 1) // DIV + 1) if a + size < (k + 1) * DIV):
                break
        else:
            size, base, dot = left, 3, 0
        out.append(Value(a, size, base, bool(dot)))
        a += size
    return out


# --- MusicXML ---------------------------------------------------------------------

@dataclass
class Score:
    title: str
    xml: str
    notes: list[tuple[str, float, float]]      # id del segno, inizio, fine in secondi
    bars: list[tuple[int, float, float]]       # numero come nella dashboard, inizio, fine
    hands: bool


def build(project: Project, track: Track, hands: str = "both", title: str = "") -> Score:
    if hands not in HANDS:
        raise SheetError(t("“{hands}” is not a hand: {options}", hands=hands, options=", ".join(HANDS)))
    if track.kind != "midi":
        raise SheetError(t("Sheet music needs notes: first “Turn into notes”"))
    if track.role in DRUMS:
        raise SheetError(t("Sheet music is for tracks with notes, not for drums"))
    tones = collect(track)
    if not tones:
        raise SheetError(t("There are no notes to write here yet"))
    grid = steady(project)
    quantize(tones, grid)
    middle = sorted(t.pitch for t in tones)[len(tones) // 2]
    two = track.role in BOTH
    if two:
        split_hands(tones)
    else:
        for tone in tones:
            tone.hand = 0 if middle >= 57 else 1
    # ogni mano ha i suoi tempi: terzine sopra e ottavi sotto restano tali
    metres = [quantize([t for t in tones if t.hand == h], grid) for h in (0, 1)]
    if project.time_signature[1] == 8 and project.time_signature[0] % 3 == 0:
        for m in metres:
            m.group = 3
    wanted = {"both": (0, 1), "right": (0,), "left": (1,)}[hands] if two else (tones[0].hand,)
    if two and not any(t.hand in wanted for t in tones):
        raise SheetError(t("{hands}: nothing plays here", hands=t(HANDS[hands])))
    fifths, minor = key_of(tones, project.key)
    first, last = min(t.a for t in tones), max(t.b for t in tones)
    bars = [Bar(round(a * DIV), round(b * DIV), grid.bar_index(a) + 1) for a, b in grid.bar_beats(first / DIV, last / DIV)]
    out = _Writer(project, track, tones, metres, bars, fifths, minor, grid)
    staves = [voices([t for t in tones if t.hand == h], metres[h]) for h in wanted]
    xml = out.write(staves, wanted, title or track.name)
    return Score(title or track.name, xml, out.sounding, [(b.number, grid.time(b.a / DIV), grid.time(b.b / DIV)) for b in bars], two)


class _Writer:
    def __init__(self, project, track, tones, metres, bars, fifths, minor, grid):
        self.project, self.track, self.tones, self.metres, self.bars = project, track, tones, metres, bars
        self.fifths, self.minor, self.grid = fifths, minor, grid
        self.sounding: list[tuple[str, float, float]] = []
        self.count = 0
        self.unit = project.time_signature[1]                          # che nota è un movimento
        self.shift = int(math.log2(self.unit)) - 2                     # di quanto si accorciano le figure
        self.fine = math.lcm(*(r.n for m in metres for r in m.runs))   # le durate dei gruppi irregolari restano esatte

    def write(self, staves: list[list[list[Chunk]]], hands: tuple[int, ...], title: str) -> str:
        out = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">',
               '<score-partwise version="4.0">', f"<work><work-title>{escape(title)}</work-title></work>",
               "<identification><encoding><software>Plak</software></encoding></identification>",
               f'<part-list><score-part id="P1"><part-name print-object="no">{escape(self.track.name)}</part-name></score-part></part-list>', '<part id="P1">']
        empty = [not any(c.a < b.b and c.b > b.a for s in staves for lane in s for c in lane) for b in self.bars]
        clefs, size, loud, i = [None] * len(staves), 0, "", 0
        spans = [0] * len(self.bars)
        while i < len(self.bars):              # tre battute vuote o più diventano una pausa sola
            j = i
            while j < len(self.bars) and empty[j] and self.bars[j].b - self.bars[j].a == self.bars[i].b - self.bars[i].a:
                j += 1
            if j - i >= 3:
                spans[i] = j - i
            i = max(j, i + 1)
        lanes_left = [[list(lane) for lane in s] for s in staves]
        for n, bar in enumerate(self.bars):
            out.append(f'<measure number="{bar.number}" id="b{bar.number}">')
            attrs = []
            if n == 0:
                attrs.append(f"<divisions>{DIV * self.fine * self.unit // 4}</divisions><key><fifths>{self.fifths}</fifths><mode>{'minor' if self.minor else 'major'}</mode></key>")
            length = bar.b - bar.a
            if length != size:
                attrs.append(f"<time><beats>{length // DIV}</beats><beat-type>{self.unit}</beat-type></time>")
                size = length
            if n == 0 and len(staves) > 1:
                attrs.append(f"<staves>{len(staves)}</staves>")
            for s, hand in enumerate(hands):
                clef = self._clef(staves[s], bar, hand, clefs[s])
                if clef != clefs[s]:
                    clefs[s] = clef
                    sign, line = ("G", 2) if clef == "G" else ("F", 4)
                    attrs.append(f'<clef number="{s + 1}"><sign>{sign}</sign><line>{line}</line></clef>')
            if spans[n]:
                attrs.append(f"<measure-style><multiple-rest>{spans[n]}</multiple-rest></measure-style>")
            if attrs:
                out.append(f"<attributes>{''.join(attrs)}</attributes>")
            if n == 0:
                bpm = round(60 * ((self.bars[-1].b - bar.a) / DIV) / (self.grid.time(self.bars[-1].b / DIV) - self.grid.time(bar.a / DIV)))
                beat = f"<beat-unit>{UNITS[self.unit]}</beat-unit>"
                if self.metres[0].group == 3:
                    beat, bpm = "<beat-unit>quarter</beat-unit><beat-unit-dot/>", round(bpm / 3)
                out.append(f'<direction placement="above"><direction-type><metronome>{beat}<per-minute>{bpm}</per-minute></metronome></direction-type><staff>1</staff></direction>')
            if (mark := self._loud(n)) and mark != loud:
                loud = mark
                out.append(f'<direction placement="below"><direction-type><dynamics><{mark}/></dynamics></direction-type><staff>1</staff></direction>')
            for s, lanes in enumerate(lanes_left):
                wrote = False
                active = [k for k, lane in enumerate(lanes) if any(c.a < bar.b and c.b > bar.a for c in lane)]
                for k in active or [0]:
                    if wrote or s:
                        out.append(f"<backup><duration>{length * self.fine}</duration></backup>")
                    wrote = True
                    out += self._voice([c for c in (lanes[k] if active else []) if c.a < bar.b and c.b > bar.a], bar, self.metres[hands[s]], s, s * 4 + k + 1, len(active) > 1 and self._up(lanes, active, k, bar), len(staves), k)
            if n == len(self.bars) - 1:
                out.append('<barline location="right"><bar-style>light-heavy</bar-style></barline>')
            out.append("</measure>")
        out.append("</part></score-partwise>")
        return "\n".join(out)

    def _up(self, lanes, active, k: int, bar: Bar) -> str:
        """Con due voci i gambi si dividono: su quella più acuta, giù l'altra."""
        def height(lane):
            pitches = [t.pitch for c in lane if c.a < bar.b and c.b > bar.a for t in c.tones]
            return sum(pitches) / len(pitches)
        other = active[1] if k == active[0] else active[0]
        mine, theirs = height(lanes[k]), height(lanes[other])
        return "up" if mine > theirs or mine == theirs and k < other else "down"

    def _clef(self, lanes, bar: Bar, hand: int, now: str | None) -> str:
        pitches = sorted(t.pitch for lane in lanes for c in lane if c.a < bar.b + 2 * DIV and c.b > bar.a for t in c.tones)
        home = "F" if hand else "G"
        if not pitches:
            return now or home
        low, high = pitches[len(pitches) // 6], pitches[-1 - len(pitches) // 6]
        if hand:                                # la sinistra sale in chiave di violino solo se ci resta
            return "G" if low >= (62 if now != "G" else 57) else "F"
        return "F" if high <= (55 if now != "F" else 60) else "G"

    def _loud(self, n: int) -> str:
        """Un segno di dinamica ogni quattro battute, solo quando cambia."""
        if n % 4:
            return ""
        a, b = self.bars[n].a, self.bars[min(len(self.bars), n + 4) - 1].b
        force = [t.velocity for t in self.tones if a <= t.a < b]
        if not force:
            return ""
        force.sort()
        v = force[int(len(force) * 0.7)]
        return next(name for top, name in ((0.32, "pp"), (0.46, "p"), (0.60, "mp"), (0.76, "mf"), (0.90, "f"), (2, "ff")) if v <= top)

    def _voice(self, chunks: list[Chunk], bar: Bar, metre: Metre, staff: int, voice: int, stem: str | bool, staves: int, lane: int) -> list[str]:
        out: list[str] = []
        tail = f"<staff>{staff + 1}</staff>" if staves > 1 else ""
        if not chunks:
            return [f'<note><rest measure="yes"/><duration>{(bar.b - bar.a) * self.fine}</duration><voice>{voice}</voice>{tail}</note>']
        pieces: list[tuple[Chunk | None, Value]] = []
        at = bar.a
        for c in chunks:
            a, b = max(c.a, bar.a), min(c.b, bar.b)
            if a > at:
                pieces += [(None, v) for v in values(at, a, bar.a, metre)]
            pieces += [(c, v) for v in values(max(a, at), b, bar.a, metre)]
            at = b
        if at < bar.b:
            pieces += [(None, v) for v in values(at, bar.b, bar.a, metre)]
        beams, brackets = _beams(pieces, bar.a, metre.group, self.shift), _brackets(pieces)
        for i, (c, v) in enumerate(pieces):
            a, size, base = v.a, v.size, v.base
            long = v.run.span * self.fine // v.run.n if v.run else size * self.fine
            shape = f"<type>{TYPES[BASES[base] + self.shift]}</type>" + ("<dot/>" if v.dot else "") + (f"<time-modification><actual-notes>{v.tuplet[0]}</actual-notes><normal-notes>{v.tuplet[1]}</normal-notes></time-modification>" if v.tuplet else "")
            mark = f'<tuplet type="{brackets[i]}" bracket="{"yes" if not beams[i] else "no"}"/>' if i in brackets else ""
            if c is None:
                hidden = ' print-object="no"' if lane else ""       # le pause della seconda voce ingombrano e basta
                out.append(f"<note{hidden}><rest/><duration>{long}</duration><voice>{voice}</voice>{shape}{tail}{f'<notations>{mark}</notations>' if mark else ''}</note>")
                continue
            goes, came = a + size < c.b, a > c.a
            for k, t in enumerate(c.tones):
                letter, alter, octave = spell(t.pitch, self.fifths)
                self.count += 1
                name = f"n{self.count}"
                self.sounding.append((name, self.grid.time(a / DIV) if came else t.start, self.grid.time((a + size) / DIV) if goes else max(t.end, t.start + 0.05)))
                ties = ('<tie type="stop"/>' if came else "") + ('<tie type="start"/>' if goes else "")
                tied = ('<tied type="stop"/>' if came else "") + ('<tied type="start"/>' if goes else "") + (mark if k == 0 else "")
                tied += "<articulations><staccato/></articulations>" if c.short and k == 0 and not v.run else ""
                out.append(f'<note id="{name}">' + ("<chord/>" if k else "") + f"<pitch><step>{letter}</step>" + (f"<alter>{alter}</alter>" if alter else "")
                           + f"<octave>{octave}</octave></pitch><duration>{long}</duration>{ties}<voice>{voice}</voice>{shape}"
                           + (f"<stem>{stem}</stem>" if stem and BASES[base] + self.shift > 1 else "") + tail + ("".join(f'<beam number="{x}">{w}</beam>' for x, w in beams[i]) if k == 0 else "")
                           + (f"<notations>{tied}</notations>" if tied else "") + "</note>")
        return out


def _group(v: Value, bar: int = 0, beats: int = 1) -> tuple[int, int]:
    """Ciò che si scrive unito: un gruppo irregolare intero, altrimenti il movimento (tre, nei tempi composti)."""
    return (v.run.a, v.run.n) if v.run else ((v.a - bar) // (DIV * beats), 0)


def _beams(pieces: list[tuple[Chunk | None, Value]], bar: int, beats: int, shift: int) -> list[list[tuple[int, str]]]:
    depth = [0 if c is None else max(0, BASES[v.base] + shift - 3) for c, v in pieces]
    out: list[list[tuple[int, str]]] = [[] for _ in pieces]
    groups: list[list[int]] = []
    for i, (_, v) in enumerate(pieces):
        if depth[i] and groups and groups[-1][-1] == i - 1 and _group(pieces[groups[-1][0]][1], bar, beats) == _group(v, bar, beats):
            groups[-1].append(i)
        elif depth[i]:
            groups.append([i])
    for g in groups:
        if len(g) < 2:
            continue
        for k, i in enumerate(g):
            for level in range(1, depth[i] + 1):
                before, after = k > 0 and depth[g[k - 1]] >= level, k + 1 < len(g) and depth[g[k + 1]] >= level
                out[i].append((level, "continue" if before and after else "begin" if after else "end" if before else "backward hook" if k else "forward hook"))
    return out


def _brackets(pieces: list[tuple[Chunk | None, Value]]) -> dict[int, str]:
    out: dict[int, str] = {}
    groups: dict[tuple[int, int], list[int]] = {}
    for i, (_, v) in enumerate(pieces):
        if v.tuplet:
            groups.setdefault(_group(v), []).append(i)
    for g in groups.values():
        if len(g) > 1:
            out[g[0]], out[g[-1]] = "start", "stop"
    return out


# --- pagine -----------------------------------------------------------------------

def pages(score: Score, scale: int = 78, small: bool = False) -> list[str]:
    """Le pagine A4 in SVG, disegnate da Verovio (unità: decimi di millimetro). `small`: foglietti per il telefono, con note leggibili."""
    import verovio

    verovio.enableLog(verovio.LOG_OFF)
    # la cartella dei caratteri vale solo per il thread che ha importato verovio: negli altri va ridetta
    kit = verovio.toolkit(False)
    kit.setResourcePath(str(Path(verovio.__file__).parent / "data"))
    kit.setOptions({"inputFrom": "musicxml", "pageWidth": (105000 if small else 210000) // scale, "pageHeight": (148500 if small else 297000) // scale, "scale": scale, "svgViewBox": True,
                    **dict.fromkeys(("pageMarginLeft", "pageMarginRight", "pageMarginTop", "pageMarginBottom"), 60 if small else 160), "breaks": "auto",
                    "header": "auto", "footer": "none", "spacingStaff": 9, "spacingSystem": 12})
    if not kit.loadData(score.xml):
        raise SheetError(t("The sheet music could not be drawn"))
    first, *rest = [kit.renderToSVG(n + 1) for n in range(kit.getPageCount())]
    return [_HEAD.sub(_fit, first, count=1), *rest]


_HEAD = re.compile(r'(class="pgHead.*?x="(\d+)".*?font-size=")(\d+)(px">)([^<]*)', re.S)


def _fit(m: re.Match) -> str:
    """Verovio non manda a capo il titolo: se è lungo si scrive più piccolo, e oltre si accorcia, invece di uscire dalla pagina."""
    room, name = 2 * int(m[2]) / int(m[3]), unescape(m[5]).strip()

    def wide(t: str) -> float:                 # in «em», abbondante
        return sum(1 if c in "mwMW@" or c > "\u2e00" else 0.72 if c.isupper() else 0.5 for c in t)
    k = max(0.6, min(1, room / max(1, wide(name))))
    if wide(name) * k > room:
        while wide(name) * k > room - k:
            name = name[:-1]
        name = name.rstrip() + "…"
    return f"{m[1]}{round(int(m[3]) * k)}{m[4]}{escape(name)}"
