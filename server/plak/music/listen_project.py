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
import soxr
from scipy.fft import irfft, next_fast_len, rfft

from plak.core import assets, mixdown, paths
from plak.core.errors import NotFound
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


def _played(track: Track, start: float, end: float) -> list[tuple[float, float]] | None:
    """(second, strength 0-1) of what is played from notes, drums too: a chord is one attack."""
    if track.kind != "midi":
        return None
    notes = sorted((at - start, n.velocity) for c in track.clips if not c.muted for n in c.notes or []
                   if n.start >= c.offset - 1e-6 and start <= (at := c.start + n.start - c.offset) < min(end, c.start + c.duration))
    out: list[tuple[float, float]] = []
    for at, force in notes:
        if out and at - out[-1][0] <= 0.03:
            out[-1] = out[-1][0], max(out[-1][1], min(1.0, force / 0.7))
        else:
            out.append((at, min(1.0, force / 0.7)))
    return out


def _genre(project: Project) -> str | None:
    """Il genere, se il brano nasce da `create_beat` («beat Trap, seme 7», "beat Trap, seed 7")."""
    names = [m[1] for t in project.tracks if (m := re.match(r"beat (.+), (?:seme|seed) \d+", t.origin or ""))]  # it
    return max(set(names), key=names.count) if names and len(names) * 2 > len(project.tracks) else None


STEMS = ("separazione", "remix")     # it  (what `origin` says of a piece of a recording)
KEPT_VERSION = 5                     # to raise when the measures of a track change (`listen_tracks.analyse`)
RING = 8.0                           # seconds an instrument or an effect may go on after its clip
LEAD = 8.0                           # seconds heard before the stretch, to know what stops where it begins
RATE, PIECE = 2000, 8                # to recognise a piece of the vocals: Hz, seconds at a time


def _family(track: Track) -> str | None:
    """Which recording a stem comes from: in a remix the name says it, "Bass · Song"."""
    return None if track.kind != "audio" or track.origin not in STEMS else track.name.partition(" · ")[2]


def _apart(track: Track, others: list[Track]) -> list[tuple[Clip, float]]:
    """Seconds each clip of a stem sits away from the others of its recording, from the clips alone: a slow attack fools the ear, not this."""
    found = []
    for c in (c for c in track.clips if not c.muted):
        near = [(o, d) for o in others for d in o.clips if not d.muted and d.stretch == c.stretch and
                min(c.start + c.duration, d.start + d.duration) - max(c.start, d.start) > 0.5 * min(c.duration, d.duration)]
        if near and not (len({o.id for o, _ in near}) == 1 and track.role in DRUMS):     # of two that disagree, the drums are right
            found.append((c, c.start - c.offset - float(np.median([d.start - d.offset for _, d in near]))))
        elif near:
            found.append((c, 0.0))
    return found


def _place(apart: list[tuple[Clip, float]]) -> float | None:
    """Milliseconds the stem sits away: those of its longest clip."""
    return 1000 * max(apart, key=lambda x: (x[0].duration, -abs(x[1])))[1] if apart else None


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


Line = list[tuple[float, float, float, str, "str | None"]]     # from, to, where that is in the recording, the sound of the recording, its vocals


def _small(project: Project, asset: str) -> np.ndarray:
    return soxr.resample(assets.read_pcm(mixdown._where(project.id, asset), asset).mean(axis=1), SAMPLE_RATE, RATE)


def _matches(project: Project, voice: str, asset: str) -> list[tuple[float, float, float]]:
    """(from, to, where it is in `voice`) of a piece of vocals that was saved as a sound of its own: only the waveform knows where it comes from.
    Cleaned or equalised it is less alike, but nowhere else comes close; another singer matches nothing."""
    from .listen_tracks import keep, recall

    if (known := recall(kept := _file("matches", voice, asset))) is not None:
        return [(a, b, at) for a, b, at in known["found"].reshape(-1, 3).tolist()]
    x, song = _small(project, asset), _small(project, voice)
    n = next_fast_len(len(song) + PIECE * RATE, real=True)
    spec, power = rfft(song, n), np.concatenate([[0.0], np.cumsum(np.square(song, dtype=np.float64))])
    out: list[tuple[float, float, float]] = []
    for a in range(0, len(x), PIECE * RATE):
        piece = x[a:a + PIECE * RATE]
        energy, last = float(np.square(piece, dtype=np.float64).sum()), len(song) - len(piece) + 1
        if len(piece) < RATE // 2 or energy < 1e-6 * len(piece) or last < 1:      # nobody sings there
            continue
        alike = irfft(spec * np.conj(rfft(piece, n)), n)[:last] / np.sqrt(energy * np.maximum(power[len(piece):len(piece) + last] - power[:last], 0.01 * energy))
        at, best = int(np.argmax(alike)), float(alike.max())
        after = round(out[-1][2] * RATE) + PIECE * RATE if out and out[-1][1] * RATE == a else -1      # the piece before goes on here
        if 0 <= after < last and (near := alike[max(0, after - 4):after + 5]).max() > max(0.2, 0.6 * best):
            at = max(0, after - 4) + int(np.argmax(near))
        else:
            elsewhere = np.abs(np.concatenate([alike[:max(0, at - RATE // 10)], alike[at + RATE // 10:]])).max(initial=0.0)
            if best < 0.7 and (best < 0.2 or best < 2 * elsewhere):      # 0.7: a chorus sung once and copied is alike in two places
                continue
        out.append((a / RATE, (a + len(piece)) / RATE, at / RATE))
    keep(kept, {"found": np.array(out, float)})
    return out


def _joined(spans: Line) -> Line:
    """In order, one at a time. A gap in a stretch that goes on where it had stopped belongs to it: something was cut out there."""
    out: Line = []
    for a, b, at, *sound in sorted(spans):
        if out and [*out[-1][3:]] == sound and abs((a - at) - (out[-1][0] - out[-1][2])) < 0.05:
            out[-1] = (*out[-1][:1], max(b, out[-1][1]), *out[-1][2:])
        elif b - (first := max(a, out[-1][1] if out else a)) > 0.05:
            out.append((first, b, at + first - a, *sound))
    return out


def _covers(line: Line, start: float, end: float) -> float:
    return sum(max(0.0, min(b, end) - max(a, start)) for a, b, *_ in line)


def _group(role: str) -> str:
    return "drums" if role in DRUMS else role if role in ("vocals", "bass") else "other"


def _original(project: Project, audible: list[Track], start: float, end: float, render: Callable[..., Any]) -> dict[str, Any] | None:
    """The recording the song was imported from, as it was where the pieces that play now come from, and its vocals alone: they set what is normal here.
    `hear` answers None for a song as it was imported."""
    mix = next((t for t in project.tracks if t.role == "mix" and t.clips and t.kind == "audio" and t.clips[0].asset_id), None)
    if mix is None:
        return None
    whole = mix.clips[0].asset_id

    def length(asset: str) -> float:
        with suppress(NotFound):      # a muted track may have lost its sound
            return a.duration if (a := assets.load_info(mixdown._where(project.id, asset), asset)) else 0.0
        return 0.0
    long = length(whole)
    entire = lambda c: bool(c.asset_id) and abs(length(c.asset_id) - long) < 0.1      # a stem as it was separated: its seconds are those of the recording
    stems = [t for t in project.tracks if t.origin == STEMS[0]]
    sung = [c for t in stems if t.role == "vocals" for c in t.clips if entire(c)]
    voice = sung[0].asset_id if sung else None
    if (voice and all(t.origin in (STEMS[0], "importazione") for t in project.tracks) and not project.master.effects and  # it
            all(not (t.mute or t.solo or t.effects or t.automation or t.pan or abs(t.gain_db) > 0.5) and len(t.clips) == len(mix.clips) and
                all(c.start == d.start and c.offset == d.offset and not (c.muted or c.gain_db or c.transpose) for c, d in zip(t.clips, mix.clips)) for t in stems)):
        return {"hear": lambda: None}        # nobody has touched it: the song is its own original
    # the recording at the speed and pitch each piece may be at now
    sounds = {(1.0, 0.0): (whole, voice)}
    for c in mix.clips:
        if c.asset_id == whole and c.render_asset_id:
            sounds[c.stretch, c.transpose] = c.render_asset_id, next((v.render_asset_id for v in sung if (v.stretch, v.transpose) == (c.stretch, c.transpose)), None)

    def placed(c: Clip) -> Line:
        for key in sorted((k for k in sounds if k[0] == c.stretch), key=lambda k: (voice is not None and not sounds[k][1], k[1] != c.transpose)):
            if entire(c):
                return [(c.start, c.start + c.duration, c.offset, *sounds[key])]
            if voice and c.asset_id and key == (c.stretch, c.transpose) == (1.0, 0.0):
                return [(max(c.start, c.start + a - c.offset), min(c.start + c.duration, c.start + b - c.offset), at + max(0.0, c.offset - a), *sounds[key])
                        for a, b, at in _matches(project, voice, c.asset_id) if b > c.offset and a < c.offset + c.duration]
        return []

    heard = lambda t: [c for c in t.clips if not c.muted and c.start < end and c.start + c.duration > start - LEAD]
    known = {t.id: _joined([s for c in heard(t) for s in placed(c)]) for t in audible if t.role == "vocals" and t.kind == "audio"}
    line = _joined([s for x in known.values() for s in x])
    bed = max((_joined([s for c in heard(t) if entire(c) for s in placed(c)]) for t in audible if (t.origin == STEMS[0] or t is mix) and t.role != "vocals"),
              key=lambda x: _covers(x, start, end), default=[]) or line
    if all(any(abs((a - at) - (c - on)) < 0.05 and a >= c - 0.05 and b <= d + 0.05 and s == [*r] for c, d, on, *r in bed) for a, b, at, *s in line):
        line = bed
    plain = mix.model_copy(update={"gain_db": 0.0, "pan": 0.0, "effects": [], "automation": {}, "mute": False, "solo": False})

    def play(where: Line, sound: int, a: float, b: float) -> Any:
        clips = [Clip(id=f"original-{i}", start=x[0], offset=x[2], duration=x[1] - x[0], asset_id=x[sound]) for i, x in enumerate(where) if x[sound]]
        song = project.model_copy(update={"tracks": [plain.model_copy(update={"id": "original-vocals" if sound == 4 else mix.id, "clips": clips})]})
        return render(song, a, b, track_ids=[song.tracks[0].id], apply_master=False)

    def pair(where: Line, a: float = start, b: float = end) -> tuple[Any, Any]:
        return play(where, 3, a, b), play(where, 4, a, b) if voice else None
    there = lambda where, a: [(x - a, y - a) for x, y, *_ in where]
    present = {_group(t.role) for t in audible if _covers([(c.start, c.start + c.duration) for c in heard(t)], start, end) > 0.5 * (end - start)}  # type: ignore[misc]
    new = {_group(t.role) for t in audible if t.origin != STEMS[0] and t.role not in ("mix", "fx")}
    lacking = mix not in audible and bool(({"vocals", "drums", "bass"} - present) | ({_group(t.role) for t in stems if t not in audible} - new))
    same = bed is line
    out: dict[str, Any] = {"hear": lambda: pair(line), "bed": None if same else lambda: pair(bed), "at": there(bed, start), "warped": any(x[3] != whole for x in [*line, *bed]), "lacking": lacking,
                           "before": lambda a: (*pair(bed, a, start), there(bed, a)), "known": {k: there(x, start) for k, x in known.items()}}
    if _covers(bed, start, end) < 0.5 * (end - start):       # nothing says what the recording was like here: its sound as a whole does
        out["tone"] = lambda: play([(0.0, long, 0.0, whole, None)], 3, 0.0, long)
    return {**out, "kept": _file("original", line, bed, "tone" in out, start, end) if end - start >= 30 else None}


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
    apart = {t.id: _apart(t, stems.get(t.id) or []) for t in audible}
    tracks = [{
        "id": t.id, "name": t.name, "role": "drums" if _is_percussion(t) and t.role not in DRUMS else t.role,
        "notes": _notes(t, start, end), "played": _played(t, start, end), "gainDb": t.gain_db, "struck": t.role not in DRUMS and _is_percussion(t),
        "clips": [{"id": c.id, "start": c.start - start, "end": c.start + c.duration - start, "offset": c.offset,
                   "transpose": c.transpose} for c in t.clips if not c.muted],
        "audio": lambda x=t: _around(project, x, start, end, render),
        "kept": _kept(project, t, start, end),
        "place": _place(apart[t.id]), "apart": [(c.start - start, c.start + c.duration - start, by) for c, by in apart[t.id]] or None,
        "settled": bool(stems.get(t.id)) and t.origin == STEMS[0] and tone[t.id] == float(np.median([tone[o.id] for o in stems[t.id]])),
    } for t in audible]
    early = max(0.0, start - LEAD)

    def lead() -> tuple[float, dict[str, Any]]:
        return start - early, {t.id: _around(project, t, early, start, render) for t in audible}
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
        "original": None if track_ids is not None else _original(project, audible, start, end, render),
        "lead": lead if track_ids is None and start - early >= 2 else None,
        "loose": None if project.master.effects or not project.master.limiter else project.master.gain_db,
        "dry": None if track_ids is not None or not project.master.limiter else
               lambda: render(project.model_copy(update={"master": project.master.model_copy(update={"limiter": False})}), start, end),
        "released": any(_family(t) is not None for t in audible),
    }
