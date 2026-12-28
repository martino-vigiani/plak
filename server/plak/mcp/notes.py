"""Note di una traccia → testo compatto di `plak.music.notation`."""
from __future__ import annotations

from typing import Any

from . import fmt
from .timeline import Grid
from .tracks import is_drums

MOST = 800
_NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")


_FLATS = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")
_SHARPS = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def pitch_name(pitch: int, names: tuple[str, ...] = _NAMES) -> str:
    return f"{names[pitch % 12]}{pitch // 12 - 1}"


def _spelling(key: str) -> tuple[str, ...]:
    """In Fa minore si legge Reb, non Do#."""     # it
    from plak.music.theory import parse_key, uses_flats

    if not parse_key(key or ""):
        return _NAMES
    tonic, mode = parse_key(key)
    natural = tonic == (9 if mode == "minor" else 0)   # La minore e Do maggiore: niente alterazioni in chiave
    return _NAMES if natural else _FLATS if uses_flats(key) else _SHARPS


def timeline_notes(track: dict[str, Any], start: float, end: float | None) -> list[dict[str, Any]]:
    """Le note della traccia in tempi della timeline, solo quelle che si sentono nelle clip."""
    out = []
    for clip in track.get("clips") or []:
        offset = clip.get("offset") or 0
        for note in clip.get("notes") or []:
            local = note["start"] - offset
            if local < -1e-6 or local >= clip["duration"] - 1e-6:
                continue
            at = clip["start"] + local
            if at < start - 0.01 or (end is not None and at >= end - 0.01):
                continue
            out.append({**note, "start": at, "pitch": note["pitch"] + int(clip.get("transpose") or 0)})
    return sorted(out, key=lambda n: (n["start"], n["pitch"]))


def _short(value: float) -> str:
    """«.4» per 0,396: il centesimo di movimento non si sente, e in una parte fitta ogni cifra si paga centinaia di volte."""     # it
    return fmt.num(value, 2).removeprefix("0") or "0"


def describe_notes(project: dict[str, Any], track: dict[str, Any], start: float, end: float | None) -> str:
    """Testo che `write_part` e `write_drums` rileggono: «bN beat:note/duration», o griglia per la batteria."""
    from plak.core.models import Note
    from plak.music.notation import Clock, format_notes  # numpy solo quando serve

    notes = timeline_notes(track, start, end)
    if not notes:
        return f"No notes in that part of {fmt.quote(track['name'], 40)}."
    grid = Grid(project)
    beats, downbeats = project.get("beats") or None, project.get("downbeats") or None
    signature = tuple(project.get("timeSignature") or (4, 4))
    bpm = float(project.get("bpm") or 120)
    total, notes = len(notes), notes[:MOST]
    more = f"\n// … {total - MOST} more notes: narrow with start/end." if total > MOST else ""
    head = f"// {fmt.quote(track['name'], 40)} · {track.get('instrument')}"

    if is_drums(track):
        first = grid.position(notes[0]["start"])[0]
        at = grid.bar_start(first)
        local = [Note(pitch=n["pitch"], start=max(0.0, n["start"] - at), duration=n["duration"],
                      velocity=n["velocity"]) for n in notes]
        text = format_notes(local, bpm, beats=beats, downbeats=downbeats, time_signature=signature, at=at, drums=True)
        return f"{head} · grid from bar {first}\n{text}{more}"

    clock, names = Clock(bpm, beats, downbeats, signature), _spelling(project.get("key") or "")
    bars: dict[int, list[str]] = {}
    for note in notes:
        bar = grid.position(note["start"])[0]
        origin = clock.beat(grid.bar_start(bar))
        beat = 1 + max(0.0, round((clock.beat(note["start"]) - origin) * 48) / 48)
        length = max(1, round((clock.beat(note["start"] + note["duration"]) - clock.beat(note["start"])) * 48)) / 48
        force = "" if abs(note["velocity"] - 0.8) < 0.05 else "@" + _short(note["velocity"])
        bars.setdefault(bar, []).append(f"{_short(beat)}:{pitch_name(note['pitch'], names)}/{_short(length)}{force}")
    lines = [f"{head} · beat:note/duration in beats[@velocity]"]
    lines += [f"b{bar}  " + " ".join(items) for bar, items in bars.items()]
    return "\n".join(lines) + more
