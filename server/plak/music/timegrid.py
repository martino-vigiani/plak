"""Movimenti ↔ secondi, seguendo i beat analizzati quando ci sono (il tempo vero respira)."""
from __future__ import annotations

from typing import Any

import numpy as np


class Grid:
    def __init__(self, bpm: float = 120.0, beats: list[float] | None = None, downbeats: list[float] | None = None,
                 time_signature: tuple[int, int] = (4, 4)):
        self.bpm = float(bpm) if bpm and bpm > 0 else 120.0
        self.beats_per_bar = max(1, int(time_signature[0]))
        self.time_signature = tuple(time_signature)
        found = np.unique(np.asarray(beats if beats is not None else [], float))
        self.marks = found if len(found) >= 2 else np.array([0.0, 60.0 / self.bpm])
        self._head = float(np.median(np.diff(self.marks[:9])))
        self._tail = float(np.median(np.diff(self.marks[-9:])))
        n = self.beats_per_bar
        if downbeats is not None and len(downbeats) and len(found) >= 2:
            bars = sorted({int(round(self.beat(t))) for t in downbeats})
            first = bars[0] % n if bars[0] >= 0 else bars[0]
            # prima e dopo le battute analizzate la griglia continua regolare
            before = list(range(bars[0] - n, -n, -n))[::-1]
            self.bars = np.array(before + bars, int)
        else:
            self.bars = np.array([0], int)

    @classmethod
    def of(cls, project: Any) -> "Grid":
        return cls(project.bpm, project.beats, project.downbeats, project.time_signature)

    def time(self, beat: float) -> float:
        last = len(self.marks) - 1
        if beat <= 0:
            return float(self.marks[0] + beat * self._head)
        if beat >= last:
            return float(self.marks[-1] + (beat - last) * self._tail)
        i = int(beat)
        return float(self.marks[i] + (beat - i) * (self.marks[i + 1] - self.marks[i]))

    def beat(self, time: float) -> float:
        if time <= self.marks[0]:
            return float((time - self.marks[0]) / self._head)
        if time >= self.marks[-1]:
            return float(len(self.marks) - 1 + (time - self.marks[-1]) / self._tail)
        i = int(np.searchsorted(self.marks, time, "right")) - 1
        return float(i + (time - self.marks[i]) / (self.marks[i + 1] - self.marks[i]))

    def bar_beats(self, start_beat: float, end_beat: float) -> list[tuple[float, float]]:
        """Battute (inizio, fine in movimenti) che toccano l'intervallo."""
        n, marks = self.beats_per_bar, [int(b) for b in self.bars]
        while marks[0] > start_beat:
            marks.insert(0, marks[0] - n)
        while marks[-1] < end_beat:
            marks.append(marks[-1] + n)
        return [(float(a), float(b)) for a, b in zip(marks, marks[1:]) if b > start_beat + 1e-6 and a < end_beat - 1e-6]

    def in_bar(self, beat: float) -> float:
        """Beats from the downbeat before it."""
        i = int(np.searchsorted(self.bars, beat + 1e-6, "right")) - 1
        since = float(beat - self.bars[max(0, i)])
        return since if 0 <= i < len(self.bars) - 1 else since % self.beats_per_bar

    def bar_index(self, beat: float) -> int:
        """Numero di battuta da 0, come le conta la dashboard (la prima analizzata è la 0)."""
        i = int(np.searchsorted(self.bars, beat + 1e-6, "right")) - 1
        if i == len(self.bars) - 1:
            return i + int((beat + 1e-6 - self.bars[-1]) // self.beats_per_bar)
        return max(0, i)
