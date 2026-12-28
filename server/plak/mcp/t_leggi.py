"""Leggere il progetto e le sue note con pochi token."""
from __future__ import annotations

from . import fmt, tracks
from .app import tool
from .notes import describe_notes
from .stdio import ToolError
from .studio import studio
from .view import project_view


@tool("read_project", read=True)
def leggi_progetto(project: str = "", chords: bool = True) -> str:
    """The project in short: bpm, key, sections, markers, tracks with clips, effects and ids for `edit_project`, chords per bar (chords=false drops them: cuts and volumes don't need them). Positions are in bars (9.3 = third beat of bar 9): in arguments write “bar 9.3”."""
    song = studio.project(project)
    return project_view(song, chords=chords, verses=studio.verses(song))


@tool("read_notes", read=True)
def leggi_note(track: str, start: str = "", end: str = "", project: str = "") -> str:
    """The notes of a note track, in the notation `write_part` reads back (drums: a grid). A long part is heavy: ask for the passage you need with start/end. For audio, `convert_track` without instrument."""
    song = studio.project(project)
    found = tracks.find(song, track, studio.selected())
    if found["kind"] != "midi":
        raise ToolError(f"{fmt.quote(found['name'])} is audio: it has no notes. `convert_track` (without instrument) transcribes it.")
    begin, stop = studio.grid(song).span(start, end, studio.ui().get("playhead"))
    return describe_notes(song, found, begin or 0.0, stop)
