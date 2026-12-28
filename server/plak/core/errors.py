"""Errori che arrivano all'utente (o a Claude): sempre nella sua lingua, sempre con un rimedio."""
from __future__ import annotations

import linecache
from pathlib import Path

from pydantic import ValidationError

from .lang import mark, plural, t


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
    "missing": mark("is missing"),
    "extra_forbidden": mark("unknown field"),
    "int_parsing": mark("must be a whole number"),
    "int_type": mark("must be a whole number"),
    "int_from_float": mark("must be a whole number"),
    "float_parsing": mark("must be a number"),
    "float_type": mark("must be a number"),
    "finite_number": mark("must be a finite number"),
    "bool_parsing": mark("must be true or false"),
    "bool_type": mark("must be true or false"),
    "string_type": mark("must be text"),
    "list_type": mark("must be a list"),
    "dict_type": mark("must be an object"),
    "model_type": mark("must be an object"),
    "model_attributes_type": mark("must be an object"),
    "tuple_type": mark("must be a list"),
}


def explain(exc: ValidationError, where: str = "", limit: int = 4) -> str:
    """Traduce gli errori di pydantic in una frase utile."""
    parts: list[str] = []
    errors = exc.errors(include_url=False)
    for err in errors[:limit]:
        path = ".".join(str(p) for p in err["loc"] if p not in ("float", "str", "constrained-str"))
        kind, ctx = err["type"], err.get("ctx") or {}
        if kind == "literal_error":
            text = t("{value} is not allowed; allowed: {expected}", value=repr(err["input"]), expected=ctx.get("expected", "").replace(" or ", ", "))
        elif kind == "greater_than_equal":
            text = t("must be at least {low} (got {value})", low=f"{ctx['ge']:g}", value=err["input"])
        elif kind == "greater_than":
            text = t("must be greater than {low} (got {value})", low=f"{ctx['gt']:g}", value=err["input"])
        elif kind == "less_than_equal":
            text = t("must be at most {high} (got {value})", high=f"{ctx['le']:g}", value=err["input"])
        else:
            text = t(_TYPES.get(kind, mark("is not valid")))
        line = t("“{field}” {problem}", field=path, problem=text) if path else text
        if line not in parts:
            parts.append(line)
    if len(errors) > limit:
        parts.append(plural(len(errors) - limit, "and {n} more error", "and {n} more errors"))
    return (f"{where}: " if where else "") + "; ".join(parts)


BROKEN = mark("Something went wrong")
_PACKAGE = str(Path(__file__).resolve().parents[1])
# modulo che manca → cosa non si può fare. Vale il primo che corrisponde.
_FEATURES = (
    ("plak.music.listen", mark("Song analysis is not available yet")),
    ("plak.music", mark("Transcription and accompaniment are not available yet")),
    ("plak.neural", mark("Music generation is not available yet")),
    ("plak.media", mark("Import and separation are not available yet")),
    ("plak.instruments.stretch", mark("Changing the key or tempo of audio is not possible yet")),
    ("plak.instruments", mark("Instruments are not available yet")),
    ("plak.agent", mark("Chat with Claude is not available yet")),
    ("plak.core.engine_native", mark("The audio engine is not available yet")),
)


def unavailable(module: str) -> str:
    """Cosa manca all'utente se manca questo modulo."""
    return t(next((text for name, text in _FEATURES if module.startswith(name)), mark("A part of Plak is missing: reinstall it")))


def readable(exc: BaseException) -> str:
    """Una frase per l'utente, senza nomi di moduli né messaggi delle librerie."""
    if isinstance(exc, PlakError):
        return str(exc) or t(BROKEN)
    if isinstance(exc, MemoryError):
        return t("Not enough memory")
    if isinstance(exc, FileNotFoundError):
        return t("File not found: {name}", name=Path(str(exc.filename)).name) if exc.filename else t("File not found")
    if isinstance(exc, PermissionError):
        return t("Plak is not allowed to use this file")
    if isinstance(exc, OSError) and (exc.errno == 28 or ("requested and" in str(exc) and "written" in str(exc))):
        return t("The disk is full")
    if isinstance(exc, ImportError):
        module = exc.name or ""
        # `from plak.music import listen` dice solo il pacchetto: il pezzo che manca sta in name_from
        return unavailable(f"{module}.{part}" if (part := getattr(exc, "name_from", None)) else module)
    if exc.args and isinstance(exc.args[0], str) and _raised_here(exc):
        return exc.args[0].strip().splitlines()[0][:300] if exc.args[0].strip() else t(BROKEN)
    return t(BROKEN)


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
