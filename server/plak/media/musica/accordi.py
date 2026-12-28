"""Accordi: la rete dice ogni 40 ms cosa sente, qui si sceglie dove cambiano e come si chiamano. Da Tsumugi-Chords."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace

import mlx.core as mx
import numpy as np

from . import nativo, reti
from .forma import MODI, NOTE
from .reti import FPS

# Le 62 qualità della rete, nel suo ordine, e le note di ognuna partendo da Do (bit 0 = Do, bit 1 = Do diesis…).
QUALITA = (
    "5", "", "-5", "m", "dim", "aug", "sus2", "sus4", "6", "7", "M7", "m6", "m7", "mM7", "7-5", "m7-5", "aug7", "augM7", "7sus4", "dim7", "add9", "madd9", "69", "7(9)",
    "7(13)", "7(b9)", "7(#9)", "7(#11)", "7(b13)", "7-5(b13)", "M7(9)", "M7(b9)", "M7(13)", "M7(#11)", "m69", "m7(9)", "m7(11)", "m7(13)", "m7(b9)", "mM7(9)", "mM7(13)",
    "aug7(9)", "augM7(#9)", "add9(#11)", "m7-5(b9)", "7(9,13)", "7(9,b13)", "7(9,#11)", "7(b9,#9)", "7(b9,13)", "7(b9,b13)", "7(b9,#11)", "7(#9,13)", "7(#9,b13)",
    "7(#11,13)", "m7(9,11)", "m7(9,13)", "M7(9,13)", "M7(9,#11)", "7(9,#11,13)", "7(9,#11,b13)", "M7(9,#11,13)")
_BIT = (
    129, 145, 81, 137, 73, 273, 133, 161, 657, 1169, 2193, 649, 1161, 2185, 1105, 1097, 1297, 2321, 1185, 585, 149, 141, 661, 1173, 1681, 1171, 1177, 1233, 1425, 1361,
    2197, 2195, 2705, 2257, 653, 1165, 1193, 1673, 1163, 2189, 2697, 1301, 2329, 213, 1099, 1685, 1429, 1237, 1179, 1683, 1427, 1235, 1689, 1433, 1745, 1197, 1677, 2709,
    2261, 1749, 1493, 2773)
_DA_DO = np.array([[b >> i & 1 for i in range(12)] for b in _BIT], np.float32)
SUONANO = np.stack([np.roll(n, r) for n in _DA_DO for r in range(12)] + [np.zeros(12, np.float32)])   # (745, 12): 12 * qualità + fondamentale, poi «nessuno»
NESSUNO = 12 * len(QUALITA)

# La famiglia è la qualità senza le tensioni.
_COME = {"add9": "", "madd9": "m", "69": "6", "m69": "m6"}
_famiglia = [_COME.get(b, b) for b in (re.sub(r"\(.*\)", "", q) for q in QUALITA)]
FAMIGLIE = tuple(dict.fromkeys(_famiglia))
_DI_CHI = np.array([FAMIGLIE.index(f) for f in _famiglia])
N_FAM = 12 * len(FAMIGLIE)                                                 # «nessun accordo», l'ultimo dei 241 stati
_STATO = np.append(12 * _DI_CHI[np.arange(NESSUNO) // 12] + np.arange(NESSUNO) % 12, N_FAM)
_UNO = np.eye(N_FAM + 1, dtype=np.float32)[_STATO]                         # (745, 241)
_UGUALI = {FAMIGLIE.index("aug"): 4, FAMIGLIE.index("dim7"): 3}            # stesse note da più fondamentali, a questa distanza

# Quante volte, nei brani dell'addestramento, ogni famiglia ha il basso a ogni distanza dalla fondamentale.
_BASSI = np.array([
    (335, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0), (25657, 6, 1677, 3, 4376, 146, 3, 1351, 1, 8, 427, 28), (2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    (6838, 3, 14, 410, 6, 119, 0, 214, 0, 10, 145, 11), (678, 0, 2, 40, 3, 0, 9, 2, 0, 4, 19, 0), (1245, 0, 97, 10, 8, 0, 1326, 12, 0, 0, 14, 0),
    (84, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0), (1707, 52, 50, 49, 15, 0, 1, 17, 28, 19, 47, 0), (972, 0, 2, 0, 13, 0, 0, 0, 0, 0, 0, 0),
    (11967, 10, 7, 1, 626, 30, 2, 42, 0, 0, 612, 0), (9541, 0, 632, 0, 25, 2, 0, 54, 0, 0, 0, 1), (368, 0, 0, 7, 0, 0, 0, 3, 0, 0, 0, 0),
    (19973, 1, 6, 12, 1, 2091, 1, 44, 0, 0, 51, 4), (405, 0, 34, 5, 0, 70, 0, 18, 0, 2, 0, 0), (215, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0),
    (2122, 0, 2, 7, 0, 159, 105, 0, 0, 0, 24, 0), (244, 0, 0, 0, 2, 0, 9, 0, 0, 0, 0, 0), (43, 0, 42, 0, 0, 0, 5, 0, 0, 0, 1, 0),
    (251, 0, 0, 0, 0, 5, 0, 3, 0, 0, 19, 0), (1268, 9, 0, 4, 6, 0, 0, 10, 0, 0, 0, 0)], float)

_PADRE = dict(zip(MODI, (0, -2, -4, -5, -7, 3, 1, 3, -4)))                 # semitoni dalla tonica alla maggiore che ha le stesse note


# --- cosa legge la rete, oltre all'audio ------------------------------------------------------------

def _da_quanto(t: np.ndarray, segni: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Secondi dall'ultimo segno e fino al prossimo, al massimo 8, in scala logaritmica da 0 a 1."""
    if not len(segni):
        return np.ones_like(t), np.ones_like(t)
    i = np.searchsorted(segni, t, side="right")
    prima = np.where(i > 0, t - segni[np.clip(i - 1, 0, None)], 8.0)
    dopo = np.where(i < len(segni), segni[np.clip(i, None, len(segni) - 1)] - t, 8.0)
    return tuple(np.log1p(np.clip(x, 0, 8)) / np.log1p(8.0) for x in (prima, dopo))


def _dati_beat(beat: np.ndarray, primi: np.ndarray, inizio: float, n: int) -> np.ndarray:
    out = np.zeros((n, 11), np.float32)
    t = inizio + (np.arange(n) + 0.5) / FPS
    for k, segni in enumerate((beat, primi)):
        i = np.floor((segni - inizio) * FPS).astype(int)
        out[i[(i >= 0) & (i < n)], k] = 1
        if len(segni) >= 2:
            j = np.searchsorted(segni, t, side="right") - 1
            dentro = (j >= 0) & (j < len(segni) - 1)
            j = np.clip(j, 0, len(segni) - 2)
            fase = 2 * np.pi * np.where(dentro, (t - segni[j]) / (segni[j + 1] - segni[j]), 0)
            out[:, 2 + 2 * k], out[:, 3 + 2 * k] = np.where(dentro, np.sin(fase), 0), np.where(dentro, np.cos(fase), 0)
        out[:, 6 + 2 * k], out[:, 7 + 2 * k] = _da_quanto(t, segni)
    out[:, 10] = 1
    return out


def _dati_tonalita(chiavi: list[dict], inizio: float, n: int) -> np.ndarray:
    out = np.zeros((n, 25), np.float32)
    t = inizio + (np.arange(n) + 0.5) / FPS
    for k in chiavi:
        tonica, _, modo = k["key"].partition(":")
        i = NOTE.index(tonica) + 12 if modo == "minor" else (NOTE.index(tonica) + (_PADRE[modo] if modo != "phrygian_dominant" else 0)) % 12
        dentro = (t >= k["start"]) & (t < k["end"])
        out[dentro, i] = out[dentro, 24] = 1
    return out


def probabilita(rete: reti.Accordi, audio: np.ndarray, g: dict, passo: Callable[[float], None] = lambda f: None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Finestre di 30 s di cui si tengono i 20 al centro. `audio`: (2, campioni) a 25,6 kHz."""
    per_frame, finestra, margine = reti.ACCORDI_SR // FPS, 30 * FPS, 5 * FPS
    frame, tieni = audio.shape[1] // per_frame, finestra - 2 * margine
    audio = np.pad(audio, ((0, 0), (0, max(0, finestra * per_frame - audio.shape[1]))))
    beat, primi = np.array(g["beats"], float), np.array(g["downbeats"], float)
    pezzi = []
    for a in range(0, frame, tieni):
        s, b = min(max(0, a - margine), max(0, frame - finestra)), min(a + tieni, frame)
        y = rete(mx.array(audio[:, s * per_frame:(s + finestra) * per_frame]), _dati_beat(beat, primi, s / FPS, finestra), _dati_tonalita(g["keys"], s / FPS, finestra))
        y = [v[a - s:b - s] for v in y]
        mx.eval(y)
        pezzi.append([np.array(v) for v in y])
        passo(b / frame)
    return tuple(np.concatenate(p) for p in zip(*pezzi))


# --- le battute che si ripetono si ascoltano a vicenda ----------------------------------------------

def _unitario(x: np.ndarray) -> np.ndarray:
    return x / (np.linalg.norm(x, axis=-1, keepdims=True) + 1e-6)


def ripetute(acc: np.ndarray, basso: np.ndarray, primi: np.ndarray, beta: float = 0.5, k: int = 2) -> np.ndarray:
    """Le probabilità di ogni battuta mescolate con quelle delle battute uguali, anche trasportate."""
    d = np.round(primi * FPS).astype(int)
    d = d[(d >= 0) & (d < len(acc))]
    tratti = np.c_[d[:-1], d[1:]]
    tratti = tratti[tratti[:, 1] > tratti[:, 0]]
    n = len(tratti)
    if n < 2 * k + 2:
        return acc

    def ottavi(x: np.ndarray) -> np.ndarray:
        bordi = [np.linspace(a, b, 9).round().astype(int) for a, b in tratti]
        return np.stack([[x[e[s]:max(e[s + 1], e[s] + 1)].mean(0) for s in range(8)] for e in bordi])

    note, bassi = _unitario(ottavi(acc @ SUONANO)), ottavi(basso) * 0.7
    qui = _unitario(np.concatenate([note, bassi], 2)).reshape(n, -1)
    simili = np.stack([qui @ _unitario(np.concatenate([np.roll(note, s, 2), np.roll(bassi[..., :12], s, 2), bassi[..., 12:]], 2)).reshape(n, -1).T for s in range(12)]) / 8
    intorno, quanti = np.zeros_like(simili), np.zeros((n, n), np.float32)
    for v in (v for v in range(-k, k + 1) if v):
        a, b = max(0, -v), min(n, n - v)
        intorno[:, a:b, a:b] += simili[:, a + v:b + v, a + v:b + v]
        quanti[a:b, a:b] += 1
    intorno /= np.maximum(quanti, 1)
    su = intorno.argmax(0)
    i, j = np.indices((n, n))
    peso = intorno[su, i, j]
    pari = (np.abs(i - j) >= 2) & (peso >= 0.9) & (simili[su, i, j] >= 0.75)
    out = acc.copy()
    for i in np.flatnonzero(pari.any(1)):
        a, b = tratti[i]
        posto = (np.arange(a, b) - a) / (b - a)
        somma, tot = np.zeros((b - a, acc.shape[1]), np.float32), 0.0
        for j in np.flatnonzero(pari[i]):
            c, d = tratti[j]
            x = acc[np.clip(np.round(c + posto * (d - c)).astype(int), 0, len(acc) - 1)]
            somma[:, :-1] += peso[i, j] * np.roll(x[:, :-1].reshape(b - a, -1, 12), su[i, j], 2).reshape(b - a, -1)
            somma[:, -1] += peso[i, j] * x[:, -1]
            tot += peso[i, j]
        out[a:b] = (acc[a:b] + beta * somma) / (1 + beta * tot)
    return out


# --- dove cambiano ----------------------------------------------------------------------------------

_SUDDIVISIONI = (0.0, 0.25, 1 / 3, 0.5, 2 / 3, 0.75)
_DURATE = np.array([0.375, 0.625, 0.875, 1.25, 1.75, 2.5, 3.5, 5.0, 7.0, 10.0, 14.0])   # beat
_NEG = -1e9


def tabelle(conta: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Dai conteggi dell'addestramento: quanto è normale una durata, un punto della battuta, un basso, un passaggio."""
    out = {}
    griglia = np.array([i % 7 < 6 for i in range(28)] + [False])
    for tipo in ("chord", "bass"):
        d = conta[f"dur_{tipo}"] + 1.0
        out[f"dur_{tipo}"] = 2.0 * (np.log(d / d.sum()) - np.log(d.max() / d.sum()))
        h, o = conta[f"hits_{tipo}"], conta["offered"]
        pos = np.where(griglia, np.log((h + 0.5) / (o + 1.0) / (h[griglia].sum() / max(o[griglia].sum(), 1))), -2.0)
        pos[-1] = 0.0
        out[f"pos_{tipo}"] = pos
    b = np.log((_BASSI + 20.0 * (_BASSI.sum(0) + 1.0) / (_BASSI.sum() + 12.0)) / (_BASSI.sum(1, keepdims=True) + 20.0))
    out["bassi"] = 0.5 * (b - b.max(1, keepdims=True))
    t = conta["teacher"] + conta["labels"]
    np.fill_diagonal(t, 0.0)
    uno = (t.sum(0) + 0.5) / (t.sum() + 0.5 * len(t))
    p = (t + 20.0 * uno[None]) / (t.sum(1, keepdims=True) + 20.0)
    np.fill_diagonal(p, 1e-12)
    out["passaggi"] = np.log(p / p.sum(1, keepdims=True))
    return out


def _in_beat(beat: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Il tempo contato in beat."""
    passo = float(np.median(np.diff(beat)))
    out = np.where(t < beat[0], (t - beat[0]) / passo, np.interp(t, beat, np.arange(len(beat), dtype=float)))
    return np.where(t > beat[-1], len(beat) - 1 + (t - beat[-1]) / passo, out)


def _candidati(beat: np.ndarray, cambio: np.ndarray, n: int) -> np.ndarray:
    """I frame dove un accordo può cominciare: metà, terzi e quarti di beat, e dove la rete sente un cambio."""
    d = np.diff(beat)
    punti = np.concatenate([beat] + [beat[:-1] + k / v * d for v in (2, 3, 4) for k in range(1, v)])
    p = cambio.astype(float)
    picchi = np.flatnonzero((p[1:-1] >= p[:-2]) & (p[1:-1] > p[2:]) & (p[1:-1] > 0.2)) + 1
    c = np.concatenate([np.round(punti * FPS).astype(int), picchi])
    return np.unique(np.concatenate([[0], c[(c > 0) & (c < n)], [n]]))


def _posti(u: np.ndarray, beat: np.ndarray, primi: np.ndarray) -> np.ndarray:
    """Quale punto della battuta: beat (0-3) per suddivisione, 28 se non si sa."""
    if not len(primi):
        return np.full(len(u), 28)
    inizi = np.unique(np.abs(primi[:, None] - beat[None]).argmin(1))
    i = np.arange(len(beat))
    ultimo = np.searchsorted(inizi, i, side="right") - 1
    nella = np.where(ultimo >= 0, np.minimum(i - inizi[np.maximum(ultimo, 0)], 3), -1)
    intero = np.floor(u + 1e-6).astype(int)
    d = np.abs((u - intero)[:, None] - np.append(_SUDDIVISIONI, 1.0)[None])
    sotto, vicino = d.argmin(1), d.min(1) <= 0.07
    su = sotto == 6                                                        # appena prima del beat dopo: è quello
    intero = np.where(su & vicino, intero + 1, intero)
    sotto = np.where(vicino, np.where(su, 0, sotto), 6)
    b = np.where((intero >= 0) & (intero < len(beat)), nella[np.clip(intero, 0, len(beat) - 1)], -1)
    return np.where(b >= 0, b * 7 + sotto, 28)


def _per_frame(chiavi: list[dict], n: int) -> np.ndarray:
    """La tonica della maggiore con le stesse note, frame per frame."""
    out, fine = np.zeros(n, int), 0
    for k in chiavi:
        tonica, _, modo = k["key"].partition(":")
        a, b = round(k["start"] * FPS), round(k["end"] * FPS)
        out[max(a, 0):max(min(b, n), 0)] = (NOTE.index(tonica) + _PADRE[modo]) % 12
        fine = max(fine, min(b, n))
    if 0 < fine < n:
        out[fine:] = out[fine - 1]
    return out


def _percorso(fam: np.ndarray, basso: np.ndarray, cambio: np.ndarray, tonica: np.ndarray, beat: np.ndarray, primi: np.ndarray, tab: dict) -> tuple[np.ndarray, np.ndarray]:
    """Per ogni frame lo stato (fondamentale x famiglia) e il basso della divisione migliore."""
    n = len(fam)
    fam = fam.copy()
    for f, passo in _UGUALI.items():                                       # chi suona uguale da più fondamentali vota insieme
        c = fam[:, 12 * f:12 * f + 12].copy()
        fam[:, 12 * f:12 * f + 12] = sum(np.roll(c, k * passo, 1) for k in range(12 // passo))
    vivi = np.union1d(np.flatnonzero(fam.max(0) >= 0.01), [N_FAM])
    kk = len(vivi)
    p = np.clip(cambio.astype(float), 1e-4, 1 - 1e-4)
    cambia, resta = -np.log(p), -np.log1p(-p)
    passo = float(np.median(np.diff(beat)))
    sec = n / FPS
    griglia = np.concatenate([np.arange(beat[0] - passo, -passo, -passo)[::-1], beat, np.arange(beat[-1] + passo, sec + passo, passo)])
    cand = _candidati(griglia, cambio, n)
    cp = np.vstack([np.zeros((1, kk)), np.cumsum(np.log(np.clip(fam[:, vivi], 1e-6, None)).astype(float), 0)])[cand]
    bp = np.vstack([np.zeros((1, 12)), np.cumsum(np.log(np.clip(basso[:, :12], 1e-6, None)).astype(float), 0)])[cand]
    sp = np.append(0.0, np.cumsum(resta))
    qui, dopo = np.minimum(cand, n - 1), sp[np.minimum(cand + 1, n)]
    u = _in_beat(griglia, cand / FPS)
    posto = _posti(u, griglia, primi)
    toniche, quale = np.unique(tonica[qui], return_inverse=True)
    trans = []
    for k in toniche:
        rel = np.where(vivi == N_FAM, N_FAM, 12 * (vivi // 12) + (vivi % 12 - k) % 12)
        t = tab["passaggi"][np.ix_(rel, rel)].copy()
        np.fill_diagonal(t, _NEG)
        trans.append(t)
    estraneo, abito = np.zeros((kk, 12)), np.zeros((kk, 12))
    for i, s in enumerate(vivi[:-1]):
        f, r = divmod(int(s), 12)
        estraneo[i] = 8.0 * (SUONANO[12 * int(np.flatnonzero(_DI_CHI == f)[0]) + r] == 0)
        abito[i] = np.max([np.roll(tab["bassi"][f], r + g) for g in range(0, 12, _UGUALI.get(f, 12))], 0)
    chi, sotto = nativo.accordi(cp, bp, sp[cand], dopo - np.where(cand > 0, cambia[qui], 0.0), dopo - np.where(cand > 0, resta[qui], 0.0), u,
                                tab["pos_chord"][posto], tab["pos_bass"][posto], tab["dur_chord"], tab["dur_bass"], _DURATE, np.stack(trans), quale, estraneo, abito,
                                massimi=200, cambio=8.0, cambio_basso=2.0, max_beat=8.0, lungo=4.0)
    lunghi = np.diff(cand)
    stato, sotto = np.repeat(vivi[chi], lunghi), np.repeat(sotto, lunghi)
    return stato, np.where(stato == N_FAM, 12, sotto)


# --- come si chiamano -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Tratto:
    da: int
    a: int
    acc: int      # 12 * qualità + fondamentale, NESSUNO se non c'è
    basso: int


def _tratti(acc: np.ndarray, fam: np.ndarray, stato: np.ndarray, basso: np.ndarray) -> list[Tratto]:
    """Un accordo per tratto: la qualità che tiene la fetta più grande della sua famiglia."""
    out = []
    bordi = np.flatnonzero((np.diff(stato) != 0) | (np.diff(basso) != 0)) + 1
    for a, b in zip([0, *bordi], [*bordi, len(stato)]):
        s = int(stato[a])
        if s == N_FAM:
            out.append(Tratto(int(a), int(b), NESSUNO, 12))
            continue
        f, r = divmod(s, 12)
        if f in _UGUALI:
            radici = [(r + g) % 12 for g in range(0, 12, _UGUALI[f])]
            r = radici[int(fam[a:b, [12 * f + x for x in radici]].sum(0).argmax())]
        sue = np.flatnonzero(_DI_CHI == f)
        quote = (acc[a:b][:, 12 * sue + r] / np.clip(fam[a:b, 12 * f + r], 1e-9, None)[:, None]).mean(0)
        out.append(Tratto(int(a), int(b), int(12 * sue[quote.argmax()] + r), int(basso[a])))
    return out


def _ripulisci(tratti: list[Tratto], acc: np.ndarray, beat: np.ndarray) -> list[Tratto]:
    """Un accordo che si apre per poco su un altro basso è già quello; due letture vicine dello stesso suono sono una."""
    out: list[Tratto] = []
    for t in tratti:
        p = out[-1] if out else None
        apre = p is not None and (len(out) == 1 or out[-2].acc != p.acc)
        if apre and p.acc == t.acc < NESSUNO and p.basso != t.basso == t.acc % 12 and np.diff(_in_beat(beat, np.array([p.da, p.a]) / FPS))[0] < 1.25:
            out[-1] = replace(t, da=p.da)
        else:
            out.append(t)
    note = lambda t: set(np.flatnonzero(SUONANO[t.acc]).tolist()) | {t.basso}  # noqa: E731

    def peso(t: Tratto, a: int, b: int) -> float:
        q, r = divmod(t.acc, 12)
        return float(acc[a:b, [12 * q + (r + g) % 12 for g in range(0, 12, _UGUALI.get(int(_DI_CHI[q]), 12))]].sum())

    fine: list[Tratto] = []
    for t in out:
        p = fine[-1] if fine else None
        if (p and NESSUNO not in (p.acc, t.acc) and p.basso == t.basso and p.acc % 12 != t.acc % 12 and (note(p) <= note(t) or note(t) <= note(p))):
            fine[-1] = replace(p if peso(p, p.da, t.a) >= peso(t, p.da, t.a) else t, da=p.da, a=t.a)
        else:
            fine.append(t)
    return fine


_BEMOLLI = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")
_LETTERE, _NATURALI = "CDEFGAB", (0, 2, 4, 5, 7, 9, 11)
_GRADO = (0, 1, 1, 2, 2, 3, 3, 4, 5, 5, 6, 6)
_STRANI = ("Cb", "Fb", "E#", "B#")


def _scritta(nota: int, lettera: str) -> str | None:
    """`nota` scritta con quella lettera, se basta un'alterazione."""
    return {0: lettera, 1: lettera + "#", -1: lettera + "b"}.get((nota - _NATURALI[_LETTERE.index(lettera)] + 6) % 12 - 6)


def _nome(nota: int, chiave: str, alzata: bool = False) -> str:
    """La nota come si scrive in quella tonalità: Sol diesis in La minore, Si bemolle in Fa."""
    tonica, _, modo = chiave.partition(":")
    t = NOTE.index(tonica)
    padre, grado = (t + _PADRE[modo]) % 12, (nota - t) % 12
    nomi = _BEMOLLI if padre in (1, 3, 5, 8, 10) else NOTE
    passo = _GRADO[grado] - (alzata and (nota - padre) % 12 not in _NATURALI and grado in (1, 3, 8, 10))
    n = _scritta(nota, _LETTERE[(_LETTERE.index(nomi[t][0]) + passo) % 7]) or nomi[nota]
    return nomi[nota] if n in _STRANI else n


def simbolo(radice: int, qualita: str, basso: int, chiave: str) -> str:
    nome = _nome(radice, chiave, qualita.startswith("dim"))
    if basso == radice:
        return nome + qualita
    dist = (basso - radice) % 12
    passo = 4 if dist == 6 and ("-5" in qualita or qualita.startswith("dim")) or dist == 8 and "aug" in qualita else _GRADO[dist]
    n = _scritta(basso, _LETTERE[(_LETTERE.index(nome[0]) + passo) % 7])
    return f"{nome}{qualita}/{n if n and n not in _STRANI else _nome(basso, chiave)}"


def scegli(acc: np.ndarray, basso: np.ndarray, cambio: np.ndarray, g: dict, tab: dict) -> list[dict]:
    beat, primi, chiavi = np.array(g["beats"], float), np.array(g["downbeats"], float), g["keys"]
    acc = acc.astype(np.float32)
    if len(primi):
        acc = ripetute(acc, basso, primi)
    fam = acc @ _UNO
    stato, sotto = _percorso(fam, basso, cambio, _per_frame(chiavi, len(acc)), beat, primi, tab)
    out = []
    for t in _ripulisci(_tratti(acc, fam, stato, sotto), acc, beat):
        a, b = t.da / FPS, t.a / FPS
        if t.acc == NESSUNO:
            out.append({"start": a, "end": b, "symbol": "N", "root": None, "quality": None})
            continue
        q, r = divmod(t.acc, 12)
        chiave = next((k["key"] for k in chiavi if k["start"] <= (a + b) / 2 < k["end"]), chiavi[-1]["key"] if chiavi else "C:major")
        out.append({"start": a, "end": b, "symbol": simbolo(r, QUALITA[q], t.basso if t.basso < 12 else r, chiave), "root": r, "quality": QUALITA[q]})
    return out
