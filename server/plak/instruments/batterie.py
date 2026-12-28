"""Batterie elettroniche sintetizzate (808, 909, trap, house, lo-fi, anni '80), con mappa GM.

Ogni colpo nasce a 384 kHz e scende a 48 kHz con soxr VHQ: niente aliasing nelle onde quadre dei piatti.
"""
from __future__ import annotations

import numpy as np
import soxr
from scipy.signal import butter, sosfilt

from plak.core.lang import t
from . import campioni as K

OS = 384_000
SR = 48_000

# mappa GM: nota -> pezzo
GM = {35: "cassa2", 36: "cassa", 37: "bordo", 38: "rullante", 39: "clap", 40: "rullante2", 41: "tom1", 42: "chiuso", 43: "tom1", 44: "chiuso",  # it
      45: "tom2", 46: "aperto", 47: "tom2", 48: "tom3", 49: "crash", 50: "tom3", 51: "ride", 53: "campana", 54: "tamburello", 56: "campanaccio",
      57: "crash", 59: "ride", 62: "conga3", 63: "conga2", 64: "conga1", 69: "shaker", 70: "shaker", 75: "claves"}
TRASPOSTI = {41: -2, 45: -1, 48: -1}


def _t(s: float) -> np.ndarray:
    return np.arange(int(s * OS)) / OS


def _filtro(x, tipo, f, ordine=2):
    return sosfilt(butter(ordine, f, tipo, fs=OS, output="sos"), x)


def _fase(freq: np.ndarray) -> np.ndarray:
    return 2 * np.pi * np.cumsum(freq) / OS


def _satura(x, d):
    return np.tanh(x * (1 + 4 * d)) / np.tanh(1 + 4 * d) if d else x


def cassa(r, f=48, salto=180, tp=.018, dur=.5, click=.3, drive=.1, attacco=4000, corpo2=0.0):
    t = _t(dur * 2.6)
    s = np.sin(_fase(f + salto * np.exp(-t / tp) + salto * .35 * np.exp(-t / (tp * 4))))
    e = np.exp(-t / (dur * .42))
    x = s * e + corpo2 * np.sin(_fase(f * 2 + salto * np.exp(-t / tp))) * np.exp(-t / .06)
    x = _satura(x, drive)
    c = _filtro(r.standard_normal(len(t)), "low", attacco) * np.exp(-t / .0022) + _filtro(np.exp(-t / .0004), "low", 9000) * .8
    return x + click * c


def rullante(r, f=185, tono=.5, dur=.18, hp=1200, lp=11000, drive=.1, crepa=.3, forza=1.0):
    t = _t(dur * 4)
    corpo = np.sin(_fase(f + 60 * np.exp(-t / .012))) * np.exp(-t / (dur * .45)) + .6 * np.sin(_fase(f * 1.78 + 40 * np.exp(-t / .01))) * np.exp(-t / (dur * .3))
    n = _filtro(_filtro(r.standard_normal(len(t)), "high", hp), "low", min(lp * (.55 + .45 * forza), 20000))
    n *= .55 * np.exp(-t / (dur * .5)) + .45 * np.exp(-t / .012)
    scatto = _filtro(r.standard_normal(len(t)), "band", [2500, 9000]) * np.exp(-t / .0035)
    return _satura(tono * corpo + (1 - tono) * 1.5 * n + crepa * scatto, drive)


def clap(r, dur=.16, f=(900, 3400)):
    t = _t(dur * 4)
    e = np.zeros_like(t)
    for k, d in enumerate((0, .0105, .0215, .032)):
        u = t - d - r.uniform(-.0008, .0008)
        e += (u >= 0) * np.exp(-np.maximum(u, 0) / (.0035 if k < 3 else dur * .42)) * (.85 if k < 3 else 1)
    n = r.standard_normal(len(t))
    return _filtro(n, "band", f) * e + .25 * _filtro(n, "high", 5000) * e


def metallo(r, dur=.06, fs=(205.3, 304.4, 369.6, 522.7, 540, 800), k=1.0, hp=7000, rumore=.35, coda=None):
    t = _t(max(dur * 5, .08))
    x = sum(np.sign(np.sin(2 * np.pi * f * k * t + r.uniform(0, 6.28))) for f in fs)
    x = _filtro(_filtro(x, "band", [6500 * min(1, k), 14500]), "high", hp, 3) * .55 + _filtro(r.standard_normal(len(t)), "high", hp, 3) * rumore
    e = np.exp(-t / dur) if coda is None else .6 * np.exp(-t / dur) + .4 * np.exp(-t / coda)
    return x * e


def piatto(r, dur=1.4, k=1.35, hp=3800, ping=0.0):
    t = _t(dur * 3.2)
    x = sum(np.sin(_fase(np.full(len(t), f * k)) + r.uniform(0, 6.28)) * np.exp(-t / (dur * r.uniform(.3, 1))) for f in r.uniform(700, 9000, 42)) * .16
    n = _filtro(r.standard_normal(len(t)), "high", hp) * (.6 * np.exp(-t / .05) + .5 * np.exp(-t / (dur * .55)))
    p = ping * np.sin(2 * np.pi * 3150 * t) * np.exp(-t / .22) + ping * .6 * np.sin(2 * np.pi * 4730 * t) * np.exp(-t / .15)
    return _filtro(x, "high", 900) + n * .7 + p


def tom(r, f=110, dur=.32, rumore=.12, salto=.6):
    t = _t(dur * 3.5)
    x = np.sin(_fase(f * (1 + salto * np.exp(-t / .028)))) * np.exp(-t / (dur * .5))
    return x + rumore * _filtro(r.standard_normal(len(t)), "band", [300, 5000]) * np.exp(-t / .02)


def campanaccio(r, f=(540, 800), dur=.12):
    t = _t(dur * 5)
    x = sum(np.sign(np.sin(2 * np.pi * q * t)) for q in f)
    return _filtro(x, "band", [500, 5200]) * (.6 * np.exp(-t / .012) + .4 * np.exp(-t / dur))


def legno(r, f=2500, dur=.018, armonica=1.52):
    t = _t(dur * 9)
    return np.sin(2 * np.pi * f * t) * np.exp(-t / dur) + .5 * np.sin(2 * np.pi * f * armonica * t) * np.exp(-t / (dur * .5))


def bordo(r):
    a, b = legno(r, 1720, .008, 1.31), .3 * legno(r, 480, .02)
    b[: len(a)] += a
    return b


def shaker(r, dur=.045):
    t = _t(dur * 5)
    return _filtro(r.standard_normal(len(t)), "band", [5200, 14000]) * np.minimum(1, t / .012) * np.exp(-t / dur)


def tamburello(r, dur=.09):
    t = _t(dur * 5)
    x = sum(np.sin(2 * np.pi * f * t + r.uniform(0, 6)) for f in r.uniform(5200, 13500, 16)) * .1
    return (x + .3 * _filtro(r.standard_normal(len(t)), "high", 7000)) * (np.exp(-t / dur) + .5 * np.exp(-np.abs(t - .022) / .006))


KIT = {
    "drums.808": dict(cassa=lambda r, v: cassa(r, 47, 95, .012, 1.05, .12, .12), cassa2=lambda r, v: cassa(r, 54, 110, .012, .45, .2, .1),
                      rullante=lambda r, v: rullante(r, 176, .5, .15, 1500, 9500, .05, .2, v), rullante2=lambda r, v: rullante(r, 200, .4, .11, 1800, 10500, .05, .3, v),
                      chiuso=lambda r, v: metallo(r, .032), aperto=lambda r, v: metallo(r, .2, coda=.32), piatto=1.2, tom=(88, 125, 175), conga=(165, 250, 370)),
    "drums.909": dict(cassa=lambda r, v: cassa(r, 51, 230, .021, .42, .5, .28, 6000), cassa2=lambda r, v: cassa(r, 56, 260, .017, .3, .7, .35, 7000),
                      rullante=lambda r, v: rullante(r, 190, .42, .17, 1100, 12500, .12, .45, v), rullante2=lambda r, v: rullante(r, 215, .35, .13, 1500, 13000, .1, .6, v),
                      chiuso=lambda r, v: metallo(r, .036, k=1.27, hp=7600, rumore=.6), aperto=lambda r, v: metallo(r, .19, k=1.27, hp=7200, rumore=.6, coda=.3), piatto=1.6, tom=(98, 140, 196), conga=(180, 260, 380)),
    "drums.trap": dict(cassa=lambda r, v: cassa(r, 44, 240, .014, .62, .7, .45, 5200, .2), cassa2=lambda r, v: cassa(r, 58, 280, .012, .22, .9, .5, 7000, .3),
                       rullante=lambda r, v: rullante(r, 235, .38, .13, 1700, 15000, .25, .8, v) * 1.0, rullante2=lambda r, v: rullante(r, 330, .3, .07, 2500, 16000, .2, 1.0, v),
                       chiuso=lambda r, v: metallo(r, .019, k=1.5, hp=8800, rumore=.55), aperto=lambda r, v: metallo(r, .13, k=1.5, hp=8200, rumore=.6, coda=.2), piatto=1.5, tom=(80, 118, 165), conga=(190, 280, 410)),
    "drums.house": dict(cassa=lambda r, v: cassa(r, 52, 210, .024, .36, .6, .35, 5000, .25), cassa2=lambda r, v: cassa(r, 49, 190, .03, .3, .4, .4, 3800, .3),
                        rullante=lambda r, v: rullante(r, 205, .36, .14, 1300, 13500, .15, .5, v), rullante2=lambda r, v: rullante(r, 240, .3, .1, 1800, 14000, .15, .6, v),
                        chiuso=lambda r, v: metallo(r, .028, k=1.36, hp=8000, rumore=.7), aperto=lambda r, v: metallo(r, .15, k=1.36, hp=7400, rumore=.75, coda=.2), piatto=1.4, tom=(105, 150, 210), conga=(200, 290, 420)),
    "drums.80s": dict(cassa=lambda r, v: cassa(r, 58, 150, .016, .26, .8, .2, 4200, .35), cassa2=lambda r, v: cassa(r, 64, 160, .014, .2, .8, .2, 5000, .35),
                      rullante=lambda r, v: rullante(r, 172, .48, .24, 700, 11500, .3, .5, v), rullante2=lambda r, v: rullante(r, 190, .45, .2, 900, 12500, .3, .6, v),
                      chiuso=lambda r, v: metallo(r, .042, k=1.15, hp=6800, rumore=.8), aperto=lambda r, v: metallo(r, .24, k=1.15, hp=6500, rumore=.8, coda=.36), piatto=1.9, tom=(82, 116, 164), conga=(170, 245, 350), ambiente=.35),
    "drums.lofi": dict(cassa=lambda r, v: cassa(r, 56, 120, .02, .24, .35, .5, 2200, .3), cassa2=lambda r, v: cassa(r, 62, 110, .018, .2, .3, .5, 2200, .3),
                       rullante=lambda r, v: rullante(r, 195, .5, .12, 700, 6500, .35, .35, v), rullante2=lambda r, v: rullante(r, 165, .55, .14, 600, 5500, .35, .3, v),
                       chiuso=lambda r, v: metallo(r, .024, k=1.05, hp=5200, rumore=.9), aperto=lambda r, v: metallo(r, .12, k=1.05, hp=5000, rumore=.9, coda=.16), piatto=.9, tom=(100, 140, 185), conga=(185, 265, 380), sporco=1.0, ambiente=.12),
}
LIVELLI = dict(cassa=1.0, cassa2=.95, rullante=.78, rullante2=.74, clap=.62, bordo=.45, chiuso=.34, aperto=.36, tom1=.8, tom2=.76, tom3=.72, crash=.5, ride=.33,
               campana=.36, tamburello=.3, campanaccio=.36, conga1=.55, conga2=.52, conga3=.5, shaker=.24, claves=.4)
PANNO = dict(chiuso=.12, aperto=.12, tom1=-.35, tom2=-.05, tom3=.3, crash=-.3, ride=.35, campana=.35, tamburello=.25, campanaccio=-.2, conga1=-.25, conga2=-.2, conga3=-.12, shaker=-.3, claves=.2)


def _pezzo(k: dict, nome: str, r, v: float) -> np.ndarray:
    if nome in ("cassa", "cassa2", "rullante", "rullante2", "chiuso", "aperto"):  # it
        return k[nome](r, v)
    if nome[:-1] == "tom":
        return tom(r, k["tom"][int(nome[-1]) - 1])
    if nome[:-1] == "conga":
        return tom(r, k["conga"][int(nome[-1]) - 1], .16, .1, .12)
    return {"clap": lambda: clap(r), "bordo": lambda: bordo(r), "crash": lambda: piatto(r, k["piatto"]),
            "ride": lambda: piatto(r, 1.1, 1.1, 6500, .5) , "campana": lambda: piatto(r, .8, 1.1, 7500, 1.4), "tamburello": lambda: tamburello(r),
            "campanaccio": lambda: campanaccio(r), "shaker": lambda: shaker(r), "claves": lambda: legno(r)}[nome]()


def _finisci(x: np.ndarray, k: dict, r) -> np.ndarray:
    y = soxr.resample(x, OS, SR, "VHQ").astype(np.float64)
    if k.get("sporco"):  # campionatore a 12 bit e 26 kHz, come i dischi lo-fi
        y = soxr.resample(y, SR, 26040, "HQ")
        m = np.abs(y).max()
        y = np.round(y / m * 1023) / 1023 * m
        y = soxr.resample(y, 26040, SR, "VHQ")
    y = np.stack([y, y], 1)
    if a := k.get("ambiente"):  # stanza corta con porta: il rullante degli anni '80
        n = int(.32 * SR)
        t = np.arange(n) / SR
        ir = r.standard_normal((n, 2)) * (np.exp(-t / .16) * (t < .26) * np.minimum(1, (0.3 - t).clip(0) / .03))[:, None]
        ir = sosfilt(butter(1, [300, 7000], "band", fs=SR, output="sos"), ir, axis=0)
        ir /= np.sqrt((ir ** 2).sum(0))
        L = len(y) + n
        w = np.fft.irfft(np.fft.rfft(y, 2 * L, axis=0) * np.fft.rfft(ir, 2 * L, axis=0), axis=0)[:L]
        w[: len(y)] = w[: len(y)] * a + y
        w[len(y):] *= a
        y = w
    return y.astype(np.float32)


def costruisci(p: K.Pacco) -> None:
    for sid, k in KIT.items():
        reg, indici = [], {}
        for nota, nome in GM.items():
            strati = ((0, 70, .55), (71, 104, .8), (105, 127, 1.0)) if nome.startswith("rullante") else ((0, 127, 1.0),)  # it
            giri = 3 if nome in ("rullante", "rullante2", "chiuso", "clap", "shaker", "tamburello") else 1  # it
            for lv, hv, forza in strati:
                for g in range(giri):
                    ch = (nome, lv, g)
                    if ch not in indici:
                        r = np.random.default_rng([sum(map(ord, sid + nome)), lv, g])
                        x = _finisci(_pezzo(k, nome, r, forza), k, r)
                        x = x[: K.coda(x, SR, -66)]
                        n = min(960, len(x) // 4)
                        x[-n:] *= np.linspace(1, 0, n, dtype=np.float32)[:, None] ** 2
                        x *= LIVELLI[nome] / np.abs(x).max()
                        indici[ch] = p.campione(x, SR)
                    reg.append({"c": indici[ch], "lo": nota, "hi": nota, "lv": lv, "hv": hv, "root": nota - TRASPOSTI.get(nota, 0), "tr": 1.0, "g": 1.0,
                                "pan": PANNO.get(nome, 0) * (1 if nome[0] not in "cr" or nome in ("chiuso", "crash", "ride", "campana", "campanaccio") else .5),
                                "rr": [g + 1, giri], "vt": .85, "a": .0005, "h": 0, "d": 0, "s": 1, "r": .02, "un": True,
                                **({"gr": 1, "ob": 1} if nome in ("chiuso", "aperto") else {})})
        p.strumenti[sid] = {"regioni": reg, "lo": min(GM), "hi": max(GM)}
        print(t("  {id:20s} {n} hits", id=sid, n=len(indici)), flush=True)
