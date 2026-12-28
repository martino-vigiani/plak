"""Lo scaffale: gli attrezzi di serie, che si leggono e basta, e quelli personali in PLAK_HOME/attrezzi.

Il codice qui si legge soltanto, con `ast`: a farlo girare ci pensa il recinto. Di un personale si tiene l'esito dell'ultima prova,
legato al codice con cui è stata fatta, e l'ultima versione che funzionava."""
from __future__ import annotations

import ast
import hashlib
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

from plak.core import files, paths
from plak.core.errors import NotFound, PlakError
from plak.core.files import read_json, write_atomic, write_json
from plak.core.lang import t

SERIE = Path(__file__).resolve().parent / "serie"
NOME = re.compile(r"[a-z0-9_-]{2,40}", re.A)               # quelli che si leggono: anche con i trattini di prima
NUOVO = re.compile(r"(?=.{2,40}$)[a-z][a-z0-9]*(_[a-z0-9]+)*", re.A)
KINDS = ("track", "tracks", "moment", "stretch", "song")
SECONDS = (1, 600)
LUNGO = 60_000
QUANTI = 200
_uno = threading.RLock()


def cartella() -> Path:
    c = paths.home() / "attrezzi"
    c.mkdir(exist_ok=True)
    return c


def _nome(nome: Any) -> str:
    if not isinstance(nome, str) or not NOME.fullmatch(nome):
        raise PlakError(t("A tool name uses lowercase letters, digits, - and _ (2 to 40)"))
    return nome


def _di_serie(nome: str) -> Path | None:
    file = SERIE / f"{nome}.py"
    return file if not nome.startswith("_") and file.is_file() else None


# --- capire il codice senza eseguirlo ---------------------------------------------------------

def analizza(codice: str, *, serve_prova: bool = True) -> dict[str, Any]:
    """Descrizione e parametri di un attrezzo, o un errore che dice cosa sistemare.

    Un attrezzo ha `PARAMETERS`, `run(o, …)` e `test(o)`; quelli di prima hanno `PARAMETRI`, `esegui` e `prova`, e valgono uguale."""
    if not isinstance(codice, str) or not codice.strip():
        raise PlakError(t("The tool code is missing"))
    if len(codice) > LUNGO:
        raise PlakError(t("The code is too long: at most {n} characters", n=LUNGO))
    try:
        albero = ast.parse(codice)
    except SyntaxError as exc:
        raise PlakError(t("The code can’t be read, line {line} “{code}”: {error}", line=exc.lineno, code=(exc.text or "").strip()[:120], error=exc.msg)) from None
    except (ValueError, RecursionError, MemoryError):
        raise PlakError(t("The code can’t be read")) from None
    descrizione = (ast.get_docstring(albero) or "").strip().split("\n\n")[0].replace("\n", " ")
    if not descrizione:
        raise PlakError(t('The description is missing: the first line of the file must be """One line that says what it does."""'))
    funzioni = {n.name: n for n in albero.body if isinstance(n, ast.FunctionDef)}
    corre, prova = _quale(funzioni, "esegui", "run"), _quale(funzioni, "prova", "test")
    if corre not in funzioni or (serve_prova and prova not in funzioni):
        sua = "prova" if corre == "esegui" else prova             # a chi scrive coi nomi di prima si dice il nome di prima
        manca = f"{sua}(o)" if corre in funzioni else "esegui(o, ...)" if "prova" in funzioni else "run(o, ...)"
        raise PlakError(t("“def {signature}” is missing", signature=manca))
    tabella, parametri = _parametri(albero)
    tabella = tabella or ("PARAMETRI" if corre == "esegui" else "PARAMETERS")
    a = funzioni[corre].args
    nomi = [x.arg for x in (*a.posonlyargs, *a.args)][1:] + [x.arg for x in a.kwonlyargs]
    if not a.args and not a.posonlyargs or (not a.kwarg and set(nomi) != set(parametri)) or set(nomi) - set(parametri):
        niente = t("nothing##params")
        raise PlakError(t("“{function}” must take `o` and then the same names as {table}: it takes {takes}, {table} has {names}",
                          function=corre, table=tabella, takes=", ".join(nomi) or niente, names=", ".join(parametri) or niente))
    alias = _alias(albero, parametri)
    seconds = seconds_of(albero)
    return {"descrizione": descrizione[:300], "parametri": parametri, **({"alias": alias} if alias else {}), **({"seconds": seconds} if seconds else {})}


def seconds_of(code: ast.Module | str) -> int | None:
    """`SECONDS = 300`: how long this program may take, if it says so."""
    try:
        tree = ast.parse(code) if isinstance(code, str) else code
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None         # the sandbox will say what is wrong with it
    if (written := _costante(tree, "SECONDS")) is None:
        return None
    value = written.value if isinstance(written, ast.Constant) else None
    if type(value) is not int or not SECONDS[0] <= value <= SECONDS[1]:
        raise PlakError(t("SECONDS must be a whole number from {low} to {high}", low=SECONDS[0], high=SECONDS[1]))
    return value


def _quale(funzioni: dict[str, Any], vecchio: str, nuovo: str) -> str:
    """Il nome italiano di prima, se c'è, è quello dell'attrezzo: in quelli di prima `run` e `test` possono essere funzioni d'aiuto."""
    return vecchio if vecchio in funzioni else nuovo


def ha_prova(codice: str) -> bool:
    return any(isinstance(n, ast.FunctionDef) and n.name in ("prova", "test") for n in ast.parse(codice).body)


def da_vuoto(codice: str) -> bool:
    """La prova si costruisce le sue tracce: allora parte da un brano vuoto, così sa cosa aspettarsi."""
    funzioni = {n.name: n for n in ast.parse(codice).body if isinstance(n, ast.FunctionDef)}
    prova = funzioni.get(_quale(funzioni, "prova", "test"))
    crea = ("new_track", "new_audio", "nuova_traccia", "nuovo_audio")
    return prova is not None and any(isinstance(n, ast.Attribute) and n.attr in crea for n in ast.walk(prova))


def _costante(albero: ast.Module, nome: str) -> ast.expr | None:
    for n in albero.body:
        bersagli = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) else []
        if any(isinstance(x, ast.Name) and x.id == nome for x in bersagli) and n.value is not None:
            return n.value
    return None


def _parametri(albero: ast.Module) -> tuple[str, dict[str, dict[str, Any]]]:
    for tabella in ("PARAMETRI", "PARAMETERS"):
        if (valore_di := _costante(albero, tabella)) is not None:
            break
    else:
        return "", {}
    try:
        grezzi = ast.literal_eval(valore_di)
        out = {}
        for nome, (valore, spiega, *more) in grezzi.items():
            if not (isinstance(nome, str) and nome.isidentifier() and isinstance(spiega, str) and _semplice(valore)) or len(more) > 1:
                raise ValueError
            out[nome] = {"valore": valore, "spiega": spiega[:200], **(_limits(nome, valore, more[0]) if more else _known(nome, valore))}  # it
        return tabella, out
    except PlakError:
        raise
    except Exception:
        esempio = "{" + t('"name": (default, "explanation")') + "}"
        raise PlakError(t("{table} must be written out in full: {example}, with numbers, text, true or false, lists", table=tabella, example=esempio)) from None


def _known(name: str, value: Any) -> dict[str, Any]:
    """Tools written before the third element: a text called “track” is a track, and the form shows it as one."""
    return {"kind": "track"} if name in ("track", "traccia") and isinstance(value, str) else {}  # it


def _limits(name: str, value: Any, limits: Any) -> dict[str, Any]:
    """The third element of a parameter: `[0, 12]` two numbers from-to, `["1/8", "1/16"]` the only ones that count, or what it is: "track", "tracks" (comma separated), "moment", "stretch" of this song, or another "song"."""
    numbers = isinstance(limits, list) and bool(limits) and all(type(x) in (int, float) for x in limits)
    if isinstance(limits, str) and limits in KINDS and isinstance(value, str):
        return {"kind": limits}
    if numbers and len(limits) == 2 and type(value) in (int, float) and limits[0] < limits[1]:
        found = {"range": limits}
    elif isinstance(limits, list) and len(limits) > 1 and (numbers or all(isinstance(x, str) for x in limits)):
        found = {"choices": limits}
    else:
        raise PlakError(t("The third element of “{name}” is [from, to] for a number, a list of choices, or “track”, “tracks”, “moment”, “stretch”, “song” with a text as default", name=name))
    _within(name, value, found)
    return found


def _within(name: str, value: Any, p: dict[str, Any]) -> None:
    if (span := p.get("range")) and not (type(value) in (int, float) and span[0] <= value <= span[1]):
        raise PlakError(t("“{name}” must be between {low:g} and {high:g}, not {value}", name=name, low=span[0], high=span[1], value=str(value)[:60]))
    if (choices := p.get("choices")) and value not in choices:
        raise PlakError(t("“{name}” can be {choices}, not {value}", name=name, choices=", ".join(map(str, choices))[:300], value=str(value)[:60]))


def _alias(albero: ast.Module, parametri: dict[str, Any]) -> dict[str, str]:
    """`ALIASES = {"nome di prima": "name"}`: nomi di parametri che valgono ancora. Se è scritto male non conta."""
    try:
        grezzi = ast.literal_eval(_costante(albero, "ALIASES"))
        return {k: v for k, v in grezzi.items() if isinstance(k, str) and v in parametri and k not in parametri}
    except Exception:
        return {}


def _semplice(v: Any) -> bool:
    return v is None or isinstance(v, (bool, int, float, str)) or (isinstance(v, list) and all(_semplice(x) for x in v))


def valori(parametri: dict[str, dict[str, Any]], dati: Any, alias: dict[str, str] | None = None) -> dict[str, Any]:
    """I valori con cui eseguire: quelli dati, portati al tipo del valore iniziale, e per il resto quelli iniziali.
    `alias`: nomi di prima che valgono ancora."""
    dati = dati or {}
    if not isinstance(dati, dict):
        raise PlakError(t("“params” must be an object {shape}", shape="{" + t("name: value") + "}"))
    dati = {(alias or {}).get(k, k): v for k, v in dati.items()}
    if strani := set(dati) - set(parametri):
        raise PlakError(t("Unknown params: {unknown}. Available: {names}", unknown=", ".join(map(str, sorted(strani, key=str)))[:200],
                          names=", ".join(parametri) or t("none##params")))
    pronti = {nome: _come(p["valore"], dati[nome], nome) if nome in dati else p["valore"] for nome, p in parametri.items()}  # it
    for nome in dati:
        _within(nome, pronti[nome], parametri[nome])
    return pronti


def _come(iniziale: Any, v: Any, nome: str) -> Any:
    try:
        if not _semplice(v) or len(str(v)) > 20_000:
            raise ValueError
        if iniziale is None or v is None or type(v) is type(iniziale):
            return v
        if isinstance(iniziale, bool):
            return {"true": True, "yes": True, "vero": True, "sì": True, "si": True, "1": True, "false": False, "falso": False, "no": False, "0": False}[str(v).lower()]  # it
        if isinstance(iniziale, int) and not isinstance(v, (bool, list)):
            n = float(str(v).replace(",", "."))
            return int(n) if n == int(n) else n
        if isinstance(iniziale, float) and not isinstance(v, (bool, list)):
            return float(str(v).replace(",", "."))
        if isinstance(iniziale, str) and not isinstance(v, (bool, list)):
            return str(v)
        if isinstance(iniziale, list):
            return [v]
        raise ValueError
    except (ValueError, KeyError, OverflowError):
        raise PlakError(t("“{name}” isn’t valid: it needs a value like {value}", name=nome, value=repr(iniziale))) from None


# --- leggere ------------------------------------------------------------------------------------

def _impronta(codice: str) -> str:
    return hashlib.sha256(codice.encode()).hexdigest()[:16]


def elenco() -> list[dict[str, Any]]:
    """Prima i personali, dal più recente, poi quelli di serie."""
    miei = sorted((c.name for c in cartella().iterdir() if NOME.fullmatch(c.name) and (c / "attrezzo.py").is_file()), key=lambda n: -_quando(n))
    loro = sorted(f.stem for f in SERIE.glob("*.py") if NOME.fullmatch(f.stem) and _di_serie(f.stem))
    out = []
    for nome in [*(n for n in miei if n not in loro), *loro]:
        try:
            out.append({k: v for k, v in leggi(nome).items() if k != "codice"})
        except PlakError as exc:      # rovinato a mano: si vede lo stesso, così si può sistemare o togliere
            out.append({"nome": nome, "serie": nome in loro, "descrizione": "", "parametri": {}, "prova": {"ok": False, "messaggio": str(exc)}, "aggiornato": 0, "prima": False, "uses": 0, "failed": None})
    return out


def _quando(nome: str) -> float:
    try:
        return (cartella() / nome / "attrezzo.py").stat().st_mtime
    except OSError:
        return 0


def leggi(nome: str) -> dict[str, Any]:
    """{nome, serie, descrizione, parametri, prova, prima, aggiornato, codice}. `prova` è None se questa versione non è stata provata."""
    if file := _di_serie(_nome(nome)):
        codice = file.read_text()
        a = analizza(codice, serve_prova=False)
        # la riga che si legge in Attrezzi è nella lingua di chi usa Plak; a Claude va quella inglese
        for p in a["parametri"].values():
            p["label"] = t(p["spiega"])     # what the form shows; `spiega` stays English, for Claude
            if any(isinstance(c, str) and c.isalpha() for c in p.get("choices", ())):
                p["names"] = [t(key) for key in (f"{c}##choice" for c in p["choices"])]
        return {"nome": nome, "serie": True, **a, "descrizione": t(a["descrizione"]), "description_en": a["descrizione"], "prova": None,
                "prima": False, "aggiornato": 0, **_memory(nome, codice), "codice": codice}
    casa = cartella() / nome
    try:
        codice = (casa / "attrezzo.py").read_text()
    except (OSError, UnicodeDecodeError):
        raise NotFound(t("There is no tool “{name}”", name=nome)) from None
    scheda = read_json(casa / "scheda.json", {})
    prova = scheda.get("prova") if isinstance(scheda, dict) else None
    if not isinstance(prova, dict) or prova.get("impronta") != _impronta(codice):
        prova = None
    return {"nome": nome, "serie": False, **analizza(codice), "prova": prova, "prima": (casa / "prima.py").is_file(), "aggiornato": _quando(nome), **_memory(nome, codice), "codice": codice}


# --- cambiare -------------------------------------------------------------------------------------

def salva(nome: str, codice: str) -> dict[str, Any]:
    """Crea o cambia un personale. La versione che c'era resta da parte se funzionava."""
    if _di_serie(_nome(nome)):
        raise PlakError(t("“{name}” is a built-in tool and can’t be changed: save your edited copy under another name", name=nome))
    if not NUOVO.fullmatch(nome) and not (cartella() / nome).exists():
        raise PlakError(t("A new tool’s name is in English, lowercase, with _ between words: “level_vocals” (2 to 40 characters)"))
    if nome in ("search_web", "read_web_page"):
        raise PlakError(t("“{name}” is already the name of a web tool: choose another one", name=nome))
    analizza(codice)
    with _uno:
        casa = cartella() / nome
        if not casa.exists() and sum(NOME.fullmatch(c.name) is not None for c in cartella().iterdir()) >= QUANTI:
            raise PlakError(t("There are already {n} tools: remove some first", n=QUANTI))
        vecchio = None
        if casa.exists():
            try:
                vecchio = leggi(nome)
            except PlakError:
                pass
        casa.mkdir(exist_ok=True)
        if vecchio and vecchio["codice"] != codice and (vecchio["prova"] or {}).get("ok"):
            write_atomic(casa / "prima.py", vecchio["codice"].encode())
        write_atomic(casa / "attrezzo.py", codice.encode())
        _scheda(nome, vecchio["prova"] if vecchio and vecchio["codice"] == codice else None)
        return leggi(nome)


def change(name: str, changes: dict[str, str]) -> dict[str, Any]:
    """Corrects a personal tool without writing it all again: {exact old text: new text}, each found once. All of them or none."""
    with _uno:
        code = leggi(name)["codice"]
        if not changes or not all(isinstance(old, str) and old and isinstance(new, str) for old, new in changes.items()):
            raise PlakError(t("Say what to change: the exact text that is there, and the new one"))
        for old, new in changes.items():
            if (n := code.count(old)) != 1:
                raise PlakError(t("In “{name}” this text is found {n} times, it must be once: {text}", name=name, n=n, text=old[:120]))
            code = code.replace(old, new)
        return salva(name, code)


# --- what is remembered of each tool --------------------------------------------------------------

def _used() -> dict[str, Any]:
    data = read_json(cartella() / "uses.json", {})
    return data if isinstance(data, dict) else {}


def used(name: str, code: str, params: dict[str, Any], error: str = "") -> None:
    """How a tool went on a real song. The last failure stays until the code changes, or it works with the same parameters."""
    with _uno:
        every = _used()
        row = every[name] if isinstance(every.get(name), dict) else {}
        row = {"n": int(row.get("n") or 0) + (not error), "last": time.time(), "failed": row.get("failed")}
        if error:
            row["failed"] = {"params": params, "error": error[:600], "code": _impronta(code)}
        elif (row["failed"] or {}).get("params") == params:
            row["failed"] = None
        write_json(cartella() / "uses.json", {**every, name: row})


def _memory(name: str, code: str) -> dict[str, Any]:
    row = _used().get(name)
    if not isinstance(row, dict):
        return {"uses": 0, "failed": None}
    failed = row.get("failed")
    return {"uses": int(row.get("n") or 0), "failed": {k: failed[k] for k in ("params", "error")} if isinstance(failed, dict) and failed.get("code") == _impronta(code) else None}


def indietro(nome: str) -> dict[str, Any]:
    """Rimette l'ultima versione che funzionava; quella di adesso prende il suo posto."""
    with _uno:
        ora = leggi(nome)
        if ora["serie"] or not ora["prima"]:
            raise PlakError(t("There is no earlier version of “{name}”", name=nome))
        casa = cartella() / nome
        prima = (casa / "prima.py").read_text()
        write_atomic(casa / "prima.py", ora["codice"].encode())
        write_atomic(casa / "attrezzo.py", prima.encode())
        _scheda(nome, None)
        return leggi(nome)


def segna(nome: str, codice: str, ok: bool, messaggio: str) -> None:
    """L'esito di una prova. Se intanto il codice è cambiato non vale più."""
    with _uno:
        if (ora := leggi(nome))["serie"] or ora["codice"] != codice:
            return
        _scheda(nome, {"ok": ok, "messaggio": messaggio[:4000], "quando": time.time(), "impronta": _impronta(codice)})  # it


def _scheda(nome: str, prova: dict[str, Any] | None) -> None:
    a = leggi(nome)
    write_json(cartella() / nome / "scheda.json", {"descrizione": a["descrizione"], "parametri": a["parametri"], "prova": prova})


def _cestino() -> Path:
    c = cartella() / ".cestino"
    c.mkdir(exist_ok=True)
    return c


def elimina(nome: str) -> None:
    """Va nel cestino: `ripristina` lo riporta, per un mese."""
    if _di_serie(_nome(nome)):
        raise PlakError(t("“{name}” is built in and can’t be deleted", name=nome))
    with _uno:
        casa, cestino = cartella() / nome, _cestino()
        if not casa.is_dir():
            raise NotFound(t("There is no tool “{name}”", name=nome))
        dove = cestino / nome
        if os.path.lexists(dove) and not files.remove(dove, cartella()):
            raise PlakError(t("The tools trash can’t be accessed"))
        os.utime(casa, follow_symlinks=False)      # da adesso contano i giorni
        casa.rename(dove)


def ripristina(nome: str) -> dict[str, Any]:
    with _uno:
        da, casa = _cestino() / _nome(nome), cartella() / nome
        if not da.is_dir() or casa.exists():
            raise NotFound(t("The tool “{name}” isn’t in the trash", name=nome))
        da.rename(casa)
        return leggi(nome)
