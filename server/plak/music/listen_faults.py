"""Difetti: clipping, scatti (clic), buchi di silenzio, componente continua."""
from __future__ import annotations

import numpy as np

from plak.core.models import SAMPLE_RATE

FULL = 0.999
QUIET = 10 ** (-60 / 20)


def clipping(audio: np.ndarray) -> tuple[int, float]:
    """(campioni in tratti di almeno 3 fermi a fondo scala, secondo del primo)."""
    count, first = 0, len(audio)
    for c in range(2):
        hit = np.abs(audio[:, c]) >= FULL
        if not hit.any():
            continue
        flat = hit[2:] & hit[1:-1] & hit[:-2]
        if flat.any():
            covered = np.zeros(len(hit), bool)
            at = np.flatnonzero(flat)
            for shift in range(3):
                covered[at + shift] = True
            count += int(covered.sum())
            first = min(first, int(at[0]))
    return count, (first / SAMPLE_RATE if count else 0.0)


def clicks(audio: np.ndarray, jump: float = 0.08, around: int = 2400) -> list[float]:
    """Scatti isolati: un salto netto (derivata seconda) che nei 50 ms prima e dopo non ha nulla di paragonabile.

    Il confronto è col massimo dei dintorni, non con la media: così i fronti di un'onda quadra o a dente
    di sega, che si ripetono, e gli attacchi rumorosi della batteria non contano.
    """
    found: list[int] = []
    for c in range(2):
        d2 = np.abs(np.diff(audio[:, c], 2))
        last = -around
        for i in np.flatnonzero(d2 > jump):
            if i - last < 96:       # stesso scatto
                continue
            last = int(i)
            peak = float(d2[i:i + 6].max())
            before = d2[max(0, i - around):max(0, i - 8)]
            after = d2[i + 10:i + around]
            near = max(float(before.max()) if len(before) else 0.0, float(after.max()) if len(after) else 0.0)
            if peak > 4 * near:
                found.append(int(i) + 2)
    out: list[float] = []
    for i in sorted(found):
        if not out or i / SAMPLE_RATE - out[-1] > 0.005:
            out.append(i / SAMPLE_RATE)
    return out


def silences(audio: np.ndarray, at_least: float = 2.0) -> list[tuple[float, float]]:
    """Buchi (sotto -60 dBFS) in mezzo al brano; quelli in testa e in coda non contano."""
    block = SAMPLE_RATE // 100
    n = len(audio) // block
    if not n:
        return []
    quiet = np.abs(audio[:n * block]).reshape(n, block * 2).max(axis=1) < QUIET
    loud = np.flatnonzero(~quiet)
    if not len(loud):
        return []
    gaps = np.flatnonzero(np.diff(loud) > at_least * 100)
    return [((loud[i] + 1) / 100, loud[i + 1] / 100) for i in gaps]


def dc_offset(audio: np.ndarray) -> float:
    """La componente continua più grande tra i due canali (ampiezza, con segno)."""
    if not len(audio):
        return 0.0
    mean = audio.mean(axis=0, dtype=np.float64)
    return float(mean[np.argmax(np.abs(mean))])
