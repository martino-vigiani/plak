"""Le proposte: ciò che a Claude manca mentre lavora, scritto perché qualcuno lo aggiunga davvero a Plak."""
from __future__ import annotations

import re
import secrets
import threading
import time
import unicodedata
from difflib import SequenceMatcher
from typing import Any

from plak.core.errors import NotFound, PlakError
from plak.core.files import read_json, write_json
from plak.core.lang import t

from . import scaffale

CAMPI = ("cosa", "mancava", "come", "esempio", "attrezzo")  # it
INGLESI = dict(zip(("what", "missing", "how", "example", "tool"), CAMPI))     # gli stessi campi, coi nomi che usa Claude
STATI = ("nuova", "vista", "mandata", "fatta")  # “mandata”: the user has opened it on GitHub as an issue  # it
QUANTE = 200
_uno = threading.RLock()
# Lettere, segni e spazi che non si vedono pur non essendo di «controllo» (Default_Ignorable_Code_Point, più il braille vuoto): possono portare un testo nascosto.
_VUOTI = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0000-\U000e0fff]")


def _file():
    return scaffale.cartella() / "proposte.json"


def _tutte() -> list[dict[str, Any]]:
    letto = read_json(_file(), [])
    buone = [p for p in letto if isinstance(p, dict) and isinstance(p.get("id"), str)] if isinstance(letto, list) else []
    return [{**p, "titolo": _riga(p.get("titolo"), 120), **{c: _riga(p.get(c), 1000) for c in CAMPI}} for p in buone]


def elenco() -> list[dict[str, Any]]:
    """Prima quelle ancora da fare, dalla più richiesta e più recente."""
    return sorted(_tutte(), key=lambda p: (p["stato"] == "fatta", -p["volte"], -p["ultima"]))  # it


def _nudo(testo: str) -> str:
    piano = "".join(c for c in unicodedata.normalize("NFD", testo.casefold()) if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", piano))


def _riga(testo: Any, limite: int) -> str:
    """Su un rigo solo e senza caratteri che non si vedono. La proposta si copia in Claude Code, che può fare molto più della chat,
    e può riportare parole altrui (il titolo di un video): qui non deve poter fingere una struttura né nascondere niente."""
    testo = _VUOTI.sub("", str(testo or ""))
    visto = "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c for c in testo if unicodedata.category(c) not in ("Cf", "Co", "Cs", "Cn"))
    return " ".join(visto.split())[:limite]


def _uguali(a: str, b: str) -> bool:
    a, b = _nudo(a), _nudo(b)
    return a == b or set(a.split()) == set(b.split()) or SequenceMatcher(None, a, b, autojunk=False).ratio() > 0.88


def aggiungi(titolo: Any, dati: Any) -> dict[str, Any]:
    """Una proposta nuova, o una volta in più per quella che c'era già (che torna da fare se era data per fatta)."""
    dati = {INGLESI.get(k, k): v for k, v in dati.items()} if isinstance(dati, dict) else {}
    if strani := set(dati) - set(CAMPI):
        raise PlakError(t("Unknown fields: {unknown}. Available: {names}", unknown=", ".join(map(str, sorted(strani, key=str)))[:200],
                          names=t("what, missing, how, example, tool")))
    titolo, campi = _riga(titolo, 120), {c: _riga(dati.get(c), 1000) for c in CAMPI}
    if campi["attrezzo"] not in {a["nome"] for a in scaffale.elenco()}:
        campi["attrezzo"] = ""
    if len(titolo) < 4 or not campi["mancava"] or not campi["come"]:
        raise PlakError(t("Needed: a title, “missing” (what can’t be done today) and “how” (how it should work)"))
    with _uno:
        tutte, adesso = _tutte(), time.time()
        if p := next((p for p in tutte if _uguali(p["titolo"], titolo)), None):
            p.update(volte=p["volte"] + 1, ultima=adesso, stato="nuova" if p["stato"] == "fatta" else p["stato"], **{c: v for c, v in campi.items() if v and not p.get(c)})  # it
        else:
            if len(tutte) >= QUANTE:
                raise PlakError(t("There are already {n} ideas: remove some first", n=QUANTE))
            p = {"id": f"pro_{secrets.token_hex(5)}", "titolo": titolo, **campi, "volte": 1, "stato": "nuova", "creata": adesso, "ultima": adesso}
            tutte.append(p)
        write_json(_file(), tutte)
        return p


def segna(quale: str, stato: Any) -> dict[str, Any]:
    if stato not in STATI:
        raise PlakError(t("The status can be {names}", names=", ".join(STATI)))
    with _uno:
        tutte = _tutte()
        p = _trova(tutte, quale)
        p["stato"] = stato
        write_json(_file(), tutte)
        return p


def togli(quale: str) -> None:
    with _uno:
        tutte = _tutte()
        p = _trova(tutte, quale)
        write_json(_file(), [x for x in tutte if x is not p])


def _trova(tutte: list[dict[str, Any]], quale: str) -> dict[str, Any]:
    p = next((p for p in tutte if p["id"] == quale), None)
    if p is None:
        raise NotFound(t("This idea is gone"))
    return p
