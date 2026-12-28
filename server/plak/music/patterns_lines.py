"""Le linee a una voce: basso legato alla cassa, motivo della melodia, arpeggio."""
from __future__ import annotations

import random

from .patterns_genres import Genre, Hit
from .patterns_harmony import ChordEvent, allowed


def _chord_at(chords: list[ChordEvent], beat: float) -> int:
    for i in range(len(chords) - 1, -1, -1):
        if chords[i].beat <= beat + 1e-6:
            return i
    return 0


def _up(pc: int, floor: int) -> int:
    return floor + (pc - floor) % 12


# --- basso ----------------------------------------------------------------------

class Bass:
    def __init__(self, genre: Genre, key: str, rng: random.Random):
        self.genre, self.key, self.rng = genre, key, rng
        self.pattern = rng.choice(genre.bass)
        # il tocco del brano: nelle battute dispari una delle fondamentali sale di ottava o va alla quinta
        roots = [i for i, ch in enumerate(self.pattern) if ch == "r" and i]
        self.spice = (rng.choice(roots), rng.choice("of")) if roots else (-1, "r")

    def root(self, chords: list[ChordEvent], i: int) -> int:
        return _up(chords[i].chord.bass, self.genre.bass_range[0])

    def _passing(self, chords: list[ChordEvent], i: int, now: int) -> int:
        """Nota di passaggio: un gradino sotto (o sopra) la fondamentale in arrivo."""
        target = self.root(chords, (i + 1) % len(chords))
        fine = allowed(self.key, chords[i].chord)
        for step in (-1, -2, 1, 2, -3, 3, -5):
            if (target + step) % 12 in fine:
                return target + step
        return now

    def _hit(self, beat: float, dur: float, pitch: int, vel: float, slide: bool = False) -> Hit:
        shift, spread = self.genre.timing.get("bass", (0.0, 2.0))
        return Hit(beat, dur, pitch, round(min(1.0, max(0.2, vel + self.rng.gauss(0, 0.035))), 3),
                   ms=shift + max(-2.0, min(2.0, self.rng.gauss(0, 1))) * spread, slide=slide)

    def section(self, chords: list[ChordEvent], first_bar: int, bars: int, kicks: set[int], final: bool) -> list[Hit]:
        """`kicks`: passi di sedicesimo (assoluti) in cui batte la cassa."""
        kind, rng = self.pattern, self.rng
        start, end = first_bar * 4, (first_bar + bars) * 4
        mine = [(i, e) for i, e in enumerate(chords) if start <= e.beat < end]
        if kind == "drone":
            return [self._hit(e.beat, e.beats - 0.1, self.root(chords, i), 0.62) for i, e in mine]
        out: list[Hit] = []
        if kind == "walk":
            out = self._walk(chords, start, end)
        elif kind in ("kick", "808"):
            out = self._follow(chords, start, end, kicks, kind == "808")
        else:
            for bar in range(first_bar, first_bar + bars):
                cells = kind
                for step, ch in enumerate(cells):
                    if ch in ".-":
                        continue
                    beat = bar * 4 + step / 4
                    i = _chord_at(chords, beat)
                    root = self.root(chords, i)
                    length = 1
                    while step + length < 16 and cells[step + length] == "-":
                        length += 1
                    fifth = _up(chords[i].chord.fifth, root)
                    if step == self.spice[0] and bar % 2:
                        ch = self.spice[1]
                    pitch = {"r": root, "f": fifth, "o": root + 12}.get(ch) or self._passing(chords, i, root)
                    accent = 0.86 if step % 4 == 0 else 0.76
                    out.append(self._hit(beat, length / 4 if length > 1 else 0.23, pitch, accent))
            if (first_bar + bars) % 4 == 0 and out and not final:  # fine frase: l'ultima nota sale
                last = out[-1]
                if self.genre.bass_link != "off":
                    last.pitch = self.root(chords, _chord_at(chords, last.beat)) + 12
        if final:  # l'ultima battuta si ferma sulla fondamentale
            stop = end - 4
            i = _chord_at(chords, stop)
            out = [h for h in out if h.beat < stop] + [self._hit(stop, 3.8, self.root(chords, i), 0.85)]
        return out

    def _follow(self, chords: list[ChordEvent], start: int, end: int, kicks: set[int], long: bool) -> list[Hit]:
        rng = self.rng
        steps = {s for s in kicks if start * 4 <= s < end * 4}
        steps |= {int(e.beat * 4) for e in chords if start <= e.beat < end}  # ogni accordo ha il suo basso
        ordered: list[int] = []
        for s in sorted(steps):
            if ordered and s - ordered[-1] < 2:
                continue
            ordered.append(s)
        out: list[Hit] = []
        for n, step in enumerate(ordered):
            beat = step / 4
            i = _chord_at(chords, beat)
            root = self.root(chords, i)
            following = ordered[n + 1] / 4 if n + 1 < len(ordered) else float(end)
            gap = following - beat
            first = abs(chords[i].beat - beat) < 1e-6
            pitch, roll = root, rng.random()
            if not first and roll < 0.14:
                pitch = _up(chords[i].chord.fifth, root)
            elif not first and roll < 0.24 and not long:
                pitch = root + 12
            elif not first and following >= chords[i].beat + chords[i].beats - 1e-6 and roll < 0.6 and gap <= 1.5:
                pitch = self._passing(chords, i, root)
            limit = 8.0 if long else 2.0
            out.append(self._hit(beat, min(gap, limit) - 0.04, pitch, 0.9 if step % 16 == 0 else 0.8))
            # funk e boom bap: ogni tanto un sedicesimo di rilancio prima del colpo dopo
            if not long and self.genre.id == "funk" and gap >= 1.0 and rng.random() < 0.45:
                out[-1].dur = gap - 0.55
                out.append(self._hit(following - 0.25, 0.2, root + 12, 0.6))
        if long and len(out) > 2:  # 808: scivolate di ottava o di quinta a fine frase
            for n in range(1, len(out)):
                bar_end = int(out[n].beat // 4) % 2 == 1
                last_of_bar = n + 1 == len(out) or int(out[n + 1].beat // 4) != int(out[n].beat // 4)
                if bar_end and last_of_bar and rng.random() < 0.65:
                    i = _chord_at(chords, out[n].beat)
                    root = self.root(chords, i)
                    out[n].pitch = rng.choice((root + 12, root + 12, _up(chords[i].chord.fifth, root)))
                    out[n - 1].slide = True
                    out[n - 1].dur = out[n].beat - out[n - 1].beat
        return out

    def _walk(self, chords: list[ChordEvent], start: int, end: int) -> list[Hit]:
        rng = self.rng
        low, high = self.genre.bass_range
        out: list[Hit] = []
        previous = None
        for beat in range(start, end):
            i = _chord_at(chords, beat)
            chord = chords[i].chord
            root = self.root(chords, i)
            within = beat - int(chords[i].beat)
            left = int(chords[i].beat + chords[i].beats) - beat
            if within == 0:
                pitch = root
            elif left == 1:  # sull'ultimo movimento ci si avvicina, anche di semitono
                target = self.root(chords, (i + 1) % len(chords))
                pitch = target + rng.choice((-1, 1)) if rng.random() < 0.6 else self._passing(chords, i, root)
            else:
                fine = allowed(self.key, chord)
                tones = [p for p in range(low, high + 8) if p % 12 in fine and p != previous]
                near = [p for p in tones if abs(p - previous) <= 4]
                solid = [p for p in near if p % 12 in chord.pcs]
                pitch = rng.choice(solid if solid and rng.random() < 0.65 else near or tones)
            previous = pitch
            out.append(self._hit(beat, 0.94, pitch, 0.82 if beat % 2 else 0.74))
        return out


# --- melodia ----------------------------------------------------------------------

def _rhythm(cells: str) -> list[tuple[int, int]]:
    out = []
    for step, ch in enumerate(cells):
        if ch == "x":
            length = 1
            while step + length < 16 and cells[step + length] == "-":
                length += 1
            out.append((step, length))
    return out


class Melody:
    """Un motivo di una battuta: ritmo più intervalli sulla scala. La frase è A · A' · A · risposta."""

    def __init__(self, genre: Genre, key: str, rng: random.Random):
        self.genre, self.key, self.rng = genre, key, rng
        first = rng.choice(genre.melody)
        second = rng.choice([r for r in genre.melody if r != first] or [first])
        self.question, self.answer = _rhythm(first), _rhythm(second)
        steps = (-2, -1, -1, 1, 1, 2, 2, 0, 3, -3)
        self.contour = [rng.choice(steps) for _ in range(16)]
        self.other = [rng.choice(steps) for _ in range(16)]
        self.start = rng.choice((0, 1, 2))

    def section(self, chords: list[ChordEvent], first_bar: int, bars: int, lift: int, final: bool) -> list[Hit]:
        low, high = self.genre.melody_range
        out: list[Hit] = []
        anchor = (low + high) // 2 - 2 + lift
        shift, spread = self.genre.timing.get("melody", (4.0, 4.0))
        for bar in range(bars):
            phrase = bar % 4
            rhythm = self.answer if phrase == 3 else self.question
            contour = self.contour
            if phrase == 1:
                contour = self.contour[:max(1, len(rhythm) - 2)] + self.other
            elif phrase == 3:
                contour = self.other
            closing = final and bar == bars - 1
            if closing:
                rhythm = [(0, 16)]
            position = None
            for n, (step, length) in enumerate(rhythm):
                beat = (first_bar + bar) * 4 + step / 4
                i = _chord_at(chords, beat)
                chord = chords[i].chord
                fine = allowed(self.key, chord)
                pool = [p for p in range(low - 5, high + 6) if p % 12 in fine]
                tones = [p for p in pool if p % 12 in chord.pcs]
                if position is None:
                    home = min(tones, key=lambda p: (abs(p - anchor), p))
                    home = tones[min(len(tones) - 1, tones.index(home) + self.start % 2)]
                    position = home
                else:
                    index = min(range(len(pool)), key=lambda k: (abs(pool[k] - position), k))
                    move = contour[n % len(contour)]
                    if not low <= pool[max(0, min(len(pool) - 1, index + move))] <= high:
                        move = -move
                    position = pool[max(0, min(len(pool) - 1, index + move))]
                pitch = position
                last = n == len(rhythm) - 1
                if step % 4 == 0 or (last and phrase == 3) or closing:  # sui battere e in chiusura, note dell'accordo
                    goals = [p for p in tones if p % 12 in (chord.root, chord.third)] if (closing or (last and phrase == 3)) else tones
                    pitch = min(goals or tones, key=lambda p: (abs(p - position), p))
                if phrase == 3 and last and (bar // 4) % 2 == 1 and not closing:  # alla ripresa il finale sale
                    higher = [p for p in tones if pitch < p <= high + 5]
                    pitch = higher[0] if higher else pitch
                # un semitono sopra una nota dell'accordo va bene di passaggio, non tenuto
                if length >= 2 and pitch % 12 not in chord.pcs and (pitch - 1) % 12 in chord.pcs:
                    pitch = min(tones, key=lambda p: (abs(p - pitch), p))
                dur = length / 4 if not (last and phrase == 3) else max(length / 4, 1.0)
                dur = min(dur, (first_bar + bar + 1) * 4 - beat)
                vel = 0.78 + (0.08 if step % 4 == 0 else -0.05) + self.rng.gauss(0, 0.04)
                out.append(Hit(beat, max(0.2, dur - 0.05), pitch, round(min(1.0, max(0.3, vel)), 3),
                               ms=shift + max(-2.0, min(2.0, self.rng.gauss(0, 1))) * spread))
        return out


class Arpeggio:
    def __init__(self, genre: Genre, rng: random.Random):
        self.step = 0.25 if genre.arp == "16" else 0.5
        self.order = rng.choice(("su", "giu", "sugiu", "salti"))

    def section(self, chords: list[ChordEvent], shapes: list[list[int]], first_bar: int, bars: int,
                velocity: float = 0.62) -> list[Hit]:
        start, end = first_bar * 4.0, (first_bar + bars) * 4.0
        out: list[Hit] = []
        for i, e in enumerate(chords):
            if not start <= e.beat < end:
                continue
            notes = sorted(shapes[i]) + [p + 12 for p in sorted(shapes[i])[:2]]
            cycle = {"su": notes, "giu": notes[::-1], "sugiu": notes + notes[-2:0:-1],
                     "salti": [p for pair in zip(notes, notes[2:] + notes[:2]) for p in pair]}[self.order]
            for k in range(int(round(e.beats / self.step))):
                beat = e.beat + k * self.step
                out.append(Hit(beat, self.step * 0.8, cycle[k % len(cycle)], velocity + (0.14 if k % 4 == 0 else 0.0)))
        return out
