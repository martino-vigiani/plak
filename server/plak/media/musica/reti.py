"""Le reti dell'analisi. Dentro ogni funzione `w` sono i pesi di quel pezzo, `p` il prefisso del nome.

L'encoder lavora in float16: contro i conti esatti sbaglia un quarto del bfloat16 in cui girava con PyTorch, e costa uguale.
Its large matrices are in 8 bits: on seven songs that moves its output by -41 dB, ten less than turning the song down by half a decibel does.
Le teste lavorano in float32."""
from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import mlx.core as mx
import numpy as np

from ..nets import stft
from ..weights import Ritaglio
from . import nativo

FPS = 25                              # frame al secondo delle uscite
STATI, LARGO = 25, 1024
GRUPPI = ((0, 9), (9, 17), (17, 25))  # strati bassi, medi, alti: le tre medie che leggono sezioni e tonalità
PEZZO, CONTESTO = 1500, 375           # le reti ricorrenti vanno a pezzi di 60 s con 15 s di contesto per lato

GRUPPO = 64                           # weights that share one scale, in the 8-bit matrices

Pesi = dict[str, mx.array]


def sotto(w: Pesi, p: str) -> Pesi:
    return {k[len(p):]: v for k, v in w.items() if k.startswith(p)}


def _per(w: Pesi, p: str, x: mx.array) -> mx.array:
    """x times the matrix `p`. The encoder's large ones are stored in 8 bits, and are used as they are."""
    if p + ".scales" in w:
        return mx.quantized_matmul(x, w[p + ".weight"], w[p + ".scales"], w[p + ".biases"], transpose=True, group_size=GRUPPO, bits=8)
    return x @ w[p + ".weight"].T


def _lin(w: Pesi, p: str, x: mx.array) -> mx.array:
    if p + ".scales" in w:
        return _per(w, p, x) + w[p + ".bias"]
    return mx.addmm(w[p + ".bias"], x, w[p + ".weight"].T)


def _norma(w: Pesi, p: str, x: mx.array, eps: float = 1e-5) -> mx.array:
    return mx.fast.layer_norm(x, w[p + ".weight"], w[p + ".bias"], eps)


def _gelu(x: mx.array) -> mx.array:
    y = x.astype(mx.float32)
    return (y * (0.5 * (1 + mx.erf(y * 0.7071067811865476)))).astype(x.dtype)


def _conv(w: Pesi, p: str, x: mx.array, **k) -> mx.array:
    y = mx.conv1d(x, w[p + ".weight"], **k)
    return y + w[p + ".bias"] if p + ".bias" in w else y


# --- MERT: dall'audio a 25 stati al secondo --------------------------------------------------------

def _mel(w: Pesi, x: mx.array) -> mx.array:
    s = mx.abs(stft(x[None], 2048, 240, w["window"])[0]) ** 2
    m = 10 * mx.log10(mx.maximum(s @ w["mel_fb"], 1e-10))[:-1]
    return (m - w["mel_mean"]) / mx.maximum(w["mel_std"], 1e-5)


def _convnext(w: Pesi, x: mx.array) -> mx.array:
    y = _conv(w, "depthwise", x[None], padding=3, groups=x.shape[-1])[0]
    y = _gelu(_lin(w, "fc1", _norma(w, "norm", y, 1e-6)))
    f = y.astype(mx.float32)
    n = mx.sqrt(mx.sum(f * f, 0, keepdims=True))
    y = w["grn_gamma"] * (y * (n / (mx.mean(n, -1, keepdims=True) + 1e-6)).astype(y.dtype)) + w["grn_beta"] + y
    return x + _lin(w, "fc2", y)


def _giri(frame: int, dtype, dim: int = 64) -> tuple[mx.array, mx.array]:
    """Coseni e seni delle posizioni, arrotondati in bfloat16 come nell'addestramento: con gli angoli esatti il modello si perde."""
    bf = lambda a: a.astype(mx.bfloat16).astype(mx.float32)  # noqa: E731
    freq = mx.array(1.0 / (np.float32(10_000.0) ** (np.arange(0, dim, 2, dtype=np.float32) / dim)), mx.float32)
    a = bf(bf(mx.arange(frame, dtype=mx.float32))[:, None] * bf(freq)[None])
    a = mx.concatenate([a, a], -1)
    return mx.cos(a).astype(dtype), mx.sin(a).astype(dtype)


def _conformer(w: Pesi, x: mx.array, cos: mx.array, sin: mx.array) -> mx.array:
    ff = lambda p, h: _lin(w, p + ".fc2", _gelu(_lin(w, p + ".fc1", h)))  # noqa: E731
    x = x + 0.5 * ff("ffn1", _norma(w, "ffn1_norm", x))
    h = _norma(w, "attn_norm", x)
    q, k, v = (_lin(w, f"attn.{n}", h).reshape(len(x), 16, 64).swapaxes(0, 1) for n in "qkv")
    gira = lambda t: t * cos + mx.concatenate([-t[..., 32:], t[..., :32]], -1) * sin  # noqa: E731
    y = mx.fast.scaled_dot_product_attention(gira(q)[None], gira(k)[None], v[None], scale=0.125)[0]
    x = _lin(w, "attn.out", y.swapaxes(0, 1).reshape(x.shape)) + x
    a, b = mx.split(_per(w, "conv.pointwise_in", _norma(w, "conv.norm", x)), 2, -1)
    h = _conv(w, "conv.depthwise", (a * mx.sigmoid(b))[None], padding=15, groups=LARGO)[0]
    x = _per(w, "conv.pointwise_out", _gelu(_norma(w, "conv.depthwise_norm", h))) + x
    x = x + 0.5 * ff("ffn2", _norma(w, "ffn2_norm", x))
    return _norma(w, "final_norm", x)


class Encoder:
    def __init__(self, w: Pesi):
        self.w = sotto(w, "frontend.")
        self.dtype = w["layers.0.attn.q.bias"].dtype
        self.stadi = [([sotto(w, f"stages.{s}.layers.{i}.") for i in range(n)], sotto(w, f"stages.{s}.")) for s, n in enumerate((3, 4, 5))]
        self.strati = [sotto(w, f"layers.{i}.") for i in range(STATI - 1)]
        self._convnext, self._conformer = mx.compile(_convnext), mx.compile(_conformer)

    def __call__(self, audio: mx.array, miscele: mx.array, passo: Callable[[], None] = lambda: None) -> mx.array:
        """Mono a 24 kHz -> (miscele, frame, 1024) float32: somme dei 25 stati coi pesi `miscele` (n, 25), senza tenerli tutti."""
        x = _mel(self.w, audio).astype(self.dtype)
        for s, (strati, w) in enumerate(self.stadi):
            if s:
                x = _conv(w, "down_conv", _norma(w, "down_norm", x, 1e-6)[None], stride=2)[0]
            for w in strati:
                x = self._convnext(w, x)
        cos, sin = _giri(len(x), self.dtype)
        somma = lambda i, x: miscele[:, i, None, None] * x.astype(mx.float32)  # noqa: E731
        out = somma(0, x)
        for i, w in enumerate(self.strati):
            x = self._conformer(w, x, cos, sin)
            out = out + somma(i + 1, x)
            mx.eval(x, out)
            passo()
        return out


# --- teste: beat, melodia, accordi di massima -------------------------------------------------------

def _gru(w: dict[str, np.ndarray], x: np.ndarray, fili: ThreadPoolExecutor) -> np.ndarray:
    """Due strati nei due versi, a pezzi col contesto. Un passo alla volta: è lavoro da CPU, sulla GPU costa cento volte tanto."""
    n = len(x)
    pezzi = [(s, max(s - CONTESTO, 0), min(s + PEZZO + CONTESTO, n)) for s in range(0, n, PEZZO)] if n > PEZZO + 2 * CONTESTO else [(0, 0, n)]

    def strato(x: np.ndarray, i: int) -> np.ndarray:
        return np.concatenate(list(fili.map(lambda v: nativo.gru(x, *(w[f"rnn.{k}_l{i}{v}"] for k in ("weight_ih", "weight_hh", "bias_ih", "bias_hh")), bool(v)),
                                            ("", "_reverse"))), 1)

    out = np.empty_like(x)
    for s, da, a in pezzi:
        y = strato(strato(x[da:a], 0), 1)
        fine = min(s + PEZZO, n)
        out[s:fine] = y[s - da:fine - da]
    return out


class Testa:
    def __init__(self, w: Pesi):
        self.w = w
        self.rnn = {k: np.array(v) for k, v in w.items() if k.startswith("rnn.")}
        self.miscele = mx.softmax(w["mix"].reshape(-1, STATI), -1)

    def __call__(self, stati: mx.array, fili: ThreadPoolExecutor) -> Callable[[str], mx.array]:
        """(miscele, frame, 1024) -> una funzione che dà le uscite per nome."""
        w = self.w
        x = _gelu(_lin(w, "inp", mx.concatenate([_norma(w, "norm", s) for s in stati], -1)))
        for i in (0, 1):
            x = x + _gelu(_conv(w, f"convs.{i}", x[None], padding=4, groups=x.shape[-1] // 32)[0])
        y = mx.array(_gru(self.rnn, np.array(x), fili))
        return lambda nome: _lin(w, nome, y)


# --- sezioni e tonalità, dai beat -------------------------------------------------------------------

def _blocco(w: Pesi, p: str, x: mx.array) -> mx.array:
    """(b, n, c): convoluzione nel tempo canale per canale, poi due strati pieni."""
    k = w[p + "depth.weight"].shape[1]
    y = _conv(w, p + "depth", _norma(w, p + "norm", x), padding=k // 2, groups=x.shape[-1])
    return x + _lin(w, p + "out", _gelu(_lin(w, p + "point", y)))


def _coseno(x: mx.array) -> mx.array:
    x = x / mx.maximum(mx.linalg.norm(x, axis=-1, keepdims=True), 1e-12)
    return x @ x.T


def battute(w: Pesi, d: dict[str, np.ndarray]) -> mx.array:
    """Un vettore per battuta, dai dati dei beat (vedi `forma.ingressi`)."""
    m = {k: mx.array(v) for k, v in d.items()}
    n = len(d["bar_beats"])
    x = sum(_lin(w, f"states.{g}.1", _norma(w, f"states.{g}.0", m["states"][:, g])) for g in range(3))
    x = x + _lin(w, "melody", mx.concatenate([m["melody"].reshape(len(x), -1), m["vocal"][:, None]], -1))
    if "chord.weight" in w:
        x = x + _lin(w, "chord", m["chord"])
    x = x + w["beat_position.weight"][mx.minimum(m["beat_position"], 15)]
    for i in (0, 1):
        x = _blocco(w, f"beat_layers.{i}.", x[None])[0]
    medie = m["medie"] @ x
    dove = mx.arange(n) / n
    onde = mx.stack([f(math.pi * k * dove) for k in (1, 2, 4, 8) for f in (mx.sin, mx.cos)], -1)
    y = medie + w["bar_beats.weight"][mx.minimum(m["bar_beats"], 16)] + _lin(w, "song_position", onde)
    distanza = mx.clip(mx.arange(n)[None] - mx.arange(n)[:, None], -64, 64) + 64
    simili = mx.stack([_coseno(m["bar_melody"]), _coseno(medie)]) if "similar" in w else None
    for i in range(4):
        p = f"bar_layers.{i}."
        bias = w["distance"][i][:, distanza]
        if simili is not None:
            bias = bias + mx.tensordot(w["similar"][i], simili, 1)
        q, k, v = _lin(w, p + "qkv", _norma(w, p + "norm1", y)).reshape(n, 3, 4, -1).transpose(1, 2, 0, 3)
        h = mx.fast.scaled_dot_product_attention(q[None], k[None], v[None], scale=q.shape[-1] ** -0.5, mask=bias[None])[0]
        y = y + _lin(w, p + "proj", h.swapaxes(0, 1).reshape(n, -1))
        y = y + _lin(w, p + "ff.3", _gelu(_lin(w, p + "ff.0", _norma(w, p + "norm2", y))))
    return _norma(w, "norm", y)


def tonalita_vicina(w: Pesi, d: dict[str, np.ndarray]) -> mx.array:
    """(battute, 108): modo per tonica, guardando accordi e melodia intorno. Le note si leggono da ognuna delle 12 toniche."""
    x = _blocchi(w, "beat_layers.", _lin(w, "input", mx.array(d["da_ogni_tonica"])) + w["beat_position.weight"][mx.array(np.minimum(d["beat_position"], 15))], 3)
    y = _blocchi(w, "bar_layers.", mx.array(d["medie"]) @ x, 1)
    return _lin(w, "head.1", _norma(w, "head.0", y)).transpose(1, 2, 0).reshape(y.shape[1], -1)


def _blocchi(w: Pesi, p: str, x: mx.array, n: int) -> mx.array:
    for i in range(n):
        x = _blocco(w, f"{p}{i}.", x)
    return x


# --- accordi ----------------------------------------------------------------------------------------

ACCORDI_SR, ACCORDI_HOP = 25_600, 512
TONI, PER_OTTAVA = 312, 36            # da La0, un terzo di semitono l'uno
_QUANTI = 320                         # quelli sotto la metà della frequenza di campionamento, armoniche comprese


def _nuclei() -> list[tuple[mx.array, mx.array]]:
    """Per ogni ottava, dall'alto: finestra e filtri (1 + n/2 frequenze, toni) come coppia reale-immaginaria affiancata."""
    q = 0.475 / (2 ** (1 / PER_OTTAVA) - 1)
    f = 27.5 * 2.0 ** (np.arange(_QUANTI) / PER_OTTAVA)
    out, sr = [], float(ACCORDI_SR)
    for i in range(math.ceil(_QUANTI / PER_OTTAVA)):
        ottava = f[max(0, _QUANTI - (i + 1) * PER_OTTAVA):_QUANTI - i * PER_OTTAVA]
        n = 2 ** math.ceil(math.log2(q * sr / ottava[0]))
        hann = lambda m: (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(m) / m)).astype(np.float32)  # noqa: E731
        righe = np.zeros((len(ottava), n), np.complex64)
        for r, fr in zip(righe, ottava):
            m = math.ceil(min(q * sr / fr, n))
            atomo = hann(m) * np.exp(2j * np.pi * fr * np.arange(m, dtype=np.float32) / sr)
            r[(n - m) // 2:(n - m) // 2 + m] = atomo / np.abs(atomo).sum()
        k = np.fft.fft(righe)[:, :n // 2 + 1].T.astype(np.complex64)
        out.append((mx.array(hann(n)), mx.array(np.block([[k.real, k.imag], [-k.imag, k.real]]))))
        sr /= 2
    return out


def _tipo(x: mx.array) -> mx.array:
    """Media zero e varianza uno su tutta la finestra."""
    return (x - mx.mean(x)) / mx.maximum(mx.std(x, ddof=1), 1e-8)


class Accordi:
    def __init__(self, w: Pesi, dtype=mx.float16):
        import scipy.signal

        self.dtype = dtype
        self.w = {k: v.astype(dtype) for k, v in w.items()}
        self.nuclei = _nuclei()
        self.fir = mx.array(scipy.signal.firwin(65, ACCORDI_SR / 4, fs=ACCORDI_SR, window=("kaiser", 5.0)).astype(np.float32)).reshape(1, 65, 1)
        posto = np.clip(np.arange(TONI)[None] + PER_OTTAVA * np.log2(np.arange(1, 6))[:, None], 0, None).astype(np.float32)
        sotto_ = np.floor(posto).astype(np.int32)
        self.sotto, self.sopra, self.quota = mx.array(sotto_), mx.array(sotto_ + 1), mx.array(posto - sotto_)
        nota = np.arange(21, 109, dtype=np.float32)
        a = 2 * np.pi * nota / 12
        w = self.w
        tasti = _lin(w, "notes.pitch_query.mlp.2", _gelu(_lin(w, "notes.pitch_query.mlp.0", mx.array(np.stack([nota / 128, np.sin(a), np.cos(a), np.ones(88)], -1), dtype))))
        self.tasti = tasti + w["notes.types"][1]
        self._rete = mx.compile(self._corpo)

    def _spettro(self, x: mx.array) -> mx.array:
        """(2, campioni) -> (frame, toni, 15): cinque armoniche e l'attacco per canale, più tre misure di quanto suona largo."""
        frame = math.ceil(x.shape[1] / ACCORDI_HOP)
        ottave = []
        for i, (finestra, nucleo) in enumerate(self.nuclei):
            s = stft(x, len(finestra), ACCORDI_HOP >> i, finestra)[:, :frame]
            y = mx.concatenate([s.real, s.imag], -1) @ nucleo
            ottave.append(y.reshape(*y.shape[:2], 2, -1))
            if i < len(self.nuclei) - 1:
                x = mx.conv1d(x[..., None], self.fir, stride=2, padding=32)[..., 0]
        z = mx.concatenate(ottave[::-1], -1)                       # (2, frame, re/im, toni)
        re, im = z[:, :, 0], z[:, :, 1]
        modulo = mx.sqrt(re * re + im * im)
        largo = mx.pad(modulo, [(0, 0), (0, 0), (0, int(self.sopra.max().item()) + 1 - _QUANTI)])
        arm = largo[..., self.sotto] + self.quota * (largo[..., self.sopra] - largo[..., self.sotto])  # (2, frame, 5, toni)
        canali = [_tipo(arm).transpose(0, 2, 1, 3).reshape(10, frame, TONI)]
        re, im, modulo = re[..., :TONI], im[..., :TONI], modulo[..., :TONI]
        giro = mx.abs(mx.arctan2(im[:, 1:] * re[:, :-1] - re[:, 1:] * im[:, :-1], re[:, 1:] * re[:, :-1] + im[:, 1:] * im[:, :-1]))
        canali.append(_tipo(mx.pad(giro * modulo[:, 1:], [(0, 0), (1, 0), (0, 0)])))
        c_re, c_im = re[0] * re[1] + im[0] * im[1], im[0] * re[1] - re[0] * im[1]
        forza = mx.sqrt(c_re * c_re + c_im * c_im)
        peso = mx.minimum(mx.log1p(forza / mx.maximum(mx.mean(forza), 1e-12)), 4.0) / 4
        fondo = 1e-2 * mx.maximum(mx.mean(modulo[0] + modulo[1]), 1e-12)
        lato = mx.clip(mx.log((modulo[0] + fondo) / (modulo[1] + fondo)), -3, 3) / 3 * (peso > 0)
        unita = mx.maximum(forza, 1e-12)
        canali.append(mx.stack([c_im / unita * peso, c_re / unita * peso, lato]))
        return mx.concatenate(canali).transpose(1, 2, 0)

    def _gruppi(self, p: str, x: mx.array, n: int) -> mx.array:
        """GroupNorm: statistiche in float32 su tempo e frequenza, `n` gruppi di canali."""
        b, t, f, c = x.shape
        y = x.astype(mx.float32).reshape(b, t, f, n, c // n)
        m = mx.mean(y, (1, 2, 4), keepdims=True)
        y = ((y - m) * mx.rsqrt(mx.var(y, (1, 2, 4), keepdims=True) + 1e-5)).reshape(b, t, f, c)
        return (y * self.w[p + ".weight"] + self.w[p + ".bias"]).astype(x.dtype)

    def _c2(self, p: str, x: mx.array, **k) -> mx.array:
        return mx.conv2d(x, self.w[p + ".weight"], **k) + self.w[p + ".bias"]

    def _strato(self, p: str, x: mx.array) -> mx.array:
        w, (b, n, d) = self.w, x.shape
        h = mx.fast.rms_norm(x, w[p + "attention.norm.gamma"], 1e-6)
        q, k, v = (t.reshape(b, n, 8, 32).swapaxes(1, 2) for t in mx.split(_lin(w, p + "attention.qkv", h), 3, -1))
        q, k = (mx.fast.rope(t, 32, traditional=True, base=10_000.0, scale=1.0, offset=0) for t in (q, k))
        y = mx.fast.scaled_dot_product_attention(q, k, v, scale=32 ** -0.5) * mx.sigmoid(_lin(w, p + "attention.gates", h)).swapaxes(1, 2)[..., None]
        x = x + _lin(w, p + "attention.out", y.swapaxes(1, 2).reshape(b, n, d))
        return x + _lin(w, p + "ffn.4", _gelu(_lin(w, p + "ffn.1", mx.fast.rms_norm(x, w[p + "ffn.0.gamma"], 1e-6))))

    def _corpo(self, spec: mx.array, beat: mx.array, chiavi: mx.array) -> mx.array:
        w, p = self.w, "notes.stem."
        x = _gelu(self._c2(p + "conv1", spec[None], padding=3) + w[p + "freq_embed"])
        x = _gelu(self._c2(p + "conv2", x, padding=2))
        for i, passo in ((1, (2, 1)), (2, 2), (3, 2)):
            x = _gelu(self._gruppi(f"{p}block{i}.1", self._c2(f"{p}block{i}.0", x, stride=passo, padding=1), 4))
        x = self._gruppi(p + "block4.1", self._c2(p + "block4.0", x, padding=1), 4)
        for i in range(4):
            q, h = f"notes.stem_extra.{i}.net.", x
            for a, b in ((0, 2), (3, 5)):
                h = self._c2(f"{q}{b}", _gelu(self._gruppi(f"{q}{a}", h, 8)), padding=1)
            x = x + h
        x = x[0]                                                   # (tempo, bande, 256), un tempo ogni 160 ms
        t, d = x.shape[0], x.shape[-1]
        quattro = lambda nome, v: mx.addmm(w[nome + ".bias"], v.reshape(t, -1), w[nome + ".weight"].T)[:, None]  # noqa: E731
        ovunque = lambda v: mx.broadcast_to(v[None], (t, *v.shape))  # noqa: E731
        x = mx.concatenate([x + w["notes.types"][0], ovunque(self.tasti), quattro("key_in", chiavi) + w["types"][0],
                            quattro("beat_in", beat) + w["types"][1], ovunque(w["chord_token"] + w["types"][2])], 1)
        for i in range(6):
            x = self._strato(f"notes.row_layers.{i}.", x)
            x = self._strato(f"notes.time_layers.{i}.", x.swapaxes(0, 1)).swapaxes(0, 1)
        x = _lin(w, "merge", mx.fast.rms_norm(x[:, -4:], w["notes.norm.gamma"], 1e-6).reshape(t, -1))
        g = (x @ w["up.weight"]).reshape(4 * t, d) + w["up.bias"]   # quattro frame da ogni tempo
        g = g + _lin(w, "adapter.4", _gelu(_lin(w, "adapter.1", _norma(w, "adapter.0", g))))
        return _lin(w, "out", g).astype(mx.float32)

    def __call__(self, audio: mx.array, beat: np.ndarray, chiavi: np.ndarray) -> tuple[mx.array, mx.array, mx.array]:
        """(2, campioni) a 25,6 kHz, beat (frame, 11), tonalità (frame, 25) -> probabilità a 25 Hz: accordo (745), basso (13), cambio."""
        spec = self._spettro(audio)
        mx.eval(spec)
        t = math.ceil(spec.shape[0] / 8)
        pieno = lambda v: mx.array(np.pad(v, ((0, 4 * t - len(v)), (0, 0))), self.dtype)  # noqa: E731
        y = self._rete(spec.astype(self.dtype), pieno(beat), pieno(chiavi))[:len(beat)]
        return mx.softmax(y[:, 38:783], -1), mx.softmax(y[:, 13:26], -1), mx.sigmoid(y[:, 783])


def converti(encoder: Pesi, teste: dict[str, Pesi], dtype=mx.float16) -> Pesi:
    """I pesi com'escono da PyTorch, nella disposizione di queste reti e senza ciò che non serve. L'encoder passa in float16."""
    out = {}
    for k, v in encoder.items():
        if k.startswith("encoder."):
            k = k.removeprefix("encoder.")
            if v.ndim == 3:
                v = v[..., 0] if "pointwise" in k else v.swapaxes(1, 2)
            out["encoder." + k] = v.astype(dtype) if k.startswith(("stages.", "layers.")) else v
    for nome, w in teste.items():
        for k, v in w.items():
            if k in ("key_in.weight", "beat_in.weight"):           # passo uguale alla larghezza: è uno strato pieno su quattro frame
                v = v.swapaxes(1, 2).reshape(len(v), -1)
            elif k == "up.weight":                                 # (entra, esce, 4) -> (entra, 4 * esce)
                v = v.swapaxes(1, 2).reshape(len(v), -1)
            elif k.endswith("freq_embed"):
                v = v.transpose(0, 2, 3, 1)
            elif v.ndim == 3 and ("conv" in k or "depth" in k):
                v = v.swapaxes(1, 2)
            elif v.ndim == 4:
                v = v.transpose(0, 2, 3, 1)
            out[f"{nome}.{k}"] = v
    return out


def stringi(w: Pesi) -> Pesi:
    """As they are kept on the disk: the encoder's large matrices in 8 bits with a scale every `GRUPPO` weights, the heads in 16."""
    out = {}
    for k, v in w.items():
        if k.startswith("encoder.layers.") and v.ndim == 2 and v.dtype == mx.float16 and k.endswith(".weight") and k[:-6] + "scales" not in w:
            out[k], out[k[:-6] + "scales"], out[k[:-6] + "biases"] = mx.quantize(v, group_size=GRUPPO, bits=8)
        else:
            out[k] = v.astype(mx.float16) if v.dtype == mx.float32 and not k.startswith(("encoder.", "conta.")) else v
    return out


# The encoder as others publish it for MLX: 8 bits, this same layout, other names.
_ALTRI_NOMI = [(re.compile(a), b) for a, b in (
    (r"^feature_extractor\.mel_scale\.fb$", "frontend.mel_fb"), (r"^feature_extractor\.(spectrogram\.)?", "frontend."),
    (r"^subsampling_module\.", "stages."), (r"\.resample_", ".down_"), (r"\.expand\.", ".fc1."), (r"\.project\.", ".fc2."), (r"\.grn\.weight", ".grn_gamma"), (r"\.grn\.bias", ".grn_beta"),
    (r"\.(k|q|v)(ey|uery|alue)_proj\.", r".\1."), (r"\.out_proj\.", ".out."), (r"conv_module\.layer_norm", "conv.norm"), (r"conv_module\.", "conv."),
    (r"(ffn\d)\.w_(\d)", r"\1.fc\2"), (r"_layer_norm\.", "_norm."))]


def da_mlx(path: Path, tratti: tuple[tuple[int, int], ...]) -> Pesi:
    """The encoder ready for `Encoder`, from the stretches that were downloaded."""
    tipi, out = {"F16": np.float16, "F32": np.float32, "U32": np.uint32}, {}
    with Ritaglio(path, tratti) as f:
        n = int.from_bytes(f.read(8), "little")
        indice = json.loads(_tutti(f, n))
        for k, t in indice.items():
            if not k.startswith("encoder."):
                continue
            a, b = t["data_offsets"]
            f.seek(8 + n + a)
            v = mx.array(np.frombuffer(_tutti(f, b - a), tipi[t["dtype"]]).reshape(t["shape"]))
            k = k.removeprefix("encoder.")
            for quale, come in _ALTRI_NOMI:
                k = quale.sub(come, k)
            if k.startswith("stages."):
                v = v.astype(mx.float16)
            out["encoder." + k] = v.reshape(-1) if ".grn_" in k else v
    return out


def _tutti(f, n: int) -> bytes:
    """`n` bytes, across the stretches."""
    pezzi = []
    while n:
        p = f.read(n)
        if not p:
            raise EOFError
        pezzi.append(p)
        n -= len(p)
    return b"".join(pezzi)
