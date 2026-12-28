"""The language of what the user reads. English is the source text; other languages live in `plak/locales/<language>/*.json`.

`t("Track “{name}” not found", name=…)` gives the text in the user's language. The key is the English text itself.
When the same English word needs two translations, add a note after `##`: `t("Low##effort")` shows «Low».
What only Claude reads (tool descriptions, tool results, guides) stays in English and does not go through here.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import paths

LANGUAGES = {"en": "English", "it": "Italiano"}
DEFAULT = "en"
_seen: tuple[tuple[str, int], str] | None = None


def _file() -> Path:
    return paths.home() / "settings.json"


def language() -> str:
    """`PLAK_LANG`, then the choice saved in `settings.json`, then English."""
    global _seen
    if (forced := os.environ.get("PLAK_LANG")) in LANGUAGES:
        return forced
    path = _file()
    try:
        stamp = (str(path), path.stat().st_mtime_ns)
    except OSError:
        return DEFAULT
    if _seen is None or _seen[0] != stamp:
        try:
            chosen = json.loads(path.read_text()).get("language")
        except (OSError, ValueError, AttributeError):
            chosen = None
        _seen = (stamp, chosen if chosen in LANGUAGES else DEFAULT)
    return _seen[1]


def choose(name: str) -> None:
    from .files import write_json

    if name not in LANGUAGES:
        raise ValueError(name)
    try:
        now = json.loads(_file().read_text())
    except (OSError, ValueError):
        now = {}
    write_json(_file(), {**(now if isinstance(now, dict) else {}), "language": name})


@lru_cache
def catalog(name: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for path in sorted((Path(__file__).resolve().parents[1] / "locales" / name).glob("*.json")):
        out.update(json.loads(path.read_text()))
    return out


def t(text: str, /, **values: Any) -> str:
    """The user's version of an English text. An unknown text comes back as it is."""
    name = language()
    out = catalog(name).get(text) if name != DEFAULT else None
    if out is None:
        out = text.partition("##")[0]
    return out.format(**values) if values else out


def plural(n: float, one: str, many: str, /, **values: Any) -> str:
    """`plural(3, "{n} track", "{n} tracks")`."""
    return t(one if n == 1 else many, n=n, **values)


def mark(text: str, /) -> str:
    """Marks a text of a table that goes through `t(…)` later, so that `scripts/check-language.py` can find it."""
    return text


def number(value: float, digits: int = 1) -> str:
    """At most `digits` decimals, with the user's decimal mark: 1.5 in English, 1,5 in Italian."""
    out = f"{value:.{digits}f}"
    out = out.rstrip("0").rstrip(".") if "." in out else out
    out = "0" if out == "-0" else out
    return out.replace(".", ",") if language() == "it" else out
