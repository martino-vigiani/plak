"""Ambienti: la chiesa (risposta all'impulso di York Minster) e una stanza da concerto sintetica. Convoluzione a blocchi."""
from __future__ import annotations

import functools

import numpy as np
import scipy.fft as sf
import soxr
from scipy.signal import butter, sosfilt

from plak.core.paths import instruments_dir

from .nucleo import FILI, SR


def _chiesa_sintetica() -> np.ndarray:
    """Riserva quando la risposta vera non è installata: rumore decorrelato con tempo di riverbero diverso per banda."""
    r = np.random.default_rng(1234)
    n = int(7 * SR)
    t = np.arange(n) / SR
    out = np.zeros((n, 2))
    for banda, rt, liv in (((60, 250), 5.4, 1.0), ((250, 1000), 5.0, 1.0), ((1000, 3000), 3.8, .8), ((3000, 7000), 2.3, .5), ((7000, 15000), 1.2, .25)):
        x = sosfilt(butter(2, banda, "band", fs=SR, output="sos"), r.standard_normal((n, 2)), axis=0)
        out += liv * x * (np.minimum(1, t / .035) * 10 ** (-3 * t / rt))[:, None]
    return out


def prepara_chiesa(sorgente) -> np.ndarray:
    """Dalla registrazione alla risposta pronta: via il suono diretto (c'è già nello strumento), predelay, coda che muore pulita."""
    import soundfile
    x, sr = soundfile.read(sorgente, dtype="float32", always_2d=True)
    if sr != SR:
        x = soxr.resample(x, sr, SR, "VHQ")
    diretto = int(np.abs(x).max(1).argmax())
    x = x[diretto + int(.004 * SR):]
    n = int(.006 * SR)
    x[:n] *= (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, n)))[:, None]
    # la coda finisce dove l'inviluppo tocca il rumore di fondo della misura
    blocco = SR // 20
    e = 10 * np.log10(np.add.reduceat((x ** 2).sum(1), np.arange(0, len(x), blocco)) + 1e-20)
    fondo = np.median(e[-10:])
    fine = min(len(x), int((np.argmax(e < fondo + 6) or len(e)) * blocco))
    x = x[:fine]
    k = int(.35 * len(x))
    x[-k:] *= (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, k)))[:, None]
    # sotto i 55 Hz la coda impasta i pedali
    x = sosfilt(butter(2, 55, "high", fs=SR, output="sos"), x, axis=0)
    return np.concatenate([np.zeros((int(.018 * SR), 2)), x]).astype(np.float32)


@functools.lru_cache(1)
def risposta_chiesa() -> np.ndarray:
    p = instruments_dir() / "riverberi" / "chiesa.npy"
    x = np.load(p) if p.exists() else _chiesa_sintetica()
    return _normale(x)


@functools.lru_cache(8)
def risposta_sala(quanto: int) -> np.ndarray:
    """Sala di legno: prime riflessioni sparse e coda liscia. `quanto` 0..10 allunga il tempo da 0,8 a 2,6 s."""
    rt = .8 + .18 * quanto
    r = np.random.default_rng(77)
    n = int((rt * 1.15 + .1) * SR)
    t = np.arange(n) / SR
    out = np.zeros((n, 2))
    for banda, k, liv in (((90, 400), 1.12, .9), ((400, 1600), 1.0, 1.0), ((1600, 5000), .8, .75), ((5000, 12000), .48, .42)):
        x = sosfilt(butter(2, banda, "band", fs=SR, output="sos"), r.standard_normal((n, 2)), axis=0)
        out += liv * x * (np.minimum(1, t / .03) * 10 ** (-3 * t / (rt * k)))[:, None]
    out *= .55 / np.sqrt((out ** 2).sum(0))
    for c in (0, 1):
        for d in np.sort(r.uniform(.007, .055, 14)):
            i = int(d * SR)
            out[i, c] += r.choice((-1, 1)) * .3 * np.exp(-d / .03)
    out[: int(.004 * SR)] = 0
    return _normale(out.astype(np.float32))


def _normale(x: np.ndarray) -> np.ndarray:
    """Energia 1 su uno spettro da musica (rosa, 100 Hz-6 kHz): la coda pesa quanto il suono, a guadagno 1."""
    n = sf.next_fast_len(len(x))
    m = np.abs(sf.rfft(x, n, axis=0)) ** 2
    f = np.fft.rfftfreq(n, 1 / SR)
    w = np.where((f > 100) & (f < 6000), 1 / np.maximum(f, 1), 0)
    return (x / np.sqrt((m.mean(1) * w).sum() / w.sum())).astype(np.float32)


@functools.lru_cache(6)
def _spettro(quale: str, quanto: int, nfft: int) -> np.ndarray:
    return sf.rfft(risposta_chiesa() if quale == "chiesa" else risposta_sala(quanto), nfft, axis=0)


def convolvi(x: np.ndarray, quale: str, quanto: int = 0, lunghezza: int | None = None) -> np.ndarray:
    """Overlap-add con blocchi larghi. Un po' di ogni canale passa nell'altro, come in una stanza vera."""
    m = len(risposta_chiesa() if quale == "chiesa" else risposta_sala(quanto))
    n = min(lunghezza or len(x) + m, len(x) + m)
    nfft = 1 << 20
    while nfft > 2 * (len(x) + m) and nfft > 4 * m:
        nfft >>= 1
    while nfft < 2 * m:
        nfft <<= 1
    passo = nfft - m
    H = _spettro(quale, quanto, nfft)
    out = np.zeros((n + nfft, 2), np.float32)
    for i in range(0, len(x), passo):
        b = x[i: i + passo]
        X = sf.rfft(b, nfft, axis=0, workers=min(2, FILI))
        X = X * .8 + X[:, ::-1] * .2
        out[i: i + nfft] += sf.irfft(X * H, nfft, axis=0, workers=min(2, FILI))[: len(out) - i]
    return out[:n]


def ambiente(x: np.ndarray, quale: str, quanto: float) -> np.ndarray:
    """Mescola suono e ambiente a volume costante: `quanto` cambia la distanza, non il livello."""
    if quanto <= 0.001 or not len(x):
        return x
    bagnato = 1.5 * quanto ** 1.4
    asciutto = 1 - .45 * quanto ** 2
    y = convolvi(x, quale, round(quanto * 10))
    y *= bagnato
    y[: len(x)] += x * asciutto
    y /= np.sqrt(asciutto ** 2 + bagnato ** 2)
    return y
