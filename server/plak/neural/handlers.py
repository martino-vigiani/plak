"""Il lavoro `generate.neural`: musica nuova, varianti, strati, rifacimenti e continuazioni."""
from __future__ import annotations

import random
import re
from typing import Any

from plak.core.jobs import JobCancelled, JobContext, JobError, job
from plak.core.lang import mark, t
from plak.core.models import Clip, Project, Track, new_id

DEFAULT_BPM = 100.0  # senza un tempo il modello suona fuori griglia: meglio sceglierne uno
NAMES = {   # mode: (title of the new track, its origin)
    "similar": (mark("Similar"), mark("neural generation, similar to {name}")),
    "layer": (mark("Layer"), mark("neural generation, added to {name}")),
    "repaint": (mark("Redone"), mark("neural generation, redone stretch of {name}")),
    "extend": (mark("Continuation"), mark("neural generation, continuation of {name}")),
    "restyle": (mark("New style"), mark("neural generation, new style of {name}")),
}
LABELS = {
    "text": mark("Generated new music"), "similar": mark("Generated a similar version"), "layer": mark("Added a layer"),
    "repaint": mark("Redid a stretch"), "extend": mark("Extended the song"), "restyle": mark("Changed the style"),
}
ROLES = {"drums": "drums", "bass": "bass", "vocals": "vocals", "melodic": "other"}


@job("generate.neural", heavy=True)
def generate(
    ctx: JobContext, mode: str = "text", prompt: str = "", track_id: str | None = None,
    track_ids: list[str] | None = None, start: float | None = None, end: float | None = None,
    duration: float | None = None, bpm: float | None = None, key: str | None = None, strength: float = 0.5,
    lyrics: str = "", instrumental: bool = True, language: str = "unknown", seed: int | None = None,
    variations: int = 1, mute_original: bool = True,
) -> dict[str, Any]:
    from plak.core.handlers import settle

    from . import modes
    from .client import NeuralCancelled, NeuralError, client, missing

    prompt = " ".join((prompt or "").split())
    lyrics = (lyrics or "").strip()
    _check(mode, prompt, strength, variations, bpm, start, end, duration, lyrics, instrumental)
    if mode != "text" and not ctx.project_id:
        raise JobError(t("Missing project: only the “text” mode can start from nothing"))
    if what := missing():
        raise JobError(t("Missing {what}: install it with server/plak/neural/setup.sh (about 8 GB)", what=t(what)))

    ctx.progress(0.0, t("Preparing the music"))
    created = None
    if ctx.project_id:
        settle(ctx.store, ctx.project_id, ctx.cancelled)
        project = ctx.store.get(ctx.project_id)
    else:
        project = Project(name=_short(prompt), bpm=bpm or DEFAULT_BPM, key=key or "")
        created = project
    if mode == "text" and bpm and abs(bpm - project.bpm) > 0.01 and project.tracks:
        raise JobError(t("The project is at {bpm:g} bpm: new music must have the same tempo, or start from a new project", bpm=project.bpm))
    setup = []  # un progetto ancora vuoto prende tempo e tonalità dalla richiesta
    if mode == "text" and not project.tracks and not created:
        patch = {k: v for k, v in (("bpm", bpm), ("key", key)) if v}
        setup = [{"op": "project.update", "patch": patch}] if patch else []
        project = project.model_copy(update=patch)
    grid = modes.Grid(bpm if mode != "text" and bpm else project.bpm, project.time_signature[0], project.beats,
                      project.downbeats)

    try:
        sources = _sources(project, mode, prompt, track_id, track_ids, modes)
        plan = _plan(modes, project, sources, grid, mode, prompt, start, end, duration, strength)
        seeds = [(seed if seed is not None else random.randrange(2 ** 31)) + i for i in range(variations)]
        base = plan.run | {
            "bpm": grid.bpm, "key": key or project.key, "meter": str(grid.meter), "language": language,
            "lyrics": lyrics or "[Instrumental]",
        }
        made = client.generate([base | {"seeds": [s]} for s in seeds],
                               lambda v, m: ctx.progress(0.03 + 0.72 * v, m), ctx.cancelled)
        clips, reports = [], []
        for i, audio in enumerate(made):
            a, b = 0.75 + 0.22 * i / len(made), 0.75 + 0.22 * (i + 1) / len(made)
            ctx.progress(a, t("Matching the tempo"))
            piece, info = modes.finish(audio, plan, grid, lambda v, _=None: ctx.progress(a + (b - a) * v, t("Isolating the instrument")), ctx.cancelled)
            clips.append(piece)
            reports.append(info)
    except NeuralCancelled:
        raise JobCancelled from None
    except (NeuralError, modes.ModeError) as error:
        raise JobError(str(error)) from None
    ctx.progress(0.98, t("Adding the tracks"))
    if created:  # il progetto nasce solo quando c'è qualcosa da metterci
        project = ctx.store.create(created.name, bpm=created.bpm, key=created.key)
        ctx.project_id = project.id
    return _write(ctx, project, setup, mode, prompt, plan, sources, clips, seeds, reports, mute_original)


def _check(mode, prompt, strength, variations, bpm, start, end, duration, lyrics, instrumental) -> None:
    from .modes import LONGEST, MODES

    if mode not in MODES:
        raise JobError(t("Unknown mode “{mode}”: {modes}", mode=mode, modes=", ".join(MODES)))
    if not prompt and mode != "similar":
        raise JobError(t("“prompt” is missing: the description of the music, preferably in English (genre, instruments, mood)"))
    if not 0 <= strength <= 1:
        raise JobError(t("“strength” goes from 0 (almost the same) to 1 (very different)"))
    if not 1 <= variations <= 4:
        raise JobError(t("“variations” goes from 1 to 4"))
    if bpm is not None and not 40 <= bpm <= 240:
        raise JobError(t("“bpm” must be between 40 and 240"))
    if start is not None and start < 0:
        raise JobError(t("“start” cannot be negative"))
    if end is not None and end <= (start or 0):
        raise JobError(t("“end” must come after “start”"))
    if duration is not None and not 1 <= duration <= LONGEST:
        raise JobError(t("“duration” goes from 1 to {longest:g} seconds", longest=LONGEST))
    if not instrumental and not lyrics:
        raise JobError(t("A sung part needs the words in “lyrics”"))


def _sources(project: Project, mode: str, prompt: str, track_id, track_ids, modes) -> list[Track]:
    """Le tracce che il modello ascolta."""
    if mode == "text":
        return []
    by_id = {t.id: t for t in project.tracks}
    chosen = [*([track_id] if track_id else []), *(i for i in track_ids or [] if i != track_id)]
    if unknown := [i for i in chosen if i not in by_id]:
        there = ", ".join(f"{x.name} ({x.id})" for x in project.tracks)
        raise JobError(t("Track “{id}” does not exist. There are: {tracks}", id=unknown[0], tracks=there))
    if chosen:
        return [by_id[i] for i in chosen]
    soloed = [t for t in project.tracks if t.solo and t.clips]
    heard = soloed or [t for t in project.tracks if t.clips and not t.mute]
    if not heard:
        raise JobError(t("Nothing plays in the project: at least one active track or “trackIds” is needed"))
    if mode == "layer":
        # Uno strumento melodico si costruisce sugli accordi, una batteria su tutto il resto.
        wanted = modes.family(prompt) or "melodic"
        avoid = "bass" if wanted == "bass" else "vocals" if wanted == "vocals" else "drums"
        rest = [t for t in heard if modes.ROLE_FAMILY.get(t.role, "melodic") != avoid]
        return rest or heard
    return heard


def _plan(modes, project: Project, sources: list[Track], grid, mode: str, prompt: str,
          start: float | None, end: float | None, duration: float | None, strength: float):
    from plak.core import mixdown

    if mode == "text":
        length = duration or ((end - (start or 0.0)) if end else 30.0)
        if length > modes.LONGEST:
            raise JobError(t("At most {longest:g} seconds at a time", longest=modes.LONGEST))
        at = start or 0.0
        return modes.plan_text(prompt, grid, at + grid.beat_after(at), length)

    ids = [t.id for t in sources]
    last = max(c.start + c.duration for t in sources for c in t.clips) if any(t.clips for t in sources) else 0.0
    if last <= 0:
        raise JobError(t("The selected tracks are empty"))

    def render(a: float, b: float):
        return mixdown.render(project, a, b, track_ids=ids, apply_master=False)

    if mode == "extend":
        at = min(start, last) if start is not None else last
        return modes.plan_extend(prompt, render, grid, at, duration or ((end - at) if end and end > at else 8 * grid.bar))
    first = start if start is not None else min(c.start for t in sources for c in t.clips)
    stop = min(end if end is not None else first + duration if duration else last, last)
    if stop - first < 1:
        raise JobError(t("The stretch is empty or too short: the selected tracks end at {last:.1f} s", last=last))
    if stop - first > modes.LONGEST:
        raise JobError(t("At most {longest:g} seconds at a time: choose a stretch with “start” and “end”", longest=modes.LONGEST))
    if mode == "repaint":
        return modes.plan_repaint(prompt, render, last, first, stop, strength)
    if mode == "layer":
        keep = modes.family(prompt) or "melodic"
        plan = modes.plan_layer(prompt, render, last, grid, first, stop, strength, keep)
        plan.target = modes.BELOW[keep]
        return plan
    single = modes.ROLE_FAMILY.get(sources[0].role, "melodic") if len(sources) == 1 else None
    if mode == "similar":
        return modes.plan_similar(prompt, render, last, grid, first, stop, strength, single)
    # una traccia sola resta una traccia sola: si tiene lo strumento chiesto, non l'accompagnamento inventato
    keep = (modes.family(prompt) or single) if len(sources) == 1 and sources[0].role != "mix" else None
    return modes.plan_restyle(prompt, render, last, grid, first, stop, strength, keep)


# --- scrittura nel progetto ---------------------------------------------------------------------------

def _write(ctx, project, setup, mode, prompt, plan, sources, clips, seeds, reports, mute_original) -> dict[str, Any]:
    single = sources[0].name if len(sources) == 1 else None
    names = t("“{name}”", name=single) if single is not None else t("the song")
    title, origin = NAMES.get(mode, ("", mark("neural generation")))
    if mode == "text" or not title:
        title = _short(prompt)
    elif prompt:
        title = f"{t(title)}: {_short(prompt)}"
    else:       # only “similar” can come without a prompt
        title = t("Similar to {name}", name=single if single is not None else names)
    role = ROLES.get(plan.keep) or (sources[0].role if len(sources) == 1 and sources[0].role != "mix" else "other")
    ops, tracks = list(setup), []
    if mode in ("repaint", "extend") or (mute_original and mode in ("similar", "restyle")):
        ops += _silence(sources, plan.start, plan.end, plan.margin)
    for i, audio in enumerate(clips):
        begin = max(0.0, plan.start - plan.margin)
        audio = audio[round((begin - (plan.start - plan.margin)) * 48_000):]
        asset = ctx.store.add_asset(project.id, audio)
        name = title if len(clips) == 1 else t("{title}, version {n}", title=title, n=i + 1)
        fade = plan.margin or 0.005
        clip = Clip(name=name, start=begin, duration=asset.duration, asset_id=asset.id, fade_in=fade, fade_out=fade)
        track = Track(name=name, kind="audio", role=role, mute=i > 0, origin=t(origin, name=names), clips=[clip])
        ops.append({"op": "track.add", "track": track.json_dict()})
        tracks.append(track.id)
    ctx.store.apply(project.id, ops, label=t(LABELS[mode]), author="sistema")
    return {
        "projectId": project.id, "trackIds": tracks, "seeds": seeds, "start": round(plan.start, 3), "end": round(plan.end, 3),
        "checks": reports,
    }


def _silence(tracks: list[Track], start: float, end: float, fade: float) -> list[dict[str, Any]]:
    """Fa tacere le tracce tra `start` e `end`: la musica nuova prende il loro posto."""
    ops: list[dict[str, Any]] = []
    for track in tracks:
        if track.clips and all(start - 0.01 <= c.start and c.start + c.duration <= end + 0.01 for c in track.clips):
            ops.append({"op": "track.update", "trackId": track.id, "patch": {"mute": True}})
            continue
        for clip in track.clips:
            a, b = max(start, clip.start), min(end, clip.start + clip.duration)
            if b - a <= 0.01:
                continue
            for i, (x, y) in enumerate(((clip.start, a), (a, b), (b, clip.start + clip.duration))):
                if y - x <= 0.01:
                    continue
                piece = _part(clip, x, y)
                piece["muted"] = clip.muted or i == 1
                piece["fadeIn"] = clip.fade_in if x == clip.start else fade if i == 2 else 0.0
                piece["fadeOut"] = clip.fade_out if y == clip.start + clip.duration else fade if i == 0 else 0.0
                ops.append({"op": "clip.add", "trackId": track.id, "clip": piece})
            ops.append({"op": "clip.remove", "trackId": track.id, "clipId": clip.id})
    return ops


def _part(clip: Clip, start: float, end: float) -> dict[str, Any]:
    """La clip tra due punti della timeline."""
    cut = start - clip.start + clip.offset
    data = clip.json_dict() | {"id": new_id("clip"), "start": start, "duration": end - start, "offset": cut}
    if clip.notes is not None:
        stop = cut + end - start
        data["offset"] = 0.0
        data["notes"] = [
            n.json_dict() | {"start": max(0.0, n.start - cut), "duration": min(n.start + n.duration, stop) - n.start}
            for n in clip.notes if cut - 1e-6 <= n.start < stop - 1e-3
        ]
    return data


def _short(text: str, limit: int = 40) -> str:
    first = re.split(r"[,.;\n]", text.strip())[0].strip()
    return first if len(first) <= limit else first[:limit].rsplit(" ", 1)[0] + "…"
