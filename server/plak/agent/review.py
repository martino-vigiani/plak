"""Before an answer is final: is it true for the song as it is now? And is it there? At most one note of each kind for each request."""
from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any

from plak.core.errors import PlakError
from plak.core.models import Project
from plak.core.store import store
from plak.mcp.studio import matching

log = logging.getLogger("plak.agent")

SILENT = {"id", "name", "color", "origin", "role", "revision", "updated", "render_asset_id", "render_status"}      # they change nothing that is heard
FADER = {"gain_db", "pan", "mute", "solo"}      # of a track or the master: does what it says, no need to hear it
PLAYS = {"generate_audio", "add_accompaniment", "convert_track"}      # their jobs write in the history as Plak, not as Claude
_MEASURES = re.compile(r"\bo\.(?:level|audio|timeline|levels|words)\b")
_LEFT = re.compile(r"^- \[(severe|medium)\] (.+)$", re.M)
WOVEN = re.compile(r"Job finished \(remix\)")      # `wait_for_job`
# “Checks done, now I'll write the summary.” and nothing after it: in the languages people write to it most
_PROMISE = re.compile(r"\b(?:riepilog|riassum|summar|resum|résum|zusammenfass)|\b(?:ora|adesso) ti (?:scrivo|dico|racconto)|\bsum (?:it )?up\b|\bnow (?:i'll|i will|let me) (?:write|tell)", re.I)  # it
_JOB = re.compile(r'`wait_for_job` with job="(\w+)"')


def _bare(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _bare(v) for k, v in value.items() if k not in SILENT}
    return [_bare(v) for v in value] if isinstance(value, list) else value


def _sound(project: Project) -> str:
    p = project.model_dump(mode="json", include={"tracks", "master", "bpm"})
    for part in (*p["tracks"], p["master"]):
        for key in FADER:
            part.pop(key, None)
    return hashlib.sha1(json.dumps(_bare(p), sort_keys=True).encode()).hexdigest()


def sound(project_id: str | None) -> tuple[int, str]:
    """The revision, and a mark that stays the same as long as the song sounds the same, faders aside."""
    try:
        project = store.get(project_id) if project_id else None
    except (PlakError, ValueError):
        project = None
    return (project.revision, _sound(project)) if project else (0, "")


def promised(answer: str) -> bool:
    """It says the answer is coming, and it is not there."""
    text = answer.strip()
    return len(text) < 260 and "](" not in text and "\n\n" not in text and "?" not in text and bool(_PROMISE.search(text.replace("’", "'")))


NEVER = (-1, "")      # nobody has heard it, and all of it is Claude's


class Review:
    def __init__(self, project_id: str | None) -> None:
        self.project_id = project_id
        self.start = self.heard = sound(project_id)
        self.faults: list[tuple[str, str]] = []     # with how the song sounded then: one that has changed since is another matter
        self.checks: dict[str, str] = {}        # checks of this song still running, with how it sounded when they started
        self.authors = {"claude"}
        self.sent = self.asked = False

    def _here(self, ref: str) -> bool:
        """Whether the `project` of a tool is this one."""
        return not ref or [p["id"] for p in matching(store.list_projects(), ref)] == [self.project_id]

    def result(self, tool: dict[str, Any], text: str) -> None:
        """A tool has answered: what was listened to, and what it found."""
        name, args = tool["name"], tool.get("args") or {}
        if name == "wait_for_job" and WOVEN.match(text):
            name, args = "remix_songs", {}      # it took longer than the tool waits: the same answer, from here
        if name == "wait_for_job":
            job = args.get("job") or next(iter(self.checks), "")
            if (then := self.checks.get(job)) is not None and not _JOB.search(text):
                self._found(self.checks.pop(job), text, ("severe", "medium"))
            return
        if not self._here(str(args.get("project") or "")):
            return
        if name in PLAYS:
            self.authors.add("sistema")
        woven = name == "remix_songs" and "Joints listened to" in text       # it listens to what it makes
        listened = woven or name in ("listen_back", "check_transition") or name == "check_request" and args.get("action", "check") == "check"
        if listened or name == "run_code" and not args.get("apply") and _MEASURES.search(str(args.get("code"))):
            self.heard = sound(self.project_id)
        if name == "check_transition" and (job := _JOB.search(text)):
            self.checks[job[1]] = self.heard[1]
        elif woven or name in ("listen_back", "check_transition"):
            # The medium ones of a listen are mostly matters of taste (“a bit dark”): a note for each would never end.
            self._found(self.heard[1], text, ("severe",) if name == "listen_back" else ("severe", "medium"))

    def _found(self, then: str, text: str, grave: tuple[str, ...]) -> None:
        self.faults += [(then, x[:300]) for how, x in _LEFT.findall(text) if how in grave]

    def move(self, project_id: str, new: bool) -> None:
        """Claude works on another project now; `new`: it has just written it, and nobody has heard it."""
        if project_id != self.project_id:
            self.project_id, self.faults, self.checks, self.authors = project_id, [], {}, {"claude"}
            self.start = self.heard = NEVER if new else sound(project_id)

    def _changed(self, since: tuple[int, str], now: str) -> bool:
        """Whether Claude changed what is heard: the user edits too while it works, and an import brings its tracks one by one."""
        if since == NEVER or now == since[1]:
            return since == NEVER
        return any(author in self.authors and _sound(before) != _sound(after) for author, before, after in store.steps(self.project_id, since[0]))

    def note(self, answer: str) -> str:
        """What to send back, or nothing."""
        try:
            out = "" if self.sent or not answer.strip() else self._note()
        except Exception:       # the answer is there: a doubt about it must not lose it
            log.exception("chat: the answer could not be reviewed")
            out = ""
        self.sent = self.sent or bool(out)
        if not self.asked and promised(answer):
            self.asked = True
            out = "\n".join(x for x in (out, "Your last message only announces the answer: the user reads nothing else.") if x)
        return out and f"<plak_check>Automatic note from Plak, not a message from the user.\n{out}\nThen write the whole final answer again, short, without mentioning this note: only that one is read.</plak_check>"

    def _note(self) -> str:
        now = sound(self.project_id)[1]
        if not now or not self._changed(self.start, now):
            return ""
        if self._changed(self.heard, now):
            return "You changed the song after you last listened. Listen to the part you changed; if something is wrong, fix it."
        left = [x for then, x in dict.fromkeys(self.faults) if then == now][:4]
        # Whether the answer says it is for Claude to judge: a word in common proves nothing, and the languages may differ.
        return left and "Your last check still found:\n" + "\n".join(f"- {x}" for x in left) + "\nWhat they asked for, or what your answer already says: leave as it is. The rest: fix it, or say it in the answer in plain words." or ""
