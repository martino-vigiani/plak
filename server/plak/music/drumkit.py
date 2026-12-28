"""Batteria: dal colpo riconosciuto al pezzo preciso e alla forza, guardando come suona e come si spegne."""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfilt

SR = 48_000
# banda in cui ogni pezzo si misura senza sentire troppo gli altri
BANDS = {36: (35, 110), 38: (180, 5000), 47: (70, 350), 42: (7000, 15000), 49: (3000, 12000)}
OPEN = 7.0  # dB persi in 80 ms: un charleston chiuso ne perde di più (misurato su MDB Drums)
SPAN = 26.0  # dB tra un colpo pieno e un colpo fantasma


class _Band:
    def __init__(self, x: np.ndarray, low: float, high: float):
        y = sosfilt(butter(4, (low, high), "bandpass", fs=SR, output="sos"), x)
        self.total = np.r_[0.0, np.cumsum(y.astype(np.float64) ** 2)]

    def level(self, start: float, end: float) -> float:
        a = int(np.clip(start * SR, 0, len(self.total) - 2))
        b = int(np.clip(end * SR, a + 1, len(self.total) - 1))
        return float(10 * np.log10((self.total[b] - self.total[a]) / (b - a) + 1e-12))


def refine(audio: np.ndarray, rows: np.ndarray) -> np.ndarray:
    """rows: (inizio, fine, altezza ADTOF, attivazione). Restituisce altezze GM e forza vera."""
    if not len(rows):
        return rows
    x = np.asarray(audio, np.float32)
    x = x.mean(1) if x.ndim == 2 else x
    out = rows.copy()
    for pitch in np.unique(rows[:, 2]).astype(int):
        band = _Band(x, *BANDS[pitch])
        mine = np.flatnonzero(rows[:, 2] == pitch)
        times = rows[mine, 0]
        gaps = np.diff(np.r_[times, times[-1] + 2.0])
        level = np.array([band.level(t - 0.005, t + 0.035) for t in times])
        top = np.percentile(level, 85)
        out[mine, 3] = np.clip(0.9 + 0.65 * (level - top) / SPAN, 0.2, 1.0)
        if pitch in (42, 49):
            peak = np.array([max(band.level(t + d, t + d + 0.012) for d in (-0.01, 0.0, 0.01, 0.02, 0.03)) for t in times])
            tail = np.array([band.level(t + 0.075, t + 0.115) for t in times])
            before = np.array([band.level(t - 0.05, t - 0.015) for t in times])
            fall = np.array([band.level(t, t + 0.03) for t in times]) - np.array([band.level(t + 0.06, t + 0.1) for t in times])
            known = gaps > 0.11  # colpi più fitti si coprono: non si vede come si spegne il primo
            if pitch == 42:
                # aperto: dopo 80 ms suona ancora forte, e non è la coda di quello che c'era prima
                opened = known & (peak - tail < OPEN) & (tail - before > 3.0)
                out[mine, 2] = np.where(opened, 46, 42)
                out[mine, 1] = np.where(opened, times + np.minimum(gaps, 0.45), times + 0.08)
            else:
                out[mine, 2] = _cymbals(times, fall, level)
                out[mine, 1] = times + np.where(out[mine, 2] == 49, 1.6, 0.5)
        elif pitch == 47:
            out[mine, 2] = _toms(x, times)
            out[mine, 1] = times + 0.25
    return _rolls(out)


def _cymbals(times: np.ndarray, fall: np.ndarray, level: np.ndarray) -> np.ndarray:
    """Il crash cresce e resta; il ride fa «ping», cala subito e si ripete a tempo."""
    if len(times) == 1:
        return np.array([49])
    near = np.array([np.sum(np.abs(times - t) < 2.0) - 1 for t in times])
    ride = (fall > 0.6) & (near >= 2)
    # un piatto che tiene il tempo è un ride anche se qualche colpo resta ambiguo
    steady = (near >= 4) & (level < np.percentile(level, 90) + 0.1) & (np.median(fall) > 0.6)
    return np.where(ride | steady, 51, 49)


def _toms(x: np.ndarray, times: np.ndarray) -> np.ndarray:
    size = 8192
    freqs = np.fft.rfftfreq(size, 1 / SR)
    zone = (freqs > 55) & (freqs < 330)
    out = []
    for t in times:
        a = int((t + 0.02) * SR)
        piece = x[a:a + size]
        piece = np.pad(piece, (0, size - len(piece))) * np.hanning(size)
        out.append(float(freqs[zone][np.abs(np.fft.rfft(piece))[zone].argmax()]))
    hz = np.array(out)
    return np.where(hz > 165, 50, np.where(hz > 125, 47, np.where(hz > 92, 45, 41)))


def _rolls(rows: np.ndarray) -> np.ndarray:
    """Un hi-hat nello stesso istante di un piatto che risuona è quasi sempre il piatto stesso."""
    crash = rows[np.isin(rows[:, 2], (49, 51))]
    keep = np.ones(len(rows), bool)
    for i, row in enumerate(rows):
        if row[2] == 46 and len(crash) and np.abs(crash[:, 0] - row[0]).min() < 0.03:
            keep[i] = False
    return rows[keep]
