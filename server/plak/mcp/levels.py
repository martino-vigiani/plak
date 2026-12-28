"""A part just written, set where it belongs: how loud it comes out is measured in the song, on the stretch where it plays, not guessed on the fader.

A fader says little: the same -7 dB puts a piccolo in front and a cello nowhere. What is said to Claude is what the ear gets: LU under everything else, LU under the vocals."""
from __future__ import annotations

import threading
from typing import Any

from plak.core.lang import t
from plak.music import critic

from . import balance, fmt, notes as text
from .stdio import ToolError
from .studio import studio
from .timeline import Grid
from .tracks import is_drums

# Where each kind of part sits, in one scale: only the differences count. Vocals about level with the rest of the band and every other part 3-8 LU
# under them (Pestana and Reiss 2014, De Man 2014); piano, organ and layers were checked on songs their user had balanced by ear.
SEAT = {"front": -15.0, "drums": -20.0, "line": -20.0, "chords": -21.0, "bass": -21.8, "pad": -22.5, "small": -27.0}
WINDOW = 20.0       # seconds listened to, where the part is busiest
SMALL = ("perc.", "drums.percussion", "world.gong", "world.taiko")
STEMS = {"vocals": "front", "lead": "front", "mix": "mix", "bass": "bass", "pad": "pad", "fx": "small"}
turn = threading.Lock()     # several parts at once: each is measured against those already in place


def _seat(track: dict[str, Any], notes: list[dict[str, Any]]) -> str:
    ident = str(track.get("instrument") or "")
    if ident.startswith(SMALL) and not ident.startswith(critic.TUNED):
        return "small"
    if track["kind"] == "midi":
        kind = critic.kind(track, notes)
        return "small" if kind == "drums" and not any(n["pitch"] in (35, 36, 38, 40) for n in notes) else kind
    return STEMS.get(track.get("role") or "", "drums" if is_drums(track) else "chords")


def _window(notes: list[dict[str, Any]], start: float, end: float) -> tuple[float, float]:
    if end - start <= WINDOW:
        return start, end
    best = max((n["start"] for n in notes), key=lambda a: sum(a <= n["start"] < a + WINDOW for n in notes[::max(1, len(notes) // 200)]) if a + WINDOW <= end else -1, default=start)
    best = min(best, end - WINDOW)
    return best, best + WINDOW


def _measure(pid: str, project: dict[str, Any], start: float, end: float) -> dict[str, float]:
    """LUFS of every track that can be heard there, one by one."""
    ids = [x["id"] for x in project["tracks"] if x["clips"] and (not x.get("mute"))]
    report = studio.demone.post(f"/api/projects/{pid}/listen", {"start": round(start, 3), "end": round(end, 3), "trackIds": ids}, timeout=320.0)
    names: dict[str, int] = {}
    rows: dict[str, str] = {}
    for x in project["tracks"]:
        if x["id"] in ids:      # the report calls a second track with the same name “name 2”
            names[x["name"]] = names.get(x["name"], 0) + 1
            rows[x["name"] if names[x["name"]] == 1 else f"{x['name']} {names[x['name']]}"] = x["id"]
    return {rows[name]: value for name, value in balance._levels(report).items() if name in rows}


def _usual(project: dict[str, Any], track: dict[str, Any], notes: list[dict[str, Any]], heard: dict[str, float]) -> float:
    """How many LU under the rest this kind of part sits, given what else is playing: a bass under a lone voice is not the bass of a full band."""
    others = [(x, _seat(x, text.timeline_notes(x, 0, None))) for x in project["tracks"] if x["id"] in heard and x["id"] != track["id"]]
    seats = {seat for _, seat in others}
    if "front" not in seats and "mix" not in seats and "line" in seats:     # no vocals: the tune already there leads
        seats = seats - {"line"} | {"front"}
    if "mix" in seats:
        seats |= {"front", "drums", "bass", "chords"}
    return balance._sum([SEAT[s] for s in seats - {"mix"}]) - SEAT[_seat(track, notes)]


def place(pid: str, track_id: str, start: float, end: float, below: float | None, move: bool = True) -> str:
    """Measures the track against everything else in the stretch, moves its volume if asked (`below`, or the usual for its kind) and says where it is."""
    try:
        project = studio.project(pid)
        track = next(x for x in project["tracks"] if x["id"] == track_id)
        notes = text.timeline_notes(track, start, end)
        a, b = _window(notes, start, min(end, float(project.get("duration") or end)))
        if not notes or b - a < 1 or track.get("mute"):
            return ""
        heard = _measure(pid, project, a, b)
    except ToolError as error:      # the notes are written: a level that cannot be measured is no reason to say they are not
        return f"Level not measured ({fmt.clean(error, 120)})."
    mine, rest = heard.get(track_id), [v for k, v in heard.items() if k != track_id]
    if mine is None or not rest:
        return ""
    gain, done = float(track.get("gainDb") or 0), "volume untouched"
    if below is not None or move:
        want = _usual(project, track, notes, heard) if below is None else below
        change = round(2 * (balance._sum(rest) - want - mine)) / 2
        if (track.get("automation") or {}).get("gainDb"):
            done = "its volume moves along the song, so it was left as it is"
        elif abs(change) >= 1:
            new = round(max(-40.0, min(18.0, gain + change)), 1)
            studio.apply(pid, [{"op": "track.update", "trackId": track_id, "patch": {"gainDb": new}}], t(balance.EQUAL))
            mine, done = mine + new - gain, f"volume set to {fmt.db(new)}"
        else:
            done = f"volume {fmt.db(gain)}, already right"
    sung = [heard[x["id"]] for x in project["tracks"] if x["id"] in heard and x["id"] != track_id and x.get("role") == "vocals"]

    def against(other: float, name: str) -> str:
        return f"{fmt.num(abs(other - mine))} LU {'under' if other >= mine else 'ABOVE'} {name}"

    grid = Grid(project)
    return (f"Level, measured at bars {grid.label(a)}-{grid.label(b)}: " + against(balance._sum(rest), "everything else together")
            + (", " + against(balance._sum(sung), "the vocals") if sung else "") + f" ({done}).")


def remarks(pid: str, track_id: str, start: float, end: float, item: dict[str, Any] | None = None) -> str:
    """The weak spots of what was just written, if it has any."""
    project = studio.project(pid)
    track = next(x for x in project["tracks"] if x["id"] == track_id)
    others = [(x, found) for x in project["tracks"] if x["id"] != track_id and x["kind"] == "midi" and not x.get("mute") and not is_drums(x) and x.get("role") != "fx"
              and (found := text.timeline_notes(x, start, end))]
    found = critic.review(project, track, text.timeline_notes(track, start, end), others, *((item.get("low", 0), item.get("high", 127)) if item else (0, 127)))
    return "\n".join(["Weak spots in these notes (computed, so judge: a choice of style stays):", *(f"- {x}" for x in found)]) if found else ""
