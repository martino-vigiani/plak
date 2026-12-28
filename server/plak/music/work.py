"""I calcoli dei lavori musicali. Girano nel processo di lavoro (core.workers), mai nel demone."""
from __future__ import annotations

import zlib
from typing import Any

import numpy as np

from plak.core.errors import PlakError
from plak.core.lang import t
from plak.core.models import SAMPLE_RATE, Note, Project, Track

EXCERPT = 20.0  # secondi su cui si confrontano i volumi


class WorkError(PlakError):
    pass


def _track(project: Project, track_id: str) -> Track:
    found = next((t for t in project.tracks if t.id == track_id), None)
    if found is None:
        raise WorkError(t("Track “{id}” does not exist", id=track_id))
    return found


def _extent(track: Track, start: float | None, end: float | None) -> tuple[float, float]:
    clips = [c for c in track.clips if not c.muted]
    if not clips:
        raise WorkError(t("“{name}” is empty##track", name=track.name))
    a = max(min(c.start for c in clips), start or 0.0)
    b = min(max(c.start + c.duration for c in clips), end if end is not None else float("inf"))
    if b - a < 0.2:
        raise WorkError(t("“{name}” doesn’t play in that stretch", name=track.name))
    return a, b


def dry(project: Project, track: Track, start: float, end: float) -> np.ndarray:
    """La traccia com'è registrata: senza effetti, volume, automazioni né muto."""
    from plak.core import mixdown

    bare = track.model_copy(update={"effects": [], "automation": {}, "gain_db": 0.0, "pan": 0.0, "mute": False, "solo": False})
    alone = project.model_copy(update={"tracks": [bare]})
    return mixdown.render(alone, start, end, track_ids=[track.id], apply_master=False)


def written_notes(track: Track, start: float, end: float) -> list[Note]:
    """Le note di una traccia midi, con i tempi della timeline."""
    out = []
    for c in track.clips:
        if c.muted:
            continue
        for n in c.notes or []:
            a = c.start + n.start - c.offset
            b = min(a + n.duration, c.start + c.duration)
            if a < c.start - 1e-6 or a >= min(end, c.start + c.duration) or a < start - 1e-6 or b - a < 0.01:
                continue
            pitch = min(127, max(0, n.pitch + round(c.transpose)))
            out.append(Note(pitch=pitch, start=a, duration=b - a, velocity=n.velocity))
    return sorted(out, key=lambda n: (n.start, n.pitch))


def _heard(project: Project, track: Track, start: float, end: float, snap: float, progress: Any, role: str | None = None,
           audio: np.ndarray | None = None, threads: int | None = None) -> list[Note]:
    """Note della traccia in tempi della timeline: scritte se è midi, trascritte se è audio."""
    if track.kind == "midi":
        return written_notes(track, start, end)
    from . import transcribe

    audio = dry(project, track, start, end) if audio is None else audio
    analysis = {"bpm": project.bpm, "key": project.key,
                "beats": [b - start for b in project.beats], "downbeats": [b - start for b in project.downbeats]}
    found = transcribe.transcribe(audio, role or track.role, analysis, snap=snap, progress=progress, threads=threads)
    return [n.model_copy(update={"start": n.start + start}) for n in found]


def _packed(notes: list[Note], start: float) -> list[dict[str, Any]]:
    return [n.model_copy(update={"start": round(max(0.0, n.start - start), 4)}).json_dict() for n in notes]


def transcribe_track(project: dict[str, Any], track_id: str, start: float | None = None, end: float | None = None,
                     snap: float = 0.0, threads: int | None = None, progress: Any = None) -> dict[str, Any]:
    p = Project.model_validate(project)
    track = _track(p, track_id)
    if track.kind == "midi":
        raise WorkError(t("“{name}” is already made of notes", name=track.name))
    a, b = _extent(track, start, end)
    notes = _heard(p, track, a, b, snap, progress, threads=threads)
    if not notes:
        raise WorkError(t("No notes recognized in “{name}”", name=track.name))
    return {"notes": _packed(notes, a), "start": a, "end": b}


def convert_track(project: dict[str, Any], track_id: str, instrument: str, octave: int = 0, simplify: float = 0.0,
                  threads: int | None = None, progress: Any = None) -> dict[str, Any]:
    from plak.instruments import catalog

    from . import convert
    from .timegrid import Grid

    p = Project.model_validate(project)
    track, info = _track(p, track_id), catalog.get(instrument)
    if reason := convert.refusal(track.name, track.role, info):
        raise WorkError(reason)
    a, b = _extent(track, None, None)
    say = (lambda v, text=None: progress(0.85 * v, text)) if progress else None
    source = dry(p, track, a, b) if track.kind == "audio" else None
    notes = _heard(p, track, a, b, 0.0, say, audio=source, threads=threads)
    if not notes:
        raise WorkError(t("No notes recognized in “{name}”", name=track.name))
    grid = Grid.of(p)
    played = convert.adapt(notes, info, source_role=track.role, octave=octave, simplify=simplify, grid=grid, seed=zlib.crc32(track_id.encode()))
    played = [n for n in played if n.start < b]
    if not played:
        raise WorkError(t("No note of “{name}” fits the range of {instrument}", name=track.name, instrument=info.name))
    if progress:
        progress(0.88, t("Balancing the volume"))
    if source is None:
        source = _instrument_excerpt(p, track, notes, a, b)
    gain = _balance(source, a, played, instrument, 0.0) if source is not None else 0.0
    return {"notes": _packed(played, a), "start": a, "end": b, "gainDb": round(float(np.clip(track.gain_db + gain, -40, 18)), 1)}


def _instrument_excerpt(p: Project, track: Track, notes: list[Note], a: float, b: float) -> np.ndarray | None:
    """Per una traccia midi il riferimento è come suona adesso, se la resa è pronta."""
    if any(c.render_asset_id for c in track.clips):
        return dry(p, track, a, b)
    return None


def _loudest(audio: np.ndarray, seconds: float = EXCERPT) -> tuple[int, int]:
    size = int(seconds * SAMPLE_RATE)
    if len(audio) <= size:
        return 0, len(audio)
    block = SAMPLE_RATE
    power = np.add.reduceat((audio.astype(np.float64) ** 2).sum(1), np.arange(0, len(audio), block))
    window = np.convolve(power, np.ones(int(seconds)), "valid")
    at = min(int(window.argmax()) * block, len(audio) - size)
    return at, at + size


def _balance(source: np.ndarray, offset: float, notes: list[Note], instrument: str, relative: float,
             params: dict[str, Any] | None = None) -> float:
    """dB da dare alla parte nuova perché stia `relative` LU rispetto a `source`, sullo stesso tratto."""
    from plak.core.assets import loudness
    from plak.instruments import render

    first, last = _loudest(source)
    t0, t1 = offset + first / SAMPLE_RATE, offset + last / SAMPLE_RATE
    piece = [n.model_copy(update={"start": max(0.0, n.start - t0), "duration": min(n.start + n.duration, t1) - max(n.start, t0)})
             for n in notes if n.start < t1 - 0.05 and n.start + n.duration > t0 + 0.05]
    if not piece:
        return 0.0
    made = render.render_notes(instrument, piece, t1 - t0, params)
    here, wanted = loudness(made), loudness(source[first:last])
    if here is None or wanted is None:
        return 0.0
    return wanted + relative - here


def accompany_project(project: dict[str, Any], instrument: str, style: str = "", start: float | None = None,
                      end: float | None = None, density: float = 0.5, octave: int = 0, seed: int | None = None,
                      threads: int | None = None, progress: Any = None) -> dict[str, Any]:
    from plak.core import mixdown
    from plak.instruments import catalog

    from . import accompany

    say = progress or (lambda *_: None)
    p, info = Project.model_validate(project), catalog.get(instrument)
    name, _ = accompany.pick_style(style, info)
    a = max(0.0, start or 0.0)
    b = min(end, p.duration) if end and p.duration else (end or p.duration or None)
    kicks = melody = None
    if b and name == "basso":  # it
        say(0.1, t("Analyzing the kick"))
        kicks = _kicks(p, a, b, threads)
    elif b and name != "batteria":  # it
        say(0.1, t("Analyzing the vocals"))
        melody = _tune(p, a, b, threads)
    say(0.5, t("Writing the part"))
    notes, chosen = accompany.write(p, info, style, a, b, density, octave, seed=seed, kicks=kicks, melody=melody)
    if not notes:
        raise WorkError(t("There is nothing to accompany in this stretch"))
    b = b or max(n.start + n.duration for n in notes)
    say(0.7, t("Balancing the volume"))
    gain = -6.0
    if any(not x.mute and x.clips for x in p.tracks) and p.duration:
        around = mixdown.render(p, a, min(b, p.duration), apply_master=False)
        if len(around) and float(np.abs(around).max()) > 1e-4:
            gain = _balance(around, a, notes, instrument, chosen.level)
    return {"notes": _packed(notes, a), "start": a, "end": b, "gainDb": round(float(np.clip(gain, -40, 12)), 1),
            "style": chosen.name}


def _audible(p: Project, roles: tuple[str, ...], a: float, b: float) -> Track | None:
    found = [t for r in roles for t in p.tracks if t.role == r and any(not c.muted and c.start < b and c.start + c.duration > a for c in t.clips)]
    return next((t for t in found if not t.mute), None)


def _kicks(p: Project, a: float, b: float, threads: int | None = None) -> list[float]:
    """Dove batte la cassa, dalle note o dall'audio della batteria."""
    from . import onsets, transcribe_env

    track = _audible(p, ("kick", "drums"), a, b)
    if track is None:
        return []
    if track.kind == "midi":
        return [n.start for n in written_notes(track, a, b) if n.pitch in (35, 36)]
    audio = dry(p, track, a, b)
    if transcribe_env.ready():
        return [n.start for n in _heard(p, track, a, b, 0.0, None, role="kick", audio=audio, threads=threads)]
    times, _ = onsets.detect(audio, 0.08, 30, 130)
    return [a + float(t) for t in times]


def _tune(p: Project, a: float, b: float, threads: int | None = None) -> list[Note]:
    """La melodia da non coprire. Non vale la pena scaricare i trascrittori solo per questo."""
    from . import transcribe_env

    track = _audible(p, ("vocals", "lead"), a, b)
    if track is None or (track.kind == "audio" and not transcribe_env.ready()):
        return []
    return _heard(p, track, a, b, 0.0, None, threads=threads)
