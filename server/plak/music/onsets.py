"""Attacchi: SuperFlux (flusso spettrale con filtro di massimo, che ignora il vibrato). Solo numpy e scipy."""
from __future__ import annotations

from functools import lru_cache

import numpy as np
from scipy.fft import rfft
from scipy.ndimage import maximum_filter1d, uniform_filter1d
from scipy.signal import resample_poly

RATE = 24_000
HOP = 240  # 10 ms


@lru_cache(maxsize=8)
def _bands(size: int, rate: int, per_octave: int, low: float, high: float) -> tuple[np.ndarray, int]:
    n = int(np.ceil(np.log2(high / low) * per_octave)) + 2
    edges = np.unique(np.round(low * 2.0 ** (np.arange(n) / per_octave) * size / rate).astype(int))
    edges = edges[edges < size // 2]
    bank = np.zeros((len(edges) - 2, size // 2 + 1), np.float32)
    for i, (a, b, c) in enumerate(zip(edges, edges[1:], edges[2:])):
        bank[i, a:b] = np.linspace(0, 1, b - a, endpoint=False)
        bank[i, b:c] = np.linspace(1, 0, c - b, endpoint=False)
    return bank, len(edges) - 2


def mono(audio: np.ndarray) -> np.ndarray:
    x = np.asarray(audio, np.float32)
    x = x.mean(1) if x.ndim == 2 else x
    return resample_poly(x, 1, 2).astype(np.float32)


def flux(x: np.ndarray, low: float = 30.0, high: float = 11_000.0, size: int = 1024, hop: int = HOP) -> np.ndarray:
    """Forza d'attacco a 100 Hz del segnale mono a 24 kHz. Il valore k sta a k*10 ms."""
    count = len(x) // hop + 1
    padded = np.pad(x, (size // 2, size))
    window = np.hanning(size).astype(np.float32)
    bank, _ = _bands(size, RATE, 24 if size >= 2048 else 12, low, high)
    out = np.empty((count, len(bank)), np.float32)
    for a in range(0, count, 2048):
        idx = np.arange(a, min(a + 2048, count))[:, None] * hop + np.arange(size)[None]
        out[a:a + 2048] = np.abs(rfft(padded[idx] * window, axis=1)).astype(np.float32) @ bank.T
    level = np.log10(1 + 10 * out / (np.percentile(out.max(1), 95) + 1e-9) * 10)
    lag = 2
    before = maximum_filter1d(level, 3, axis=1)[:-lag]
    rise = np.zeros(count, np.float32)
    rise[lag:] = np.maximum(0, level[lag:] - before).mean(1)
    return rise


def pick(env: np.ndarray, delta: float = 0.04, gap: float = 0.04, step: float = 0.01) -> np.ndarray:
    """Indici dei picchi: massimi locali sopra la media vicina."""
    if len(env) < 3:
        return np.zeros(0, int)
    local = maximum_filter1d(env, 7)
    average = uniform_filter1d(env, 21)
    peaks = np.flatnonzero((env >= local) & (env > average + delta))
    out: list[int] = []
    for p in peaks:
        if not out or p - out[-1] >= gap / step:
            out.append(int(p))
        elif env[p] > env[out[-1]]:
            out[-1] = int(p)
    return np.array(out, int)


def detect(audio: np.ndarray, delta: float = 0.04, low: float = 30.0, high: float = 11_000.0) -> tuple[np.ndarray, np.ndarray]:
    """(tempi, forza) degli attacchi di un audio a 48 kHz."""
    env = flux(mono(audio), low, high)
    peaks = pick(env, delta)
    return peaks * 0.01, env[peaks]
