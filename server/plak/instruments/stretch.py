"""Cambio di tonalità e di durata con Rubber Band 4 (motore R3). Durata esatta al campione, canali elaborati insieme.

Il materiale percussivo rallentato o accelerato ha un percorso a parte: il corpo lo fa R3, ma ogni attacco è quello originale,
rimesso al suo posto nel tempo nuovo e allineato in fase. Così i colpi restano netti.
"""
from __future__ import annotations

import ctypes as C
import functools
import math
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from plak.core.lang import t
import scipy.fft as sf
from scipy.ndimage import maximum_filter1d, median_filter

SR = 48_000
FINE, CORTO, FORMANTI, PRECISO, INSIEME, SENZA_THREAD = 0x20000000, 0x00100000, 0x01000000, 0x02000000, 0x10000000, 0x00010000
RATIO_MIN, RATIO_MAX = 0.125, 8.0


@functools.lru_cache(1)
def _lib():
    nome = next((p for p in ("/opt/homebrew/lib/librubberband.3.dylib", "/opt/homebrew/lib/librubberband.dylib", "/usr/local/lib/librubberband.dylib") if Path(p).exists()), None)
    if nome is None:
        return None
    L = C.CDLL(nome)
    P, U, I, D = C.c_void_p, C.c_uint, C.c_int, C.c_double
    for f, arg, res in [("new", [U, U, I, D, D], P), ("delete", [P], None), ("set_expected_input_duration", [P, U], None), ("set_max_process_size", [P, U], None),
                        ("study", [P, P, U, I], None), ("process", [P, P, U, I], None), ("available", [P], I), ("retrieve", [P, P, U], U), ("set_key_frame_map", [P, U, C.POINTER(U), C.POINTER(U)], None)]:
        g = getattr(L, "rubberband_" + f)
        g.argtypes, g.restype = arg, res
    return L


def _r3(x: np.ndarray, ratio: float, scala: float, opzioni: int, mappa: list[tuple[int, int]] | None = None) -> np.ndarray:
    L = _lib()
    if L is None:
        if mappa:
            raise RuntimeError(t("Fixing the tempo needs Rubber Band (brew install rubberband)"))
        return _binario(x, ratio, scala, opzioni)
    n, canali = x.shape
    piano = np.ascontiguousarray(x.T, dtype=np.float32)
    atteso = int(round(n * ratio))
    fuori = np.zeros((canali, atteso + SR), np.float32)
    s = L.rubberband_new(SR, canali, FINE | INSIEME | PRECISO | SENZA_THREAD | opzioni, ratio, scala)
    if not s:
        raise RuntimeError(t("Rubber Band didn’t start"))
    punt = C.c_void_p * canali

    def fetta(a: np.ndarray, da: int):
        return punt(*(a[c].ctypes.data + da * 4 for c in range(canali)))
    try:
        blocco = 1 << 14
        L.rubberband_set_expected_input_duration(s, n)
        L.rubberband_set_max_process_size(s, blocco)
        for i in range(0, n, blocco):
            L.rubberband_study(s, fetta(piano, i), min(blocco, n - i), int(i + blocco >= n))
        if mappa:
            interi = C.c_uint * len(mappa)
            L.rubberband_set_key_frame_map(s, len(mappa), interi(*(a for a, _ in mappa)), interi(*(b for _, b in mappa)))
        pos = 0

        def raccogli() -> int:
            nonlocal pos
            while (k := L.rubberband_available(s)) > 0:
                k = min(k, fuori.shape[1] - pos)
                if k <= 0:
                    return -1
                pos += L.rubberband_retrieve(s, fetta(fuori, pos), k)
            return k
        for i in range(0, n, blocco):
            L.rubberband_process(s, fetta(piano, i), min(blocco, n - i), int(i + blocco >= n))
            raccogli()
        for _ in range(10000):
            if raccogli() < 0:
                break
    finally:
        L.rubberband_delete(s)
    return _esatta(fuori[:, :pos].T, atteso)


def _binario(x: np.ndarray, ratio: float, scala: float, opzioni: int) -> np.ndarray:
    exe = next((p for p in ("/opt/homebrew/bin/rubberband", "/usr/local/bin/rubberband") if Path(p).exists()), None)
    if exe is None:
        raise RuntimeError(t("Rubber Band isn’t installed (brew install rubberband)"))
    import soundfile
    with tempfile.TemporaryDirectory() as d:
        a, b = f"{d}/a.wav", f"{d}/b.wav"
        soundfile.write(a, x, SR, "FLOAT")
        subprocess.run([exe, "-3", "-q", "-t", repr(ratio), "-f", repr(scala), *(["-F"] if opzioni & FORMANTI else []), a, b], check=True, capture_output=True)
        y = soundfile.read(b, dtype="float32", always_2d=True)[0]
    return _esatta(y, int(round(len(x) * ratio)))


def _esatta(y: np.ndarray, n: int) -> np.ndarray:
    y = np.ascontiguousarray(y[:n], dtype=np.float32)
    return y if len(y) == n else np.concatenate([y, np.zeros((n - len(y), y.shape[1]), np.float32)])


def _spettri(m: np.ndarray, n: int, passo: int) -> np.ndarray:
    f = np.lib.stride_tricks.sliding_window_view(np.concatenate([np.zeros(n // 2, np.float32), m, np.zeros(n // 2, np.float32)]), n)[::passo]
    w = np.hanning(n).astype(np.float32)
    return np.concatenate([np.abs(sf.rfft(f[i: i + 4096] * w, axis=1)) for i in range(0, len(f), 4096)])


def attacchi(x: np.ndarray, passo: int = 128) -> np.ndarray:
    """Indici dei colpi: crescita dello spettro in scala logaritmica, con soglia che segue la musica."""
    m = x.mean(1)
    if len(m) < 4096:
        return np.zeros(0, int)
    S = _spettri(m, 512, passo)
    L = np.log1p(200 * S / (S.max() + 1e-9))
    flusso = np.maximum(L[3:] - L[:-3], 0).mean(1)
    flusso = np.concatenate([flusso[:1] * 0, flusso[:1] * 0, flusso, flusso[:1] * 0])
    base = median_filter(flusso, 61)
    soglia = np.maximum(base * 2.2, .22 * np.percentile(flusso, 99.5))
    cima = maximum_filter1d(flusso, 13)
    fini = []
    for i in np.flatnonzero((flusso == cima) & (flusso > soglia)):
        # dal passo di 2,7 ms al campione in cui il colpo comincia davvero
        a, b = max(0, (i - 4) * passo), min(len(x), (i + 4) * passo)
        z = np.abs(np.diff(x[a:b], axis=0, prepend=x[a:a + 1])).max(1)
        prima = float(z[: 2 * passo].max()) if a else 0.0
        su = np.flatnonzero(z > max(.15 * z.max(), 1.3 * min(prima, .6 * z.max())))
        c = a + max(0, int(su[0]) - 16)
        if not fini or c - fini[-1] > .03 * SR:
            fini.append(c)
    return np.array(fini, int)


def percussivo(x: np.ndarray) -> bool:
    """Vero per batterie e percussioni: nello spettro le righe verticali (colpi) pesano più di quelle orizzontali (note)."""
    m = x[: 25 * SR].mean(1)
    if len(m) < SR // 2 or np.abs(m).max() < 1e-4:
        return False
    S = _spettri(m, 2048, 1024)[:, 4:700]
    note = median_filter(S, (15, 1))
    colpi = median_filter(S, (1, 25))
    P = (S ** 2 * (colpi > note)).sum()
    return bool(P > .34 * (S ** 2).sum() and len(attacchi(x[: 25 * SR])) > 1.2 * len(m) / SR)


def _riattacca(x: np.ndarray, y: np.ndarray, ratio: float) -> np.ndarray:
    """Rimette sugli attacchi stirati quelli originali, cercando prima e dopo il punto in cui le forme d'onda combaciano."""
    colpi = attacchi(x)
    out = y.copy()
    entra, ampio = 96, int(.030 * SR)
    for j, a in enumerate(colpi):
        dopo = colpi[j + 1] if j + 1 < len(colpi) else len(x)
        b = int(round(a * ratio))
        tieni = min(ampio, int((dopo - a) * min(1.0, ratio)) - entra, len(x) - a, len(y) - b)
        if tieni < 480 or b < entra:
            continue
        esci = min(tieni // 2, 480)
        # il corpo stirato può essere fuori fase: si sceglie dove uscire guardando la correlazione
        k0 = tieni - esci
        migliore, scelto = -2.0, 0
        for d in range(0, min(384, len(y) - b - tieni, len(x) - a - tieni, max(1, int((dopo - a) * min(1.0, ratio)) - tieni)), 8):
            q = x[a + k0 + d: a + tieni + d].mean(1)
            z = y[b + k0 + d: b + tieni + d].mean(1)
            c = float(q @ z / (np.sqrt((q @ q) * (z @ z)) + 1e-9))
            if c > migliore:
                migliore, scelto = c, d
        tieni += scelto
        w = np.ones(tieni, np.float32)
        w[-esci:] = 0.5 + 0.5 * np.cos(np.linspace(0, np.pi, esci))
        in0 = max(0, a - entra)
        salita = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, a - in0))).astype(np.float32)
        seg = np.concatenate([x[in0:a], x[a: a + tieni]])
        w = np.concatenate([salita, w])[:, None]
        p = b - (a - in0)
        out[p: p + len(seg)] = out[p: p + len(seg)] * (1 - w) + seg * w
        # il colpo spalmato in anticipo da R3 non deve sentirsi prima di quello vero
        pre = min(int(.012 * SR), p)
        if pre > 64:
            livello = float(np.sqrt((x[max(0, in0 - pre):in0] ** 2).mean()) + 1e-6) if in0 > 64 else 1e-6
            ora = float(np.sqrt((out[p - pre: p] ** 2).mean()) + 1e-6)
            if ora > 1.4 * livello:
                g = np.linspace(1, max(.05, livello / ora), pre, dtype=np.float32)[:, None]
                out[p - pre: p] *= g
    return out


def process(audio: np.ndarray, semitones: float = 0.0, ratio: float = 1.0, preserve_formants: bool = False) -> np.ndarray:
    """`ratio` è durata nuova / durata vecchia: 2 raddoppia. Uscita stereo float32 lunga esattamente round(len × ratio)."""
    x = np.asarray(audio, np.float32)
    if x.ndim == 1:
        x = np.stack([x, x], 1)
    if x.ndim != 2 or x.shape[1] != 2:
        raise ValueError(t("Audio must be (frames, 2)"))
    if not (math.isfinite(ratio) and RATIO_MIN <= ratio <= RATIO_MAX):
        raise ValueError(t("“ratio” must be between {low} and {high}", low=RATIO_MIN, high=RATIO_MAX))
    if not (math.isfinite(semitones) and abs(semitones) <= 48):
        raise ValueError(t("“semitones” must be between -48 and 48"))
    n = int(round(len(x) * ratio))
    if n == 0 or not np.isfinite(x).all():
        if n:
            raise ValueError(t("The audio has invalid values"))
        return np.zeros((0, 2), np.float32)
    if abs(semitones) < 1e-6 and abs(ratio - 1) < 1e-9:
        return x.copy()
    if not x.any():
        return np.zeros((n, 2), np.float32)
    if len(x) < 4096:  # R3 ha bisogno di un po' di contesto
        y = _r3(np.concatenate([x, np.zeros((4096, 2), np.float32)]), ratio, 2 ** (semitones / 12), FORMANTI * preserve_formants)
        return _esatta(y, n)
    y = _r3(x, ratio, 2 ** (semitones / 12), FORMANTI * preserve_formants)
    if abs(semitones) < 1e-6 and percussivo(x):
        y = _riattacca(x, y, ratio)
    return y


def warp(audio: np.ndarray, marks: list[tuple[float, float]], length: float) -> np.ndarray:
    """Porta ogni punto `marks` = (secondi di partenza, secondi di arrivo) al suo posto; in mezzo stira in modo continuo.

    Serve ai brani suonati a mano, che rallentano e accelerano: `length` è la durata nuova in secondi."""
    x = np.asarray(audio, np.float32)
    n, fine = len(x), int(round(length * SR))
    if n < 4096 or fine < 1 or not x.any():
        return np.zeros((max(fine, 0), 2), np.float32)
    mappa: list[tuple[int, int]] = []
    for a, b in marks:
        p, q = int(round(a * SR)), int(round(b * SR))
        if 0 < p < n and 0 < q < fine and (not mappa or (p > mappa[-1][0] and q > mappa[-1][1])):
            mappa.append((p, q))
    return _esatta(_r3(x, fine / n, 1.0, 0, mappa), fine)
