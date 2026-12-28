"""Tamburi a mano per sintesi modale: tabla e taiko, che nessuna libreria libera di pregio copre.

Una pelle è una somma di modi smorzati. Sulla tabla il disco di pasta nera li rende quasi armonici (1:2:3:4:5), sul taiko
restano quelli di Bessel e la tensione della botta li fa scendere d'intonazione.
"""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfilt

from . import campioni as K

SR = 48_000

# tasti della tabla: a destra il dayan (acuto, in Re), a sinistra il bayan (grave)
TABLA = {60: "na", 62: "tin", 64: "tun", 65: "te", 67: "ti", 48: "ghe", 50: "ghe_su", 52: "ke", 72: "dha", 74: "dhin"}


def _t(s: float) -> np.ndarray:
    return np.arange(int(s * SR)) / SR


def _rumore(r, n, banda, tau):
    return sosfilt(butter(2, banda, "band", fs=SR, output="sos"), r.standard_normal(n)) * np.exp(-np.arange(n) / SR / tau)


def _modi(t, f, rapporti, livelli, tempi, scivolo=None, r=None):
    fase = np.cumsum(f * (scivolo if scivolo is not None else np.ones_like(t))) / SR
    return sum(a * np.sin(2 * np.pi * k * fase * (1 + (r.uniform(-.0008, .0008) if r is not None else 0))) * np.exp(-t / d)
               for k, a, d in zip(rapporti, livelli, tempi))


def tabla(colpo: str, r, forza: float) -> np.ndarray:
    re = 293.66
    t = _t(2.6)
    n = len(t)
    dito = _rumore(r, n, [1800, 9000], .0016) * (.55 + 1.1 * forza)  # su una tabla vera un quinto dell'attacco sta sopra i 3 kHz
    if colpo == "na":  # bordo: la fondamentale è spenta dall'anulare, restano gli armonici alti
        return _modi(t, re, (1, 2, 3, 4, 5, 6.04), (.05, .6, .75, .6, .5 * forza, .15 * forza), (.12, .75, .6, .45, .32, .12), r=r) + 1.3 * dito
    if colpo == "tin":
        return _modi(t, re, (1, 2, 3, 4, 5), (.14, .85, .5, .28, .2 * forza), (.25, .85, .55, .4, .26), r=r) + .6 * dito
    if colpo == "tun":  # a mano aperta: la fondamentale canta e scende appena
        return _modi(t, re, (1, 2, 3, 4), (1, .32, .16, .1), (.7, .5, .35, .22), 1 + .035 * np.exp(-t / .03), r) + .5 * dito
    if colpo in ("te", "ti"):
        k = 1.0 if colpo == "te" else 1.22
        return .5 * _modi(t, re * k * 1.15, (1, 1.52, 2.35, 3.4), (1, .7, .5, .3), (.022, .018, .014, .01), r=r) + 1.6 * _rumore(r, n, [500, 5200], .008)
    if colpo == "ke":
        return .6 * _modi(t, 150, (1, 1.6, 2.5), (1, .6, .4), (.025, .02, .012), r=r) + 1.8 * _rumore(r, n, [250, 2800], .011)
    su = .42 if colpo == "ghe_su" else .06  # il polso preme la pelle e l'intonazione sale
    sc = 1 + su * (1 - np.exp(-np.maximum(t - .05, 0) / .11)) + .22 * np.exp(-t / .012)
    return _modi(t, 88, (1, 2.02, 2.93, 4.1), (1, .3, .12, .06), (.62, .24, .1, .05), sc, r) + .5 * _rumore(r, n, [200, 2500], .006)


def taiko(r, forza: float) -> np.ndarray:
    t = _t(3.2)
    sc = 1 + (.05 + .16 * forza) * np.exp(-t / .045)
    bessel = (1, 1.594, 2.136, 2.296, 2.653, 2.918, 3.156, 3.5, 4.06, 4.6)
    liv = [1, .62, .42, .3, .3 * forza, .24 * forza, .2 * forza, .16 * forza, .1 * forza, .07 * forza]
    tempi = [.62, .34, .24, .2, .15, .12, .1, .085, .065, .05]
    corpo = _modi(t, 65.406, bessel, liv, tempi, sc, r)
    cassa = _modi(t, 142 + r.uniform(-3, 3), (1, 1.83, 2.9), (.22, .12, .06), (.16, .09, .05), r=r)  # il fusto di legno
    bacchetta = _rumore(r, len(t), [900, 1500 + 7000 * forza], .0045) * (.5 + 1.3 * forza) + _rumore(r, len(t), [90, 420], .03) * .8
    return corpo + cassa + bacchetta


def _pronto(x: np.ndarray, r, largo: float, livello: float) -> np.ndarray:
    """Porta a stereo con le prime riflessioni del legno e della stanza, chiude la coda e fissa il picco."""
    y = np.stack([x, x], 1)
    for c in (0, 1):
        for _ in range(7):
            d = int(r.uniform(.0025, .024) * SR)
            y[d:, c] += largo * r.choice((-1, 1)) * r.uniform(.3, 1) * x[:-d]
    y = y.astype(np.float32)
    y = y[: K.coda(y, SR, -64)]
    n = min(2400, len(y) // 4)
    y[-n:] *= np.linspace(1, 0, n, dtype=np.float32)[:, None] ** 2
    y[:24] *= np.linspace(0, 1, 24, dtype=np.float32)[:, None]
    return y * livello / np.abs(y).max()


STRATI = ((0, 55, .3), (56, 92, .65), (93, 127, 1.0))


def costruisci(p: K.Pacco) -> None:
    livelli = {"na": .8, "tin": .7, "tun": .85, "te": .55, "ti": .5, "ke": .6, "ghe": 1, "ghe_su": 1, "dha": 1, "dhin": 1}
    reg = []
    base = {"tr": 1.0, "g": 1.0, "pan": 0.0, "vt": .8, "a": .0005, "h": 0, "d": 0, "s": 1, "r": .06, "un": True}
    for tasto, colpo in TABLA.items():
        for lv, hv, forza in STRATI:
            for g in range(3):
                r = np.random.default_rng([tasto, lv, g])
                if colpo in ("dha", "dhin"):  # le due mani insieme
                    x = .9 * tabla("ghe", r, forza) + tabla("na" if colpo == "dha" else "tin", r, forza)
                else:
                    x = tabla(colpo, r, forza)
                c = p.campione(_pronto(x, r, .1, livelli[colpo]), SR)
                reg.append({"c": c, "lo": tasto, "hi": tasto, "lv": lv, "hv": hv, "root": tasto, "rr": [g + 1, 3], **base})
    p.strumenti["world.tabla"] = {"regioni": reg, "lo": min(TABLA), "hi": max(TABLA)}
    reg = []
    for lv, hv, forza in STRATI:
        for g in range(3):
            r = np.random.default_rng([777, lv, g])
            c = p.campione(_pronto(taiko(r, forza), r, .16, 1.0), SR)
            reg.append({"c": c, "lo": 24, "hi": 72, "lv": lv, "hv": hv, "root": 36, "rr": [g + 1, 3], **base})
    p.strumenti["world.taiko"] = {"regioni": reg, "lo": 24, "hi": 72}
    print("  world.tabla, world.taiko", flush=True)
