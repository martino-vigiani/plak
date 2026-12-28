"""Ciò che l'ascolto ha bisogno di sapere del progetto, oltre al mix: tracce, note, griglia, sezioni, accordi.

Chi chiama `listen.report` dopo il mixdown aggiunge `**context(project, start, end, track_ids, render)`.
Tutti i tempi che ne escono partono dall'inizio della zona ascoltata.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from plak.core.models import Clip, Project, Track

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
    tracks = [{
        "id": t.id, "name": t.name, "role": "drums" if _is_percussion(t) and t.role not in DRUMS else t.role,
        "notes": _notes(t, start, end), "gainDb": t.gain_db,
        "clips": [{"id": c.id, "start": c.start - start, "end": c.start + c.duration - start, "offset": c.offset,
                   "transpose": c.transpose} for c in t.clips if not c.muted],
        "audio": lambda i=t.id: render(project, start, end, track_ids=[i], apply_master=False),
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
    }
