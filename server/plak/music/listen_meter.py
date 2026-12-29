"""Misure di livello, dinamica e stereo. Audio float32 (frames, 2) a 48 kHz."""
from __future__ import annotations

from concurrent.futures import Executor
from dataclasses import dataclass

import numpy as np
import soxr
from scipy.signal import butter, firwin, resample_poly, sosfilt

from plak.core.models import SAMPLE_RATE

HOP = SAMPLE_RATE // 10  # 100 ms
# Filtro K di ITU-R BS.1770-4: i coefficienti a 48 kHz sono quelli scritti nella norma.
K_SOS = np.array([
    [1.53512485958697, -2.69169618940638, 1.19839281085285, 1.0, -1.69065929318241, 0.73248077421585],
    [1.0, -2.0, 1.0, 1.0, -1.99004745483398, 0.99007225036621],
])
# Interpolatore per il picco vero (4x): stesso taglio e finestra di ffmpeg. Filtri più ripidi (soxr HQ)
# sovraoscillano sui gradini e leggono mezzo dB in più.
_UP4 = firwin(129, 0.97 / 4, window=("kaiser", 9)).astype(np.float32)


def envelope(audio: np.ndarray) -> np.ndarray:
    """|campione| più grande tra i due canali (molto più svelto di `abs().max(axis=1)`)."""
    return np.maximum(np.abs(audio[:, 0]), np.abs(audio[:, 1]))


def mono(audio: np.ndarray) -> np.ndarray:
    return (audio[:, 0] + audio[:, 1]) * np.float32(0.5)


def db(x: float, floor: float = -120.0) -> float:
    return max(floor, 10 * float(np.log10(x))) if x > 0 else floor


@dataclass
class Loudness:
    integrated: float | None      # LUFS
    short_term: np.ndarray        # LUFS su 3 s, un valore ogni 100 ms (il k-esimo parte a k*0,1 s)
    short_max: float | None
    momentary_max: float | None
    lra: float | None             # EBU Tech 3342
    steps: np.ndarray             # K-weighted energy of both channels, one value every 100 ms


def _power(channel: np.ndarray) -> np.ndarray:
    """Energia per passi da 100 ms dopo il filtro K, a blocchi per tenere bassa la memoria."""
    zi = np.zeros((len(K_SOS), 2))
    out = []
    for at in range(0, len(channel), HOP * 100):
        y, zi = sosfilt(K_SOS, channel[at:at + HOP * 100].astype(np.float64), zi=zi)
        whole = len(y) // HOP
        if whole:
            y = y[:whole * HOP].reshape(whole, HOP)
            out.append(np.einsum("ij,ij->i", y, y))
    return np.concatenate(out) if out else np.zeros(0)


def _lufs(power: np.ndarray) -> np.ndarray:
    return -0.691 + 10 * np.log10(np.maximum(power, 1e-20))


def _window(steps: np.ndarray, size: int) -> np.ndarray:
    if len(steps) < size:
        return np.zeros(0)
    total = np.concatenate([[0.0], np.cumsum(steps)])
    return np.maximum(total[size:] - total[:-size], 0) / (size * HOP)


def loudness(audio: np.ndarray, pool: Executor | None = None) -> Loudness:
    run = pool.map if pool else map
    return from_steps(sum(run(lambda c: _power(audio[:, c]), (0, 1))))


def from_steps(steps: np.ndarray) -> Loudness:
    blocks, long = _window(steps, 4), _window(steps, 30)
    integrated = momentary = lra = short_max = None
    gated = blocks[_lufs(blocks) > -70]
    if len(gated):
        momentary = float(_lufs(blocks).max())
        gated = gated[gated > gated.mean() * 0.1]     # cancello relativo a -10 LU
        integrated = float(_lufs(gated.mean()))
    short = _lufs(long) if len(long) else np.zeros(0)
    wide = long[short > -70]
    if len(wide):
        short_max = float(short.max())
        wide = wide[wide > wide.mean() * 0.01]        # cancello relativo a -20 LU
        low, high = np.percentile(_lufs(wide), (10, 95))
        lra = float(high - low)
    return Loudness(integrated, short, short_max, momentary, lra, steps)


def true_peak(audio: np.ndarray) -> tuple[float | None, float]:
    """(dBTP, secondo in cui cade). Sovracampiona 4 volte solo i tratti che possono contenere il massimo."""
    if not len(audio):
        return None, 0.0
    size, pad = 2048, 64
    env = envelope(audio)
    peaks = np.maximum.reduceat(env, np.arange(0, len(env), size))
    when = int(np.argmax(env))
    best = float(env[when])
    if best <= 1e-9:
        return None, 0.0
    # Solo i pezzi entro 3 dB dal massimo (tra un campione e l'altro non si sale di più), uniti se vicini.
    near = np.flatnonzero(peaks >= best * 0.7)
    runs = np.split(near, np.flatnonzero((np.diff(near) > 1) | (near[1:] % 64 == 0)) + 1)
    for run in runs:
        a, b = int(run[0]) * size, min(int(run[-1] + 1) * size, len(audio))
        first = max(0, a - pad)
        part = resample_poly(audio[first:b + pad], 4, 1, axis=0, window=_UP4)
        # Solo l'interno: ai bordi del pezzo il filtro inventa picchi, e anche l'inizio e la fine della
        # zona ascoltata sono tagli nostri, non qualcosa che si sente.
        skip = max(a, pad) - first
        part = envelope(part[skip * 4:(min(b, len(audio) - pad) - first) * 4])
        if not len(part):
            continue
        at = int(np.argmax(part))
        value = float(part[at])
        if value > best:
            best, when = value, first + skip + at // 4
    return 20 * float(np.log10(best)), when / SAMPLE_RATE


@dataclass
class Stereo:
    correlation: float | None     # -1..1 su tutto il brano
    mono_loss_db: float           # quanto cala sommando L+R (0 = niente)
    bass_mono_loss_db: float      # lo stesso sotto i 150 Hz
    bass_share_db: float          # peso dei bassi rispetto a tutto
    bass_worst: float             # secondo del punto peggiore dei bassi


def _mono_loss(left: np.ndarray, right: np.ndarray) -> float:
    pair = float(np.dot(left, left) + np.dot(right, right)) / 2
    both = (left + right) / 2
    return db(float(np.dot(both, both)) / pair, -60) if pair > 1e-12 else 0.0


def energy(x: np.ndarray) -> float:
    """Somma dei quadrati, a blocchi e in doppia precisione senza copiare tutto."""
    return sum(float(np.dot(y, y)) for y in (x[at:at + (1 << 18)].astype(np.float64) for at in range(0, len(x), 1 << 18)))


def bass(audio: np.ndarray) -> tuple[float, float, float]:
    """(perdita in mono sotto i 150 Hz, peso dei bassi rispetto a tutto, secondo peggiore)."""
    low_rate = 2000
    small = soxr.resample(audio, SAMPLE_RATE, low_rate, "HQ")
    low = sosfilt(butter(4, 150, "lowpass", fs=low_rate, output="sos"), small, axis=0)
    step, worst, worst_value = low_rate * 2, 0.0, 0.0
    for at in range(0, len(low), step):
        part = low[at:at + step]
        e = float(np.sum(part ** 2))
        lost = e / 2 * (1 - 10 ** (_mono_loss(part[:, 0], part[:, 1]) / 10))  # energia persa davvero
        if lost > worst_value:
            worst, worst_value = at / low_rate, lost
    total = (energy(audio[:, 0]) + energy(audio[:, 1])) / 2 / max(1, len(audio))
    share = db(float(np.sum(low ** 2)) / 2 / max(1, len(low))) - db(total) if total > 1e-12 else -120.0
    return _mono_loss(low[:, 0], low[:, 1]), share, worst


def stereo(audio: np.ndarray) -> Stereo:
    ll, rr, lr, both = 0.0, 0.0, 0.0, 0.0
    for at in range(0, len(audio), 1 << 18):
        left, right = audio[at:at + (1 << 18), 0].astype(np.float64), audio[at:at + (1 << 18), 1].astype(np.float64)
        ll, rr, lr = ll + float(left @ left), rr + float(right @ right), lr + float(left @ right)
        half = (left + right) / 2
        both += float(half @ half)
    pair = (ll + rr) / 2
    corr = lr / np.sqrt(ll * rr) if ll > 1e-12 and rr > 1e-12 else None
    loss, share, worst = bass(audio)
    return Stereo(None if corr is None else float(corr), db(both / pair, -60) if pair > 1e-12 else 0.0, loss, share, worst)
