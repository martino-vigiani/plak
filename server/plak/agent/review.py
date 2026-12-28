"""Before an answer is final: is it true for the song as it is now? At most one note for each request, and never on a question."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from plak.core.errors import PlakError
from plak.core.store import store

SILENT = {"id", "name", "color", "origin", "role", "revision", "updated", "render_asset_id", "render_status"}      # they change nothing that is heard
FADER = {"gain_db", "pan", "mute", "solo"}      # does what it says: no need to hear it
_MEASURES = re.compile(r"\bo\.(?:level|audio|timeline|levels|words)\b")
_LEFT = re.compile(r"^- \[(?:severe|medium)\] (.+)$", re.M)
_COMMON = {"manca", "missi", "perde", "loses", "secon", "bars", "battu"}      # said of any fault  # it


def _told(fault: str, answer: str) -> bool:
    """Whether the answer talks about it: one of the things it names is enough."""
    names = {w[:5] for w in re.findall(r"[^\W\d_]{4,}", re.sub(r"\(.*?\)", "", fault.split(" Fix:")[0]).lower())} - _COMMON
    return any(n in answer.lower() for n in names)


def _bare(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _bare(v) for k, v in value.items() if k not in SILENT and k not in FADER}
    return [_bare(v) for v in value] if isinstance(value, list) else value


def sound(project_id: str) -> str:
    """The same as long as the song sounds the same, faders aside."""
    try:
        p = store.get(project_id).model_dump(mode="json", include={"tracks", "master", "bpm"})
    except (PlakError, ValueError):
        return ""
    return hashlib.sha1(json.dumps(_bare(p), sort_keys=True).encode()).hexdigest()


class Review:
    def __init__(self, project_id: str | None) -> None:
        self.project_id = project_id
        self.start = self.heard = sound(project_id) if project_id else ""
        self.faults: list[tuple[str, str]] = []     # with how the song sounded then: one that has changed since is another matter
        self.sent = False

    def result(self, tool: dict[str, Any], text: str) -> None:
        """A tool has answered: what was listened to, and what it found."""
        name, args = tool["name"], tool.get("args") or {}
        listened = name in ("listen_back", "check_transition") or name == "check_request" and args.get("action", "check") == "check"
        if listened or name == "run_code" and not args.get("apply") and _MEASURES.search(str(args.get("code"))):
            self.heard = sound(self.project_id) if self.project_id else ""
        if name in ("listen_back", "check_transition") or name == "wait_for_job" and _LEFT.search(text):
            now = sound(self.project_id) if self.project_id else ""
            self.faults += [(now, x[:300]) for x in _LEFT.findall(text)]

    def move(self, project_id: str, new: bool) -> None:
        """Claude works on another project now; `new`: it has just written it, and nobody has heard it."""
        if project_id != self.project_id:
            self.project_id, self.faults = project_id, []
            self.start = self.heard = "" if new else sound(project_id)

    def note(self, answer: str) -> str:
        """What to send back, or nothing."""
        now = sound(self.project_id) if self.project_id else ""
        if self.sent or not now or now == self.start or not answer.strip():
            return ""
        out, left = [], [x for s, x in dict.fromkeys(self.faults) if s == now and not _told(x, answer)][:4]
        if now != self.heard:
            out.append("You changed the song after you last listened. Listen to the part you changed; if something is wrong, fix it.")
        elif left:
            out.append("Your last check still found:\n" + "\n".join(f"- {x}" for x in left) + "\nIf it is what they asked for, leave it and don't mention it. If not: fix it, or say it in the answer in plain words.")
        if not out:
            return ""
        self.sent = True
        return "<plak_check>Automatic note from Plak, not a message from the user.\n" + "\n".join(out) + "\nThen write the whole final answer again, short, without mentioning this note: only that one is read.</plak_check>"
