"""Ciò che l'ascolto ha bisogno di sapere del progetto, oltre al mix: tracce, note, griglia, sezioni, accordi.

Chi chiama `listen.report` dopo il mixdown aggiunge `**context(project, start, end, track_ids, render)`.
Tutti i tempi che ne escono partono dall'inizio della zona ascoltata.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

import numpy as np

from plak.core import paths
from plak.core.models import SAMPLE_RATE, Clip, Master, Project, Track

from .listen_tracks import DRUMS


def _is_percussion(track: Track) -> bool:
    if track.role in DRUMS:
        return True
    if not track.instrument:
        return False
    try:
        from plak.instruments import catalog

        return catalog.get(track.instrument).family in ("Batterie", "Percussioni")  # it
    except Exception:     # strumento sconosciuto: lo si tratta come intonato
        return False


def _notes(track: Track, start: float, end: float) -> list[dict[str, Any]] | None:
    if track.kind != "midi" or track.role == "fx" or _is_percussion(track):
        return None
    out = []
    clip: Clip
    for clip in track.clips:
        if clip.muted:
            continue
        for n in clip.notes or []:
            a = clip.start + n.start - clip.offset
            b = min(a + n.duration, clip.start + clip.duration)
            a = max(a, clip.start)
            pitch = n.pitch + int(clip.transpose)
            if b > start and a < end and b > a:
                out.append({"pitch": pitch, "start": a - start, "end": b - start, "id": n.id, "clipId": clip.id,
                            "shift": int(clip.transpose)})
    return sorted(out, key=lambda n: n["start"])


def _genre(project: Project) -> str | None:
    """Il genere, se il brano nasce da `create_beat` («beat Trap, seme 7», "beat Trap, seed 7")."""
    names = [m[1] for t in project.tracks if (m := re.match(r"beat (.+), (?:seme|seed) \d+", t.origin or ""))]  # it
    return max(set(names), key=names.count) if names and len(names) * 2 > len(project.tracks) else None


STEMS = ("separazione", "remix")     # it  (what `origin` says of a piece of a recording)
KEPT_VERSION = 1                     # to raise when the measures of a track change (`listen_tracks.analyse`)
RING = 8.0                           # seconds an instrument or an effect may go on after its clip


def _family(track: Track) -> str | None:
    """Which recording a stem comes from: in a remix the name says it, "Bass · Song"."""
    return None if track.kind != "audio" or track.origin not in STEMS else track.name.partition(" · ")[2]


def _place(track: Track, others: list[Track]) -> float | None:
    """Milliseconds this stem sits away from the others of its recording, from the clips alone: a slow attack fools the ear, not this."""
    found = []
    for c in (c for c in track.clips if not c.muted):
        near = [(o, d) for o in others for d in o.clips if not d.muted and d.stretch == c.stretch and
                min(c.start + c.duration, d.start + d.duration) - max(c.start, d.start) > 0.5 * min(c.duration, d.duration)]
        if near and not (len({o.id for o, _ in near}) == 1 and track.role in DRUMS):     # of two that disagree, the drums are right
            found.append((c.start - c.offset - float(np.median([d.start - d.offset for _, d in near])), c.duration))
        elif near:
            found.append((0.0, c.duration))
    return 1000 * max(found, key=lambda x: (x[1], -abs(x[0])))[0] if found else None


def _around(project: Project, track: Track, start: float, end: float, render: Callable[..., Any]) -> Any:
    """The track alone, rendered only where its clips are: an effect that plays three times costs three moments, not the whole song."""
    after = RING if track.kind == "midi" or track.effects else 0.5
    spans: list[list[float]] = []
    for c in sorted((c for c in track.clips if not c.muted), key=lambda c: c.start):
        a, b = max(start, c.start - 0.05), min(end, c.start + c.duration + after)
        if b <= a:
            continue
        if spans and a - spans[-1][1] < 3:
            spans[-1][1] = max(b, spans[-1][1])
        else:
            spans.append([a, b])
    if spans and sum(b - a for a, b in spans) > 0.8 * (end - start):
        return render(project, start, end, track_ids=[track.id], apply_master=False)
    out = np.zeros((round(end * SAMPLE_RATE) - round(start * SAMPLE_RATE), 2), np.float32)
    for a, b in spans:
        at = round(a * SAMPLE_RATE) - round(start * SAMPLE_RATE)
        piece = render(project, a, b, track_ids=[track.id], apply_master=False)[:len(out) - at]
        out[at:at + len(piece)] = piece
    return out


def _file(*what: Any) -> Path:
    from plak.core import engine_native

    with suppress(OSError):
        what = (*what, engine_native.DYLIB.stat().st_mtime_ns)
    return paths.cache_dir() / "listen" / f"{hashlib.sha256(repr((KEPT_VERSION, *what)).encode()).hexdigest()[:32]}.npz"


def _kept(project: Project, track: Track, start: float, end: float) -> Path | None:
    """The file of what was measured on this track the last time, named after everything its sound depends on. On a whole song most tracks are the same as before."""
    if end - start < 30 or any(c.render_status != "ready" for c in track.clips):
        return None
    from plak.core import engine_native

    wanted = {v for e in track.effects for v in e.params.values() if isinstance(v, str)}     # a duck listens to another track
    tracks = [t.model_copy(update={"name": "", "color": "", "origin": "", "mute": False, "solo": False}) for t in project.tracks if t is track or t.id in wanted]
    alone = project.model_copy(update={"id": "", "name": "", "parent": None, "created": 0, "updated": 0, "revision": 0, "key": "", "master": Master(), "tracks": tracks})
    return _file(engine_native.project_json(alone, [track.id], False), track.role, start, end)


def _original(project: Project, start: float, end: float, render: Callable[..., Any]) -> dict[str, Any] | None:
    """The recording the song was imported from, over the same stretch, and its vocals alone (None if they are gone): they set what is normal here.
    `hear` answers None for a song as it was imported."""
    mix = next((t for t in project.tracks if t.role == "mix" and t.clips and t.kind == "audio"), None)
    if mix is None:
        return None
    plain = {"gain_db": 0.0, "pan": 0.0, "effects": [], "automation": {}, "mute": False, "solo": False}
    clips = [c.model_copy(update={"gain_db": 0.0, "muted": False}) for c in mix.clips]
    same = {(round(c.start - c.offset, 2), c.stretch, c.transpose) for c in clips} if len({c.render_asset_id for c in clips}) == 1 else set()
    voice = next((c for t in project.tracks if t.role == "vocals" and t.origin == STEMS[0] for c in t.clips
                  if c.asset_id and (round(c.start - c.offset, 2), c.stretch, c.transpose) in same), None)
    stems = [t for t in project.tracks if t.origin == STEMS[0]]
    if (voice and all(t.origin in (STEMS[0], "importazione") for t in project.tracks) and not project.master.effects and  # it
            all(not (t.mute or t.solo or t.effects or t.automation or t.pan or abs(t.gain_db) > 0.5) and len(t.clips) == len(clips) and
                all(c.start == d.start and c.offset == d.offset and not (c.muted or c.gain_db or c.transpose) for c, d in zip(t.clips, clips)) for t in stems)):
        return {"hear": lambda: None}        # nobody has touched it: the song is its own original
    tracks = [mix.model_copy(update={**plain, "clips": clips})]
    if voice:
        sound = {"asset_id": voice.asset_id, "render_asset_id": voice.render_asset_id}
        tracks.append(mix.model_copy(update={**plain, "id": "original-vocals", "clips": [c.model_copy(update=sound) for c in clips]}))
    song = project.model_copy(update={"tracks": tracks})

    def hear() -> tuple[Any, Any]:
        out = [render(song, start, end, track_ids=[t.id], apply_master=False) for t in tracks]
        return out[0], out[1] if len(out) > 1 else None
    layout = [(c.start, c.offset, c.duration, c.fade_in, c.fade_out, c.render_asset_id or c.asset_id) for t in tracks for c in t.clips]
    return {"hear": hear, "kept": _file("original", layout, start, end) if end - start >= 30 else None}


def context(
    project: Project, start: float, end: float, track_ids: list[str] | None,
    render: Callable[..., Any], genre: str | None = None,
) -> dict[str, Any]:
    """Argomenti in più per `listen.report`. `render` è `core.mixdown.render`; le tracce si rendono solo quando servono."""
    soloed = any(t.solo for t in project.tracks)
    audible = [t for t in project.tracks if t.clips and (
        t.id in track_ids if track_ids is not None else not t.mute and (t.solo or not soloed))]
    if len(audible) > 1 and track_ids is None:
        audible = [t for t in audible if t.role != "mix"]     # l'originale coprirebbe tutto
    stems = {t.id: [o for o in audible if o is not t and _family(o) == _family(t)] for t in audible if _family(t) is not None}
    tone = {t.id: float(np.median([c.transpose for c in t.clips])) for t in audible}
    tracks = [{
        "id": t.id, "name": t.name, "role": "drums" if _is_percussion(t) and t.role not in DRUMS else t.role,
        "notes": _notes(t, start, end), "gainDb": t.gain_db,
        "clips": [{"id": c.id, "start": c.start - start, "end": c.start + c.duration - start, "offset": c.offset,
                   "transpose": c.transpose} for c in t.clips if not c.muted],
        "audio": lambda x=t: _around(project, x, start, end, render),
        "kept": _kept(project, t, start, end),
        "place": _place(t, stems[t.id]) if stems.get(t.id) else None,
        "settled": bool(stems.get(t.id)) and t.origin == STEMS[0] and tone[t.id] == float(np.median([tone[o.id] for o in stems[t.id]])),
    } for t in audible]
    downbeats = list(project.downbeats)
    if not downbeats and not project.beats:
        bar = 60.0 / project.bpm * project.time_signature[0]
        downbeats = [i * bar for i in range(int(project.duration / bar) + 2)]
    return {
        "tracks": tracks,
        "start": start,
        "downbeats": [d - start for d in downbeats],
        "sections": [{"label": s.label, "start": s.start - start, "end": s.end - start}
                     for s in project.sections if s.end > start and s.start < end],
        "chords": [{"name": c.name, "start": c.start - start, "end": c.end - start}
                   for c in project.chords if c.end > start and c.start < end],
        "partial": track_ids is not None,
        "section": start > 0.5 or end < project.duration - 0.5,
        "master": {"gainDb": project.master.gain_db, "ceilingDb": project.master.ceiling_db, "limiter": project.master.limiter},
        "genre": genre or _genre(project),
        "original": None if track_ids is not None else _original(project, start, end, render),
        "loose": None if project.master.effects or not project.master.limiter else project.master.gain_db,
        "dry": None if track_ids is not None or not project.master.limiter else
               lambda: render(project.model_copy(update={"master": project.master.model_copy(update={"limiter": False})}), start, end),
        "released": any(_family(t) is not None for t in audible),
    }
