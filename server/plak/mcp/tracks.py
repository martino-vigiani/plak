"""Trovare una traccia da come la chiama una persona: id, nome, ruolo, sinonimi."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import fmt
from .stdio import ToolError
from .timeline import fold

ROLE_WORDS = {
    "mix": ("mix", "original", "originale"),     # it
    "vocals": ("vocals", "vocal", "voice", "lead vocal", "singer", "singing", "voce", "voci", "cantato", "canto", "cantante"),     # it
    "drums": ("drums", "drum", "percussion", "rhythm", "batteria", "percussioni", "ritmica"),     # it
    "bass": ("bass", "basso"),     # it
    "guitar": ("guitar", "guitars", "chitarra", "chitarre"),     # it
    "piano": ("piano", "pianoforte"),     # it
    "other": ("other", "others", "rest", "altro", "resto"),     # it
    "kick": ("kick", "kick drum", "bass drum", "cassa", "grancassa"),     # it
    "snare": ("snare", "snare drum", "rullante"),     # it
    "toms": ("toms", "tom", "timpani"),
    "hihat": ("hihat", "hi-hat", "hi hat", "hi-hats", "hihats", "hats", "charleston", "charlie"),     # it
    "cymbals": ("cymbals", "cymbal", "crash", "ride", "piatti", "piatto"),     # it
    "keys": ("keys", "keyboard", "keyboards", "organ", "rhodes", "electric piano", "bells", "tastiere", "tastiera", "organo", "piano elettrico", "campanelle"),     # it
    "strings": ("strings", "violins", "violin", "cello", "harp", "archi", "violini", "violino", "violoncello", "arpa"),     # it
    "brass": ("brass", "trumpets", "trumpet", "trombone", "horn", "horns", "ottoni", "trombe", "tromba", "corno"),     # it
    "winds": ("winds", "woodwinds", "sax", "saxophone", "flute", "clarinet", "oboe", "fiati", "legni", "sassofono", "flauto", "clarinetto"),     # it
    "synth": ("synth", "synthesizer", "sintetizzatore", "sinth"),     # it
    "pad": ("pad", "pads", "tappeto"),     # it
    "lead": ("lead", "melody", "solista", "melodia"),     # it
    "fx": ("fx", "sound effects", "noises", "effetti sonori", "rumori"),     # it
}

_ARTICLES = ("the track ", "the ", "track ", "la traccia ", "traccia ", "il ", "lo ", "la ", "l'", "i ", "gli ", "le ")     # it
_SELECTED = ("selected", "selection", "this", "this one", "current", "selezionata", "selezionato", "selezione", "questa", "questa traccia")     # it


def listing(project: dict[str, Any]) -> str:
    return ", ".join(f"{fmt.quote(t['name'], 40)} ({t['id']})" for t in project["tracks"]) or "no tracks"


def find(project: dict[str, Any], ref: str, selected: str | None = None) -> dict[str, Any]:
    tracks = project["tracks"]
    raw = str(ref or "").strip().strip("«»“”\"'")
    for track in tracks:
        if track["id"] == raw:
            return track
    text = fold(raw)
    if not any(fold(t["name"]) == text for t in tracks):       # una traccia che si chiama proprio così vince sugli articoli
        for article in _ARTICLES:
            if text.startswith(article):
                text = text[len(article):]
                break
        text = text.removesuffix(" track")      # «the bass track»
    if text in _SELECTED:
        for track in tracks:
            if track["id"] == selected:
                return track
        raise ToolError(f"No track is selected in the dashboard. There are: {listing(project)}.")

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
                raise ToolError(f"Several tracks match {fmt.quote(ref)}: {options}. Give the id.")
            found = audible
        if found:
            return found[0]
    raise ToolError(f"No track {fmt.quote(ref)}. There are: {listing(project)}.")


def resolve(ops: list[dict[str, Any]], project: dict[str, Any], look: Callable[[dict[str, Any], str], str]) -> list[dict[str, Any]]:
    """Operations where a track can be written by name, also one that an earlier operation of the same list adds or renames.
    `look(project, name)` → id."""
    from plak.core.models import new_id

    song, out = {**project, "tracks": [dict(x) for x in project["tracks"]]}, []

    def named(ref: Any) -> Any:
        return ref if not isinstance(ref, str) or not ref or ref == "master" or ref.startswith("trk_") else look(song, ref)

    for given in ops:
        op = dict(given)
        for key in ("trackId", "target"):
            if op.get(key):
                op[key] = named(op[key])
        for key in ("effect", "patch"):
            held = op.get(key)
            if isinstance(held, dict) and isinstance(params := held.get("params"), dict) and params.get("source"):
                op[key] = {**held, "params": {**params, "source": named(params["source"])}}
        if op.get("op") == "track.add" and isinstance(op.get("track"), dict):
            op["track"] = {"id": new_id("trk"), **op["track"]}      # the id is chosen here, so the next operations can use it
            song["tracks"].append({"role": "other", "mute": False, "name": "", **op["track"]})
        elif op.get("op") == "track.update" and isinstance(op.get("patch"), dict):
            for x in song["tracks"]:
                if x["id"] == op.get("trackId"):
                    x.update({k: v for k, v in op["patch"].items() if k in ("name", "role", "mute")})
        out.append(op)
    return out


def is_drums(track: dict[str, Any]) -> bool:
    return (track.get("role") in ("drums", "kick", "snare", "toms", "hihat", "cymbals")
            or str(track.get("instrument") or "").startswith("drums."))
