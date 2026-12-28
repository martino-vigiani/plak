"""Le guide di dettaglio, servite da `read_guide` solo quando servono."""
from __future__ import annotations

from pathlib import Path

from ..core.lang import DEFAULT, language, mark, t
from . import fmt, instruments
from .stdio import ToolError
from .studio import studio
from .timeline import fold

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent
FILES = {
    "usage": (HERE / "USAGE.md",),
    "mix": (HERE / "MIX.md",),
    "arrangement": (HERE / "ARRANGEMENT.md",),
    "notation": (PACKAGE / "music" / "NOTATION.md",),
    "drums": (PACKAGE / "music" / "NOTATION.md",),
    "sounds": (HERE / "SOUNDS.md",),
    "neural": (PACKAGE / "neural" / "GUIDE.md",),
}
# I nomi di prima si accettano ancora.
OLD = {"uso": "usage", "arrangiamento": "arrangement", "notazione": "notation", "batteria": "drums", "suoni": "sounds",  # it
       "neurale": "neural", "strumenti": "tools", "instruments": "tools"}  # it
# Il manuale è in inglese: con l'interfaccia in un'altra lingua Claude deve sapere come si chiamano le cose sullo schermo.
SCREEN = (
    mark("Export##screen"), mark("Ask Claude##screen"), mark("History##screen"), mark("Quieter##screen"), mark("Louder##screen"),
    mark("Silence##screen"), mark("Split at the edges##screen"), mark("Split here##screen"), mark("Add a marker at…##screen"),
    mark("Create a variant##screen"), mark("Move the last change to a variant##screen"), mark("History and variants##screen"),
    mark("Variant from here##screen"), mark("Move from here to a variant##screen"), mark("Whole tree##screen"), mark("Volume##screen"),
    mark("Pan##screen"), mark("Tone##screen"), mark("Space##screen"), mark("Echo##screen"), mark("Warmth##screen"), mark("Punch##screen"),
    mark("Pitch##screen"), mark("Speed##screen"), mark("Play with another instrument##screen"), mark("Turn into notes##screen"),
    mark("View sheet music##screen"), mark("Add a track##screen"), mark("Other##screen"), mark("Split the instruments##screen"),
    mark("Low##screen"), mark("Medium##screen"), mark("High##screen"), mark("Just right##screen"), mark("Earlier##screen"),
    mark("Later##screen"), mark("Listen again##screen"), mark("Search online##screen"), mark("Tools##screen"), mark("Done##screen"),
    mark("Notify me when Claude is done##screen"),
)


def read(topic: str, part: str = "") -> str:
    topic = OLD.get(topic, topic)
    if topic == "tools":
        return families()
    for path in FILES.get(topic, ()):
        if path.is_file():
            text = _part(path.read_text(), part) if part else path.read_text()
            return text + _on_screen() if topic == "usage" else text
    raise ToolError(f"The “{topic}” guide isn’t available in this installation.")


def _on_screen() -> str:
    if language() == DEFAULT:
        return ""
    return "\n\nThe user's interface is not in English. Names on screen, as they appear there: " + " · ".join(
        f"{name.partition('##')[0]} = “{t(name)}”" for name in SCREEN) + "."


def _part(text: str, wanted: str) -> str:
    """I capitoli che ne parlano (al massimo tre) e i titoli degli altri; tutta la guida se non ne parla nessuno."""
    head, *chapters = text.split("\n## ")
    words = [_stem(w) for w in fold(wanted).split() if len(w) > 2]
    score = {c: sum(10 * (w in fold(c.split("\n")[0])) + min(3, fold(c).count(w)) for w in words) for c in chapters}
    best = sorted((c for c in chapters if score[c]), key=lambda c: -score[c])[:3]
    if not best:
        return text
    kept = [c for c in chapters if c in best and score[c] * 4 >= score[best[0]]]
    return "\n## ".join([head, *kept]) + "\n\nOther chapters: " + " · ".join(c.split("\n")[0] for c in chapters if c not in kept)


def _stem(word: str) -> str:
    """«exporting» e «shortcuts» trovano «Export» e «shortcut»."""
    if word.endswith("ing") and len(word) > 6:
        return word[:-3]
    return word[:max(4, len(word) - 1)]


def families() -> str:
    found: dict[str, list[str]] = {}
    for item in studio.demone.get("/api/instruments"):
        found.setdefault(instruments.family_name(item), []).append(item["id"])
    lines = [f"{fmt.clean(family, 30)} ({len(ids)}): " + ", ".join(ids[:6]) + ("…" if len(ids) > 6 else "")
             for family, ids in found.items()]
    return "\n".join(lines) + "\nSearch with `find_instruments`."
