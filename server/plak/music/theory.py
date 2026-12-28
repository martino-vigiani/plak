"""Note, accordi, tonalità e scale: nomi ↔ numeri."""
from __future__ import annotations

import re
from dataclasses import dataclass

STEP = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
SHARPS = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
FLATS = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")

SCALES = {
    "major": (0, 2, 4, 5, 7, 9, 11),
    "minor": (0, 2, 3, 5, 7, 8, 10),
    "dorian": (0, 2, 3, 5, 7, 9, 10),
    "phrygian": (0, 1, 3, 5, 7, 8, 10),
    "lydian": (0, 2, 4, 6, 7, 9, 11),
    "mixolydian": (0, 2, 4, 5, 7, 9, 10),
}

# qualità → intervalli dalla fondamentale; le più lunghe si provano per prime
QUALITIES: dict[str, tuple[int, ...]] = {
    "": (0, 4, 7), "m": (0, 3, 7), "5": (0, 7), "dim": (0, 3, 6), "aug": (0, 4, 8),
    "sus2": (0, 2, 7), "sus4": (0, 5, 7), "6": (0, 4, 7, 9), "m6": (0, 3, 7, 9), "69": (0, 4, 7, 9, 14),
    "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11), "m7": (0, 3, 7, 10), "mmaj7": (0, 3, 7, 11),
    "dim7": (0, 3, 6, 9), "m7b5": (0, 3, 6, 10), "7sus4": (0, 5, 7, 10), "7b5": (0, 4, 6, 10),
    "7#5": (0, 4, 8, 10), "7b9": (0, 4, 7, 10, 13), "7#9": (0, 4, 7, 10, 15), "7#11": (0, 4, 7, 10, 18),
    "7b13": (0, 4, 7, 10, 20), "maj7#11": (0, 4, 7, 11, 18), "maj7#5": (0, 4, 8, 11),
    "9": (0, 4, 7, 10, 14), "maj9": (0, 4, 7, 11, 14), "m9": (0, 3, 7, 10, 14), "add9": (0, 4, 7, 14),
    "madd9": (0, 3, 7, 14), "9sus4": (0, 5, 7, 10, 14), "11": (0, 7, 10, 14, 17), "m11": (0, 3, 7, 10, 14, 17),
    "13": (0, 4, 7, 10, 14, 21), "m13": (0, 3, 7, 10, 14, 21), "maj13": (0, 4, 7, 11, 14, 21),
}
_ALIASES = {
    "maj": "", "M": "", "major": "", "min": "m", "-": "m", "minor": "m", "°": "dim", "o": "dim", "+": "aug",
    "sus": "sus4", "2": "sus2", "4": "sus4", "min6": "m6", "-6": "m6", "6/9": "69", "6add9": "69",
    "dom7": "7", "M7": "maj7", "Δ": "maj7", "Δ7": "maj7", "min7": "m7", "-7": "m7", "ma7": "maj7", "j7": "maj7",
    "mM7": "mmaj7", "m(maj7)": "mmaj7", "minmaj7": "mmaj7", "mMaj7": "mmaj7", "°7": "dim7", "o7": "dim7",
    "ø": "m7b5", "ø7": "m7b5", "hdim7": "m7b5", "hdim": "m7b5", "min7b5": "m7b5", "m7(b5)": "m7b5", "-7b5": "m7b5",
    "7sus": "7sus4", "sus47": "7sus4", "aug7": "7#5", "+7": "7#5", "7+": "7#5", "7alt": "7#9", "alt": "7#9",
    "M9": "maj9", "min9": "m9", "-9": "m9", "9sus": "9sus4", "sus9": "9sus4", "min11": "m11", "-11": "m11",
    "min13": "m13", "M13": "maj13", "add2": "add9", "m(add9)": "madd9", "minadd9": "madd9", "(add9)": "add9",
    "7(b9)": "7b9", "7(#9)": "7#9", "7(#11)": "7#11", "7(b13)": "7b13", "maj7(#11)": "maj7#11",
}

_CHORD = re.compile(r"^([A-G])([#♯b♭]?)(.*)$")
_NOTE = re.compile(r"^([A-Ga-g])(##|bb|[#♯b♭])?(-?\d)$")


@dataclass(frozen=True)
class Harmony:
    """Un accordo pronto da suonare: classi d'altezza, non altezze."""
    root: int
    intervals: tuple[int, ...]
    bass: int
    name: str = ""

    @property
    def pcs(self) -> tuple[int, ...]:
        return tuple(dict.fromkeys((self.root + i) % 12 for i in self.intervals))

    @property
    def third(self) -> int | None:
        return next(((self.root + i) % 12 for i in self.intervals if i in (3, 4)), None)

    @property
    def fifth(self) -> int:
        return (self.root + next((i for i in self.intervals if i in (6, 7, 8)), 7)) % 12

    @property
    def minor(self) -> bool:
        return 3 in self.intervals

    @property
    def essential(self) -> tuple[int, ...]:
        """Quello che dà il colore: terza (o quarta) e settima, poi le estensioni."""
        keep = [i for i in self.intervals if i % 12 in (2, 3, 4, 5, 9, 10, 11) and i != 0]
        return tuple(dict.fromkeys((self.root + i) % 12 for i in keep[:3]))


def _shift(sign: str | None) -> int:
    return {"#": 1, "♯": 1, "b": -1, "♭": -1, "##": 2, "bb": -2}.get(sign or "", 0)


def parse_chord(name: str) -> Harmony | None:
    """«F#m7b5/E» → Harmony. None se non è un accordo (o è «N»)."""
    text = name.strip()
    if text in ("N", "NC", "N.C.", "X", ""):
        return None
    if text.endswith(("6/9",)):
        text = text[:-3] + "69"
    head, slash, low = text.partition("/")
    m = _CHORD.match(head)
    if not m:
        return None
    root = (STEP[m[1]] + _shift(m[2])) % 12
    quality = m[3].lstrip(":")
    quality = _ALIASES.get(quality, quality)
    if quality not in QUALITIES:
        return None
    bass = root
    if slash:
        b = _CHORD.match(low)
        if not b or b[3]:
            return None
        bass = (STEP[b[1]] + _shift(b[2])) % 12
    return Harmony(root, QUALITIES[quality], bass, text)


def loose_chord(name: str) -> Harmony | None:
    """Come `parse_chord`, ma davanti a una qualità strana ripiega sulla triade."""
    if found := parse_chord(name):
        return found
    m = _CHORD.match(name.strip())
    if not m or name.strip().startswith("N"):
        return None
    root = (STEP[m[1]] + _shift(m[2])) % 12
    minor = m[3].startswith(("m", "-")) and not m[3].startswith("maj")
    return Harmony(root, QUALITIES["m" if minor else ""], root, name)


def parse_key(key: str) -> tuple[int, str] | None:
    """«A minor», «F# major», «Am», «C» → (tonica, scala)."""
    m = re.match(r"^\s*([A-Ga-g])([#♯b♭]?)\s*(.*)$", key or "")
    if not m:
        return None
    tonic = (STEP[m[1].upper()] + _shift(m[2])) % 12
    q = m[3].strip()
    low = q.lower()
    if q == "m" or low.startswith("min"):
        return tonic, "minor"
    for name in SCALES:
        if low.startswith(name[:3]):
            return tonic, name
    return tonic, "major"


def scale_pcs(key: str) -> tuple[int, ...]:
    """Classi d'altezza della tonalità; vuoto se ignota."""
    parsed = parse_key(key)
    if not parsed:
        return ()
    return tuple((parsed[0] + i) % 12 for i in SCALES[parsed[1]])


def is_minor(key: str) -> bool:
    parsed = parse_key(key)
    return bool(parsed and 3 in SCALES[parsed[1]])


def uses_flats(key: str) -> bool:
    parsed = parse_key(key)
    if not parsed:
        return True
    major = (parsed[0] + (3 if 3 in SCALES[parsed[1]] else 0)) % 12
    return major in (5, 10, 3, 8, 1)


def note_name(pitch: int, flats: bool = True) -> str:
    return f"{(FLATS if flats else SHARPS)[pitch % 12]}{pitch // 12 - 1}"


def parse_note(text: str) -> int | None:
    """«C4» = 60."""
    m = _NOTE.match(text)
    if not m:
        return None
    pitch = STEP[m[1].upper()] + _shift(m[2]) + (int(m[3]) + 1) * 12
    return pitch if 0 <= pitch <= 127 else None


def transpose_chord_name(name: str, semitones: int, flats: bool = True) -> str:
    names = FLATS if flats else SHARPS

    def move(part: str) -> str:
        m = _CHORD.match(part)
        return names[(STEP[m[1]] + _shift(m[2]) + semitones) % 12] + m[3] if m else part

    head, slash, low = name.partition("/")
    return move(head) + (slash + move(low) if slash else "")


def nearest(pc: int, target: float, low: int = 0, high: int = 127) -> int:
    """L'altezza di classe `pc` più vicina a `target` dentro [low, high]."""
    options = [p for p in range(pc % 12, 128, 12) if low <= p <= high]
    if not options:
        options = list(range(pc % 12, 128, 12))
        target = min(max(target, low), high)
    return min(options, key=lambda p: (abs(p - target), p))
