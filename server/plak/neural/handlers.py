"""Il lavoro `generate.neural`: musica nuova, varianti, strati, rifacimenti e continuazioni."""
from __future__ import annotations

import random
import re
from typing import Any

from plak.core.jobs import JobCancelled, JobContext, JobError, job
from plak.core.models import Clip, Project, Track, new_id

DEFAULT_BPM = 100.0  # senza un tempo il modello suona fuori griglia: meglio sceglierne uno
NAMES = {
    "similar": ("Simile", "generazione neurale, simile a {}"),
    "layer": ("Strato", "generazione neurale, aggiunto a {}"),
    "repaint": ("Rifatto", "generazione neurale, tratto rifatto di {}"),
    "extend": ("Continuazione", "generazione neurale, continuazione di {}"),
    "restyle": ("Nuovo stile", "generazione neurale, nuovo stile di {}"),
}
LABELS = {
    "text": "Generata musica nuova", "similar": "Generata una versione simile", "layer": "Aggiunto uno strato",
    "repaint": "Rifatto un tratto", "extend": "Continuato il brano", "restyle": "Cambiato lo stile",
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
        raise JobError("Manca il progetto: solo la modalità «text» può partire da zero")
    if what := missing():
        raise JobError(f"Manca {what}: si installa con server/plak/neural/setup.sh (circa 8 GB)")

    ctx.progress(0.0, "Preparazione della musica")
    created = None
    if ctx.project_id:
        settle(ctx.store, ctx.project_id, ctx.cancelled)
        project = ctx.store.get(ctx.project_id)
    else:
        project = Project(name=_short(prompt), bpm=bpm or DEFAULT_BPM, key=key or "")
        created = project
    if mode == "text" and bpm and abs(bpm - project.bpm) > 0.01 and project.tracks:
        raise JobError(f"Il progetto è a {project.bpm:g} bpm: la musica nuova deve avere lo stesso tempo, "
                       "oppure si parte da un progetto nuovo")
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
            ctx.progress(a, "Messa a tempo")
            piece, info = modes.finish(audio, plan, grid, lambda v, _=None: ctx.progress(a + (b - a) * v, "Isolamento dello strumento"), ctx.cancelled)
            clips.append(piece)
            reports.append(info)
    except NeuralCancelled:
        raise JobCancelled from None
    except (NeuralError, modes.ModeError) as error:
        raise JobError(str(error)) from None
    ctx.progress(0.98, "Aggiunta delle tracce")
    if created:  # il progetto nasce solo quando c'è qualcosa da metterci
        project = ctx.store.create(created.name, bpm=created.bpm, key=created.key)
        ctx.project_id = project.id
    return _write(ctx, project, setup, mode, prompt, plan, sources, clips, seeds, reports, mute_original)


def _check(mode, prompt, strength, variations, bpm, start, end, duration, lyrics, instrumental) -> None:
    from .modes import LONGEST, MODES

    if mode not in MODES:
        raise JobError(f"Modalità «{mode}» sconosciuta: {', '.join(MODES)}")
    if not prompt and mode != "similar":
        raise JobError("Manca «prompt»: la descrizione della musica, meglio in inglese (genere, strumenti, atmosfera)")
    if not 0 <= strength <= 1:
        raise JobError("«strength» va da 0 (quasi uguale) a 1 (molto diverso)")
    if not 1 <= variations <= 4:
        raise JobError("«variations» va da 1 a 4")
    if bpm is not None and not 40 <= bpm <= 240:
        raise JobError("«bpm» deve stare tra 40 e 240")
    if start is not None and start < 0:
        raise JobError("«start» non può essere negativo")
    if end is not None and end <= (start or 0):
        raise JobError("«end» deve venire dopo «start»")
    if duration is not None and not 1 <= duration <= LONGEST:
        raise JobError(f"«duration» va da 1 a {LONGEST:g} secondi")
    if not instrumental and not lyrics:
        raise JobError("Per una parte cantata servono le parole in «lyrics»")


def _sources(project: Project, mode: str, prompt: str, track_id, track_ids, modes) -> list[Track]:
    """Le tracce che il modello ascolta."""
    if mode == "text":
        return []
    by_id = {t.id: t for t in project.tracks}
    chosen = [*([track_id] if track_id else []), *(i for i in track_ids or [] if i != track_id)]
    if unknown := [i for i in chosen if i not in by_id]:
        raise JobError(f"La traccia «{unknown[0]}» non esiste. Ci sono: " + ", ".join(f"{t.name} ({t.id})" for t in project.tracks))
    if chosen:
        return [by_id[i] for i in chosen]
    soloed = [t for t in project.tracks if t.solo and t.clips]
    heard = soloed or [t for t in project.tracks if t.clips and not t.mute]
    if not heard:
        raise JobError("Nel progetto non suona niente: serve almeno una traccia attiva o «trackIds»")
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
            raise JobError(f"Al massimo {modes.LONGEST:g} secondi per volta")
        at = start or 0.0
        return modes.plan_text(prompt, grid, at + grid.beat_after(at), length)

    ids = [t.id for t in sources]
    last = max(c.start + c.duration for t in sources for c in t.clips) if any(t.clips for t in sources) else 0.0
    if last <= 0:
        raise JobError("Le tracce scelte sono vuote")

    def render(a: float, b: float):
        return mixdown.render(project, a, b, track_ids=ids, apply_master=False)

    if mode == "extend":
        at = min(start, last) if start is not None else last
        return modes.plan_extend(prompt, render, grid, at, duration or ((end - at) if end and end > at else 8 * grid.bar))
    first = start if start is not None else min(c.start for t in sources for c in t.clips)
    stop = min(end if end is not None else first + duration if duration else last, last)
    if stop - first < 1:
        raise JobError(f"Il tratto è vuoto o troppo corto: le tracce scelte finiscono a {last:.1f} s")
    if stop - first > modes.LONGEST:
        raise JobError(f"Al massimo {modes.LONGEST:g} secondi per volta: si sceglie un tratto con «start» e «end»")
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
    names = f"«{sources[0].name}»" if len(sources) == 1 else "il brano"
    title, origin = NAMES.get(mode, ("", "generazione neurale"))
    title = _short(prompt) if mode == "text" or not title else f"{title}: {_short(prompt)}" if prompt else f"{title} a {names.strip('«»')}"
    role = ROLES.get(plan.keep) or (sources[0].role if len(sources) == 1 and sources[0].role != "mix" else "other")
    ops, tracks = list(setup), []
    if mode in ("repaint", "extend") or (mute_original and mode in ("similar", "restyle")):
        ops += _silence(sources, plan.start, plan.end, plan.margin)
    for i, audio in enumerate(clips):
        begin = max(0.0, plan.start - plan.margin)
        audio = audio[round((begin - (plan.start - plan.margin)) * 48_000):]
        asset = ctx.store.add_asset(project.id, audio)
        name = title if len(clips) == 1 else f"{title}, versione {i + 1}"
        fade = plan.margin or 0.005
        clip = Clip(name=name, start=begin, duration=asset.duration, asset_id=asset.id, fade_in=fade, fade_out=fade)
        track = Track(name=name, kind="audio", role=role, mute=i > 0, origin=origin.format(names), clips=[clip])
        ops.append({"op": "track.add", "track": track.json_dict()})
        tracks.append(track.id)
    ctx.store.apply(project.id, ops, label=LABELS[mode], author="sistema")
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
