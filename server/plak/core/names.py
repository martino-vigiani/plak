"""What people call the parts of a song. Projects keep the names they were given, in any language: here they are recognised."""
from __future__ import annotations

import re
import unicodedata

SECTION_WORDS = {
    "intro": ("intro", "introduction", "introduzione"),
    "verse": ("verse", "strofa"),   # it
    "prechorus": ("prechorus", "pre-chorus", "pre chorus", "preritornello", "pre-ritornello"),   # it
    "chorus": ("chorus", "refrain", "hook", "ritornello"),   # it
    "bridge": ("bridge", "ponte"),
    "solo": ("solo", "assolo"),
    "drop": ("drop",),
    "break": ("break", "breakdown", "stacco"),
    "instrumental": ("instrumental", "interlude", "strumentale", "interludio"),
    "outro": ("outro", "ending", "coda", "finale"),
    "silence": ("silence", "silenzio"),
}
_KIND = {word: kind for kind, words in SECTION_WORDS.items() for word in words}


def fold(text: str) -> str:
    """Lower case, no accents, single spaces."""
    plain = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", plain.casefold()).strip()


def section_kind(label: str) -> str:
    """«Ritornello 2», "Chorus" → "chorus". An unknown name comes back folded and without its number."""
    base = re.sub(r"[\s_]*\d+$", "", fold(label))
    return _KIND.get(base, base)
