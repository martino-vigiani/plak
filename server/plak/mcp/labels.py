"""Le voci di storico che scrive Claude: le legge l'utente negli avvisi e in «annulla». Brevi, umane, senza id né parametri. Nella sua lingua.

I nomi delle tracce hanno generi diversi («Batteria», «Basso», «Archi»): si scelgono frasi che vanno bene per tutti.
"""
from __future__ import annotations

import re
from functools import reduce
from typing import Any

from plak.core.lang import mark, number, t

from . import fmt

_ID = re.compile(r"\s*\(?\b(?:prj|trk|clip|fx|ast|job|n|seg)_[0-9a-z]{6,}\b\)?")
_SEED = re.compile(r",?\s*\(?\b(?:sem[ei]|seeds?) \d+\)?")     # it
NOTES = {"C": mark("C##note"), "D": mark("D##note"), "E": mark("E##note"), "F": mark("F##note"), "G": mark("G##note"),
         "A": mark("A##note"), "B": mark("B##note")}
# Per effetto: tolto, spento, riacceso, messo. Frasi intere: in italiano il genere cambia.
EFFECTS = {
    "eq": (mark("Removed the EQ from {where}"), mark("Turned off the EQ on {where}"), mark("Turned the EQ back on for {where}"), mark("EQ on {where}")),
    "filter": (mark("Removed the filter from {where}"), mark("Turned off the filter on {where}"), mark("Turned the filter back on for {where}"), mark("Filter on {where}")),
    "compressor": (mark("Removed the compressor from {where}"), mark("Turned off the compressor on {where}"), mark("Turned the compressor back on for {where}"),
                   mark("Compressor on {where}")),
    "saturation": (mark("Removed the saturation from {where}"), mark("Turned off the saturation on {where}"), mark("Turned the saturation back on for {where}"),
                   mark("Saturation on {where}")),
    "reverb": (mark("Removed the reverb from {where}"), mark("Turned off the reverb on {where}"), mark("Turned the reverb back on for {where}"), mark("Reverb on {where}")),
    "delay": (mark("Removed the delay from {where}"), mark("Turned off the delay on {where}"), mark("Turned the delay back on for {where}"), mark("Delay on {where}")),
    "chorus": (mark("Removed the chorus from {where}"), mark("Turned off the chorus on {where}"), mark("Turned the chorus back on for {where}"), mark("Chorus on {where}")),
    "tremolo": (mark("Removed the tremolo from {where}"), mark("Turned off the tremolo on {where}"), mark("Turned the tremolo back on for {where}"), mark("Tremolo on {where}")),
    "crush": (mark("Removed the bitcrusher from {where}"), mark("Turned off the bitcrusher on {where}"), mark("Turned the bitcrusher back on for {where}"),
              mark("Bitcrusher on {where}")),
    "width": (mark("Removed the stereo width from {where}"), mark("Turned off the stereo width on {where}"), mark("Turned the stereo width back on for {where}"),
              mark("Stereo width on {where}")),
    "duck": (mark("Removed the ducking from {where}"), mark("Turned off the ducking on {where}"), mark("Turned the ducking back on for {where}"), mark("Ducking on {where}")),
}
_OTHER = (mark("Removed {effect} from {where}"), mark("Turned off {effect} on {where}"), mark("Turned {effect} back on for {where}"), mark("{effect} on {where}"))
_STEPS = {1: (mark("a half step up"), mark("a half step down")), 2: (mark("a whole step up"), mark("a whole step down")),
          3: (mark("a step and a half up"), mark("a step and a half down")), 4: (mark("two whole steps up"), mark("two whole steps down")),
          12: (mark("an octave up"), mark("an octave down"))}
_CUTS = {"split": mark("Split {who} at {bars}"), "duplicate": mark("Repeated {bars} of {who}"), "move": mark("Moved {bars} of {who}"),
         "mute": mark("Muted {bars} of {who}"), "unmute": mark("Unmuted {bars} of {who}"), "delete": mark("Removed {bars} of {who}")}


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def tidy(text: str, limit: int = 70) -> str:
    return fmt.clean(_SEED.sub("", _ID.sub("", str(text))).strip(" ,;:·") or t("Edit by Claude"), limit, quotes=True)


def join(parts: list[str]) -> str:
    """«a e b e c»."""
    return reduce(lambda first, second: t("{first} and {second}", first=first, second=second), parts)


def key(name: str | None) -> str:
    """«F# minor» nella lingua dell'utente: in italiano «Fa diesis minore»."""
    match = re.fullmatch(r"([A-G])([#b♯♭]?)\s*(minor|major|m)?", str(name or "").strip())
    if not match:
        return str(name or "")
    note = t(NOTES[match[1]])
    if match[2]:
        note = t("{note}#", note=note) if match[2] in "#♯" else t("{note}b", note=note)
    return t("{note} minor", note=note) if match[3] in ("minor", "m") else t("{note} major", note=note)


def interval(semitones: int) -> str:
    size, down = abs(semitones), int(semitones <= 0)
    if size in _STEPS:
        return t(_STEPS[size][down])
    return t("{n} semitones down", n=size) if down else t("{n} semitones up", n=size)


def level(name: str | None, change: float) -> str:
    """`name` None: il brano intero."""
    size = f"{number(abs(change))} dB"
    if name is None:
        return t("Song {size} louder", size=size) if change > 0 else t("Song {size} quieter", size=size)
    return t("{name} up {size}", name=name, size=size) if change > 0 else t("{name} down {size}", name=name, size=size)


def mix(changes: list[tuple[str | None, dict[str, Any], float]]) -> str:
    """`changes`: (nome della traccia o None per il master, cosa cambia, volume di prima)."""
    said = []
    for name, patch, before in changes:
        if "gainDb" in patch and abs(patch["gainDb"] - before) >= 0.05:
            said.append(level(name, patch["gainDb"] - before))
        if "pan" in patch:
            pan = patch["pan"]
            where = t("{name} centered", name=name) if abs(pan) < 0.05 else t("{name} to the right", name=name) if pan > 0 else t("{name} to the left", name=name)
            said.append(where)
        if "mute" in patch:
            said.append(t("{name} muted", name=name) if patch["mute"] else t("{name} unmuted", name=name))
        if "solo" in patch:
            said.append(t("Solo {name}", name=name) if patch["solo"] else t("{name} no longer solo", name=name))
        if "name" in patch:
            said.append(t("{name} renamed to {new}", name=name, new=patch["name"]))
    if not said:
        return t("Mix")
    if len(said) <= 2:
        return join(said)
    return t("Mix of {n} tracks", n=len(changes)) if len(changes) > 1 else t("Mix of {name}", name=changes[0][0])


def effect(action: str, kind: str, name: str | None, source: str | None = None) -> str:
    """`action`: set, add, adjust (cambiato uno che c'era), remove, off, on."""
    where = name or t("the whole song")
    if kind == "duck" and source and action in ("set", "add"):
        return t("{where} ducks under {source}", where=where, source=source)
    forms = EFFECTS.get(kind, _OTHER)
    what = _capital(kind) if action not in ("remove", "off", "on") else kind
    text = t(forms[{"remove": 0, "off": 1, "on": 2}.get(action, 3)], where=where, effect=what)
    return t("{text} (adjusted)", text=text) if action == "adjust" else text


def tempo(before: float, bpm: float, semitones: int) -> str:
    said = []
    if bpm:
        said.append(t("Faster, {bpm} bpm", bpm=number(bpm)) if bpm > before else t("Slower, {bpm} bpm", bpm=number(bpm)))
    if semitones:
        said.append(interval(semitones))
    return _capital(", ".join(said))


def cut(action: str, names: list[str], bars: str) -> str:
    """`bars`: il tratto già scritto nella lingua dell'utente («battute 9→13»)."""
    if action == "shorten":
        return t("Removed {bars}, song shortened", bars=bars)
    if action == "repeat":
        return t("{bars} played again, song longer", bars=bars[:1].upper() + bars[1:])
    return t(_CUTS[action], bars=bars, who=names[0] if len(names) == 1 else t("all tracks"))


def beat(name: str, song_key: str, new: bool) -> str:
    plain = name if len(name) < 2 or name[1].isupper() else name[0].lower() + name[1:]
    return _capital(t("{name} beat in {key}", name=plain, key=key(song_key)) if new else t("Added {name} beat", name=plain))
