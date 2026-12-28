"""Trovare una traccia da come la chiama una persona: id, nome, ruolo, sinonimi."""
from __future__ import annotations

from typing import Any

from . import fmt
from .stdio import ToolError
from .timeline import fold

ROLE_WORDS = {
    "mix": ("mix", "originale"),
    "vocals": ("vocals", "vocal", "voce", "voci", "voice", "cantato", "canto", "cantante"),
    "drums": ("drums", "drum", "batteria", "percussioni", "ritmica"),
    "bass": ("bass", "basso"),
    "guitar": ("guitar", "chitarra", "chitarre"),
    "piano": ("piano", "pianoforte"),
    "other": ("other", "altro", "resto"),
    "kick": ("kick", "cassa", "grancassa"),
    "snare": ("snare", "rullante"),
    "toms": ("toms", "tom", "timpani"),
    "hihat": ("hihat", "hi-hat", "hi hat", "charleston", "charlie"),
    "cymbals": ("cymbals", "piatti", "piatto", "crash", "ride"),
    "keys": ("keys", "tastiere", "tastiera", "organo", "rhodes", "piano elettrico", "campanelle"),
    "strings": ("strings", "archi", "violini", "violino", "violoncello", "arpa"),
    "brass": ("brass", "ottoni", "trombe", "tromba", "trombone", "corno"),
    "winds": ("winds", "fiati", "legni", "sax", "sassofono", "flauto", "clarinetto", "oboe"),
    "synth": ("synth", "sintetizzatore", "sinth"),
    "pad": ("pad", "tappeto"),
    "lead": ("lead", "solista", "melodia"),
    "fx": ("fx", "effetti sonori", "rumori"),
}

_ARTICLES = ("la traccia ", "traccia ", "il ", "lo ", "la ", "l'", "i ", "gli ", "le ")


def listing(project: dict[str, Any]) -> str:
    return ", ".join(f"{fmt.quote(t['name'], 40)} ({t['id']})" for t in project["tracks"]) or "nessuna traccia"


def find(project: dict[str, Any], ref: str, selected: str | None = None) -> dict[str, Any]:
    tracks = project["tracks"]
    raw = str(ref or "").strip().strip("«»\"'")
    for track in tracks:
        if track["id"] == raw:
            return track
    text = fold(raw)
    for article in _ARTICLES:
        if text.startswith(article):
            text = text[len(article):]
            break
    if text in ("selezionata", "selezionato", "selezione", "questa", "selected"):
        for track in tracks:
            if track["id"] == selected:
                return track
        raise ToolError(f"Nessuna traccia selezionata nella dashboard. Ci sono: {listing(project)}.")

    def matching(test) -> list[dict[str, Any]]:
        return [t for t in tracks if test(t)]

    roles = {role for role, words in ROLE_WORDS.items() if text in words}
    for test in (
        lambda t: fold(t["name"]) == text,
        lambda t: t.get("role") in roles,
        lambda t: bool(text) and fold(t["name"]).startswith(text),
        lambda t: bool(text) and text in fold(t["name"]),
        lambda t: bool(roles) and any(word in fold(t["name"]) for r in roles for word in ROLE_WORDS[r]),
    ):
        found = matching(test)
        if len(found) > 1:
            # Fra più candidate vince quella che si sente (una traccia separata resta muta).
            audible = [t for t in found if not t.get("mute")]
            if len(audible) != 1:
                options = ", ".join(f"{fmt.quote(t['name'], 40)} ({t['id']})" for t in found)
                raise ToolError(f"Più tracce corrispondono a {fmt.quote(ref)}: {options}. Indica l'id.")
            found = audible
        if found:
            return found[0]
    raise ToolError(f"Nessuna traccia {fmt.quote(ref)}. Ci sono: {listing(project)}.")


def is_drums(track: dict[str, Any]) -> bool:
    return (track.get("role") in ("drums", "kick", "snare", "toms", "hihat", "cymbals")
            or str(track.get("instrument") or "").startswith("drums."))
