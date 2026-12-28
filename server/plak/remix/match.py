"""Che tonalità e che punto d'incontro scegliere fra due brani."""
from __future__ import annotations

from typing import Any

import numpy as np

from plak.music.theory import loose_chord, parse_key, scale_pcs

SLOTS = 2           # mezze battute


def fifths(a: str, b: str, shift: int = 0) -> int | None:
    """Distanza fra due tonalità sul giro delle quinte (0 = stesse note, 1 = una nota diversa), con `b` spostata."""
    if not parse_key(a) or not parse_key(b):
        return None
    one, two = set(scale_pcs(a)), {(pc + shift) % 12 for pc in scale_pcs(b)}
    return 7 - len(one & two)


def shifts(a: str, b: str, reach: int = 6) -> list[tuple[int, int]]:
    """(semitoni, distanza) sensati per portare `b` vicino ad `a`."""
    if fifths(a, b) is None:
        return [(0, 0)]
    found = [(s, fifths(a, b, s) or 0) for s in range(-reach, reach + 1)]
    return [f for f in found if f[1] <= 1]


def mild(a: str, b: str) -> int:
    """Per passare da un brano all'altro basta che stiano vicini: si sposta il meno possibile."""
    near = shifts(a, b)
    return min(near, key=lambda f: (abs(f[0]), f[1]))[0]


def grid(chords: list[dict[str, Any]], bar: float, first: int, last: int) -> np.ndarray:
    """Note di ogni accordo per mezza battuta: (mezze battute, 12)."""
    out = np.zeros(((last - first) * SLOTS, 12), np.float32)
    for i in range(len(out)):
        t = (first + (i + 0.5) / SLOTS) * bar
        chord = next((c for c in chords if c["start"] <= t < c["end"]), None)
        harmony = loose_chord(chord["name"]) if chord and chord["name"] != "N" else None
        for pc in harmony.pcs if harmony else ():
            out[i, pc % 12] = 1
    return out


def fit(base: np.ndarray, guest: np.ndarray, sung: np.ndarray, shift: int, move: int) -> tuple[float, float]:
    """(accordo medio, quota di voce che ci sta) con `guest` spostata di `move` mezze battute e `shift` semitoni."""
    n = len(guest)
    a, b = max(0, move), min(len(base), move + n)
    total = float(sung.sum()) or 1.0
    if b - a < SLOTS:
        return 0.0, 0.0
    x, y, w = base[a:b], np.roll(guest, shift, axis=1)[a - move:b - move], sung[a - move:b - move]
    size = np.minimum(x.sum(1), y.sum(1))
    known = size > 0
    same = np.where(known, (x * y).sum(1) / np.maximum(size, 1), 0.5)
    inside = float(w.sum())
    return (float((same * w).sum() / inside) if inside else 0.0), inside / total
