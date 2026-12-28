"""Attacchi, tempo e fase dell'audio generato, per rimetterlo sulla griglia del progetto."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import stft

RATE = 48_000
HOP = 240
FPS = RATE / HOP  # 200 punti al secondo: 5 ms
SHARP, CLEAR = 1.3, 2.0  # nitidezza del ritmo: misurabile, marcato


def onsets(audio: np.ndarray) -> np.ndarray:
    """Curva degli attacchi: aumento di energia logaritmica su bande larghe, una voce ogni 5 ms."""
    mono = audio.mean(axis=1) if audio.ndim == 2 else audio
    freqs, _, spec = stft(mono, RATE, nperseg=1024, noverlap=1024 - HOP, boundary="zeros", padded=True)
    power = np.abs(spec) ** 2
    edges = np.geomspace(40, 16_000, 25)
    bands = np.stack([power[(freqs >= lo) & (freqs < max(hi, lo + 47))].sum(axis=0)
                      for lo, hi in zip(edges[:-1], edges[1:])])
    floor = bands.max() * 1e-6 + 1e-12
    level = np.log(bands + floor)
    rise = np.maximum(level[:, 2:] - level[:, :-2], 0).mean(axis=0)
    env = np.concatenate([[0], rise, [0]]).astype(np.float32)
    env = env[: int(np.ceil(len(mono) / HOP)) + 1]
    return env - env.mean()


def fit(env: np.ndarray, bpm: float, tolerance: float = 0.03) -> tuple[float, float, float]:
    """Griglia di battiti che combacia meglio vicino a `bpm`: (bpm, primo battito in secondi, nitidezza).

    La nitidezza confronta gli attacchi sui battiti con la media: sotto SHARP il ritmo non si sente
    abbastanza e la misura non vale.
    """
    smooth = gaussian_filter1d(env, 0.010 * FPS)
    x = np.arange(len(env))
    best = (-np.inf, bpm, 0.0)

    def search(tempos: np.ndarray, step: float) -> None:
        nonlocal best
        for candidate in tempos:
            period = 60 * FPS / candidate
            offsets = np.arange(0, period, step)
            beats = np.arange(int((len(env) - period) // period)) * period
            if len(beats) < 4:
                return
            score = np.interp(offsets[:, None] + beats[None], x, smooth).mean(axis=1)
            i = int(score.argmax())
            if score[i] > best[0]:
                best = (float(score[i]), float(candidate), float(offsets[i] / FPS))

    search(np.linspace(bpm * (1 - tolerance), bpm * (1 + tolerance), 121), 1.0)
    if best[0] == -np.inf:
        return bpm, 0.0, 0.0
    around = bpm * tolerance / 60
    search(np.linspace(best[1] - around, best[1] + around, 21), 0.25)
    return best[1], best[2], best[0] / (float(env.std()) or 1.0)


def conform(audio: np.ndarray, bpm: float, beat: float | None = 0.0, source: np.ndarray | None = None) -> tuple[np.ndarray, dict]:
    """Rimette l'audio sulla griglia: battiti a `beat` + k * 60/bpm (secondi dall'inizio dell'audio).

    Il ritardo si misura a mezzo battito: chi suona in levare non va spostato.
    Con `source` il modello è già agganciato al brano: si corregge una deriva di tempo netta e, solo se il
    ritmo è marcato in tutti e due (CLEAR), la fase. Su strumenti morbidi la misura è distorta e peggiora.
    """
    info = {"bpm": None, "stretch": 1.0, "shift": 0.0}
    found = fit(onsets(audio), bpm)
    if found[2] < SHARP:
        return audio, info
    info["bpm"] = round(found[0], 2)
    if source is not None:
        real = fit(onsets(source), bpm)
        bpm = real[0] if real[2] >= SHARP else bpm
        if found[2] < CLEAR or real[2] < CLEAR:
            if found[2] < 1.6 or abs(found[0] / bpm - 1) < 0.003:
                return audio, info
            beat = None
        else:
            beat = real[1]
    ratio = found[0] / bpm
    if abs(ratio - 1) * len(audio) / RATE > 0.015:
        from plak.instruments.stretch import process

        audio = process(audio, ratio=ratio)
        info["stretch"] = round(ratio, 5)
        found = fit(onsets(audio), bpm, 0.002)
    if beat is None:
        return audio, info
    half = 30 / bpm
    late = (found[1] - beat + half / 2) % half - half / 2
    if 0.004 < abs(late) < 0.075:
        audio = advance(audio, late)
        info["shift"] = round(-late, 4)
    return audio, info


def first_beat(audio: np.ndarray, bpm: float) -> float:
    """Dove comincia la musica: la griglia più vicina al primo suono. Un brano generato parte dall'uno."""
    block = RATE // 200
    level = np.sqrt((audio[: len(audio) // block * block] ** 2).mean(axis=1).reshape(-1, block).mean(axis=1))
    loud = np.flatnonzero(level > 0.1 * np.sqrt((level ** 2).mean()))
    begin = float(loud[0]) * block / RATE if len(loud) else 0.0
    _, beat, sharp = fit(onsets(audio), bpm, 0.002)
    if sharp < SHARP:
        return begin
    half = 30 / bpm
    line = beat + round((begin - beat) / half) * half
    return max(0.0, line) if abs(line - begin) < 0.12 else begin


def advance(audio: np.ndarray, seconds: float) -> np.ndarray:
    """Anticipa l'audio (secondi negativi: lo ritarda) senza cambiarne la durata."""
    n = round(seconds * RATE)
    if n == 0:
        return audio
    out = np.zeros_like(audio)
    if n > 0:
        out[: len(audio) - n] = audio[n:]
        fade = min(480, len(audio) - n)
        out[len(audio) - n - fade: len(audio) - n] *= np.linspace(1, 0, fade)[:, None]
    else:
        out[-n:] = audio[:n]
    return out
