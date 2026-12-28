"""Catalogo degli strumenti: elenco, id stabili e ricerca tollerante in italiano e in inglese."""
from __future__ import annotations

import functools
import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from plak.core.models import InstrumentInfo
from plak.core.paths import instruments_dir

from .elenco import TABELLA
from .organo import REGISTRAZIONI

BANCO_GM = "MuseScore_General.sf2"

# Batterie: nota GM -> pezzo. Vale per ogni strumento della famiglia «Batterie» e per «drums.percussion».
DRUM_MAP: dict[int, str] = {
    35: "Cassa 2", 36: "Cassa", 37: "Bordo del rullante", 38: "Rullante", 39: "Battito di mani", 40: "Rullante 2", 41: "Timpano basso", 42: "Charleston chiuso",
    43: "Timpano", 44: "Charleston a pedale", 45: "Tom basso", 46: "Charleston aperto", 47: "Tom medio-basso", 48: "Tom medio", 49: "Crash", 50: "Tom alto",
    51: "Ride", 52: "China", 53: "Campana del ride", 54: "Tamburello", 55: "Splash", 56: "Campanaccio", 57: "Crash 2", 58: "Vibraslap", 59: "Ride 2",
    60: "Bongo alto", 61: "Bongo basso", 62: "Conga alta stoppata", 63: "Conga alta", 64: "Conga bassa", 65: "Timbales alto", 66: "Timbales basso",
    67: "Agogo alto", 68: "Agogo basso", 69: "Cabasa", 70: "Maracas", 71: "Fischietto corto", 72: "Fischietto lungo", 73: "Guiro corto", 74: "Guiro lungo",
    75: "Claves", 76: "Legnetto alto", 77: "Legnetto basso", 78: "Cuica chiusa", 79: "Cuica aperta", 80: "Triangolo chiuso", 81: "Triangolo aperto",
    82: "Shaker", 83: "Sonagli",
}

# la parola secca, com'è detta di solito -> lo strumento che ci si aspetta
PREFERITI = {
    "piano": "piano.grand", "pianoforte": "piano.grand", "organo": "organ.church.plenum", "organ": "organ.church.plenum", "church organ": "organ.church.plenum",
    "pipe organ": "organ.church.plenum", "organo da chiesa": "organ.church.plenum", "basso": "bass.electric.finger", "bass": "bass.electric.finger",
    "batteria": "drums.rock", "drums": "drums.rock", "drum kit": "drums.rock", "chitarra": "guitar.acoustic", "guitar": "guitar.acoustic",
    "chitarra elettrica": "guitar.electric.clean", "electric guitar": "guitar.electric.clean", "archi": "strings.ensemble", "strings": "strings.ensemble",
    "violini": "strings.violins", "coro": "choir.ah", "choir": "choir.ah", "voci": "choir.ah", "ottoni": "brass.ensemble", "brass": "brass.ensemble",
    "fiati": "winds.ensemble", "legni": "winds.ensemble", "sax": "winds.sax.alto", "sassofono": "winds.sax.alto", "saxophone": "winds.sax.alto",
    "synth": "synth.poly", "sintetizzatore": "synth.poly", "lead": "lead.saw", "pad": "pad.warm", "tappeto": "pad.warm", "pluck": "pluck.supersaw", "campane": "perc.tubular",
    "campana": "perc.churchbell", "bells": "perc.tubular", "808": "bass.808", "percussioni": "drums.percussion", "percussion": "drums.percussion",
    "piano elettrico": "keys.rhodes", "electric piano": "keys.rhodes", "contrabbasso": "bass.upright", "double bass": "bass.upright", "arpa": "strings.harp",
    "harp": "strings.harp", "flauto": "winds.flute", "flute": "winds.flute", "corno": "brass.horn", "horn": "brass.horn", "clavicembalo": "harpsichord.french",
    "harpsichord": "harpsichord.french", "flauto dolce": "winds.recorder", "recorder": "winds.recorder", "tamburo": "world.framedrum",
}
FAMIGLIE_EN = {
    "Organi": "organs organo", "Tastiere": "keys keyboard tastiera", "Archi": "strings arco", "Fiati": "winds woodwinds fiato legni", "Ottoni": "brass ottone",
    "Chitarre": "guitars chitarra", "Bassi": "bass basses basso", "Percussioni": "percussion mallets percussione", "Batterie": "drums drumkit kit batteria",
    "Voci": "voices vocals choir voce coro", "Synth": "synthesizer sintetizzatore synth", "Dal mondo": "world ethnic etnico etnici mondo tradizionale",
}
VUOTE = {"di", "da", "a", "al", "alla", "con", "il", "lo", "la", "i", "gli", "le", "un", "una", "uno", "e", "d", "l", "in", "per", "del", "della", "dei", "the", "of", "an", "and", "with",
         "suono", "sound", "strumento", "instrument", "tipo", "stile", "come", "like"}


@dataclass(frozen=True)
class Strumento:
    info: InstrumentInfo
    motore: str              # p, o, g, s, c
    dove: tuple              # argomenti del motore
    gm: tuple[int, int] | None
    kit: bool = False


def _gm(t: str) -> tuple[int, int] | None:
    return tuple(int(x) for x in t.split(":")) if t else None  # type: ignore[return-value]


def _parametri(motore: str, dove: tuple, mono: bool, kit: bool, iniziali: dict[str, float]) -> dict[str, Any]:
    def p(etichetta: str, minimo: float, massimo: float, valore: float) -> dict[str, Any]:
        return {"label": etichetta, "min": minimo, "max": massimo, "default": valore}
    d: dict[str, Any] = {}
    if motore == "o":
        d["registrazione"] = {"label": "Registrazione", "options": list(REGISTRAZIONI), "default": dove[0]}
        d["chiesa"] = p("Chiesa", 0, 1, .4)
        d["pedale"] = p("Pedale", 0, 1, 1 if dove[0] in ("pieno", "tutti", "principali", "ance", "pedale") else .7)
    d["brillantezza"] = p("Brillantezza", -1, 1, 0)
    if motore == "t":
        return d
    if motore != "o" and not kit:
        d["attacco"] = p("Attacco", .25, 4, 1)
    if motore != "o":
        d["rilascio"] = p("Rilascio", .25, 4, 1)
        d["spazio"] = p("Spazio", 0, 1, 0)
    if motore == "s":
        from .suoni import BASE, PATCH
        base = {**BASE, **PATCH[dove[0]]}
        if mono:
            d["scivolata"] = p("Scivolata", 0, .5, base["glide"])
        d["grinta"] = p("Grinta", 0, 1, base["drive"])
    d["umanizza"] = p("Umanizza", 0, 1, 0)
    for k, v in iniziali.items():
        d[k]["default"] = v
    return d


@functools.lru_cache(1)
def _tabella() -> dict[str, Strumento]:
    """Tutto ciò che Plak sa suonare, installato o no. L'estensione dei campioni si completa in `_estesi`."""
    out: dict[str, Strumento] = {}
    famiglia = ""
    for riga in TABELLA.strip().splitlines():
        if riga.startswith("#"):
            famiglia = riga[1:].strip()
            continue
        sid, nome, dove, gm, qualita, est, tag, opz = (x.strip() for x in riga.split("|"))
        tipo, resto = dove.split(":", 1)
        argomenti: tuple = _gm(resto) if tipo == "g" else (*resto.split("/"), sid)[:2] if tipo == "p" else (resto,)  # type: ignore[assignment]
        opzioni = opz.split()
        iniziali = {k: float(v) for k, v in (o.split("=") for o in opzioni if "=" in o)}
        mono, kit = "mono" in opzioni, "kit" in opzioni
        lo, hi = (int(x) for x in est.split("-")) if est else (0, 0)
        riserva = _gm(gm) or (argomenti if tipo == "g" else None)
        out[sid] = Strumento(InstrumentInfo(id=sid, name=nome, family=famiglia, tags=[t.strip() for t in tag.split(",") if t.strip()], low=lo, high=hi, polyphonic=not mono,
                                            quality=int(qualita), params=_parametri(tipo, argomenti, mono, kit, iniziali)), tipo, argomenti, riserva, kit)
    return out


def _firma() -> tuple:
    d = instruments_dir()
    return tuple((p.name, p.stat().st_mtime_ns) for p in sorted([*d.glob("*.json"), *d.glob("*.sf2"), *(d / "packs").glob("*.json")]))


def taratura() -> dict[str, dict]:
    return _taratura(str(instruments_dir()), _firma())


@functools.lru_cache(4)
def _taratura(cartella: str, firma: tuple) -> dict[str, dict]:
    p = instruments_dir() / "taratura.json"
    if not p.exists():
        return {}
    d = json.loads(p.read_text())["strumenti"]
    for t in d.values():
        if "acc" in t:
            t["acc"] = {int(k): c for k, c in t["acc"].items()}
    return d


@functools.lru_cache(4)
def _estesi(cartella: str, firma: tuple) -> tuple[dict[str, Strumento], frozenset[str]]:
    from . import pacchi
    ha_gm = (instruments_dir() / BANCO_GM).exists()
    tar = taratura()
    out, pronti = {}, set()
    for sid, s in _tabella().items():
        presente = s.motore in "sct" or (s.motore == "g" and ha_gm) or (s.motore == "o" and pacchi.esiste("organo")) or (s.motore == "p" and pacchi.esiste(s.dove[0]))
        if s.motore == "p" and presente and s.info.high == 0:
            t = tar.get(sid)
            if t is None:
                k = pacchi.apri(s.dove[0]).strumenti.get(s.dove[1])
                t, presente = (k, True) if k else ({"lo": 36, "hi": 96}, False)
            s = Strumento(s.info.model_copy(update={"low": t["lo"], "high": t["hi"]}), s.motore, s.dove, s.gm, s.kit)
        if not presente and s.gm and s.motore != "g":  # libreria non installata: il banco General MIDI fa da riserva
            s = Strumento(s.info.model_copy(update={"quality": 1, "low": s.info.low or 36, "high": s.info.high or 96}), "g", s.gm, s.gm, s.kit)
            presente = ha_gm
        if s.info.high == 0:
            s = Strumento(s.info.model_copy(update={"low": 36, "high": 96}), s.motore, s.dove, s.gm, s.kit)
        out[sid] = s
        if presente:
            pronti.add(sid)
    return out, frozenset(pronti)


def _tutti() -> tuple[dict[str, Strumento], frozenset[str]]:
    return _estesi(str(instruments_dir()), _firma())


def strumento(instrument_id: str) -> Strumento:
    tutti, _ = _tutti()
    if instrument_id in tutti:
        return tutti[instrument_id]
    if m := re.fullmatch(r"gm\.(\d{1,3})", instrument_id):  # ogni programma General MIDI resta raggiungibile, anche se fuori elenco
        n = int(m[1])
        if n < 128:
            info = InstrumentInfo(id=instrument_id, name=f"General MIDI {n + 1}", family="Synth", tags=["general midi"], low=24, high=103, quality=1,
                                  params=_parametri("g", (0, n), False, False, {}))
            return Strumento(info, "g", (0, n), (0, n))
    raise KeyError(f"Lo strumento «{instrument_id}» non esiste")


def installato(instrument_id: str) -> bool:
    return instrument_id in _tutti()[1] or (instrument_id.startswith("gm.") and (instruments_dir() / BANCO_GM).exists())


def list_instruments() -> list[InstrumentInfo]:
    """Gli strumenti che si possono suonare adesso, nell'ordine del catalogo."""
    tutti, pronti = _tutti()
    return [s.info for sid, s in tutti.items() if sid in pronti]


def get(instrument_id: str) -> InstrumentInfo:
    return strumento(instrument_id).info


def da_gm(programma: int, banco: int = 0) -> str:
    """Lo strumento migliore del catalogo per un programma General MIDI (0..127; banco 128 = batterie). Utile per importare file MIDI."""
    tutti, pronti = _tutti()
    adatti = [s for sid, s in tutti.items() if sid in pronti and s.gm == (banco, programma)]
    if adatti:
        return max(adatti, key=lambda s: s.info.quality).info.id  # a parità vince il primo dell'elenco
    return "drums.standard" if banco == 128 else f"gm.{programma}"


# --- ricerca ---------------------------------------------------------------

def _piega(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower()).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", t))


def _parole(t: str) -> list[str]:
    return _piega(t).split()


def _distanza(a: str, b: str, tetto: int) -> int:
    """Damerau-Levenshtein limitata: conta anche due lettere scambiate come un errore solo."""
    if abs(len(a) - len(b)) > tetto:
        return tetto + 1
    pp, p = [], list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        q = [i]
        for j, y in enumerate(b, 1):
            v = min(p[j] + 1, q[j - 1] + 1, p[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                v = min(v, pp[j - 2] + 1)
            q.append(v)
        if min(q) > tetto:
            return tetto + 1
        pp, p = p, q
    return p[-1]


@functools.lru_cache(20000)
def _somiglia(cerca: str, parola: str) -> float:
    if cerca == parola:
        return 1.0
    n = len(cerca)
    if n >= 3 and parola.startswith(cerca):
        return 0.86
    if n >= 4 and len(parola) >= 4:
        if cerca[:-1] == parola[:-1]:  # singolare e plurale
            return 0.9
        tetto = 1 if n < 7 else 2
        d = _distanza(cerca, parola, tetto)
        if d <= tetto:
            return 0.78 - 0.14 * (d - 1)
        if n >= 5 and cerca in parola:
            return 0.6
    return 0.0


@functools.lru_cache(4)
def _indice(cartella: str, firma: tuple) -> list[tuple]:
    tutti, pronti = _estesi(cartella, firma)
    out = []
    for i, (sid, s) in enumerate((k, v) for k, v in tutti.items() if k in pronti):
        x = s.info
        parole: dict[str, float] = {}
        for peso, testo in ((2.0, x.family), (1.8, FAMIGLIE_EN.get(x.family, "")), (3.5, " ".join(x.tags)), (3.6, sid.replace(".", " ")), (5.0, x.name)):
            for w in _parole(testo):
                if w not in VUOTE:
                    parole[w] = max(parole.get(w, 0), peso)
        out.append((i, x, parole, {_piega(t) for t in x.tags} | {_piega(x.name)}))
    return out


def search(text: str) -> list[InstrumentInfo]:
    """Dal più adatto. Tollera errori di battitura, accetta italiano e inglese; se una parola non c'entra con nulla, la ignora."""
    q = _piega(text)
    for i in list_instruments():
        if i.id == text.strip():
            return [i]
    parole = [w for w in q.split() if w not in VUOTE] or q.split()
    if not parole:
        return list_instruments()
    preferito = PREFERITI.get(q) or next((v for k, v in PREFERITI.items() if len(q) >= 5 and _distanza(q, k, 1 if len(q) < 9 else 2) <= (1 if len(q) < 9 else 2)), None)
    trovati = []
    for ordine, info, indice, frasi in _indice(str(instruments_dir()), _firma()):
        punti, prese = 0.0, 0
        for w in parole:
            m = max(_somiglia(w, k) * peso for k, peso in indice.items())
            if m >= 1.0:
                punti, prese = punti + m, prese + 1
        if not prese:
            continue
        punti += 3.0 * (q in frasi) + 0.35 * info.quality + 100 * (info.id == preferito)
        # chi appartiene alla famiglia nominata viene prima di chi la cita soltanto
        punti += 1.2 * any(_somiglia(w, f) >= .78 for w in parole for f in _parole(info.family + " " + FAMIGLIE_EN.get(info.family, "")))
        trovati.append((prese, punti, -ordine, info))
    if not trovati:
        return []
    massimo = max(t[0] for t in trovati)
    return [t[3] for t in sorted((t for t in trovati if t[0] == massimo), key=lambda t: t[:3], reverse=True)]
