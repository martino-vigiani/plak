"""Equilibrio tra le bande, rispetto a una curva di riferimento per genere.

Da dove vengono le curve:
- la pendenza dello spettro medio (dB per ottava, tra 100 Hz e 4 kHz) è di Pestana, Ma, Reiss, Barbosa e Black,
  «Spectral Characteristics of Popular Commercial Recordings 1950-2010», AES 135th Convention, 2013: circa
  5 dB per ottava sull'insieme dei brani, più ripida oltre, taglio netto sotto i 60 Hz. I valori per genere sono
  la «spectral slope» della loro tabella 2 (100 Hz-10 kHz) per 6,02;
- ciò che sta fuori da 100 Hz-4 kHz e tutte le tolleranze sono STIME di Plak, non misure: per questo sono
  larghe e un avviso scatta solo per scostamenti grossi.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.fft import rfft

from plak.core.lang import language, mark
from plak.core.models import SAMPLE_RATE

SLOPES = {  # dB per ottava dell'ampiezza media per riga di spettro
    "generico": -5.0, "pop": -5.7, "rock": -5.9, "elettronica": -4.5, "hiphop": -4.9, "jazz": -7.8,
    "folk": -7.1, "disco": -4.8, "rnb": -6.2, "soul": -6.2,
}
_GENRE_WORDS = {"electronic": "elettronica", "electro": "elettronica", "edm": "elettronica", "house": "elettronica",
                "techno": "elettronica", "hip-hop": "hiphop", "hip hop": "hiphop", "trap": "hiphop", "rap": "hiphop", "drill": "hiphop",
                "boom bap": "hiphop", "lo-fi hip hop": "hiphop", "reggaeton": "hiphop", "drum and bass": "elettronica",
                "synthwave": "elettronica", "funk": "soul", "bossa nova": "jazz", "jazz (swing)": "jazz",
                "r&b": "rnb", "acustico": "folk", "acoustic": "folk", "metal": "rock"}


@dataclass(frozen=True)
class Band:
    name: str
    low: float
    high: float
    over: float          # dB sopra la curva oltre i quali si avvisa (stima)
    under: float | None  # idem sotto; None: l'assenza è normale


BANDS = (
    Band("sub", 30, 60, 10, None),
    Band("bassi", 60, 150, 10, 12),
    Band("medio-bassi", 150, 500, 7, 10),
    Band("medi", 500, 2000, 7, 9),
    Band("presenza", 2000, 5000, 7, 9),
    Band("sibilanti", 5000, 9000, 8, 13),
    Band("aria", 9000, 16000, 10, 18),
)

# The band and curve ids above are internal. What Claude reads in the measures is ENGLISH; what the user reads is `t(LABELS[...])`.
ENGLISH = {"sub": "sub", "bassi": "bass", "medio-bassi": "low-mids", "medi": "mids", "presenza": "presence", "sibilanti": "sibilance",  # it
           "aria": "air", "generico": "generic", "elettronica": "electronic"}  # it
LABELS = {"sub": mark("sub##band"), "bassi": mark("bass##band"), "medio-bassi": mark("low mids##band"), "medi": mark("mids##band"),  # it
          "presenza": mark("presence##band"), "sibilanti": mark("sibilance##band"), "aria": mark("air##band")}  # it
CURVES = {"generico": mark("generic##curve"), "elettronica": mark("electronic##curve")}  # it

_THIRDS = 1000 * 2.0 ** (np.arange(-15, 13) / 3)     # 31 Hz .. 16 kHz


def genre_of(name: str | None) -> str:
    text = (name or "").strip().lower()
    text = _GENRE_WORDS.get(text, text)
    return text if text in SLOPES else "generico"


def spectrum(mono: np.ndarray, size: int = 8192) -> np.ndarray:
    """Ampiezza media per riga di spettro del segnale mono a 48 kHz, come nello studio citato."""
    if len(mono) < size:
        mono = np.pad(mono, (0, size - len(mono)))
    n = len(mono) // size
    frames = mono[:n * size].reshape(n, size)
    window = np.hanning(size).astype(np.float32)
    total = np.zeros(size // 2 + 1)
    for at in range(0, n, 256):
        total += np.abs(rfft(frames[at:at + 256] * window, axis=1)).sum(axis=0)
    return total / n


def third_octaves(mag: np.ndarray) -> np.ndarray:
    """Livello (dB) di ogni terzo d'ottava: ampiezza media delle sue righe."""
    step = SAMPLE_RATE / (2 * (len(mag) - 1))
    out = np.empty(len(_THIRDS))
    for i, f in enumerate(_THIRDS):
        a, b = int(np.ceil(f * 2 ** (-1 / 6) / step)), int(f * 2 ** (1 / 6) / step)
        out[i] = 20 * np.log10(mag[a:b + 1].mean() + 1e-12)
    return out


def curve(genre: str) -> np.ndarray:
    """La curva di riferimento sui terzi d'ottava (0 dB a 1 kHz)."""
    slope = SLOPES[genre_of(genre)]
    octs = np.log2(_THIRDS / 1000)
    out = slope * octs
    high, low, floor = np.log2(4), np.log2(0.1), np.log2(0.06)
    out = np.where(octs > high, slope * high + (slope - 3) * (octs - high), out)   # stima: oltre 4 kHz scende di più
    out = np.where(octs < low, slope * low, out)                                  # stima: piatta tra 60 e 100 Hz
    return np.where(octs < floor, slope * low - 12 * (floor - octs), out)         # taglio sotto i 60 Hz


def _inside(band: Band) -> np.ndarray:
    return (_THIRDS >= band.low) & (_THIRDS < band.high)


def shape(mag: np.ndarray) -> tuple[np.ndarray, bool]:
    """(terzi d'ottava centrati sulla zona media, spettro pieno). Pieno = un mix, non uno strumento solo."""
    levels = third_octaves(mag)
    middle = (_THIRDS >= 95) & (_THIRDS <= 4100)
    levels = levels - np.median((levels - curve("generico"))[middle])
    off = levels - curve("generico")
    full = np.mean(off[middle] > -20) > 0.75 and np.mean(off[(_THIRDS >= 60) & (_THIRDS <= 9000)] > -28) > 0.75
    return levels, bool(full)


def deviations(levels: np.ndarray, target: np.ndarray) -> dict[str, float]:
    """Scostamento di ogni banda dalla curva (o da un altro spettro), in dB."""
    middle = (_THIRDS >= 95) & (_THIRDS <= 4100)
    off = levels - target
    off = off - np.median(off[middle])
    return {b.name: round(float(off[_inside(b)].mean()), 1) for b in BANDS}


def rise(levels: np.ndarray, before: np.ndarray, gain: float) -> dict[str, float]:
    """How much louder each band is in itself, whatever the others do. `gain`: what the master adds to all of them, less what its limiter takes."""
    return {b.name: float((levels - before - gain)[_inside(b)].mean()) for b in BANDS}


def limits(band: Band, genre: str, released: bool = False) -> tuple[float, float | None]:
    """`released`: made of pieces of records. Those of today go 13-20 dB over the curve in the sub and up to 13 at the top: it was measured up to 2010."""
    extra = 11.0 if released and band.name == "sub" else 4.0 if released and band.low >= 5000 else 3.0 if genre_of(genre) in ("elettronica", "hiphop") and band.high <= 150 else 0.0
    return band.over + extra, band.under
