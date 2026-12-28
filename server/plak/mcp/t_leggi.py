"""Leggere il progetto e le sue note con pochi token."""
from __future__ import annotations

from . import fmt, tracks
from .app import tool
from .notes import describe_notes
from .stdio import ToolError
from .studio import studio
from .view import project_view


@tool("read_project", read=True)
def leggi_progetto(progetto: str = "", accordi: bool = True) -> str:
    """Il progetto in breve: bpm, tonalità, sezioni, segnaposti, tracce con clip, effetti e id per `edit_project`, accordi per battuta (accordi=false li toglie: per tagli e volumi non servono). Posizioni in battute (9.3 = terzo movimento della nona): negli argomenti scrivi «battuta 9.3»."""
    project = studio.project(progetto)
    return project_view(project, chords=accordi, verses=studio.verses(project))


@tool("read_notes", read=True)
def leggi_note(traccia: str, da: str = "", a: str = "", progetto: str = "") -> str:
    """Le note di una traccia a note, nella scrittura che `write_part` rilegge (batteria: a griglia). Una parte lunga pesa: chiedi il passaggio che serve con da/a. Per l'audio `convert_track` senza strumento."""
    project = studio.project(progetto)
    track = tracks.find(project, traccia, studio.selected())
    if track["kind"] != "midi":
        raise ToolError(f"{fmt.quote(track['name'])} è audio: non ha note. `convert_track` (senza strumento) le trascrive.")
    start, end = studio.grid(project).span(da, a, studio.ui().get("playhead"))
    return describe_notes(project, track, start or 0.0, end)
