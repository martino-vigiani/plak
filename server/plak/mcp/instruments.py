"""Cercare nel catalogo, con le parole che userebbe una persona."""
from __future__ import annotations

from typing import Any

from . import fmt
from .stdio import ToolError
from .studio import studio
from .timeline import fold

SYNONYMS = {
    "organo": ("organ", "organi"), "pianoforte": ("piano",), "piano": ("piano",), "tastiera": ("tastiere", "keys"),
    "basso": ("bass", "bassi"), "chitarra": ("guitar", "chitarre"), "batteria": ("drums", "batterie"),
    "archi": ("strings",), "ottoni": ("brass",), "fiati": ("winds", "flauto"), "coro": ("choir", "voci"),
    "voce": ("choir", "voci"), "sintetizzatore": ("synth",), "tappeto": ("pad",), "flauto": ("flute",),
    "violino": ("violin",), "violoncello": ("cello",), "tromba": ("trumpet",), "sassofono": ("sax",),
}
ROLES = {"Bassi": "bass", "Batterie": "drums", "Percussioni": "drums", "Chitarre": "guitar", "Tastiere": "keys",
         "Organi": "keys", "Archi": "strings", "Fiati": "winds", "Ottoni": "brass", "Synth": "synth"}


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
    families = sorted({i.get("family", "") for i in items})
    raise ToolError(f"Nessuno strumento per {fmt.quote(ref)}. Famiglie: {', '.join(families)}. Cerca con `find_instruments`.")


def role(item: dict[str, Any]) -> str:
    ident = item["id"]
    if ident.startswith("piano."):
        return "piano"
    if ident.startswith("pad."):
        return "pad"
    if ident.startswith(("synth.lead", "lead.")):
        return "lead"
    if ident.startswith(("synth.bass", "bass.")):
        return "bass"
    return ROLES.get(item.get("family", ""), "other")


def lines(items: list[dict[str, Any]]) -> str:
    """Una riga a strumento; ciò che si può regolare si scrive una volta per gruppo."""
    groups: dict[str, list[str]] = {}
    for item in items:
        mono = "" if item.get("polyphonic", True) else " · una nota alla volta"
        groups.setdefault(", ".join(list(item.get("params") or {})[:8]), []).append(
            f"{item['id']} — {fmt.clean(item['name'], 60)} {'★' * int(item.get('quality', 2))}, note {item.get('low', 0)}-{item.get('high', 127)}{mono}")
    return "\n".join("\n".join(rows) + (f"\n  (regolabili: {params})" if params else "") for params, rows in groups.items())
