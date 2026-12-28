"""Sezioni e tonalità, battuta per battuta. Da sections e keys di SheetSage2-Refined."""
from __future__ import annotations

import mlx.core as mx
import numpy as np

from . import reti
from .reti import FPS

ETICHETTE = ("silence", "intro", "verse", "pre-chorus", "chorus", "bridge", "interlude", "outro")
MODI = ("major", "dorian", "phrygian", "lydian", "mixolydian", "minor", "locrian", "harmonic_minor", "phrygian_dominant")
NOTE = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_QUANTI_MODI = np.array([4935.0, 360, 95, 102, 376, 4234, 20, 10, 9])     # nei brani dell'addestramento: i modi rari partono svantaggiati, di metà
_LUNGA = 64                                                                # la frase più lunga, in battute


def _medie(x: np.ndarray, da: np.ndarray, a: np.ndarray) -> np.ndarray:
    return np.stack([x[i:j].mean(0) for i, j in zip(da, a)])


def _tratti(bordi: np.ndarray, frame: int) -> tuple[np.ndarray, np.ndarray]:
    """I frame il cui centro sta fra un bordo e il prossimo, almeno uno."""
    b = bordi * FPS - 0.5
    da = np.clip(np.ceil(b[:-1]), 0, frame - 1).astype(int)
    return da, np.maximum(np.clip(np.ceil(b[1:]), 1, frame).astype(int), da + 1)


def ingressi(f: dict[str, np.ndarray], beat: np.ndarray, primi: np.ndarray) -> dict[str, np.ndarray]:
    """Dai frame ai beat: stati dell'encoder, melodia per sedicesimo ripiegata sulle 12 note, quanto è cantato, accordo di massima."""
    n = len(f["pitch"])
    passo = float(np.median(np.diff(beat)))
    bordi = np.append(beat, beat[-1] + passo)
    da, a = _tratti(bordi, n)
    note = np.zeros((n, 13), np.float32)
    np.add.at(note.T, (np.arange(88) + 21) % 12, f["pitch"][:, 1:].T)
    note[:, 12] = f["pitch"][:, 0]
    fette = (bordi[:-1, None] + np.diff(bordi)[:, None] * np.arange(5)[None] / 4)
    melodia = np.stack([_medie(note, *_quarto(fette, k, n)) for k in range(4)], 1)

    battuta = np.searchsorted(primi, beat + 1e-3, side="right") - 1
    battuta = battuta - battuta.min()                                      # i beat prima del primo inizio fanno battuta da soli
    inizi = np.flatnonzero(np.diff(np.append(-1, battuta)))
    quante = len(inizi)
    in_battuta = np.zeros((quante, 4, 4, 12), np.float32)
    for k in range(4):
        i = inizi + k
        ok = (i < len(beat)) & (battuta[np.minimum(i, len(beat) - 1)] == np.arange(quante))
        in_battuta[ok, k] = melodia[i[ok], :, :12]
    medie = (battuta[None] == np.arange(quante)[:, None]).astype(np.float32)
    accordo = _medie(f["chord"], da, a)
    d = {"states": _medie(f["states"], da, a), "melody": melodia, "vocal": _medie(f["sung"], da, a), "chord": accordo,
         "beat_position": np.arange(len(beat)) - inizi[battuta], "bar_beats": np.bincount(battuta, minlength=quante),
         "bar_melody": in_battuta.reshape(quante, -1), "medie": medie / medie.sum(1, keepdims=True), "inizi": inizi}
    d["da_ogni_tonica"] = _da_ogni_tonica(d)
    return d


def _quarto(fette: np.ndarray, k: int, n: int) -> tuple[np.ndarray, np.ndarray]:
    b = fette[:, k:k + 2] * FPS - 0.5
    da = np.clip(np.ceil(b[:, 0]), 0, n - 1).astype(int)
    return da, np.maximum(np.clip(np.ceil(b[:, 1]), 1, n).astype(int), da + 1)


def _da_ogni_tonica(d: dict[str, np.ndarray]) -> np.ndarray:
    """(12, beat, 599): accordo, quello prima, quello dopo, i passaggi fra loro e la melodia, con le note contate da ogni tonica."""
    c = d["chord"]
    firma = np.concatenate([c[:, :13].argmax(1)[:, None], c[:, 26:38] > 0.5], 1)
    nuovo = np.append(True, np.any(firma[1:] != firma[:-1], axis=1))
    giro, primo = np.cumsum(nuovo) - 1, np.flatnonzero(nuovo)
    ultimo = np.append(primo[1:] - 1, len(c) - 1)
    prima, dopo = np.zeros_like(c), np.zeros_like(c)
    ha_prima, ha_dopo = giro > 0, giro + 1 < len(primo)
    prima[ha_prima], dopo[ha_dopo] = c[ultimo[giro[ha_prima] - 1]], c[primo[giro[ha_dopo] + 1]]
    perm = (np.arange(12)[None] + np.arange(12)[:, None]) % 12
    gira = lambda x: np.moveaxis(x[..., perm], -2, 0)                      # noqa: E731
    tutte = lambda x: np.broadcast_to(x[None], (12, *x.shape))             # noqa: E731
    parti = lambda x: [gira(x[:, :12]), tutte(x[:, 12:13]), gira(x[:, 13:25]), tutte(x[:, 25:26]), gira(x[:, 26:38])]  # noqa: E731
    coppia = lambda a, b: (a[..., :, None] * b[..., None, :]).reshape(*a.shape[:-1], -1)  # noqa: E731
    qui, pre, poi = parti(c), parti(prima), parti(dopo)
    m = d["melody"]
    return np.concatenate([*qui, *pre, *poi, coppia(pre[0], qui[0]), coppia(qui[0], poi[0]), coppia(pre[2], qui[2]),
                           gira(m[..., :12]).reshape(12, len(c), -1), tutte(m[..., 12]), tutte(d["vocal"][:, None])], -1).astype(np.float32)


def _log_softmax(x: mx.array) -> np.ndarray:
    return np.array(x - mx.logsumexp(x, -1, keepdims=True)).astype(np.float64)


def tonalita(w: reti.Pesi, d: dict[str, np.ndarray], bordi: np.ndarray) -> list[dict]:
    y = reti.battute(w, d)
    voti = _log_softmax(reti._lin(w, "key", y)) + 2.0 * _log_softmax(reti.tonalita_vicina(reti.sotto(w, "local."), d))
    voti += np.repeat(-0.5 * np.log(_QUANTI_MODI / _QUANTI_MODI.sum()), 12)
    p = np.clip(np.array(mx.sigmoid(reti._lin(w, "boundary", y)[:, 0])).astype(np.float64), 1e-6, 1 - 1e-6)
    bordi = bordi.copy()
    bordi[0] = 0.0
    out: list[dict] = []
    for i, k in enumerate(_scelta_tonalita(voti, 4.0 * np.log(p), 4.0 * np.log1p(-p))):
        nome, fine = f"{NOTE[k % 12]}:{MODI[k // 12]}", round(float(bordi[i + 1]), 4)
        if out and out[-1]["key"] == nome:
            out[-1]["end"] = fine
        else:
            out.append({"start": round(float(bordi[i]), 4), "end": fine, "key": nome})
    return out


def _scelta_tonalita(voti: np.ndarray, cambia: np.ndarray, resta: np.ndarray, minimo: int = 4) -> np.ndarray:
    """La tonalità migliore per battuta; un tratto dura almeno quattro battute, salvo all'inizio e alla fine."""
    n, quante = voti.shape
    chi = np.arange(quante)
    somma, ferma = np.vstack([np.zeros(quante), np.cumsum(voti, 0)]), np.append(0.0, np.cumsum(resta))
    best = np.full((n + 1, quante), -np.inf)
    inizio, prima = np.zeros((n + 1, quante), int), np.full((n + 1, quante), -1)
    altra, arrivo = np.zeros((n + 1, quante), int), np.zeros((n + 1, quante))
    for e in range(1, n + 1):
        for s in range(e - 1, -1, -1):
            if e - s < minimo and 0 < s and e < n:
                continue
            punti = somma[e] - somma[s] + ferma[e] - ferma[s + 1]
            tot, da = (punti, np.full(quante, -1)) if s == 0 else (arrivo[s] + punti, altra[s])
            meglio = tot > best[e]
            best[e][meglio], inizio[e][meglio], prima[e][meglio] = tot[meglio], s, da[meglio]
        if e < n:                                                          # la migliore diversa da ognuna, per chi comincia qui
            o = np.argsort(best[e])[::-1][:2]
            altra[e] = np.where(chi == o[0], o[1], o[0])
            arrivo[e] = best[e][altra[e]] + cambia[e]
    out = np.zeros(n, int)
    e, k = n, int(best[n].argmax())
    while e > 0:
        s = inizio[e, k]
        out[s:e] = k
        e, k = s, prima[e, k]
    return out


def sezioni(w: reti.Pesi, d: dict[str, np.ndarray], bordi: np.ndarray) -> list[dict]:
    y = reti.battute(w, d)
    voti = _log_softmax(reti._lin(w, "label", y))
    p = np.array(mx.sigmoid(reti._lin(w, "boundary", y)[:, 0])).astype(np.float64)
    durate = np.array(w["priors.length"]).astype(np.float64)
    return [{"start": round(float(bordi[a]), 4), "end": round(float(bordi[b]), 4), "label": ETICHETTE[k], "bars": int(b - a)} for a, b, k in _frasi(voti, p, durate)]


def _frasi(voti: np.ndarray, confine: np.ndarray, durate: np.ndarray) -> list[tuple[int, int, int]]:
    """Le frasi più probabili (prima battuta, fine, etichetta): conta cosa sono, dove cominciano e quanto durano di solito."""
    n, k = voti.shape
    p = np.clip(confine, 1e-6, 1 - 1e-6)
    apre, dentro = 8.0 * np.log(p), 8.0 * np.log1p(-p)
    apre[0] = 0.0
    c_voti, c_dentro = np.vstack([np.zeros(k), np.cumsum(voti, 0)]), np.append(0.0, np.cumsum(dentro))
    best, da = np.full((n + 1, k), -np.inf), np.zeros((n + 1, k, 2), int)
    arrivo, prima = np.zeros(n + 1), np.full(n + 1, -1)
    for e in range(1, n + 1):
        s = np.arange(e - 1, max(0, e - _LUNGA) - 1, -1)                   # dalla frase più corta alla più lunga
        tot = c_voti[e] - c_voti[s] + (apre[s] + c_dentro[e] - c_dentro[s + 1] + arrivo[s])[:, None] + durate[:, e - s].T
        i = tot.argmax(0)
        best[e] = tot[i, np.arange(k)]
        da[e] = np.stack([e - s[i], prima[s[i]]], 1)
        arrivo[e], prima[e] = best[e].max(), best[e].argmax()
    out, e, k = [], n, int(best[n].argmax())
    while e > 0:
        lunga, pk = da[e, k]
        out.append((e - lunga, e, k))
        e, k = e - lunga, pk
    return out[::-1]
