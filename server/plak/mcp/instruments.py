"""Cercare nel catalogo, con le parole che userebbe una persona."""
from __future__ import annotations

from typing import Any

from plak.music.critic import TUNED

from . import fmt
from .stdio import ToolError
from .studio import studio
from .timeline import fold

# Parole italiane che chi scrive può usare, per la ricerca di riserva.
SYNONYMS = {
    "organo": ("organ", "organi"), "pianoforte": ("piano",), "piano": ("piano",), "tastiera": ("tastiere", "keys"),  # it
    "basso": ("bass", "bassi"), "chitarra": ("guitar", "chitarre"), "batteria": ("drums", "batterie"),  # it
    "archi": ("strings",), "ottoni": ("brass",), "fiati": ("winds", "flauto"), "coro": ("choir", "voci"),  # it
    "voce": ("choir", "voci"), "sintetizzatore": ("synth",), "tappeto": ("pad",), "flauto": ("flute",),  # it
    "violino": ("violin",), "violoncello": ("cello",), "tromba": ("trumpet",), "sassofono": ("sax",),  # it
}
# Il ruolo si legge dall'id, che non cambia con la lingua.
ROLES = {"bass": "bass", "drums": "drums", "perc": "drums", "guitar": "guitar", "keys": "keys", "accordion": "keys",
         "harpsichord": "keys", "organ": "keys", "strings": "strings", "winds": "winds", "brass": "brass", "synth": "synth",
         "bell": "synth", "fx": "synth", "pluck": "synth", "gm": "synth"}


def family_name(item: dict[str, Any]) -> str:
    """La famiglia in inglese, per Claude: quella che il catalogo dà in `family` è il suo id."""
    from plak.instruments.catalog import FAMILIES

    family = item.get("family") or "?"
    return FAMILIES.get(family, family).partition("##")[0]


def in_family(item: dict[str, Any], wanted: str) -> bool:
    """La famiglia chiesta, in inglese o in italiano, anche a metà. L'inizio dell'id vale come nome: “drums” sono le “Drum kits”."""
    return any(fold(wanted).rstrip("s") in fold(name) for name in (item.get("family") or "", family_name(item), item["id"].partition(".")[0]))


def english(item: dict[str, Any]) -> str:
    """Il nome dello strumento per Claude: `name` è nella lingua dell'utente."""
    return item.get("english_name") or item["name"]


def catalog() -> list[dict[str, Any]]:
    return studio.demone.get("/api/instruments")


def search(items: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    """Dal più adatto, con la ricerca del catalogo (tollera errori, italiano e inglese)."""
    by_id = {i["id"]: i for i in items}
    try:
        from plak.instruments import catalog

        found = [by_id[hit.id] for hit in catalog.search(text) if hit.id in by_id]
    except Exception:  # catalogo non installato qui: si cerca fra quelli che il demone elenca
        found = []
    return found or _plain_search(items, text)


def _plain_search(items: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    """Tutte le parole devono comparire (o un loro sinonimo)."""
    words = fold(text).split()
    scored = []
    for item in items:
        ident, name = item["id"].lower(), fold(item["name"])
        family, tags = fold(item.get("family", "")), [fold(t) for t in item.get("tags") or []]
        score = 0.0
        for word in words:
            options = (word, *SYNONYMS.get(word, ()))
            best = max((4 if o == ident.split(".")[0] else 3 if o in name.split() or o in tags else
                        2 if o in ident or o in name else 1 if o in family or any(o in t for t in tags) else 0)
                       for o in options)
            if not best:
                break
            score += best
        else:
            scored.append((-score, -item.get("quality", 2), len(ident), ident, item))
    return [entry[-1] for entry in sorted(scored, key=lambda e: e[:-1])]


def resolve(ref: str) -> dict[str, Any]:
    """Uno strumento da id o descrizione; sbagliando si suggerisce."""
    items = catalog()
    for item in items:
        if item["id"] == ref.strip():
            return item
    if found := search(items, ref):
        return found[0]
    families = sorted({family_name(i) for i in items})
    raise ToolError(f"No instrument for {fmt.quote(ref)}. Families: {', '.join(families)}. Search with `find_instruments`.")


def role(item: dict[str, Any]) -> str:
    ident = item["id"]
    if ident.startswith("piano."):
        return "piano"
    if ident.startswith(TUNED):     # una melodia di marimba non è la batteria
        return "keys"
    if ident.startswith("pad."):
        return "pad"
    if ident.startswith(("synth.lead", "lead.")):
        return "lead"
    if ident.startswith(("synth.bass", "bass.")):
        return "bass"
    return ROLES.get(ident.split(".")[0], "other")


def lines(items: list[dict[str, Any]]) -> str:
    """Una riga a strumento; ciò che si può regolare si scrive una volta per gruppo."""
    groups: dict[str, list[str]] = {}
    for item in items:
        mono = "" if item.get("polyphonic", True) else " · one note at a time"
        groups.setdefault(", ".join(list(item.get("params") or {})[:8]), []).append(
            f"{item['id']} — {fmt.clean(english(item), 60)} {'★' * int(item.get('quality', 2))}, notes {item.get('low', 0)}-{item.get('high', 127)}{mono}")
    return "\n".join("\n".join(rows) + (f"\n  (adjustable: {params})" if params else "") for params, rows in groups.items())
