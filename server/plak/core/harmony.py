"""Nomi di note, accordi e tonalità trasposti con le alterazioni giuste."""
from __future__ import annotations

import re

_STEP = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
SHARPS = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
FLATS = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")
# nome della tonica e armatura preferita per ogni classe d'altezza
_MAJOR = ("C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
_MINOR = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B")
_FLAT_MAJOR = {"F", "Bb", "Eb", "Ab", "Db", "Gb"}
_FLAT_MINOR = {"D", "G", "C", "F", "Bb", "Eb"}

_ROOT = re.compile(r"^([A-Ga-g])([#♯b♭]?)")


def _split(name: str) -> tuple[int, str] | None:
    m = _ROOT.match(name.strip())
    if not m:
        return None
    shift = {"": 0, "#": 1, "♯": 1}.get(m[2], -1)
    return (_STEP[m[1].upper()] + shift) % 12, name.strip()[m.end():]


def _is_minor(quality: str) -> bool:
    q = quality.strip().lower()
    return q.startswith(("min", "aeol", "dor", "phryg", "fris", "eol", "locr")) or q == "m"


def transpose_key(key: str, semitones: int) -> str:
    parsed = _split(key)
    if not parsed:
        return key
    pc, quality = parsed
    names = _MINOR if _is_minor(quality) else _MAJOR
    return names[(pc + semitones) % 12] + quality


def uses_flats(key: str) -> bool | None:
    """Bemolli o diesis per questa tonalità. None se la tonalità è ignota."""
    parsed = _split(key)
    if not parsed:
        return None
    tonic = key.strip()[:len(key.strip()) - len(parsed[1])]
    return tonic in (_FLAT_MINOR if _is_minor(parsed[1]) else _FLAT_MAJOR)


def transpose_chord(name: str, semitones: int, flats: bool | None) -> str:
    """"Am7/G" +2 → "Bm7/A". "N" resta "N"."""
    if flats is None:
        flats = bool(re.search(r"[A-G][b♭]", name))
    names = FLATS if flats else SHARPS
    head, slash, bass = name.partition("/")
    parsed = _split(head)
    if not parsed:
        return name
    out = names[(parsed[0] + semitones) % 12] + parsed[1]
    if slash:
        low = _split(bass)
        out += "/" + (names[(low[0] + semitones) % 12] + low[1] if low else bass)
    return out
