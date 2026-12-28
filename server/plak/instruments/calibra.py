"""Taratura: porta ogni strumento allo stesso volume percepito e ne salva guadagno ed estensione in `taratura.json`."""
from __future__ import annotations

import json
import os
import time

import numpy as np

from plak.core.lang import t
from plak.core.models import Note
from plak.core.paths import instruments_dir

from . import catalog, pacchi
from .campioni import misura_cent
from .nucleo import SR
from .render import rendi_senza_taratura

VERSIONE = 1


def frase_di_prova(s: catalog.Strumento) -> tuple[list[Note], float]:
    """La stessa per tutti: linea nel registro centrale, più accordi per chi li sa fare; un ritmo per le batterie."""
    if s.kit:
        n = [Note(pitch=42, start=i * .25, duration=.1, velocity=.62) for i in range(16)]
        n += [Note(pitch=36, start=t, duration=.2, velocity=.88) for t in (0, .75, 1.25, 2, 2.75, 3.25)] + [Note(pitch=38, start=t, duration=.2, velocity=.84) for t in (.5, 1.5, 2.5, 3.5)]
        return n, 4.0
    i = s.info
    centro = min(max(38 if i.family == "Bassi" else 60, i.low + 6), max(i.low + 6, i.high - 13))
    note = [Note(pitch=min(127, centro + g), start=k * .5, duration=.48, velocity=.75) for k, g in enumerate((0, 4, 7, 12, 11, 7, 5, 2))]
    if i.polyphonic:
        note += [Note(pitch=min(127, centro + g), start=t, duration=.98, velocity=.72) for t, acc in ((4, (-5, 0, 4, 7)), (5, (-3, 0, 5, 9)), (6, (-5, -1, 2, 7)), (7, (-5, 0, 4, 12))) for g in acc if i.low <= centro + g <= i.high]
        return note, 8.0
    return note, 4.0


def sonorita(x: np.ndarray) -> float:
    import pyloudnorm
    return float(pyloudnorm.Meter(SR).integrated_loudness(x.astype(np.float64)))


# senza un'altezza definita, o con parziali che non sono armonici: l'intonazione non si misura così
NON_INTONATI = {"strings.orchestrahit", "perc.churchbell", "perc.agogo", "perc.woodblock", "perc.reversecymbal", "perc.tubular", "perc.crotales", "perc.handchimes", "world.didgeridoo", "world.taiko", "world.tabla",
                "world.darbuka", "world.framedrum", "world.gong", "bell.fm", "bell.church", "bell.crystal", "strings.collegno", "perc.timpani", "world.glass", "winds.bottle", "guitar.harmonics", "winds.contrabassoon"}


def cent_insieme(x: np.ndarray, f0: float) -> float:
    """Un coro non ha un'altezza sola: si prende il baricentro dell'energia attorno alle prime otto armoniche (±80 cent)."""
    y = x.mean(1) if x.ndim == 2 else x
    y = y[len(y) // 6:]
    sp, f = np.abs(np.fft.rfft(y * np.hanning(len(y)), 2 ** 19)) ** 2, np.fft.rfftfreq(2 ** 19, 1 / SR)
    somma = peso = 0.0
    for h in range(1, 9):
        m = (f > f0 * h * 2 ** (-80 / 1200)) & (f < f0 * h * 2 ** (80 / 1200))
        e = sp[m].sum()
        if e > 0:
            somma += np.sqrt(e) * float((1200 * np.log2(f[m] / (f0 * h)) * sp[m]).sum() / e)
            peso += np.sqrt(e)
    return somma / peso if peso else 0.0


def accorda_insieme(s: catalog.Strumento, lo: int, hi: int) -> dict[int, float]:
    acc: dict[int, float] = {}
    for _ in range(2):
        for k in range(lo, hi + 1):
            x = rendi_senza_taratura(s, [Note(pitch=k, start=0, duration=4, velocity=.7)], 4, secco=True, accordatura=acc)
            dev = cent_insieme(x[:4 * SR], 440 * 2 ** ((k - 69) / 12))
            if abs(dev) > 4:  # sotto, è il respiro del coro
                acc[k] = round(max(-40.0, min(40.0, acc.get(k, 0.0) - dev)), 2)
    return acc


def accorda(s: catalog.Strumento, lo: int, hi: int) -> dict[int, float]:
    """Ascolta ogni tasto dei campioni e annota di quanti cent correggerlo. Il pianoforte resta com'è: la sua accordatura allargata è voluta."""
    if s.motore not in "pg" or s.kit or s.info.id in NON_INTONATI or s.info.id.startswith("piano."):
        return {}
    if s.motore == "p" and s.info.id.startswith("choir."):
        return accorda_insieme(s, lo, hi)
    acc: dict[int, float] = {}
    for giro in range(2):  # la seconda passata rifinisce i soli tasti corretti
        for k in sorted(acc) if giro else range(lo, hi + 1):
            x = rendi_senza_taratura(s, [Note(pitch=k, start=0, duration=2.6, velocity=.7)], 2.6, secco=True, accordatura=acc)
            dev, fid = misura_cent(x[: int(2.6 * SR)], SR, 440 * 2 ** ((k - 69) / 12), 60)
            if fid > .28 and .8 < abs(dev) and abs(acc.get(k, 0.0) - dev) < 45:
                acc[k] = round(acc.get(k, 0.0) - dev, 2)
    return acc


def misura(s: catalog.Strumento) -> dict:
    note, durata = frase_di_prova(s)
    x = rendi_senza_taratura(s, note, durata)
    l, picco = sonorita(x), float(np.abs(x).max())
    if not np.isfinite(l) or picco < 1e-4:
        raise RuntimeError(t("{id}: silent in the test phrase", id=s.info.id))
    mira = -30.0 if s.motore == "t" else -17.0 if s.kit else -18.5 if s.info.polyphonic else -20.0
    g = 10 ** ((mira - l) / 20)
    g = min(g, 1.0 / picco)  # i suoni brevi e i sub non devono mangiarsi tutto il margine
    lo, hi = s.info.low, s.info.high
    if s.motore == "p" and not s.kit:
        k = pacchi.apri(s.dove[0]).strumenti[s.dove[1]]
        scritta = catalog._tabella()[s.info.id].info
        lo, hi = (scritta.low, scritta.high) if scritta.high else (k["lo"], k["hi"])
    acc = accorda(s, lo, hi)
    return {**({"acc": acc} if acc else {}), "g": round(float(g), 5), "lo": lo, "hi": hi, "lufs": round(l + 20 * float(np.log10(g)), 2), "picco": round(picco * float(g), 3)}


def da_tarare(pacchi_nuovi: set[str]) -> set[str]:
    """The instruments of the packs just built, plus those never calibrated."""
    p = instruments_dir() / "taratura.json"
    note = json.loads(p.read_text())["strumenti"] if p.exists() else {}  # it
    tutti = [catalog.strumento(i.id) for i in catalog.list_instruments()]
    return {s.info.id for s in tutti if s.info.id not in note or (s.motore == "p" and s.dove[0] in pacchi_nuovi) or (s.motore == "o" and "organo" in pacchi_nuovi)}


def tara(solo: set[str] | None = None, rifai: bool = True) -> dict[str, dict]:
    dest = instruments_dir() / "taratura.json"
    vecchia = json.loads(dest.read_text())["strumenti"] if dest.exists() else {}  # it
    nuova = dict(vecchia)
    t0 = time.time()
    for i in catalog.list_instruments():
        if (solo and i.id not in solo) or (not rifai and i.id in vecchia):
            continue
        nuova[i.id] = misura(catalog.strumento(i.id))
        valori = {k: v for k, v in nuova[i.id].items() if k != "acc"}
        print(t("  {id:34s} {values} corrected {n}", id=i.id, values=str(valori), n=len(nuova[i.id].get("acc", {}))), flush=True)
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps({"versione": VERSIONE, "strumenti": nuova}, separators=(",", ":")))  # it
    os.replace(tmp, dest)
    print(t("  calibrated in {seconds:.0f} s", seconds=time.time() - t0), flush=True)
    return nuova
