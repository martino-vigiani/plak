"""Dalle note all'audio: sceglie il motore, dosa i parametri, aggiunge l'ambiente. Stereo 48 kHz float32, deterministico."""
from __future__ import annotations

import math
import zlib
from typing import Any

import numpy as np
from scipy.signal import butter, sosfilt

from plak.core.lang import t
from plak.core.models import Note

from . import catalog, fluid, organo, pacchi, spazio, suoni, trame
from .nucleo import SR, VOCE, campionatore

CODA_MAX = {"p": 16, "o": 8, "g": 12, "s": 14, "c": 12, "t": 1}
# pezzi mancanti in una batteria -> il parente più vicino
SOSTITUTI = {35: (36,), 36: (35,), 37: (38,), 38: (40,), 39: (38, 40), 40: (38,), 41: (43, 45), 42: (44,), 43: (41, 45), 44: (42,), 45: (47, 43, 48), 46: (42,), 47: (45, 48), 48: (47, 50, 45),
             49: (57, 55), 50: (48, 47), 51: (59, 49), 52: (49, 57), 53: (51,), 54: (42, 44), 55: (49, 57), 56: (53, 51), 57: (49,), 58: (56, 54), 59: (51,), 60: (50, 48), 61: (48, 47),
             62: (63, 60, 50), 63: (62, 60, 48), 64: (63, 61, 45), 65: (60, 50, 48), 66: (61, 47, 45), 67: (56, 53), 68: (56, 53), 69: (70, 42), 70: (69, 42), 71: (56, 53), 72: (56, 53), 73: (69, 42), 74: (69, 46),
             75: (37,), 76: (75, 37), 77: (75, 37), 78: (63, 48), 79: (64, 47), 80: (53, 42), 81: (53, 46), 82: (70, 42), 83: (54, 46)}


# kit registrati coi piatti lontani dal rullante (o troppo vicini): dB in più per tasto, misurati contro drums.standard
_PIATTI_GM = {49: -7, 57: -7, 51: -4, 59: -4, 53: -4, 37: -8, 43: -5, 41: -5}
PEZZI = {
    "drums.rock": {36: 4, 42: 13, 44: 20, 46: 9, 49: 11, 57: 11, 51: 14, 59: 14, 53: 14, 37: 10, 45: 6, 47: 6, 43: 8, 41: 8, 48: 6, 50: 6},
    "drums.jazz": {44: 8, 46: 8, 51: 7, 59: 7, 53: 7, 45: 5, 47: 5, 43: 5, 41: 5},
    "drums.room": _PIATTI_GM, "drums.brush": _PIATTI_GM,
}


def _kit_gm(s: catalog.Strumento, note: list[Note], minimo: int, massimo: int, **k) -> np.ndarray:
    """FluidSynth non ha un volume per tasto: i pezzi da correggere si suonano a parte e si sommano."""
    gruppi: dict[float, list[Note]] = {}
    for n in note:
        gruppi.setdefault(PEZZI.get(s.info.id, {}).get(n.pitch, 0.0), []).append(n)
    parti = [fluid.rendi(*s.dove, g, minimo, massimo, **k) * np.float32(10 ** (db / 20)) for db, g in gruppi.items()]
    out = np.zeros((max(map(len, parti)), 2), np.float32)
    for x in parti:
        out[:len(x)] += x
    return out


def parametri(s: catalog.Strumento, dati: dict[str, Any] | None) -> dict[str, Any]:
    """Valori iniziali del catalogo più quelli dati, riportati nei limiti. I nomi che lo strumento non ha si ignorano (la traccia può averne cambiato uno)."""
    out = {}
    for k, d in s.info.params.items():
        v = (dati or {}).get(k, d["default"])
        if v is None:
            v = d["default"]
        if "options" in d:
            if v not in d["options"]:
                raise ValueError(t("“{name}” accepts: {options}", name=k, options=", ".join(d["options"])))
        else:
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise ValueError(t("“{name}” must be a number", name=k)) from None
            if not math.isfinite(v):
                raise ValueError(t("“{name}” must be a number", name=k))
            v = min(d["max"], max(d["min"], v))
        out[k] = v
    return out


def _umanizza(note: list[Note], quanto: float) -> list[Note]:
    """Piccoli scarti di tempo e forza, sempre gli stessi per le stesse note. Un accordo si muove quasi insieme."""
    out = []
    for n in note:
        r = np.random.default_rng(zlib.crc32(f"{n.pitch}:{n.start:.4f}".encode()))
        insieme = np.random.default_rng(zlib.crc32(f"{n.start:.3f}".encode())).normal()
        dt = quanto * (.009 * float(np.clip(insieme, -2, 2)) + .004 * float(np.clip(r.normal(), -2, 2)))
        v = min(1.0, max(.02, n.velocity * (1 + quanto * .11 * float(np.clip(r.normal(), -2, 2)))))
        out.append(n.model_copy(update={"start": max(0.0, n.start + dt), "duration": n.duration * (1 + quanto * .05 * float(np.clip(r.normal(), -2, 2))), "velocity": v}))
    return out


def _per_kit(note: list[Note], tasti: set[int]) -> list[Note]:
    out = []
    for n in note:
        k = n.pitch
        if k not in tasti:
            k = next((q for q in SOSTITUTI.get(k, ()) if q in tasti), None)
            if k is None:
                k = min(tasti, key=lambda t: abs(t - n.pitch))
            n = n.model_copy(update={"pitch": k})
        out.append(n)
    return out


def _nell_estensione(note: list[Note], s: catalog.Strumento) -> list[Note]:
    """Una nota fuori dall'estensione si sposta di ottava: meglio un'ottava diversa di un buco nella musica."""
    lo, hi = s.info.low, s.info.high
    if all(lo <= n.pitch <= hi for n in note):
        return note
    if hi - lo < 11:  # tamburi e gong: ogni tasto è un colpo diverso, si ricomincia da capo
        return [n.model_copy(update={"pitch": lo + (n.pitch - lo) % (hi - lo + 1)}) for n in note]
    out = []
    for n in note:
        k = n.pitch
        while k < lo:
            k += 12
        while k > hi:
            k -= 12
        out.append(n.model_copy(update={"pitch": k}) if k != n.pitch else n)
    return out


def _mensola(x: np.ndarray, brillantezza: float, f: float = 3000) -> np.ndarray:
    """Filtro a mensola sugli acuti (RBJ), ±10 dB."""
    if abs(brillantezza) < .01:
        return x
    A = 10 ** (brillantezza * 10 / 40)
    w = 2 * np.pi * f / SR
    c, al = np.cos(w), np.sin(w) / 2 * np.sqrt(2)
    q = 2 * np.sqrt(A) * al
    a0 = (A + 1) - (A - 1) * c + q
    sos = np.array([[A * ((A + 1) + (A - 1) * c + q), -2 * A * ((A - 1) + (A + 1) * c), A * ((A + 1) + (A - 1) * c - q),
                     a0, 2 * ((A - 1) - (A + 1) * c), (A + 1) - (A - 1) * c - q]]) / a0
    return sosfilt(sos.astype(np.float32), x, axis=0)


def _organo(note: list[Note], minimo: int, massimo: int, v: dict[str, Any]) -> np.ndarray:
    p = pacchi.apri("organo")
    reg = organo.REGISTRAZIONI[v["registrazione"]]
    voci = []
    for registro, g, *cent in reg["man"]:
        voci += pacchi.voci(p, registro, note, guadagno=g, trasponi=(cent[0] / 100 if cent else 0.0))
    ped = v["pedale"]
    if reg["ped"] and ped > 0:
        basse = note if not reg["man"] else organo.pedale(note)
        for registro, g, *cent in reg["ped"]:
            voci += pacchi.voci(p, registro, basse, guadagno=g * ped)
    if not voci:
        return np.zeros((minimo, 2), np.float32)
    return _raccogli(campionatore(np.array(voci, VOCE), minimo, massimo))


_GRAVI = butter(2, 110, "low", fs=SR, output="sos")


def _raccogli(x: np.ndarray) -> np.ndarray:
    """I microfoni larghi di una canna sola danno canali quasi scorrelati: si stringe un poco, e i bassi di più, perché
    il pedale non si svuoti in mono e l'organo stia fra le due casse come in una registrazione vera."""
    lato = (x[:, 0] - x[:, 1]) / 2
    centro = (x[:, 0] + x[:, 1]) / 2
    lato = .78 * lato - .4 * sosfilt(_GRAVI, lato)
    return np.stack([centro + lato, centro - lato], 1).astype(np.float32)


def _asciutto(s: catalog.Strumento, note: list[Note], minimo: int, massimo: int, v: dict[str, Any], accordatura: dict[int, float] | None) -> np.ndarray:
    comuni = {"attacco": v.get("attacco", 1.0), "rilascio": v.get("rilascio", 1.0)}
    if s.motore == "o":
        return _organo(note, minimo, massimo, v)
    if s.motore == "p":
        return pacchi.rendi(*s.dove, note, minimo, massimo, da_vicino=s.kit, accordatura=accordatura, pezzi=PEZZI.get(s.info.id), **comuni)
    if s.motore == "g" and s.info.id in PEZZI:
        return _kit_gm(s, note, minimo, massimo, accordatura=accordatura, **comuni)
    if s.motore == "g":
        return fluid.rendi(*s.dove, note, minimo, massimo, accordatura=accordatura, **comuni)
    if s.motore == "t":
        return trame.rendi(s.dove[0], note, minimo, massimo)
    comuni["brillantezza"] = v["brillantezza"]
    if s.motore == "s":
        return suoni.synth(s.dove[0], note, minimo, massimo, glide=v.get("scivolata"), drive=v.get("grinta"), **comuni)
    return suoni.corda(s.dove[0], note, minimo, massimo, **comuni)


def rendi_senza_taratura(s: catalog.Strumento, note: list[Note], duration: float, params: dict[str, Any] | None = None, secco: bool = False,
                         accordatura: dict[int, float] | None = None) -> np.ndarray:
    v = parametri(s, params)
    note = [n for n in note if n.duration > 0 and n.velocity > 0]
    minimo = max(0, round(duration * SR))
    if not note:
        return np.zeros((minimo, 2), np.float32)
    if v.get("umanizza", 0) > 0:
        note = _umanizza(note, v["umanizza"])
    if s.kit and s.motore == "p":
        note = _per_kit(note, set(pacchi.apri(s.dove[0]).mappa(s.dove[1])))
    elif not s.kit:
        note = _nell_estensione(note, s)
    fine = max(round(max(n.start + n.duration for n in note) * SR), minimo)
    x = _asciutto(s, note, minimo, fine + CODA_MAX[s.motore] * SR, v, accordatura)
    if s.motore in "opgt":
        x = _mensola(x, v["brillantezza"])
    if not secco:
        x = spazio.ambiente(x, "chiesa" if s.motore == "o" else "sala", v.get("chiesa", v.get("spazio", 0.0)))
    return _chiudi(x, minimo)


def _chiudi(x: np.ndarray, minimo: int) -> np.ndarray:
    """Toglie il silenzio in fondo alla coda e la porta a zero senza scatti."""
    if len(x) <= minimo:
        return x
    coda = x[minimo:]
    b = 1024
    picchi = np.maximum.reduceat(np.abs(coda).max(1), np.arange(0, len(coda), b))
    vivi = np.flatnonzero(picchi > max(float(np.abs(x).max()) * 10 ** (-72 / 20), 1e-6))
    fine = minimo + (min(len(coda), int(vivi[-1] + 2) * b) if len(vivi) else 0)
    x = x[:fine].copy()
    n = min(4800, fine - minimo)
    if n:
        x[-n:] *= np.linspace(1, 0, n, dtype=np.float32)[:, None] ** 2
    return x


def render_notes(instrument_id: str, notes: list[Note], duration: float, params: dict[str, Any] | None = None) -> np.ndarray:
    """Suona le note e ritorna `(frame, 2)` float32 a 48 kHz: almeno `duration` secondi, più la coda. Accordi fitti possono superare 1: ci pensa il mixer."""
    s = catalog.strumento(instrument_id)
    if not catalog.installato(instrument_id):
        raise RuntimeError(t("“{name}” isn’t installed: run scripts/install-instruments.py", name=t(s.info.name)))
    tar = catalog.taratura().get(instrument_id, {})
    x = rendi_senza_taratura(s, notes, duration, params, accordatura=tar.get("acc"))
    g = tar.get("g", 1.0)
    return (x * np.float32(g)).astype(np.float32, copy=False)
