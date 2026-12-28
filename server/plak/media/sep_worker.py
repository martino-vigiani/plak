"""Processo che tiene in memoria i modelli di separazione (MLX). Si avvia da separation.py."""
from __future__ import annotations

import math
import os
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path

import mlx.core as mx
import numpy as np
import soxr

from plak.core import lang

from . import ckpt, nets, strumenti, weights
from .servizio import Contesto, condivisa, salva, servi

_modelli: dict[str, object] = {}
# Sovrapposizione di un quarto: su 4 brani MUSDB la metà dà +0,03 dB in media (voce) e costa il 50% di tempo in più.
# (classe, passo in campioni a 44,1 kHz, traccia che raccoglie il residuo, testo)
MARGINE = nets.SR
_TIPI = {
    "6stem": (nets.RoFormer, nets.RoFormer.chunk // 4 * 3, "other", lang.mark("Separating the tracks##model")),
    "drums": (nets.DrumSep, nets.DrumSep.chunk // 4 * 3, "cymbals", lang.mark("Separating the drum pieces")),
    "mega": (nets.Mega, nets.Mega.chunk // 4 * 3, "other", lang.mark("Recognizing the other instruments")),
}


def converti(ctx: Contesto, origine: str, dest: str, model: str = "") -> dict:
    """From what was downloaded to the file the networks read, in 16 bits. `origine`: a PyTorch file, whole or in stretches, or Intel's."""
    if origine.endswith(".bin"):
        dati = np.memmap(origine, "<f2", "r")
        stato = {n: dati[o // 2:o // 2 + math.prod(forma)].reshape(forma) for n, (o, forma) in weights.sorgenti("drums").items()}
    else:
        f = weights.Ritaglio(Path(origine), weights.MEGA.tratti) if origine.endswith(".tratti") else Path(origine)
        stato = ckpt.leggi(f, nets.Mega.solo_queste if model == "mega" else lambda s: s)
    salva({n: mx.array(v.astype(np.float16) if v.dtype == np.float32 else v) for n, v in stato.items()}, Path(dest))
    return {}


def _finestra(chunk: int, passo: int) -> np.ndarray:
    """Peso di ogni campione del blocco: pieno al centro, in dissolvenza dove i blocchi si sovrappongono."""
    n = chunk - passo
    r = np.sin(np.linspace(0, np.pi / 2, n, endpoint=False, dtype=np.float32) + np.pi / 4 / n) ** 2
    w = np.ones(chunk, np.float32)
    w[:n], w[-n:] = r, np.minimum(w[-n:], r[::-1])
    return np.maximum(w, 1e-4)


class Blocchi:
    """Un brano (2, n) a 44,1 kHz a blocchi sovrapposti, da calcolare nell'ordine che serve.

    I blocchi sono il meno possibile e si dividono il brano in parti uguali: ciò che avanza va in sovrapposizione, non in silenzio.
    `tipo` float16 dimezza la memoria quando le tracce sono tante."""

    def __init__(self, net, x: np.ndarray, passo: int, tipo=np.float32):
        self.net, self.n, self.chunk = net, x.shape[1], net.chunk
        self.margine = min(MARGINE, max(0, self.n - 1))             # riflesso: anche l'inizio e la fine si calcolano con contesto dai due lati
        lungo = self.n + 2 * self.margine
        quanti = 1 + max(0, -(-(lungo - self.chunk) // passo))
        self.inizi = np.linspace(0, max(0, lungo - self.chunk), quanti).round().astype(int).tolist()
        self.p = np.pad(x, ((0, 0), (self.margine, self.margine)), mode="reflect")
        self.p = np.pad(self.p, ((0, 0), (0, max(0, self.chunk - lungo))))
        self.w = _finestra(self.chunk, max(np.diff(self.inizi), default=passo))
        self.out = np.zeros((len(net.stems), 2, self.p.shape[1]), tipo)
        self.peso = np.zeros(self.p.shape[1], np.float32)

    def calcola(self, quali: Iterable[int], fatto: Callable[[], None] = lambda: None) -> None:
        """Mentre la GPU fa un blocco, la CPU somma quello prima: nessuno dei due aspetta."""
        prima = None
        for i in (*quali, None):
            y = None
            if i is not None:
                fatto()
                blocco = self.p[:, self.inizi[i]:self.inizi[i] + self.chunk]
                if np.abs(blocco).max() > 1e-5:
                    y = self.net(mx.array(blocco))
                    mx.async_eval(y)
            if prima:
                s = self.inizi[prima[0]]
                self.peso[s:s + self.chunk] += self.w
                if prima[1] is not None:
                    self.out[:, :, s:s + self.chunk] += np.array(prima[1], copy=False) * self.w
            prima = None if i is None else (i, y)

    def pezzo(self, i: int) -> tuple[np.ndarray, np.ndarray]:
        """(brano, tracce) di un blocco già calcolato che non tocca altri calcolati."""
        qui = slice(self.inizi[i], self.inizi[i] + self.chunk)
        return self.p[:, qui], self.out[:, :, qui] / self.w

    def tratto(self, i: int, sr: int) -> tuple[int, int]:
        """Da dove a dove arriva un blocco nel brano, in campioni a `sr`."""
        return tuple(round(min(max(c - self.margine, 0), self.n) * sr / nets.SR) for c in (self.inizi[i], self.inizi[i] + self.chunk))

    def tracce(self) -> np.ndarray:
        """(tracce, 2, n), quando i blocchi ci sono tutti."""
        np.divide(self.out, np.maximum(self.peso, 1e-6), out=self.out, casting="same_kind")
        return np.nan_to_num(self.out[:, :, self.margine:self.margine + self.n], copy=False)


def separa_44k(net, x: np.ndarray, passo: int, ctx: Contesto | None = None, testo: str = "", da: float = 0.0, a: float = 1.0) -> np.ndarray:
    """x: (2, n) a 44,1 kHz -> (tracce, 2, n)."""
    b, fatti = Blocchi(net, x, passo), count()
    b.calcola(range(len(b.inizi)), lambda: ctx and ctx.avanza(da + (a - da) * next(fatti) / len(b.inizi), testo))
    return b.tracce()


def _modello(nome: str, pesi: str):
    if nome not in _modelli:
        _modelli.clear()  # uno alla volta: la memoria serve al resto del Mac
        mx.clear_cache()
        _modelli[nome] = _TIPI[nome][0]({k: v.astype(mx.float32) if v.dtype == mx.float16 else v for k, v in mx.load(pesi).items()})
    return _modelli[nome]


def separa(ctx: Contesto, model: str, audio: str, frame: int, nomi: list[str], pesi: str) -> dict:
    """`audio`: memoria comune (tracce, frame, 2) nell'ordine di `nomi`; il mix arriva nel posto del residuo, le tracce tornano ognuna nel suo."""
    _, passo, resto, testo = _TIPI[model]
    testo = lang.t(testo)
    ctx.avanza(0.0, testo)
    voci = dict(zip(nomi, np.frombuffer(condivisa(audio, len(nomi) * frame * 8), np.float32).reshape(len(nomi), frame, 2)))
    mix = voci[resto]
    net = _modello(model, pesi)
    x = soxr.resample(mix, 48_000, nets.SR, "VHQ").T
    ctx.controlla()
    y = separa_44k(net, np.ascontiguousarray(x), passo, ctx, testo, 0.02, 0.95)
    mx.clear_cache()  # prima di rifinire: i due picchi di memoria non si sommano
    ctx.avanza(0.95, lang.t("Refining the tracks"))

    def torna(i: int) -> None:
        if net.stems[i] != resto:
            s, v = soxr.resample(y[i].T, nets.SR, 48_000, "VHQ")[:frame], voci[net.stems[i]]
            v[:len(s)], v[len(s):] = s, 0

    with ThreadPoolExecutor(min(3, int(os.environ.get("PLAK_THREADS", 4)))) as pool:
        list(pool.map(torna, range(len(net.stems))))
    altre = [voci[n] for n in net.stems if n != resto]
    for i in range(0, frame, 1 << 18):
        mix[i:i + (1 << 18)] -= np.sum([v[i:i + (1 << 18)] for v in altre], axis=0, dtype=np.float32)
    return {"piccoGB": round(mx.get_peak_memory() / 1e9, 2)}


def riconosci(ctx: Contesto, audio: str, frame: int, nomi: list[str], pesi: str, a_fondo: bool = False) -> dict:
    """`audio`: memoria comune (posti, frame, 2) nell'ordine di `nomi`: piano, guitar e other arrivano pieni (o muti), gli altri posti sono per ciò che si trova.
    Ritorna {posto: nome} di ciò che c'è alla fine; la somma dei posti resta quella di partenza.

    Prima un blocco su tre: se lì c'è uno strumento solo, o niente che si capisca, dividere non cambierebbe l'audio e ci si ferma,
    a meno che nei tratti saltati l'orecchio senta uno strumento nuovo. `a_fondo` li fa tutti."""
    voci = dict(zip(nomi, np.frombuffer(condivisa(audio, len(nomi) * frame * 8), np.float32).reshape(len(nomi), frame, 2)))
    testo = lang.t(_TIPI["mega"][3])
    ctx.avanza(0.0, testo)
    trovati = strumenti.conferma(voci)
    if not strumenti.vale_la_pena(voci):
        return trovati
    x = np.ascontiguousarray(soxr.resample(voci["other"], 48_000, nets.SR, "VHQ").T)
    net = _modello("mega", pesi)
    b, fatti = Blocchi(net, x, _TIPI["mega"][1], np.float16), count()
    primi = [] if a_fondo else range(0, len(b.inizi), 3)
    passo = lambda: ctx.avanza(0.05 + 0.85 * next(fatti) / len(b.inizi), testo)  # noqa: E731
    if primi:
        b.calcola(primi, passo)
        e = [strumenti.energie(p, strumenti.famiglie(dict(zip(net.stems, y)))) for p, y in map(b.pezzo, primi)]
        prese = strumenti.basta(list(strumenti.FAMIGLIE), tuple(np.concatenate(v) for v in zip(*e)))
        if prese and strumenti.sorpresa(voci["other"], [b.tratto(i, 48_000) for i in primi], ctx.controlla):
            prese = None
        if prese is not None:
            return trovati | (strumenti.nomina(voci, prese[0]) if prese else {})
    b.calcola([i for i in range(len(b.inizi)) if i not in primi], passo)
    mx.clear_cache()
    return trovati | strumenti.assegna(voci, x, dict(zip(net.stems, b.tracce())), ctx.controlla)


if __name__ == "__main__":
    mx.set_cache_limit(512 << 20)  # stesso risultato e metà memoria che con 3 GB, un decimo di tempo in più
    servi({"separa": separa, "riconosci": riconosci, "converti": converti}, quiete=30)
