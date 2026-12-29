"""Attacchi e griglia: quanto suonano a tempo."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import uniform_filter1d

from . import onsets

RATE = onsets.RATE
_MS = RATE // 1000


def strengths(mono24: np.ndarray) -> np.ndarray:
    """How hard something attacks, every 10 ms; empty when nothing is heard."""
    return np.zeros(0, np.float32) if len(mono24) < RATE // 2 or np.abs(mono24).max() < 1e-4 else onsets.flux(mono24)


def hits(env: np.ndarray) -> np.ndarray:
    """(second, strength 0-1) of every attack, the soft ones of a flute or a bow too: precise to about 10 ms."""
    peaks = onsets.pick(env, 0.03, 0.08)
    peaks = peaks[(peaks > 0) & (peaks < len(env) - 1)]
    a, b, c = (env[peaks + k].astype(float) for k in (-1, 0, 1))
    return np.stack([(peaks + np.clip(0.5 * (a - c) / (a - 2 * b + c - 1e-9), -0.5, 0.5)) * 0.01, np.minimum(1, b / 0.1)], 1)


def attack_times(mono24: np.ndarray, env: np.ndarray | None = None) -> np.ndarray:
    """Secondi degli attacchi netti di un mono a 24 kHz, precisi a circa 2 ms. `env`: its `strengths`, if known."""
    env = strengths(mono24) if env is None else env
    peaks = onsets.pick(env, 0.06, 0.06)
    if not len(peaks):
        return np.zeros(0)
    # il flusso spettrale è grossolano (finestra di 43 ms): l'istante vero è dove l'energia s'impenna
    n = len(mono24) // _MS
    energy = np.diff(mono24, prepend=0.0)[:n * _MS].reshape(n, _MS)
    energy = np.sqrt(np.maximum(uniform_filter1d(np.mean(energy.astype(np.float64) ** 2, axis=1), 4), 0))
    out = []
    for p in peaks:
        guess = int(p) * 10 + 10
        a, b = max(0, guess - 50), min(n, guess + 50)
        if b - a < 10:
            continue
        floor, top = float(energy[a:b].min()), float(energy[a:b].max())
        if top < 2.5 * floor + 1e-4:      # nessun colpo vero: niente da misurare
            continue
        # il passaggio in salita più vicino: una nota ancora accesa prima del colpo non inganna
        over = energy[a:b] > floor + 0.25 * (top - floor)
        rises = np.flatnonzero(over[1:] & ~over[:-1]) + 1
        if a == 0 and over[0]:
            rises = np.append(0, rises)
        if len(rises):
            out.append((a + int(rises[np.argmin(np.abs(a + rises - guess))])) / 1000)
    return np.unique(np.array(out))


@dataclass
class Timing:
    offset_ms: float      # mediana con segno: positiva = in ritardo
    spread_ms: float      # quanto si sparpagliano attorno alla mediana (scarto assoluto mediano)
    consistent: float     # quota di attacchi entro 15 ms dalla mediana
    on_grid: float        # quota entro 30 ms dalla griglia
    count: int
    step_ms: float        # passo della griglia (sedicesimi)


def grid(beats: list[float] | None, bpm: float | None, start: float | None, length: float) -> np.ndarray | None:
    """Sedicesimi sulla zona ascoltata. Senza beat serve sapere dove comincia la zona, sennò la fase è ignota."""
    if beats and len(beats) >= 4:
        marks = np.asarray(beats, float)
        step = float(np.median(np.diff(marks)))
        head = marks[0] - step * np.arange(int(np.ceil(marks[0] / step)) + 1, 0, -1)
        tail = marks[-1] + step * np.arange(1, int(np.ceil(max(0.0, length - marks[-1]) / step)) + 2)
        marks = np.concatenate([head, marks, tail])
    elif bpm and bpm > 0 and start is not None:
        step = 60.0 / bpm
        marks = np.arange(-1, int(length / step) + 3) * step - start % step
    else:
        return None
    return np.interp(np.arange((len(marks) - 1) * 4 + 1) / 4, np.arange(len(marks)), marks)


def measure(times: np.ndarray, lines: np.ndarray) -> Timing | None:
    times = times[(times >= lines[0]) & (times <= lines[-1])]
    if len(times) < 8:
        return None
    at = np.clip(np.searchsorted(lines, times), 1, len(lines) - 1)
    nearest = np.where(times - lines[at - 1] < lines[at] - times, lines[at - 1], lines[at])
    off = (times - nearest) * 1000
    median = float(np.median(off))
    return Timing(median, float(np.median(np.abs(off - median))), float(np.mean(np.abs(off - median) <= 15)),
                  float(np.mean(np.abs(off) <= 30)), len(times), float(np.median(np.diff(lines)) * 1000))
