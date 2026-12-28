"""Pacchi di campioni a runtime: si aprono con memmap e si trasformano le note in voci per il nucleo C."""
from __future__ import annotations

import collections
import json
import threading
from dataclasses import dataclass, field

import numpy as np

from plak.core.models import Note
from plak.core.paths import instruments_dir

from .nucleo import SR, VOCE, campionatore

_aperti: dict[str, "Pacco"] = {}
_lucchetto = threading.Lock()


# tasti il cui campione è stonato in sé (fondamentale e ottava non vanno d'accordo): suona il vicino, trasposto
PRESTITI = {"perc.steeldrum": {61: 60, 62: 63}}


@dataclass
class Pacco:
    pcm: np.ndarray
    base: int
    campioni: list[dict]
    strumenti: dict[str, dict]
    mappe: dict[str, dict[int, list]] = field(default_factory=dict)

    def mappa(self, sid: str) -> dict[int, list]:
        """tasto -> regioni, calcolata una volta."""
        if sid not in self.mappe:
            m: dict[int, list] = collections.defaultdict(list)
            for r in self.strumenti[sid]["regioni"]:
                for k in range(r["lo"], r["hi"] + 1):
                    m[k].append(r)
            for k, da in PRESTITI.get(sid, {}).items():
                if m.get(da):
                    m[k] = m[da]
            self.mappe[sid] = m
        return self.mappe[sid]


def apri(nome: str) -> Pacco:
    with _lucchetto:
        if nome not in _aperti:
            d = instruments_dir() / "packs"
            i = json.loads((d / f"{nome}.json").read_text())
            pcm = np.memmap(d / f"{nome}.i16", np.int16, "r")
            _aperti[nome] = Pacco(pcm, pcm.ctypes.data, i["campioni"], i["strumenti"])  # it
        return _aperti[nome]


def esiste(nome: str) -> bool:
    d = instruments_dir() / "packs"
    return (d / f"{nome}.json").exists() and (d / f"{nome}.i16").exists()


def voci(p: Pacco, sid: str, note: list[Note], *, attacco: float = 1.0, rilascio: float = 1.0, brillantezza: float = 0.0,
         dinamica: float = 1.0, trasponi: float = 0.0, guadagno: float = 1.0, incrocio: float = 0.03, da_vicino: bool = False, accordatura: dict[int, float] | None = None,
         pezzi: dict[int, float] | None = None) -> list[tuple]:
    """Una riga VOCE per regione suonata. I round robin avanzano per tasto, quindi la resa è deterministica. `pezzi`: tasto -> dB in più."""
    mappa = p.mappa(sid)
    tasti = sorted(mappa)
    giro: dict[int, int] = collections.defaultdict(int)
    out: list[tuple] = []
    soffocate: list[tuple[int, int, int]] = []  # (indice voce, gruppo, inizio) per i charleston
    for n in note:
        k, dk = n.pitch, trasponi + (accordatura.get(n.pitch, 0.0) / 100 if accordatura else 0.0)
        if k not in mappa:
            if da_vicino or not tasti:
                continue
            vicino = min(tasti, key=lambda t: abs(t - k))
            if abs(vicino - k) > 12:
                continue
            k = vicino
        v = max(1, min(127, round(n.velocity * 127)))
        regs = mappa[k]
        volume = guadagno * 10 ** ((pezzi or {}).get(k, 0.0) / 20)
        gi = giro[k]
        giro[k] += 1
        t0 = max(0, round(n.start * SR))
        dur = max(1, round(n.duration * SR))
        rilasci = {}
        for r in regs:
            if r.get("rel") == 2 and r["lv"] <= v <= r["hv"]:  # rilascio in fase, d'organo
                rilasci.setdefault(r["rg"], []).append(r)
        for r in regs:
            if not r["lv"] <= v <= r["hv"] or r.get("rel") == 2:
                continue
            q, tot = r["rr"]
            if tot > 1 and gi % tot != q - 1:
                continue
            c = p.campioni[r["c"]]
            passo = 2 ** ((n.pitch - r["root"] + dk) * r["tr"] / 12 if r["tr"] == 1 else ((k - r["root"]) * r["tr"] + dk) / 12) * c["sr"] / SR
            g = r["g"] * c["g"] * volume * (1 - r["vt"] * dinamica + r["vt"] * dinamica * (v / 127) ** 2)
            if xv := r.get("xv"):
                a, b, e, f = xv
                if b > a:
                    g *= min(1.0, max(0.0, (v - a) / (b - a))) ** 0.5
                if f > e:
                    g *= min(1.0, max(0.0, (f - v) / (f - e))) ** 0.5
            gl, gr = g * min(1.0, 1 - r["pan"]), g * min(1.0, 1 + r["pan"])
            taglio = 0.0
            if brillantezza < 0:
                taglio = min(20000.0, 18000 * 2 ** (brillantezza * 4.5) * (0.5 + 0.5 * v / 127))
            if r.get("rel"):
                durs = dur / SR
                g2 = 10 ** (-r["rt"] * durs / 20)
                if max(gl, gr) * g2 < 4e-4:  # sotto -68 dB: non si sente, non si paga
                    continue
                out.append((p.base + c["pos"] * 2, 0, c["n"], 0, t0 + dur, -1, passo, 1.0, 0.0, 0, 0, 0, 0, 0, gl * g2, gr * g2, 0, 0,
                            r["a"], 0, 0, 1, 0.05, taglio, 0, c["ch"], 1))
                continue
            rp = rc = None
            if r.get("rg") in rilasci:
                cand = rilasci[r["rg"]]
                ms = dur / SR * 1000
                rr = next((x for x in cand if ms <= x["mx"]), cand[-1])
                rc = p.campioni[rr["c"]]
                rp = passo / c["sr"] * rc["sr"] * 2 ** ((r["root"] - rr["root"]) / 12)
                g3 = rr["g"] * rc["g"] * gl / (r["g"] * c["g"]), rr["g"] * rc["g"] * gr / (r["g"] * c["g"])
            if r.get("gr"):
                soffocate.append((len(out), r["gr"], t0))
            if r.get("ob"):
                for j, gr_, t in soffocate:
                    if gr_ == r["ob"] and t < t0:
                        z = list(out[j])
                        if z[5] < 0 or z[4] + z[5] > t0:
                            z[5], z[22] = max(1, t0 - z[4]), 0.03
                            out[j] = tuple(z)
            out.append((p.base + c["pos"] * 2, p.base + rc["pos"] * 2 if rc else 0, c["n"], rc["n"] if rc else 0, t0,
                        -1 if r["un"] else dur, passo, rp or 1.0, 0.0, c["ls"], c["le"], c["xf"], c["per"] if rc else 0, 0,
                        gl, gr, g3[0] if rc else 0, g3[1] if rc else 0,
                        r["a"] * attacco if r["a"] > 0.002 else max(r["a"], 0.0004) + max(0.0, attacco - 1) * 0.03, r["h"], r["d"], r["s"],
                        max(0.008, r["r"] * rilascio), taglio, incrocio, c["ch"], rc["ch"] if rc else 1))
    return out


def rendi(nome: str, sid: str, note: list[Note], minimo: int, massimo: int | None = None, **k) -> np.ndarray:
    v = voci(apri(nome), sid, note, **k)
    if not v:
        return np.zeros((minimo, 2), np.float32)
    return campionatore(np.array(v, VOCE), minimo, massimo)
