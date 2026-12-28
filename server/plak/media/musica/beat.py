"""Beat, battute e metro dalle probabilità della testa dei beat: un solo percorso migliore su (beat nella battuta, tempo, posizione).

Il tempo cambia solo su un beat, il metro solo a fine battuta; fuori dai beat non serve guardare. Da bar_tracker di SheetSage2-Refined."""
from __future__ import annotations

import numpy as np

from . import nativo
from .reti import FPS

FINE = 100                 # frame al secondo dell'inseguimento
MEZZO = 4                  # un beat si sente fino a 4 frame prima e dopo
UNITA = (2, 4, 8, 16)
_TEMPI = np.unique(np.round(np.geomspace(60 * FINE / 440, 60 * FINE / 50, 60)).astype(int))   # da 440 a 50 bpm
_LAM, _SCAMBIO, _METRO, _BANDA = 100.0, 0.02, 0.02, 200.0


def _righe_a_uno(x: np.ndarray) -> np.ndarray:
    return x - np.logaddexp.reduce(x, axis=1, keepdims=True)


def _banda(tr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per ogni tempo d'arrivo quelli da cui ha senso venire, a larghezza pari."""
    tieni = [np.flatnonzero(c >= c.max() - _BANDA) for c in tr.T]
    largo = max(map(len, tieni))
    src = np.array([np.pad(k, (0, largo - len(k)), constant_values=k[0]) for k in tieni])
    val = np.array([np.pad(tr[k, j], (0, largo - len(k)), constant_values=-np.inf) for j, k in enumerate(tieni)])
    return src, val


def _metri(quanti: np.ndarray) -> list[int]:
    """I metri possibili: quelli presenti in media, il preferito, e chi tiene almeno due secondi da qualche parte."""
    media = quanti.mean(0)
    metri = {b + 1 for b in range(1, 16) if media[b] >= 0.04} | {int(media[1:].argmax()) + 2}
    n = 2 * FINE
    if len(quanti) > n:
        c = np.cumsum(np.vstack([np.zeros((1, 16)), quanti]), axis=0)
        picco = ((c[n:] - c[:-n]) / n).max(0)
        metri |= {b + 1 for b in range(1, 16) if picco[b] >= 0.5}
    return sorted(metri)


def _insegui(p: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """Tempi (s) dei beat e degli inizi di battuta, sulla griglia a 100 Hz."""
    qui = (np.arange(len(p["beat"])) + 0.5) / FPS
    t = np.arange(int(qui[-1] * FINE) + 1) / FINE
    vicino = np.minimum((t * FPS).astype(int), len(qui) - 1)
    eps = 1e-6
    pb, pd = (np.clip(np.interp(t, qui, p[k]), eps, 1 - eps) for k in ("beat", "downbeat"))
    quanti, mancano = p["bar_beats"][vicino], p["beats_left"][vicino]
    metri = _metri(quanti)
    righe = [(b, k) for b in metri for k in range(b)]
    r = _TEMPI[None, :] / _TEMPI[:, None]
    beat_tr = _righe_a_uno(-_LAM * np.abs(r - 1))
    bar_tr = _righe_a_uno(np.logaddexp.reduce(np.stack([-_LAM * np.abs(r - 1), np.log(_SCAMBIO) - _LAM * np.abs(2 * r - 1), np.log(_SCAMBIO) - _LAM * np.abs(r / 2 - 1)]), axis=0))
    nb = len(metri)
    metro_tr = np.full((nb, nb), np.log(_METRO / max(1, nb - 1)))
    np.fill_diagonal(metro_tr, np.log(1 - _METRO) if nb > 1 else 0.0)
    fuori = np.log(1 - pb)
    lq, lm = np.log(np.clip(quanti, eps, 1)), np.log(np.clip(mancano, eps, 1))
    prove = np.stack([lm[:, min(b - k, 16) - 1] + (lq[:, min(b, 16) - 1] if k == 0 else 0.0) for b, k in righe], 1)
    beat, primo = nativo.battiti(_TEMPI, [i for i, (_, k) in enumerate(righe) if k == 0], [i for i, (b, k) in enumerate(righe) if k == b - 1],
                                 *_banda(beat_tr), *_banda(bar_tr), metro_tr, np.log(pb) + np.log(pd) - fuori, np.log(pb) + np.log(1 - pd) - fuori, prove, MEZZO)
    return beat / FINE, beat[primo] / FINE


def _affina(beat: np.ndarray, primi: np.ndarray, prob: np.ndarray, scarto: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Ogni beat va dove la testa lo mette dentro il suo frame, se non lo sposta di più di 60 ms."""
    nuovi = beat.copy()
    for i, t in enumerate(beat):
        j0 = int(t * FPS)
        vicini = [j for j in (j0 - 1, j0, j0 + 1) if 0 <= j < len(prob)]
        if vicini:
            j = max(vicini, key=lambda k: prob[k])
            m = (j + 0.5 + float(np.clip(scarto[j], -1.5, 1.5))) / FPS
            if abs(m - t) <= 0.06:
                nuovi[i] = m
    if len(beat) and len(primi):
        primi = nuovi[np.abs(beat[None] - primi[:, None]).argmin(1)]
    return nuovi, primi


def _raddrizza(beat: np.ndarray, primi: np.ndarray, contesto: int = 32) -> tuple[np.ndarray, np.ndarray]:
    """Le file di battute lunghe la metà delle vicine (contate a doppio tempo) si rileggono al tempo di quelle intorno."""
    n = len(primi)
    if n < 3:
        return beat, primi
    bordi = np.append(primi, beat[-1] + 1e-3)
    dentro = [np.flatnonzero((beat >= a - 1e-6) & (beat < b - 1e-6)) for a, b in zip(bordi[:-1], bordi[1:])]
    conta, lunga = np.array([len(i) for i in dentro]), np.diff(bordi)
    mezza = np.zeros(n, bool)
    for i in range(n - 1):
        pari = [j for j in range(max(0, i - contesto), min(n - 1, i + contesto + 1)) if j != i and conta[j] == conta[i]]
        if pari:
            mezza[i] = 0.42 < lunga[i] / np.median(lunga[pari]) < 0.58
    tieni, unite = np.ones(len(beat), bool), np.zeros(n, bool)
    i = 0
    while i < n - 1:
        if not mezza[i]:
            i += 1
            continue
        j = i
        while j < n - 1 and mezza[j] and conta[j] == conta[i]:
            j += 1
        if 0 < i and not mezza[i - 1] and conta[i - 1] == conta[i] == conta[j] and not mezza[j] and conta[i] % 2 == 0:
            for k in range(i, j):
                tieni[dentro[k][1::2]] = False
            unite[i + 1:j:2] = True
        i = j
    return beat[tieni], primi[~unite]


def _unita(beat: np.ndarray, primi: np.ndarray, prob: np.ndarray, durata: float) -> list[int]:
    """Il denominatore di ogni battuta, scelto in modo che il tempo scritto resti fermo."""
    if not len(primi):
        return []
    voti, passo = [], []
    for a, b in zip(primi, [*primi[1:], durata]):
        f = int(a * FPS)
        voti.append(np.log((prob[f:max(int(b * FPS), f + 1)].mean(0) if f < len(prob) else np.full(4, 0.25)) + 1e-6))
        dentro = beat[(beat >= a - 0.01) & (beat < b + 0.01)]
        passo.append(float(np.median(np.diff(dentro))) if len(dentro) > 1 else np.nan)
    q = np.log(np.array(UNITA) / 4)
    punti, da = voti[0].copy(), np.zeros((len(voti), 4), int)
    for i in range(1, len(voti)):
        costo = 0.0 if np.isnan(passo[i - 1]) or np.isnan(passo[i]) else 4.0 * np.abs((np.log(passo[i]) + q)[None] - (np.log(passo[i - 1]) + q)[:, None])
        tot = punti[:, None] - costo
        da[i], punti = tot.argmax(0), tot.max(0) + voti[i]
    via = [int(punti.argmax())]
    for i in range(len(voti) - 1, 0, -1):
        via.append(int(da[i][via[-1]]))
    return [UNITA[j] for j in via[::-1]]


def segui(p: dict[str, np.ndarray]) -> dict:
    """Le probabilità a 25 Hz -> beat e battute, in secondi."""
    beat, primi = _raddrizza(*_affina(*_insegui(p), p["beat"], p["beat_offset"]))
    fini = [*primi[1:], np.inf]
    quanti = [int(np.sum((beat >= a - 1e-6) & (beat < b - 1e-6))) for a, b in zip(primi, fini)]
    unita = _unita(beat, primi, p["bar_unit"], len(p["beat"]) / FPS)
    return {"beats": [round(float(b), 4) for b in beat], "downbeats": [round(float(d), 4) for d in primi],
            "bars": [{"start": round(float(d), 4), "beats": n, "unit": u} for d, n, u in zip(primi, quanti, unita)]}
