"""Le voci di storico che scrive Claude: le legge l'utente negli avvisi e in «annulla». Brevi, umane, senza id né parametri.

I nomi delle tracce hanno generi diversi («Batteria», «Basso», «Archi»): si scelgono frasi che vanno bene per tutti.
"""
from __future__ import annotations

import re
from typing import Any

from . import fmt

_ID = re.compile(r"\s*\(?\b(?:prj|trk|clip|fx|ast|job|n|seg)_[0-9a-z]{6,}\b\)?")
_SEED = re.compile(r",?\s*\(?\bsem[ei] \d+\)?")
NOTES = {"C": "Do", "D": "Re", "E": "Mi", "F": "Fa", "G": "Sol", "A": "La", "B": "Si"}
EFFECTS = {   # nome con l'articolo, femminile?
    "eq": ("l'equalizzazione", True), "filter": ("il filtro", False), "compressor": ("il compressore", False),
    "saturation": ("la saturazione", True), "reverb": ("il riverbero", False), "delay": ("l'eco", False),
    "chorus": ("il chorus", False), "tremolo": ("il tremolo", False), "crush": ("il suono sgranato", False),
    "width": ("la larghezza stereo", True), "duck": ("lo spazio", False),
}


def tidy(text: str, limit: int = 70) -> str:
    return fmt.clean(_SEED.sub("", _ID.sub("", str(text))).strip(" ,;:·") or "Modifica di Claude", limit, quotes=True)


def key(name: str | None) -> str:
    """«F# minor» → «Fa diesis minore»."""
    match = re.fullmatch(r"([A-G])([#b♯♭]?)\s*(minor|major|m)?", str(name or "").strip())
    if not match:
        return str(name or "")
    sign = {"#": " diesis", "♯": " diesis", "b": " bemolle", "♭": " bemolle"}.get(match[2], "")
    return f"{NOTES[match[1]]}{sign} {'minore' if match[3] in ('minor', 'm') else 'maggiore'}"


def interval(semitones: int) -> str:
    size = abs(semitones)
    tones = {1: "un semitono", 2: "un tono", 3: "un tono e mezzo", 4: "due toni", 12: "un'ottava"}.get(size, f"{size} semitoni")
    return f"{tones} {'sopra' if semitones > 0 else 'sotto'}"


def level(name: str | None, change: float) -> str:
    """`name` None: il brano intero."""
    size = f"{fmt.num(abs(change))} dB"
    if name is None:
        return f"Brano più {'forte' if change > 0 else 'piano'} di {size}"
    return f"{name} {'su' if change > 0 else 'giù'} di {size}"


def mix(changes: list[tuple[str | None, dict[str, Any], float]]) -> str:
    """`changes`: (nome della traccia o None per il master, cosa cambia, volume di prima)."""
    said = []
    for name, patch, before in changes:
        if "gainDb" in patch and abs(patch["gainDb"] - before) >= 0.05:
            said.append(level(name, patch["gainDb"] - before))
        if "pan" in patch:
            pan = patch["pan"]
            said.append(f"{name} al centro" if abs(pan) < 0.05 else f"{name} a {'destra' if pan > 0 else 'sinistra'}")
        if "mute" in patch:
            said.append(f"{name} in muto" if patch["mute"] else f"{name} si sente di nuovo")
        if "solo" in patch:
            said.append(f"Solo {name}" if patch["solo"] else f"{name} non più in solo")
        if "name" in patch:
            said.append(f"{name} ora si chiama {patch['name']}")
    if not said:
        return "Mix"
    return " e ".join(said) if len(said) <= 2 else f"Mix di {len(changes)} tracce" if len(changes) > 1 else f"Mix di {changes[0][0]}"


def effect(action: str, kind: str, name: str | None, source: str | None = None) -> str:
    where = name or "tutto il brano"
    if kind == "duck" and source and action in ("imposta", "aggiungi"):
        return f"{where} fa spazio a {source}"
    noun, feminine = EFFECTS.get(kind, (kind, False))
    end = "a" if feminine else "o"
    if action in ("togli", "spegni", "accendi"):
        verb = {"togli": "Tolt", "spegni": "Spent", "accendi": "Riacces"}[action]
        return f"{verb}{end} {noun} su {where}"
    bare = re.sub(r"^(l'|il |la |lo )", "", noun)
    return f"{bare[0].upper()}{bare[1:]} su {where}" + (" (ritocco)" if action == "ritocca" else "")


def tempo(before: float, bpm: float, semitones: int) -> str:
    said = []
    if bpm:
        said.append(f"{'Più veloce' if bpm > before else 'Più lento'}, {fmt.num(bpm)} bpm")
    if semitones:
        said.append(interval(semitones))
    text = ", ".join(said)
    return text[0].upper() + text[1:]


def cut(action: str, names: list[str], bars: str) -> str:
    if action == "accorcia":
        return f"Tolte {bars}, brano accorciato"
    who = names[0] if len(names) == 1 else "tutte le tracce"
    verb = {"dividi": "Divise", "duplica": "Ripetute", "sposta": "Spostate", "silenzia": "Silenziate",
            "riaccendi": "Riaccese", "elimina": "Tolte"}[action]
    return f"Taglio a {bars} su {who}" if action == "dividi" else f"{verb} {bars} di {who}"


def beat(name: str, song_key: str, new: bool) -> str:
    plain = name if len(name) < 2 or name[1].isupper() else name[0].lower() + name[1:]
    return f"Beat {plain} in {key(song_key)}" if new else f"Beat {plain} aggiunto"
