"""Errori che arrivano all'utente (o a Claude): sempre in italiano, sempre con un rimedio."""
from __future__ import annotations

import linecache
from pathlib import Path

from pydantic import ValidationError


class PlakError(Exception):
    """Il testo è per l'utente; `detail` è il dettaglio tecnico, che va nel log e in un campo a parte."""
    status = 400

    def __init__(self, message: str = "", *, detail: str | None = None):
        super().__init__(message)
        self.detail = detail


class OpError(PlakError):
    """Operazione non valida. Il messaggio dice cosa correggere."""


class NotFound(OpError):
    status = 404


_TYPES = {
    "missing": "manca",
    "extra_forbidden": "campo sconosciuto",
    "int_parsing": "deve essere un numero intero",
    "int_type": "deve essere un numero intero",
    "int_from_float": "deve essere un numero intero",
    "float_parsing": "deve essere un numero",
    "float_type": "deve essere un numero",
    "finite_number": "deve essere un numero finito",
    "bool_parsing": "deve essere true o false",
    "bool_type": "deve essere true o false",
    "string_type": "deve essere un testo",
    "list_type": "deve essere una lista",
    "dict_type": "deve essere un oggetto",
    "model_type": "deve essere un oggetto",
    "model_attributes_type": "deve essere un oggetto",
    "tuple_type": "deve essere una lista",
}


def explain(exc: ValidationError, where: str = "", limit: int = 4) -> str:
    """Traduce gli errori di pydantic in una frase utile."""
    parts: list[str] = []
    errors = exc.errors(include_url=False)
    for err in errors[:limit]:
        path = ".".join(str(p) for p in err["loc"] if p not in ("float", "str", "constrained-str"))
        kind, ctx = err["type"], err.get("ctx") or {}
        if kind == "literal_error":
            text = f"valore non ammesso {err['input']!r}; ammessi: {ctx.get('expected', '').replace(' or ', ', ')}"
        elif kind == "greater_than_equal":
            text = f"deve essere almeno {ctx['ge']:g} (ricevuto {err['input']})"
        elif kind == "greater_than":
            text = f"deve essere maggiore di {ctx['gt']:g} (ricevuto {err['input']})"
        elif kind == "less_than_equal":
            text = f"deve essere al massimo {ctx['le']:g} (ricevuto {err['input']})"
        else:
            text = _TYPES.get(kind, "valore non valido")
        line = f"«{path}» {text}" if path else text
        if line not in parts:
            parts.append(line)
    if len(errors) > limit:
        parts.append(f"e altri {len(errors) - limit} errori")
    return (f"{where}: " if where else "") + "; ".join(parts)


BROKEN = "Qualcosa non ha funzionato"
_PACKAGE = str(Path(__file__).resolve().parents[1])
# modulo che manca → cosa non si può fare. Vale il primo che corrisponde.
_FEATURES = (
    ("plak.music.listen", "L'ascolto del brano non è ancora disponibile"),
    ("plak.music", "Trascrizione e accompagnamento non sono ancora disponibili"),
    ("plak.neural", "La generazione di musica non è ancora disponibile"),
    ("plak.media", "Importazione e separazione non sono ancora disponibili"),
    ("plak.instruments.stretch", "Cambiare tonalità o tempo all'audio non è ancora possibile"),
    ("plak.instruments", "Gli strumenti non sono ancora disponibili"),
    ("plak.agent", "La chat con Claude non è ancora disponibile"),
    ("plak.core.engine_native", "Il motore audio non è ancora disponibile"),
)


def unavailable(module: str) -> str:
    """Cosa manca all'utente se manca questo modulo."""
    return next((text for name, text in _FEATURES if module.startswith(name)), "Manca un componente di Plak: va reinstallato")


def readable(exc: BaseException) -> str:
    """Una frase per l'utente, senza nomi di moduli né messaggi delle librerie."""
    if isinstance(exc, PlakError):
        return str(exc) or BROKEN
    if isinstance(exc, MemoryError):
        return "Memoria insufficiente"
    if isinstance(exc, FileNotFoundError):
        return f"File non trovato: {Path(str(exc.filename)).name}" if exc.filename else "File non trovato"
    if isinstance(exc, PermissionError):
        return "Plak non ha il permesso di usare questo file"
    if isinstance(exc, OSError) and (exc.errno == 28 or ("requested and" in str(exc) and "written" in str(exc))):
        return "Il disco è pieno"
    if isinstance(exc, ImportError):
        module = exc.name or ""
        # `from plak.music import listen` dice solo il pacchetto: il pezzo che manca sta in name_from
        return unavailable(f"{module}.{part}" if (part := getattr(exc, "name_from", None)) else module)
    if exc.args and isinstance(exc.args[0], str) and _raised_here(exc):
        return exc.args[0].strip().splitlines()[0][:300] if exc.args[0].strip() else BROKEN
    return BROKEN


def _raised_here(exc: BaseException) -> bool:
    """Vero se l'errore viene da un `raise` scritto in Plak, quindi con un testo nostro."""
    tb = exc.__traceback__
    while tb and tb.tb_next:
        tb = tb.tb_next
    if tb is None:
        return False
    file = tb.tb_frame.f_code.co_filename
    return file.startswith(_PACKAGE) and linecache.getline(file, tb.tb_lineno).strip().startswith("raise ")


def detail_of(exc: BaseException) -> str | None:
    """Il dettaglio tecnico, se dice qualcosa in più della frase per l'utente."""
    if isinstance(exc, PlakError):
        return exc.detail
    return f"{type(exc).__name__}: {exc}"[:2000]
