"""Rumori d'ambiente da tenere sotto la musica: fruscio di vinile e pioggia. Una nota dura quanto deve durare il rumore;
l'altezza dice quanto è fitto (Do4 = normale, un'ottava sopra il doppio), la velocity quanto è forte."""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfilt

from plak.core.models import Note

SR = 48_000
TETTO = .16
GIRO = 60 / (100 / 3)   # secondi per giro a 33⅓: i graffi tornano a ogni giro


def _banda(x: np.ndarray, lo: float, hi: float, ordine: int = 2) -> np.ndarray:
    return sosfilt(butter(ordine, [lo, hi], "band", fs=SR, output="sos"), x, axis=0)


def _colpi(r: np.random.Generator, n: int, al_secondo: float, spread: float) -> np.ndarray:
    """Impulsi sparsi a caso, stereo, con forze molto diverse tra loro."""
    quanti = r.poisson(al_secondo * n / SR)
    x = np.zeros((n, 2))
    pan = r.uniform(-.8, .8, quanti)
    forza = r.lognormal(0, spread, quanti) * r.choice((-1, 1), quanti)
    dove = r.integers(0, n, quanti)
    np.add.at(x, (dove, 0), forza * np.sqrt((1 - pan) / 2))
    np.add.at(x, (dove, 1), forza * np.sqrt((1 + pan) / 2))
    return x


def vinile(r: np.random.Generator, n: int, fitto: float) -> np.ndarray:
    fondo = _banda(r.standard_normal((n, 2)), 400, 7000, 1) * .006
    ronzio = _banda(np.repeat(r.standard_normal((n, 1)), 2, axis=1), 28, 70) * .03
    crepitio = _banda(np.clip(_colpi(r, n, 14 * fitto, .7), -4, 4), 1200, 9000, 1) * .5
    schiocchi = _banda(np.clip(_colpi(r, n, .7 * fitto, .4), -2.5, 2.5), 350, 4000, 1) * 1.6
    giro = int(GIRO * SR)
    graffi = _colpi(r, giro, 1.6 * fitto, .4)
    graffi = _banda(np.tile(graffi, (n // giro + 1, 1))[:n], 700, 6000, 1) * .7
    colpi = crepitio + schiocchi + graffi
    return fondo + ronzio + TETTO * np.tanh(colpi / TETTO)   # senza tetto un solo schiocco arriva al livello della cassa


def pioggia(r: np.random.Generator, n: int, fitto: float) -> np.ndarray:
    velo = _banda(r.standard_normal((n, 2)), 500, 9000, 1)
    lento = np.interp(np.arange(n), np.arange(0, n + SR, SR // 2), 1 + .22 * r.standard_normal(len(range(0, n + SR, SR // 2))))
    gocce = _banda(np.clip(_colpi(r, n, 260 * fitto, .8), -6, 6), 1800, 11000, 1)
    grosse = _banda(np.clip(_colpi(r, n, 7 * fitto, .5), -3, 3), 500, 2200, 1)
    return (velo * .035 * lento[:, None]) + gocce * .16 + grosse * .5


TRAME = {"vinile": vinile, "pioggia": pioggia}


def rendi(nome: str, note: list[Note], minimo: int, massimo: int | None = None) -> np.ndarray:
    fine = max([minimo, *(round((n.start + n.duration) * SR) for n in note)])
    out = np.zeros((min(fine, massimo or fine), 2), np.float32)
    for n in note:
        a = max(0, round(n.start * SR))
        lungo = min(round(n.duration * SR), len(out) - a)
        if lungo < 64:
            continue
        x = TRAME[nome](np.random.default_rng([n.pitch, a]), lungo, 2 ** ((n.pitch - 60) / 12))
        bordo = min(2400, lungo // 4)
        x[:bordo] *= np.linspace(0, 1, bordo)[:, None]
        x[-bordo:] *= np.linspace(1, 0, bordo)[:, None]
        out[a:a + lungo] += (x * n.velocity ** 1.5).astype(np.float32)
    return out
