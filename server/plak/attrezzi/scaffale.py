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

SERIE = Path(__file__).resolve().parent / "serie"
NOME = re.compile(r"[a-z0-9_-]{2,40}", re.A)               # quelli che si leggono: anche con i trattini di prima
NUOVO = re.compile(r"(?=.{2,40}$)[a-z][a-z0-9]*(_[a-z0-9]+)*", re.A)
LUNGO = 60_000
QUANTI = 200
_uno = threading.RLock()


def cartella() -> Path:
    c = paths.home() / "attrezzi"
    c.mkdir(exist_ok=True)
    return c


def _nome(nome: Any) -> str:
    if not isinstance(nome, str) or not NOME.fullmatch(nome):
        raise PlakError("Il nome di un attrezzo è fatto di lettere minuscole, cifre, - e _ (da 2 a 40)")
    return nome


def _di_serie(nome: str) -> Path | None:
    file = SERIE / f"{nome}.py"
    return file if not nome.startswith("_") and file.is_file() else None


# --- capire il codice senza eseguirlo ---------------------------------------------------------

def analizza(codice: str, *, serve_prova: bool = True) -> dict[str, Any]:
    """Descrizione e parametri di un attrezzo, o un errore che dice cosa sistemare."""
    if not isinstance(codice, str) or not codice.strip():
        raise PlakError("Manca il codice dell'attrezzo")
    if len(codice) > LUNGO:
        raise PlakError(f"Il codice è troppo lungo: al massimo {LUNGO} caratteri")
    try:
        albero = ast.parse(codice)
    except SyntaxError as exc:
        raise PlakError(f"Il codice non si legge, riga {exc.lineno} «{(exc.text or '').strip()[:120]}»: {exc.msg}") from None
    except (ValueError, RecursionError, MemoryError):
        raise PlakError("Il codice non si legge") from None
    descrizione = (ast.get_docstring(albero) or "").strip().split("\n\n")[0].replace("\n", " ")
    if not descrizione:
        raise PlakError('Manca la descrizione: la prima riga del file deve essere """Una riga che dice cosa fa."""')
    funzioni = {n.name: n for n in albero.body if isinstance(n, ast.FunctionDef)}
    if "esegui" not in funzioni or (serve_prova and "prova" not in funzioni):
        raise PlakError(f"Manca «def {'prova(o)' if 'esegui' in funzioni else 'esegui(o, ...)'}»")
    parametri = _parametri(albero)
    a = funzioni["esegui"].args
    nomi = [x.arg for x in (*a.posonlyargs, *a.args)][1:] + [x.arg for x in a.kwonlyargs]
    if not a.args and not a.posonlyargs or (not a.kwarg and set(nomi) != set(parametri)) or set(nomi) - set(parametri):
        raise PlakError(f"«esegui» deve prendere `o` e poi gli stessi nomi di PARAMETRI: ora prende {', '.join(nomi) or 'niente'}, PARAMETRI ha {', '.join(parametri) or 'niente'}")
    return {"descrizione": descrizione[:300], "parametri": parametri}


def da_vuoto(codice: str) -> bool:
    """La prova si costruisce le sue tracce: allora parte da un brano vuoto, così sa cosa aspettarsi."""
    prova = next((n for n in ast.parse(codice).body if isinstance(n, ast.FunctionDef) and n.name == "prova"), None)
    return prova is not None and any(isinstance(n, ast.Attribute) and n.attr in ("nuova_traccia", "nuovo_audio") for n in ast.walk(prova))


def _parametri(albero: ast.Module) -> dict[str, dict[str, Any]]:
    for n in albero.body:
        bersagli = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == "PARAMETRI" for t in bersagli) and n.value is not None:
            break
    else:
        return {}
    try:
        grezzi = ast.literal_eval(n.value)
        out = {}
        for nome, (valore, spiega) in grezzi.items():
            if not (isinstance(nome, str) and nome.isidentifier() and isinstance(spiega, str) and _semplice(valore)):
                raise ValueError
            out[nome] = {"valore": valore, "spiega": spiega[:200]}
        return out
    except Exception:
        raise PlakError('PARAMETRI deve essere scritto per esteso: {"nome": (valore iniziale, "spiegazione")}, con numeri, testi, vero o falso, liste') from None


def _semplice(v: Any) -> bool:
    return v is None or isinstance(v, (bool, int, float, str)) or (isinstance(v, list) and all(_semplice(x) for x in v))


def valori(parametri: dict[str, dict[str, Any]], dati: Any) -> dict[str, Any]:
    """I valori con cui eseguire: quelli dati, portati al tipo del valore iniziale, e per il resto quelli iniziali."""
    dati = dati or {}
    if not isinstance(dati, dict):
        raise PlakError("«parametri» deve essere un oggetto {nome: valore}")
    if strani := set(dati) - set(parametri):
        raise PlakError(f"Parametri sconosciuti: {', '.join(map(str, sorted(strani, key=str)))[:200]}. Ci sono: {', '.join(parametri) or 'nessuno'}")
    return {nome: _come(p["valore"], dati[nome], nome) if nome in dati else p["valore"] for nome, p in parametri.items()}


def _come(iniziale: Any, v: Any, nome: str) -> Any:
    try:
        if not _semplice(v) or len(str(v)) > 20_000:
            raise ValueError
        if iniziale is None or v is None or type(v) is type(iniziale):
            return v
        if isinstance(iniziale, bool):
            return {"true": True, "vero": True, "sì": True, "si": True, "1": True, "false": False, "falso": False, "no": False, "0": False}[str(v).lower()]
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
        raise PlakError(f"«{nome}» non va bene: serve un valore come {iniziale!r}") from None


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
            out.append({"nome": nome, "serie": nome in loro, "descrizione": "", "parametri": {}, "prova": {"ok": False, "messaggio": str(exc)}, "aggiornato": 0, "prima": False})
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
        return {"nome": nome, "serie": True, **analizza(codice, serve_prova=False), "prova": None, "prima": False, "aggiornato": 0, "codice": codice}
    casa = cartella() / nome
    try:
        codice = (casa / "attrezzo.py").read_text()
    except (OSError, UnicodeDecodeError):
        raise NotFound(f"L'attrezzo «{nome}» non c'è") from None
    scheda = read_json(casa / "scheda.json", {})
    prova = scheda.get("prova") if isinstance(scheda, dict) else None
    if not isinstance(prova, dict) or prova.get("impronta") != _impronta(codice):
        prova = None
    return {"nome": nome, "serie": False, **analizza(codice), "prova": prova, "prima": (casa / "prima.py").is_file(), "aggiornato": _quando(nome), "codice": codice}


# --- cambiare -------------------------------------------------------------------------------------

def salva(nome: str, codice: str) -> dict[str, Any]:
    """Crea o cambia un personale. La versione che c'era resta da parte se funzionava."""
    if _di_serie(_nome(nome)):
        raise PlakError(f"«{nome}» è un attrezzo di serie e non si cambia: la copia modificata va salvata con un altro nome")
    if not NUOVO.fullmatch(nome) and not (cartella() / nome).exists():
        raise PlakError("Il nome di un attrezzo nuovo è in inglese, minuscolo, con _ fra le parole: «level_vocals» (da 2 a 40 caratteri)")
    if nome in ("search_web", "read_web_page"):
        raise PlakError(f"«{nome}» è già il nome di uno strumento di rete: serve un altro nome")
    analizza(codice)
    with _uno:
        casa = cartella() / nome
        if not casa.exists() and sum(NOME.fullmatch(c.name) is not None for c in cartella().iterdir()) >= QUANTI:
            raise PlakError(f"Ci sono già {QUANTI} attrezzi: prima ne va tolto qualcuno")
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


def indietro(nome: str) -> dict[str, Any]:
    """Rimette l'ultima versione che funzionava; quella di adesso prende il suo posto."""
    with _uno:
        ora = leggi(nome)
        if ora["serie"] or not ora["prima"]:
            raise PlakError(f"Di «{nome}» non c'è una versione precedente")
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
        _scheda(nome, {"ok": ok, "messaggio": messaggio[:4000], "quando": time.time(), "impronta": _impronta(codice)})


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
        raise PlakError(f"«{nome}» è di serie e non si può eliminare")
    with _uno:
        casa, cestino = cartella() / nome, _cestino()
        if not casa.is_dir():
            raise NotFound(f"L'attrezzo «{nome}» non c'è")
        dove = cestino / nome
        if os.path.lexists(dove) and not files.remove(dove, cartella()):
            raise PlakError("Il cestino degli attrezzi non è accessibile")
        os.utime(casa, follow_symlinks=False)      # da adesso contano i giorni
        casa.rename(dove)


def ripristina(nome: str) -> dict[str, Any]:
    with _uno:
        da, casa = _cestino() / _nome(nome), cartella() / nome
        if not da.is_dir() or casa.exists():
            raise NotFound(f"L'attrezzo «{nome}» non è nel cestino")
        da.rename(casa)
        return leggi(nome)
