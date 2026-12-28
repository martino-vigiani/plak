"""Coda d'eco a tempo solo sull'ultima parola di un verso (o su una parola scelta)."""
import re
from difflib import SequenceMatcher

import numpy as np
from scipy.signal import butter, sosfilt

PARAMETRI = {"punto": ("", "un istante del verso («battuta 9», «1:23»): l'eco va sulla sua ultima parola"),
             "parola": ("", "in alternativa o in più: la parola precisa"),
             "ogni": ("1/4", "distanza fra gli echi: 1/4, 1/8, 3/16, 1/2"),
             "ripetizioni": (4, "quanti echi, da 1 a 12"),
             "forza": (0.6, "quanto resta a ogni giro, da 0.2 a 0.9"),
             "traccia": ("voce", "la traccia cantata")}
SR = 48_000


def _scegli(versi, parola, punto):
    """(inizio, fine, testo) della parola, dai versi noti."""
    piano = lambda s: re.sub(r"\W+", "", s.lower())
    if parola:
        trovate = [(k == len(v["words"]) - 1, -abs(w["start"] - (punto or 0.0)), w) for v in versi for k, w in enumerate(v["words"])
                   if SequenceMatcher(None, piano(parola), piano(w["text"])).ratio() >= 0.75]
        if not trovate:
            raise ValueError(f"La parola «{parola[:30]}» non c'è fra quelle note: controllala con lo strumento «parole»")
        w = max(trovate, key=lambda x: (x[1], x[0]) if punto is not None else (x[0], x[1]))[2]
    else:
        primi = [v for v in versi if v["start"] <= punto + 0.3]
        dentro = [v for v in primi if punto <= v["end"]]
        w = (dentro or primi or versi)[-1]["words"][-1]
    return w["start"], w["end"], w["text"]


def esegui(o, punto, parola, ogni, ripetizioni, forza, traccia):
    t = o.traccia(traccia)
    dur = o.progetto["duration"]
    quando = o.secondi(punto) if punto else None
    if quando is None and not parola:
        raise ValueError("Indica il verso con «punto» (per esempio «battuta 9») o la «parola»")
    if quando is not None and quando > dur + 0.01:
        raise ValueError(f"Il punto è oltre la fine del brano ({dur:.1f} s)")
    try:
        num, den = (int(v) for v in str(ogni).split("/"))
        passo = 60 / o.progetto["bpm"] * 4 * num / den
        assert passo > 0.02
    except (ValueError, ZeroDivisionError, AssertionError):
        raise ValueError("«ogni» si scrive come frazione di nota: 1/4, 1/8, 3/16, 1/2") from None
    versi = o.parole(t["id"])
    if versi:
        s, e, detta = _scegli(versi, parola, quando)
    else:
        if quando is None:
            raise ValueError("Le parole di questa traccia non sono note: indica «punto» alla fine della parola")
        da = max(0.0, quando - 2.0)
        x = o.audio(t["id"], da, min(dur, quando + 0.2), asciutta=True)
        m = len(x) // 480
        forti = np.abs(x[: m * 480]).reshape(m, -1).max(1) if m else np.zeros(1)
        vivi = np.flatnonzero(forti > max(0.01, forti.max() * 0.1))
        if not vivi.size:
            raise ValueError("Prima di quel punto la traccia tace: metti «punto» subito dopo la parola")
        e = da + (vivi[-1] + 1) * 0.01
        buchi = np.flatnonzero(np.diff(vivi) > 8)
        s = max(e - 0.6, da + vivi[buchi[-1] + 1 if buchi.size else 0] * 0.01)
        detta = "l'ultimo pezzo"
    s, e = max(0.0, s - 0.02), min(dur, e + 0.06)
    x = np.array(o.audio(t["id"], s, e, asciutta=True), np.float64) if e - s > 0.03 else np.zeros((0, 2))
    if np.abs(x).max(initial=0) < 1e-3:
        raise ValueError("Lì la voce è in silenzio: scegli un altro punto")
    fi, fo = int(0.01 * SR), min(int(0.06 * SR), len(x) // 2)
    x[:fi] *= np.linspace(0, 1, fi)[:, None]
    x[len(x) - fo:] *= np.linspace(1, 0, fo)[:, None]
    quante, resta = int(min(12, max(1, ripetizioni))), float(min(0.9, max(0.2, forza)))
    d = int(passo * SR)
    out = np.zeros(((quante - 1) * d + len(x) + SR // 20, 2))
    for k in range(quante):
        filtro = butter(2, [250, max(1400, 7000 * 0.75 ** k)], "bandpass", fs=SR, output="sos")
        eco = sosfilt(filtro, np.pad(x, ((0, SR // 20), (0, 0))), axis=0) * resta ** (k + 1)
        eco[:, k % 2] *= 0.6          # un po' a destra e un po' a sinistra
        out[k * d: k * d + len(eco)] += eco
    out *= min(1.0, 0.8 / max(1e-9, np.abs(out).max()))
    out[-480:] *= np.linspace(1, 0, 480)[:, None]
    inizio = s + passo
    nome = f"Eco «{detta[:30]}»"
    o.applica([{"op": "track.add", "track": {
        "name": nome, "kind": "audio", "role": "fx", "gainDb": t["gainDb"], "pan": t["pan"],
        "effects": [{"type": "reverb", "params": {"space": "plate", "mix": 0.22, "decay": 1.2}}],
        "clips": [{"start": inizio, "duration": len(out) / SR, "assetId": o.nuovo_audio(out), "name": nome}]}}], nome)
    fine = inizio + len(out) / SR
    dopo = o.audio(t["id"], e, min(dur, fine)) if min(dur, fine) - e > 0.05 else np.zeros((0, 2))
    coperto = float(np.mean(np.abs(dopo[: len(dopo) // 960 * 960]).reshape(-1, 1920).max(1) > 0.03)) if len(dopo) >= 960 else 0.0
    nota = " Lì la voce ricomincia a cantare: se si pesta, meno ripetizioni o meno forza." if coperto > 0.4 else " Lì la voce lascia spazio."
    return (f"Eco su «{detta}» (battuta {o.battuta(s)}, {s:.2f} s): {quante} ripetizioni ogni {passo:.2f} s, "
            f"fino a battuta {o.battuta(fine)}, sulla traccia «{nome}».{nota}")


def prova(o):
    t = np.arange(int(8 * SR)) / SR
    x = (0.4 * np.sin(2 * np.pi * 800 * t) * ((t >= 1.0) & (t < 1.3))).astype(np.float32)
    o.nuova_traccia("Voce", np.stack([x, x], 1), ruolo="vocals")
    testo = esegui(o, "1.3", "", "1/4", 3, 0.6, "voce")
    assert "3 ripetizioni ogni 0.50 s" in testo and "lascia spazio" in testo, testo
    eco = o.traccia("Eco «l'ultimo pezzo»")
    y = o.audio(eco["id"], asciutta=True)[:, :].max(1)
    forza = lambda s: float(np.abs(y[int(s * SR): int((s + 0.2) * SR)]).max())
    primo, secondo, terzo = forza(1.55), forza(2.05), forza(2.55)
    assert forza(1.0) < 1e-4 and 0.3 > primo > secondo > terzo > 0.05, (primo, secondo, terzo)
    for sbagliato in (("", "", "1/4"), ("1.3", "", "svelto"), ("6", "", "1/4")):
        try:
            esegui(o, *sbagliato, 3, 0.6, "voce")
        except ValueError:
            continue
        raise AssertionError(sbagliato)
