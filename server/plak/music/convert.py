"""Da uno strumento all'altro: le stesse note, scritte come le suonerebbe chi suona lo strumento nuovo."""
from __future__ import annotations

import random
from bisect import bisect_right

import numpy as np

from plak.core.lang import t
from plak.core.models import InstrumentInfo, Note

from .accompany import is_kit
from .timegrid import Grid

# quanto è comodo suonare: fuori da qui si può, ma non è dove lo strumento suona bene
COMFORT = {"organ": (43, 84), "piano": (31, 96), "guitar": (40, 81), "bass": (28, 52), "choir": (45, 79), "pad": (43, 84)}
STRUCK = ("piano", "keys", "harpsichord", "guitar", "perc", "pluck", "bell", "world")
HELD_WORLD = ("erhu", "shakuhachi", "shenai", "bowed", "tagelharpa", "duduk", "ney", "ocarina", "didgeridoo", "bagpipe", "glass", "wineglass")


DRUM_ROLES = ("drums", "kick", "snare", "toms", "hihat", "cymbals")


def refusal(name: str, role: str, info: InstrumentInfo) -> str | None:
    """Perché questo passaggio non ha senso, o None."""
    drums = role in DRUM_ROLES
    if drums and not is_kit(info):
        return t("“{name}” is a drum kit: it can only move to another drum kit, not to {instrument}", name=name, instrument=info.name)
    if is_kit(info) and not drums:
        return t("“{name}” has pitches, {instrument} does not: choose a melodic instrument", name=name, instrument=info.name)
    return None


def nature(info: InstrumentInfo) -> str:
    """batteria · basso · solista (una nota per volta) · tenuto · organo · breve · percosso (decade da solo)."""
    head, i = info.id.split(".")[0], info.id
    if is_kit(info):
        return "batteria"  # it
    if head == "bass":
        return "basso"  # it
    if not info.polyphonic:
        return "solista"
    if any(w in i for w in ("pizzicato", "staccato", "collegno", "orchestrahit", "stab")):
        return "breve"
    if "harp" in i and head == "strings":
        return "percosso"
    if head == "organ" or head == "accordion":
        return "organo"
    if head == "world" and any(i.endswith(w) for w in HELD_WORLD):
        return "tenuto"
    if head in STRUCK and i not in ("keys.house.organ", "perc.vibraphone.bowed"):
        return "percosso"
    return "tenuto"


def adapt(notes: list[Note], info: InstrumentInfo, *, source_role: str = "other", octave: int = 0, simplify: float = 0.0,
          grid: Grid | None = None, seed: int = 0) -> list[Note]:
    """Note pronte per `info`: tessitura, voci, articolazione, forza."""
    rows = [[n.start, n.start + n.duration, n.pitch, n.velocity] for n in notes]
    kind = nature(info)
    if not rows:
        return []
    rows.sort(key=lambda r: (r[0], r[2]))
    if kind == "batteria":  # it
        return _notes(rows, info)
    simplify = min(1.0, max(0.0, simplify))
    grid = grid or Grid(120)
    if simplify > 0:
        rows = _simpler(rows, simplify, grid)
    if kind in ("solista", "basso"):  # it
        rows = _one_line(rows, lowest=kind == "basso" or source_role == "bass")  # it
    rows = _place(rows, info, kind, octave)
    if kind == "solista":
        rows = _breathing(rows, legato=True)
    elif kind == "organo":
        rows = _organ(rows, info, grid, simplify, source_role)
    elif kind == "tenuto":
        rows = _hold(_together(rows), 0.35 + 0.65 * simplify, grid)
        rows = _limit(rows, 6 if simplify < 0.5 else 4)
        _even(rows, 0.6)
    elif kind == "breve":
        for r in rows:
            r[1] = min(r[1], r[0] + 0.28)
    elif kind == "percosso":
        rows = _decaying(rows, info, grid, source_role, random.Random(seed))
    return _notes(rows, info)


# --- tessitura -----------------------------------------------------------------------

def _place(rows: list[list[float]], info: InstrumentInfo, kind: str, octave: int) -> list[list[float]]:
    """Un solo spostamento d'ottava per tutta la parte (il disegno resta); chi avanza si piega di ottava."""
    head = info.id.split(".")[0]
    low, high = COMFORT.get(head, (info.low, info.high))
    low, high = max(low, info.low), min(high, info.high)
    if high - low < 12:
        low, high = info.low, info.high
    pitch = np.array([r[2] for r in rows], float)
    weight = np.array([min(2.0, r[1] - r[0]) + 0.1 for r in rows])

    def cost(shift: int) -> float:
        p = pitch + shift
        outside = np.maximum(0, low - p) + np.maximum(0, p - high)
        return float((weight * (np.minimum(outside, 12) + 6 * (outside > 0))).sum() / weight.sum()) + 0.9 * abs(shift) / 12

    best = min((12 * k for k in range(-5, 6)), key=lambda s: (cost(s), abs(s))) + 12 * octave
    out = []
    for r in rows:
        p = int(r[2] + best)
        while p < info.low:
            p += 12
        while p > info.high:
            p -= 12
        if p >= info.low:
            out.append([r[0], r[1], p, r[3]])
    return _dedupe(out)


def _dedupe(rows: list[list[float]]) -> list[list[float]]:
    """Mai due volte lo stesso tasto insieme."""
    rows.sort(key=lambda r: (r[2], r[0], -r[1]))
    out: list[list[float]] = []
    for r in rows:
        last = out[-1] if out and out[-1][2] == r[2] else None
        if last and r[0] < last[1]:
            if r[0] - last[0] < 0.05:
                last[1], last[3] = max(last[1], r[1]), max(last[3], r[3])
                continue
            last[1] = r[0] - 0.01
        out.append(r)
    return sorted((r for r in out if r[1] - r[0] > 0.02), key=lambda r: (r[0], r[2]))


# --- semplificazione -------------------------------------------------------------------

def _simpler(rows: list[list[float]], amount: float, grid: Grid) -> list[list[float]]:
    """0 = tutto; 1 = l'ossatura: note deboli e brevi via, attacchi sulla griglia, poche voci."""
    beat = 60 / grid.bpm
    force = sorted(r[3] for r in rows)
    weak = force[int(0.35 * amount * (len(force) - 1))]
    shortest = beat * 0.25 * amount
    kept = [r for r in rows if not (r[1] - r[0] < shortest and r[3] <= max(weak, 0.5))]
    kept = [r for r in kept if not (r[3] < weak and (r[1] - r[0]) < beat * amount)] or rows
    out = []
    step = 2 if amount > 0.7 else 4
    for a, b, p, v in kept:
        at = grid.beat(a)
        moved = grid.time(round(at * step) / step) - a
        if abs(moved) < 0.12 * beat + 0.06 * amount:
            a, b = a + moved * amount, b + moved * amount
        out.append([max(0.0, a), max(a + 0.05, b), p, v])
    return _limit(_dedupe(out), max(2, round(8 - 5 * amount)))


def _limit(rows: list[list[float]], voices: int) -> list[list[float]]:
    """Al massimo `voices` note insieme: restano la più grave, la più acuta e poi le più forti."""
    out: list[list[float]] = []
    for r in sorted(rows, key=lambda r: (r[0], r[2])):
        sounding = [q for q in out if q[1] > r[0] + 0.03]
        if len(sounding) >= voices:
            group = sorted([*sounding, r], key=lambda q: q[2])
            inner = group[1:-1]
            loser = min(inner, key=lambda q: (q[3], q[1]))
            if loser is r:
                continue
            loser[1] = r[0] if r[0] - loser[0] > 0.05 else loser[0]
        out.append(r)
    return [r for r in out if r[1] - r[0] > 0.03]


# --- una voce sola ------------------------------------------------------------------------

def _one_line(rows: list[list[float]], lowest: bool) -> list[list[float]]:
    """La linea: la voce alta (o il basso), senza saltare su ogni nota di passaggio dell'accompagnamento."""
    groups: list[list[list[float]]] = []
    for r in rows:
        if groups and r[0] - groups[-1][0][0] < 0.045:
            groups[-1].append(r)
        else:
            groups.append([r])
    pick = (lambda g: min(g, key=lambda r: r[2])) if lowest else (lambda g: max(g, key=lambda r: (r[2] + 6 * r[3])))
    out: list[list[float]] = []
    for g in groups:
        r = list(pick(g))
        if out:
            last = out[-1]
            still = last[1] - r[0]
            better = r[2] < last[2] if lowest else r[2] > last[2]
            # la nota di prima canta ancora e questa sta sotto: è accompagnamento
            if still > 0.12 and not better and abs(r[2] - last[2]) > 4:
                continue
            last[1] = min(last[1], r[0])
        out.append(r)
    return [r for r in out if r[1] - r[0] > 0.04]


def _breathing(rows: list[list[float]], legato: bool, longest: float = 6.5) -> list[list[float]]:
    """Fiati, archi soli e voce: legato dentro la frase, un respiro prima che il fiato finisca."""
    since = rows[0][0] if rows else 0.0
    for a, b in zip(rows, rows[1:]):
        gap = b[0] - a[1]
        if legato and 0 < gap < 0.14:
            a[1] = b[0]
            gap = 0.0
        if gap > 0.25:
            since = b[0]
        elif b[0] - since > longest and a[1] - a[0] > 0.35:
            a[1] -= min(0.18, 0.3 * (a[1] - a[0]))
            since = b[0]
    return rows


# --- più voci -------------------------------------------------------------------------------

def _together(rows: list[list[float]], step: float = 0.025, longest: float = 0.11) -> list[list[float]]:
    """Un accordo strimpellato diventa un accordo: attacchi a catena, vicini tra loro, partono insieme."""
    rows.sort(key=lambda r: (r[0], r[2]))
    first = last = -1.0
    for r in rows:
        if r[0] - last > step or r[0] - first > longest:
            first = r[0]
        last = r[0]
        r[0] = first
    return rows


def _hold(rows: list[list[float]], amount: float, grid: Grid) -> list[list[float]]:
    """Chi decade viene tenuto: ogni nota arriva all'attacco dopo, o al cambio d'armonia se `amount` è alto."""
    starts = sorted({r[0] for r in rows})
    beat = 60 / grid.bpm
    again: dict[int, list[float]] = {}
    for r in rows:
        again.setdefault(int(r[2]), []).append(r[0])
    sets = {s: {int(r[2]) % 12 for r in rows if r[0] == s} for s in starts} if amount > 0.6 else {}
    for r in rows:
        i = bisect_right(starts, max(r[0] + 0.02, r[1] - 0.05))
        follow = starts[i] if i < len(starts) else r[1]
        if amount > 0.6:  # finché le note nuove sono consonanti con questa, resta giù
            while i + 1 < len(starts) and starts[i] - r[0] < 4 * beat and not {(int(r[2]) + d) % 12 for d in (1, 2, 10, 11)} & sets[starts[i]]:
                i += 1
            follow = starts[i] if i < len(starts) else r[1]
        if 0 < follow - r[1] < beat * (0.4 + 2.2 * amount):
            r[1] = follow
        same = [s for s in again[int(r[2])] if s > r[0] + 0.02]
        if same and r[1] > same[0] - 0.05:
            r[1] = max(r[0] + 0.05, same[0] - 0.05)
    return rows


def _organ(rows: list[list[float]], info: InstrumentInfo, grid: Grid, simplify: float, source_role: str) -> list[list[float]]:
    """L'organo non sente la forza e non decade: note tenute, legate, poche voci, pedale nei registri da chiesa."""
    rows = _hold(_together(rows), 0.5 + 0.5 * simplify, grid)
    if simplify > 0:  # lo stesso accordo ribattuto diventa un accordo tenuto
        rows = _tie(rows, 0.12 + 0.5 * simplify * 60 / grid.bpm)
    rows = _limit(rows, 6 if simplify < 0.5 else 4)
    _even(rows, 0.25)
    if info.id.startswith("organ.church") and info.id != "organ.church.pedal" and source_role not in ("bass", "vocals", "lead") and info.low <= 36:
        rows += _pedal(rows, grid)
    return _dedupe(rows)


def _tie(rows: list[list[float]], gap: float) -> list[list[float]]:
    last: dict[int, list[float]] = {}
    out = []
    for r in sorted(rows, key=lambda r: r[0]):
        before = last.get(int(r[2]))
        if before and r[0] - before[1] <= gap and r[1] - before[0] < 8:
            before[1] = max(before[1], r[1])
            continue
        last[int(r[2])] = r
        out.append(r)
    return out


def _pedal(rows: list[list[float]], grid: Grid) -> list[list[float]]:
    """La nota più grave di ogni mezza battuta, al pedale. Solo dove le mani suonano almeno tre voci."""
    if not rows:
        return []
    end = max(r[1] for r in rows)
    half = max(1, grid.beats_per_bar // 2) if grid.beats_per_bar % 2 == 0 else grid.beats_per_bar
    out: list[list[float]] = []
    for a, b in grid.bar_beats(grid.beat(rows[0][0]), grid.beat(end)):
        at = a
        while at < b - 0.1:
            t0, t1 = grid.time(at), grid.time(min(b, at + half))
            here = [r for r in rows if r[0] < t0 + 0.12 and r[1] > t0 + 0.12]
            at += half
            if len({int(r[2]) for r in here}) < 3:
                continue
            low = min(int(r[2]) for r in here)
            pitch = 36 + (low - 36) % 12
            stop = min(t1, max(r[1] for r in here))
            if low - pitch < 5:   # le mani arrivano già lì sotto
                continue
            start = max(t0, min(r[0] for r in here)) if min(abs(r[0] - t0) for r in here) > 0.1 else min((r[0] for r in here), key=lambda s: abs(s - t0))
            if out and out[-1][2] == pitch and start - out[-1][1] < 0.08:
                out[-1][1] = stop
            elif stop - start > 0.15:
                out.append([start, stop, pitch, 0.72])
    return out


def _decaying(rows: list[list[float]], info: InstrumentInfo, grid: Grid, source_role: str, rng: random.Random) -> list[list[float]]:
    """Pianoforte, chitarra, mallet: la nota muore da sola, quindi quelle lunghissime si ribattono piano."""
    guitar = info.id.startswith("guitar")
    if guitar:
        rows = _limit(rows, 6)
    bar = grid.beats_per_bar * 60 / grid.bpm
    out = []
    held_source = source_role in ("strings", "pad", "synth", "brass", "winds", "other")
    for a, b, p, v in rows:
        if held_source and b - a > 1.6 * bar:
            first = grid.beat(a)
            marks = [grid.time(x) for x, _ in grid.bar_beats(first + 0.5, grid.beat(b) - 0.5) if grid.time(x) > a + 0.6 * bar]
            points = [a, *marks, b]
            out += [[s, e - 0.02, p, v if i == 0 else 0.82 * v] for i, (s, e) in enumerate(zip(points, points[1:]))]
        else:
            out.append([a, b, p, v])
    if guitar:  # le corde non partono mai tutte insieme
        groups: dict[float, list[list[float]]] = {}
        for r in out:
            groups.setdefault(round(r[0], 2), []).append(r)
        for g in groups.values():
            if len(g) >= 3 and max(r[0] for r in g) - min(r[0] for r in g) < 0.012:
                for k, r in enumerate(sorted(g, key=lambda r: r[2])):
                    r[0] += k * rng.uniform(0.008, 0.013)
    return _dedupe(out)


def _even(rows: list[list[float]], keep: float) -> None:
    """Schiaccia la dinamica verso la mediana: `keep` è quanta ne resta."""
    if rows:
        middle = float(np.median([r[3] for r in rows]))
        for r in rows:
            r[3] = middle + keep * (r[3] - middle)
        lift = 0.7 - middle
        for r in rows:
            r[3] += lift * 0.6


def _notes(rows: list[list[float]], info: InstrumentInfo) -> list[Note]:
    return [Note(pitch=int(p), start=round(max(0.0, a), 4), duration=round(b - a, 4), velocity=round(min(1.0, max(0.1, v)), 3))
            for a, b, p, v in sorted(rows, key=lambda r: (r[0], r[2])) if b - a > 0.02 and info.low <= p <= info.high or is_kit(info)]
