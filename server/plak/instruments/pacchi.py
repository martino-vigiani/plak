"""Pacchi di campioni a runtime: le note diventano voci per il nucleo C, e in memoria si aprono solo i campioni che suonano, solo fin dove suonano."""
from __future__ import annotations

import collections
import json
import threading
from dataclasses import dataclass, field

import numpy as np

from plak.core.models import Note

from . import packfile
from .nucleo import SR, VOCE, lib, uscita

_aperti: dict[str, "Pacco"] = {}
_lucchetto = threading.Lock()
PEZZO = 32768           # the block of `ott_campionatore`: cutting a render there changes no bit
MARGINE = 1500          # frames the core may read past the last one that sounds: filter, phase alignment, half-finished blocks
FASE = 2400 + MARGINE   # frames of a recorded release read to find where to enter it
MEMORIA = 384 << 20     # the most that one stretch of a render asks for, and that a process keeps while it plays
RIPOSO = 192 << 20      # decoded samples a process keeps between one render and the next


# tasti il cui campione è stonato in sé (fondamentale e ottava non vanno d'accordo): suona il vicino, trasposto
PRESTITI = {"perc.steeldrum": {61: 60, 62: 63}}


class _Memoria:
    """The decoded samples, the last used ones up to a fixed size. Whoever plays holds the arrays too: throwing one out never pulls it
    from under a render in progress."""

    def __init__(self, tetto: int):
        self.tetto, self.byte = tetto, 0
        self.dati: collections.OrderedDict[tuple, tuple[np.ndarray, int]] = collections.OrderedDict()
        self.lucchetto = threading.Lock()

    def prendi(self, p: "Pacco", i: int, frame: int) -> np.ndarray:
        """Sample `i`, valid at least up to `frame`. It is as long as the whole one, but what is not decoded takes no memory."""
        c = p.campioni[i]
        chiave, n = (id(p), i), c["n"]
        with self.lucchetto:
            noto, fatti = self.dati.get(chiave, (None, 0))
            if noto is not None:
                self.dati.move_to_end(chiave)
                if fatti >= min(frame, n):
                    return noto
        frame = min(n, max(frame, 2 * fatti))
        if frame > .7 * n:
            frame = n
        x = packfile.decode(p.file.data(i), np.empty((n, c["ch"]), np.int16), frame)
        with self.lucchetto:
            _, prima = self.dati.pop(chiave, (None, 0))
            self.dati[chiave] = x, frame
            self.byte += (frame - prima) * c["ch"] * 2
            self._entro(self.tetto)
        return x

    def _entro(self, tetto: int) -> None:
        while self.byte > tetto and len(self.dati) > 1:
            _, (y, m) = self.dati.popitem(last=False)
            self.byte -= m * y.shape[1] * 2

    def riduci(self, tetto: int) -> None:
        with self.lucchetto:
            self._entro(tetto)


_memoria = _Memoria(MEMORIA)


@dataclass
class Pacco:
    nome: str
    file: packfile.Reader | None    # None: a pack still in the old format, which is only mapped
    pcm: np.ndarray | None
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
            d = packfile.folder()
            indice = (d / f"{nome}.json").read_bytes()
            i = json.loads(indice)
            file, pcm = _campioni(nome, indice)
            _aperti[nome] = Pacco(nome, file, pcm, i["campioni"], i["strumenti"])  # it
        return _aperti[nome]


def _campioni(nome: str, indice: bytes) -> tuple[packfile.Reader | None, np.ndarray | None]:
    nuovo, vecchio = (packfile.folder() / f"{nome}{s}" for s in (".flacs", ".i16"))
    for ultimo in (False, True):    # a conversion may end between the two looks: the new file is there before the old one goes
        try:
            return packfile.Reader(nuovo, indice), None
        except (FileNotFoundError, packfile.Damaged):
            if ultimo:
                raise
        try:
            return None, np.memmap(vecchio, np.int16, "r")
        except FileNotFoundError:
            continue
    raise AssertionError


def esiste(nome: str) -> bool:
    d = packfile.folder()
    return (d / f"{nome}.json").exists() and any((d / f"{nome}{s}").exists() for s in (".flacs", ".i16"))


def voci(p: Pacco, sid: str, note: list[Note], *, attacco: float = 1.0, rilascio: float = 1.0, brillantezza: float = 0.0,
         dinamica: float = 1.0, trasponi: float = 0.0, guadagno: float = 1.0, incrocio: float = 0.03, da_vicino: bool = False, accordatura: dict[int, float] | None = None,
         pezzi: dict[int, float] | None = None) -> list[tuple]:
    """Una riga VOCE per regione suonata, che al posto dei puntatori ha il numero del campione più uno (0 = niente): li mette `suona`. I round robin avanzano per tasto, quindi la resa è deterministica. `pezzi`: tasto -> dB in più."""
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
                out.append((r["c"] + 1, 0, c["n"], 0, t0 + dur, -1, passo, 1.0, 0.0, 0, 0, 0, 0, 0, gl * g2, gr * g2, 0, 0,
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
            out.append((r["c"] + 1, rr["c"] + 1 if rc else 0, c["n"], rc["n"] if rc else 0, t0,
                        -1 if r["un"] else dur, passo, rp or 1.0, 0.0, c["ls"], c["le"], c["xf"], c["per"] if rc else 0, 0,
                        gl, gr, g3[0] if rc else 0, g3[1] if rc else 0,
                        r["a"] * attacco if r["a"] > 0.002 else max(r["a"], 0.0004) + max(0.0, attacco - 1) * 0.03, r["h"], r["d"], r["s"],
                        max(0.008, r["r"] * rilascio), taglio, incrocio, c["ch"], rc["ch"] if rc else 1))
    return out


def suona(p: Pacco, righe: list[tuple], minimo: int, massimo: int | None = None) -> np.ndarray:
    """Le voci di `voci` diventano audio. Una resa che chiede più di MEMORIA si fa a tratti: stessi bit, memoria limitata."""
    v = np.array(righe, VOCE)
    if p.pcm is not None:
        dove = np.array([0, *(p.pcm.ctypes.data + c["pos"] * 2 for c in p.campioni)], np.uint64)
        v["pcm"], v["rpcm"] = dove[v["pcm"]], dove[v["rpcm"]]
        fine = lib().ott_prepara(v.ctypes.data, len(v))
        out = uscita(minimo, fine, massimo)
        lib().ott_campionatore(v.ctypes.data, len(v), out.ctypes.data, len(out))
        return out
    quale, rquale = v["pcm"].astype(np.int64) - 1, v["rpcm"].astype(np.int64) - 1
    grande = np.array([2 * c["ch"] for c in p.campioni])
    ciclo, tenuta = v["le"] > v["ls"], v["durata"] >= 0
    coda, limite = (rquale >= 0) & tenuta, np.inf if massimo is None else max(minimo, massimo)

    # what each voice reads and when, worked out without the core: always a little more, never less
    inizio, stacco = v["inizio"].astype(np.float64), np.where(tenuta, v["inizio"] + v["durata"], np.inf)  # it
    fini = np.minimum(np.where(ciclo, np.inf, inizio + (v["frame"] - v["partenza"]) / v["passo"] + 1),
                      stacco + (np.where(coda, v["incrocio"], v["ril"]) + .002) * SR)
    serve = np.minimum(v["partenza"] + (np.minimum(fini, limite) - inizio + 256) * v["passo"] + MARGINE, np.where(ciclo, v["le"], v["frame"]))
    rserve = np.minimum(FASE + (limite - stacco[coda]) * v["rpasso"][coda], v["rframe"][coda])
    quanto = np.zeros(len(p.campioni), np.int64)
    np.maximum.at(quanto, quale, np.maximum(serve, 0).astype(np.int64))
    np.maximum.at(quanto, rquale[coda], np.maximum(rserve, 0).astype(np.int64))
    ci_sta = int((quanto * grande).sum()) <= MEMORIA

    fine = _allinea(p, v, quale, rquale, quanto if ci_sta else None, grande, coda & (v["periodo"] >= 8))
    out = uscita(minimo, fine, massimo)
    fini = np.where(coda, np.maximum(fini, stacco + (v["rframe"] - v["rda"]) / v["rpasso"] + 1), fini) + 2
    primo = (inizio // PEZZO).astype(np.int64)
    ultimo = np.minimum(fini, len(out)) // PEZZO
    pezzi, da = -(-len(out) // PEZZO), 0
    while da < pezzi:
        a, presi, byte = pezzi if ci_sta else da, set(), 0
        while a < pezzi:        # as many blocks as fit
            ora = (primo <= a) & (ultimo >= a)
            nuovi = (set(quale[ora].tolist()) | set(rquale[ora & coda].tolist())) - presi
            byte += sum(int(quanto[i] * grande[i]) for i in nuovi)
            if a > da and byte > MEMORIA:
                break
            presi |= nuovi
            a += 1
        ora = (primo < a) & (ultimo >= da)
        if ora.any():
            q = v[ora]
            tieni = _punta(p, q, quale[ora], rquale[ora], quanto)
            q["inizio"] -= da * PEZZO  # it
            tratto = out[da * PEZZO: a * PEZZO]
            lib().ott_campionatore(q.ctypes.data, len(q), tratto.ctypes.data, len(tratto))
            del tieni
        da = a
    _memoria.riduci(RIPOSO)
    return out


def _punta(p: Pacco, v: np.ndarray, quale: np.ndarray, rquale: np.ndarray, quanto: np.ndarray) -> dict[int, np.ndarray]:
    """Writes the pointers. They hold as long as the caller keeps what comes back."""
    tieni = {i: _memoria.prendi(p, i, int(quanto[i])) for i in sorted({*quale.tolist(), *rquale.tolist()} - {-1})}
    dove = np.zeros(len(p.campioni) + 1, np.uint64)
    for i, x in tieni.items():
        dove[i] = x.ctypes.data
    v["pcm"], v["rpcm"] = dove[quale], dove[rquale]     # -1 is the last one, which stays zero
    return tieni


def _allinea(p: Pacco, v: np.ndarray, quale: np.ndarray, rquale: np.ndarray, quanto: np.ndarray | None, grande: np.ndarray, legge: np.ndarray) -> int:
    """`ott_prepara`: the core listens to a voice and to its recorded release, to join them in phase (only the `legge` voices). Returns
    where the last one ends. `quanto`: how much of each sample the whole render needs, when it all fits; otherwise only what is heard here."""
    v["pcm"], v["rpcm"] = 0, rquale >= 0        # not read for the others: it only says that a release exists
    fine, altri, fila, da = 0, np.flatnonzero(~legge), np.flatnonzero(legge), 0
    if len(altri):
        q = v[altri]
        fine = lib().ott_prepara(q.ctypes.data, len(q))
    qui = np.minimum(v["partenza"] + v["durata"] * v["passo"] + MARGINE, np.where(v["le"] > v["ls"], v["le"], v["frame"])).astype(np.int64)
    while da < len(fila):
        a, poco, byte = len(fila), quanto, 0
        if poco is None:
            a, poco = da, np.zeros(len(p.campioni), np.int64)
            while a < len(fila) and byte < MEMORIA:
                for i, n in ((quale[fila[a]], qui[fila[a]]), (rquale[fila[a]], FASE)):
                    byte += max(0, int(n - poco[i])) * int(grande[i])
                    poco[i] = max(poco[i], n)
                a += 1
        ora = fila[da:a]
        q = v[ora]
        tieni = _punta(p, q, quale[ora], rquale[ora], poco)
        fine = max(fine, lib().ott_prepara(q.ctypes.data, len(q)))
        v["rda"][ora] = q["rda"]
        del tieni
        da = a
    return fine


def rendi(nome: str, sid: str, note: list[Note], minimo: int, massimo: int | None = None, **k) -> np.ndarray:
    p = apri(nome)
    v = voci(p, sid, note, **k)
    if not v:
        return np.zeros((minimo, 2), np.float32)
    return suona(p, v, minimo, massimo)
