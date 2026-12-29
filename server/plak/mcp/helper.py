"""What a helper (one of Claude's subagents, `agent/helpers.py`) may touch. Its MCP server runs with PLAK_HELPER=listen|make|tools.

Here is the promise that a helper never changes the user's song: every request to the daemon passes from `check`, and what is not listed is refused.
`make` changes only the forks born in this process."""
from __future__ import annotations

import os
import re
from typing import Any

from .stdio import ToolError

MODE = os.environ.get("PLAK_HELPER", "")
LISTEN = {"read_project", "read_notes", "read_lyrics", "listen_back", "check_transition", "find_instruments", "find_songs", "manage_saved", "manage_forks", "manage_projects",
          "read_guide", "run_code", "wait_for_job"}
TOOLS = {
    "listen": LISTEN,
    "tools": {"read_project", "read_notes", "read_lyrics", "listen_back", "read_guide", "run_code", "custom_tools", "wait_for_job"},
    "make": LISTEN | {"custom_tools", "edit_project", "mix_tracks", "set_effect", "edit_clips", "undo_changes", "write_part", "write_drums", "add_accompaniment",
                      "convert_track", "set_tempo_and_key", "dissolve_beats", "join_phrases"},
}
NEVER = {"generate.neural", "export"}       # heavy, or it leaves files around
_born: set[str] = set()
_SONG = re.compile(r"/api/projects/([^/]+)/(\w+)")


def has(tool: str) -> bool:
    return not MODE or tool in TOOLS.get(MODE, ())


def check(method: str, path: str, body: Any) -> None:
    if not MODE or method == "GET":
        return
    body = body if isinstance(body, dict) else {}
    kind, song = str(body.get("type")), body.get("projectId")
    params = body.get("params") if isinstance(body.get("params"), dict) else {}
    if method == "POST":
        if (found := _SONG.fullmatch(path)) and (found[2] in ("listen", "timeline") or found[1] in _born or (MODE == "make" and found[2] == "fork" and not body.get("move"))):
            return
        if path == "/api/jobs" and (kind in ("words", "seam", "songs.find") or (kind == "attrezzo.codice" and not params.get("applica")) or (kind == "attrezzo" and params.get("copy") is True) or (song in _born and kind not in NEVER)):
            return
        if path == "/api/saved/use" and song in _born:
            return
        if MODE == "tools" and (path == "/api/attrezzi" or (path == "/api/jobs" and kind == "attrezzo.prova")):
            return
    if MODE == "make":
        raise ToolError("A helper changes only its own fork: make one with `manage_forks` “create”, then pass its id as `project` on every call.")
    raise ToolError("A helper of this kind changes nothing: say in the report what should be done.")


def done(path: str, answer: Any) -> None:
    """A fork just made is this helper's own."""
    if MODE == "make" and (found := _SONG.fullmatch(path)) and found[2] == "fork" and isinstance(answer, dict) and answer.get("id"):
        _born.add(answer["id"])
