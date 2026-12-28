"""Le guide di dettaglio, servite da `read_guide` solo quando servono."""
from __future__ import annotations

from pathlib import Path

from . import fmt
from .stdio import ToolError
from .studio import studio
from .timeline import fold

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent
FILES = {
    "uso": (HERE / "USO.md",),
    "mix": (HERE / "MIX.md",),
    "arrangiamento": (HERE / "ARRANGIAMENTO.md",),
    "notazione": (PACKAGE / "music" / "NOTAZIONE.md",),
    "batteria": (PACKAGE / "music" / "NOTAZIONE.md",),
    "suoni": (HERE / "SUONI.md",),
    "neurale": (PACKAGE / "neural" / "GUIDA.md",),
}


def read(topic: str, part: str = "") -> str:
    if topic == "strumenti":
        return families()
    for path in FILES.get(topic, ()):
        if path.is_file():
            return _part(path.read_text(), part) if part else path.read_text()
    raise ToolError(f"La guida «{topic}» non è disponibile in questa installazione.")


def _part(text: str, wanted: str) -> str:
    """I capitoli che ne parlano (al massimo tre) e i titoli degli altri; tutta la guida se non ne parla nessuno."""
    head, *chapters = text.split("\n## ")
    words = [w[:max(4, len(w) - 1)] for w in fold(wanted).split() if len(w) > 2]      # «esporto» trova «Esportare»
    score = {c: sum(10 * (w in fold(c.split("\n")[0])) + min(3, fold(c).count(w)) for w in words) for c in chapters}
    best = sorted((c for c in chapters if score[c]), key=lambda c: -score[c])[:3]
    if not best:
        return text
    kept = [c for c in chapters if c in best and score[c] * 4 >= score[best[0]]]
    return "\n## ".join([head, *kept]) + "\n\nAltri capitoli: " + " · ".join(c.split("\n")[0] for c in chapters if c not in kept)


def families() -> str:
    found: dict[str, list[str]] = {}
    for item in studio.demone.get("/api/instruments"):
        found.setdefault(item["family"], []).append(item["id"])
    lines = [f"{fmt.clean(family, 30)} ({len(ids)}): " + ", ".join(ids[:6]) + ("…" if len(ids) > 6 else "")
             for family, ids in found.items()]
    return "\n".join(lines) + "\nCerca con `find_instruments`."
