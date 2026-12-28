"""Organo a canne: conversione di un set GrandOrgue e registrazioni.

Ogni canna ha il suo campione (attacco + tenuta in ciclo) e il suo rilascio registrato in chiesa. Al rilascio il nucleo
entra nel campione di coda in fase con la tenuta. Le registrazioni sommano i registri come al vero organo.
"""
from __future__ import annotations

import configparser
import re
from pathlib import Path

import numpy as np
import soxr

from plak.core.lang import t
from plak.core.models import Note

from . import campioni as K
from .nucleo import SR

# registri che servono alle registrazioni: cartella del set -> nome breve
REGISTRI = {
    "HVPrincipal8": "pr8", "HVGedakt8": "bo8", "HVOktava4": "ot4", "HVRorflojt4": "fl4", "HVOktava2": "ot2", "HVSesquialtera": "ses",
    "HVMixtur": "mix", "HVTrumpet8": "tr8", "SVSalicional8": "sal8", "SVRorflojt8": "fc8", "SVPrincipal4": "pr4", "SVHalflojt4": "ft4",
    "SVTers135": "ter", "SVValdflojt2": "fl2", "SVScharff": "sch", "SVSkalmeja8": "ob8", "POSGedakt8": "pg8", "POSKoppelflojt4": "pk4",
    "POSKvinta223": "naz", "POSPrincipal2": "pp2", "POSKrummhorn8": "cro8", "PEDSubbas16": "p16", "PEDPrincipal8": "pp8", "PEDGedakt8": "pb8",
    "PEDOktava4": "po4", "PEDBasun16": "pt16", "PEDTrumpet4": "pt4",
}

# registrazione -> (nome, registri del manuale [(registro, guadagno, cent)], registri del pedale)
REGISTRAZIONI: dict[str, dict] = {
    "pieno": dict(man=[("pr8", 1), ("bo8", .6), ("ot4", .95), ("pr4", .5), ("ot2", .85), ("mix", .8)], ped=[("p16", 1), ("pp8", .8), ("po4", .5)]),
    "tutti": dict(man=[("pr8", 1), ("bo8", .6), ("ot4", 1), ("pr4", .6), ("ot2", .9), ("mix", .9), ("sch", .55), ("tr8", .8), ("ob8", .45)],
                  ped=[("p16", 1), ("pp8", .9), ("po4", .7), ("pt16", .8)]),
    "principali": dict(man=[("pr8", 1), ("ot4", .7), ("ot2", .35)], ped=[("p16", .9), ("pp8", .8)]),
    "principale8": dict(man=[("pr8", 1)], ped=[("p16", .7), ("pp8", .5)]),
    "flauti": dict(man=[("bo8", 1), ("fl4", .6)], ped=[("p16", .7), ("pb8", .6)]),
    "flauto dolce": dict(man=[("fc8", 1)], ped=[("p16", .55), ("pb8", .4)]),
    "archi": dict(man=[("sal8", 1, -4.5), ("sal8", .85, 4.5), ("fc8", .35)], ped=[("p16", .55), ("pb8", .4)]),  # it
    "ance": dict(man=[("tr8", 1), ("pr8", .6), ("ot4", .5)], ped=[("p16", .8), ("pt16", .7), ("pp8", .6)]),
    "cornetto": dict(man=[("bo8", 1), ("fl4", .8), ("naz", 1.3), ("fl2", .6), ("ter", .6)], ped=[("p16", .7), ("pb8", .6)]),
    "cromorno": dict(man=[("cro8", 1), ("pg8", .5)], ped=[("p16", .55), ("pb8", .5)]),
    "oboe": dict(man=[("ob8", 1), ("fc8", .6)], ped=[("p16", .6), ("pb8", .5)]),
    "positivo": dict(man=[("pg8", 1), ("pk4", .7), ("pp2", .45)], ped=[]),
    "pedale": dict(man=[], ped=[("p16", 1), ("pp8", .8), ("po4", .45), ("pt16", .45)]),
}


def converti(p: K.Pacco, radice: Path) -> None:
    """Dal file .organ prende livelli e armoniche; dai campioni cicli e punto di rilascio."""
    odf = configparser.ConfigParser(strict=False, interpolation=None)
    odf.optionxform = str
    odf.read_string(next(radice.glob("*.organ")).read_text("latin1").replace("\r", ""))
    fatti = set()
    for s in odf.sections():
        if not s.startswith("Stop"):
            continue
        d = odf[s]
        cart = d.get("Pipe001", "").split("\\")[0]
        if cart not in REGISTRI or cart in fatti:
            continue
        fatti.add(cart)
        liv = float(d.get("AmplitudeLevel", 100)) / 100
        arm = float(d.get("HarmonicNumber", 8))
        per_tasto = {}
        for k, v in d.items():
            if m := re.fullmatch(r"Pipe(\d+)", k):
                tasto = int(v.split("\\")[1][:3])
                per_tasto[tasto] = (float(d.get(f"Pipe{m[1]}AmplitudeLevel", 100)) / 100, float(d.get(f"Pipe{m[1]}HarmonicNumber", arm)))
        ultimo = max(per_tasto)
        lavori = []
        for f in sorted((radice / cart).glob("*.wav")):
            if re.match(r"\d{3}", f.name) and 24 <= (tasto := int(f.name[:3])) <= 100:
                a, h = per_tasto.get(tasto, per_tasto.get(ultimo if tasto > ultimo else min(per_tasto)))
                lavori.append((f, tasto, a, h))
        canne = [x for x in K.in_parallelo(_canna, lavori) if x]
        buone = [c["dev"] for c in canne if c["fid"] > 0.5]
        med = float(np.median(buone)) if buone else 0.0
        reg = []
        for c in canne:
            # A440 esatto come centro; resta un terzo delle piccole differenze fra canne: è ciò che tiene vivo l'insieme
            scarto = c["dev"] - med if c["fid"] > 0.5 and abs(c["dev"] - med) < 25 else 0.0
            resto = max(-2.0, min(2.0, scarto * 0.33))
            root = c["tasto"] + (med + scarto - resto) / 100
            # si porta la canna già intonata a 48 kHz: suonarla diventa una copia, senza interpolare
            v = 2 ** ((c["tasto"] - root) / 12) * c["sr"]
            c["x"] = soxr.resample(c["x"], v, SR, "VHQ")
            c["rel"] = None if c["rel"] is None else soxr.resample(c["rel"], v, SR, "VHQ")
            q = SR / v
            ls, le, xf = c["ciclo"]
            c["ciclo"] = (*rifinisci_ciclo(c["x"], round(ls * q), round(le * q)), xf)
            c["per"], c["sr"], root = c["per"] * q, SR, c["tasto"]
            c["x"], tenuta = spiana(c["x"], c["ciclo"][0], c["ciclo"][1])
            if c["rel"] is not None:
                c["rel"] = c["rel"] * tenuta
            i = p.campione(c["x"], c["sr"], ciclo=c["ciclo"], periodo=c["per"])
            comune = {"lo": c["tasto"], "hi": c["tasto"], "lv": 0, "hv": 127, "root": round(root, 4), "tr": 1.0, "g": round(liv * c["a"], 5), "pan": 0.0,
                      "rr": [1, 1], "vt": 0.0, "a": 0.0005, "h": 0, "d": 0, "s": 1, "r": 0.12, "un": False, "rg": c["tasto"]}
            reg.append({"c": i, **comune})
            if c["rel"] is not None:
                j = p.campione(c["rel"], c["sr"])
                reg.append({"c": j, **comune, "rel": 2, "mx": 1e9})
        guadagni = pareggia({c["tasto"]: sonorita_canna(c["x"], c["ciclo"][0]) for c in canne})
        for r in reg:
            r["g"] = round(r["g"] * guadagni[r["rg"]], 5)
        nome = REGISTRI[cart]
        # le estreme si coprono con la canna più vicina
        tasti = sorted(c["tasto"] for c in canne)
        p.strumenti[nome] = {"regioni": reg, "lo": tasti[0], "hi": tasti[-1]}
        print(t("  {stop:18s} {name:5s} {pipes} pipes {low}-{high}  A = {hz:.1f} Hz", stop=d["Name"], name=nome, pipes=len(canne), low=tasti[0], high=tasti[-1], hz=440 * 2 ** (med / 1200)), flush=True)
    if mancano := set(REGISTRI) - fatti:
        raise RuntimeError(t("stops not found: {stops}", stops=mancano))


def rifinisci_ciclo(x: np.ndarray, ls: int, le: int, raggio: int = 6) -> tuple[int, int]:
    """Dopo il ricampionamento la fine del ciclo cade tra due frame: si sceglie quello che si salda meglio con l'inizio."""
    le, w = min(le, len(x)), min(1024, ls)
    a = x[ls - w:ls].astype(np.float64)

    def intesa(z: int) -> float:
        b = x[z - w:z].astype(np.float64)
        return float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum() + 1e-20))
    return ls, max(range(max(ls + 16, w, le - raggio), min(len(x), le + raggio) + 1), key=intesa)


def spiana(x: np.ndarray, ls: int, le: int, soglia_db: float = 2.5) -> tuple[np.ndarray, float]:
    """Toglie i vuoti e i rigonfiamenti lenti di una canna tenuta (nel ciclo tornerebbero a ogni giro, come un tremolo zoppo).
    Restituisce il campione e il guadagno medio della tenuta, da dare anche al rilascio."""
    passo, da = SR // 40, int(0.25 * SR)
    if le - da < SR // 2:
        return x, 1.0
    lungo = np.concatenate([x[:le], np.resize(x[ls:le], (SR // 4, x.shape[1]))])  # oltre la fine si continua nel ciclo
    e = np.concatenate([[0.0], np.cumsum((lungo.astype(np.float64) ** 2).mean(1))])
    t = np.arange(da, le + 1, passo)
    m = SR // 16
    liv = 10 * np.log10((e[np.minimum(t + m, len(e) - 1)] - e[t - m]) / (2 * m) + 1e-14)
    liv = np.convolve(np.pad(liv, 2, "edge"), np.ones(5) / 5, "valid")
    if liv.max() - liv.min() <= soglia_db:
        return x, 1.0
    db = np.clip(0.8 * (np.median(liv) - liv), -9, 9)
    dentro = t >= ls
    if dentro.any():  # il guadagno alla fine del ciclo deve essere quello dell'inizio
        a, b = float(np.interp(ls, t, db)), float(np.interp(le, t, db))
        db = db + (a - b) * np.clip((t - ls) / max(1, le - ls), 0, 1)
    db = db * np.clip((t - da) / (0.15 * SR), 0, 1)
    g = 10 ** (np.interp(np.arange(len(x)), t, db, right=db[-1]) / 20)
    return (x * g[:, None]).astype(np.float32), float(10 ** (np.mean(db[dentro]) / 20)) if dentro.any() else 1.0


def sonorita_canna(x: np.ndarray, ls: int) -> float:
    """Livello della tenuta in dB, pesato come l'orecchio (curva A)."""
    s = x[min(ls, int(0.4 * SR)):]
    s = s[: 2 * SR]
    f = np.fft.rfftfreq(len(s), 1 / SR) + 1e-9
    a = 12194**2 * f**4 / ((f**2 + 20.6**2) * np.sqrt((f**2 + 107.7**2) * (f**2 + 737.9**2)) * (f**2 + 12194**2))
    p = (np.abs(np.fft.rfft(s * np.hanning(len(s))[:, None], axis=0)) ** 2).sum(1)
    return 10 * float(np.log10((p * a**2).sum() / len(s) ** 2 + 1e-15))


def pareggia(livelli: dict[int, float], quanto: float = 0.7, tetto: float = 9.0) -> dict[int, float]:
    """I microfoni in chiesa sentono canne vicine a livelli molto diversi (fino a 14 dB): il guadagno di ognuna
    la avvicina alla curva del suo registro, che resta quella dell'organo vero."""
    tasti = sorted(livelli)
    y = np.array([livelli[t] for t in tasti])
    out = {}
    for i, t in enumerate(tasti):
        d = np.array(tasti) - t
        w = np.exp(-0.5 * (d / 7) ** 2)
        for _ in range(3):  # retta locale, poco sensibile alle canne fuori posto
            k = np.polyfit(d, y, 1, w=np.sqrt(w))
            scarto = np.abs(y - np.polyval(k, d))
            w = np.exp(-0.5 * (d / 7) ** 2) / (1 + (scarto / 3) ** 2)
        out[t] = round(10 ** (float(np.clip(quanto * (k[1] - y[i]), -tetto, tetto)) / 20), 4)
    return out


def _canna(v: tuple) -> dict | None:
    f, tasto, a, arm = v
    x, sr, m = K.leggi(f)
    if not m["cicli"]:
        return None
    f0 = 440 * 2 ** ((tasto - 69) / 12)
    ls, le = max(m["cicli"], key=lambda c: (c[1] - c[0]) + 0.2 * c[1])
    cue = m["cue"][0] if m["cue"] else None
    dev, fid = K.misura_cent(x[: max(le, sr)], sr, f0 * arm / 8, cerca=45, da=0.3)
    per = sr / f0 * (2 if arm < 8 else 1)
    att = max(0, K.attacco(x, sr, -50) - int(0.004 * sr))
    y = x[att:le + 2].copy()
    y[:32] *= np.linspace(0, 1, 32, dtype=np.float32)[:, None]
    rel = None
    if cue and cue < len(x) - sr // 5:
        rel = x[cue:]
        z = K.coda(rel, sr, -57)
        rel = rel[:z].copy()
        n = min(len(rel) // 3, int(0.5 * sr))
        rel[-n:] *= (np.cos(np.linspace(0, np.pi, n)) * 0.5 + 0.5).astype(np.float32)[:, None]
    xf = min(256, ls - att, le - ls)  # i cicli del set sono già curati: basta una dissolvenza brevissima
    return dict(tasto=tasto, a=a, x=y, sr=sr, ciclo=(ls - att, le - att, max(0, xf)), rel=rel, dev=dev, fid=fid, per=per)


def pedale(note: list[Note]) -> list[Note]:
    """Le note che il pedale raddoppia: la più grave in ogni momento, se sta nell'estensione dei piedi."""
    ord_ = sorted(note, key=lambda n: (n.start, n.pitch))
    fuori = []
    attive: list[Note] = []
    for i, n in enumerate(ord_):
        attive = [a for a in attive if a.start + a.duration > n.start + 0.01]
        insieme = [q for q in ord_[i + 1:i + 12] if q.start - n.start < 0.03]
        if n.pitch <= 57 and all(a.pitch >= n.pitch for a in attive + insieme):
            fuori.append(n)
        attive.append(n)
    return fuori
