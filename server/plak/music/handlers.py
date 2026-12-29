"""Lavori musicali: transcribe, convert, accompany. Qui solo coda, tracce e testi: il calcolo sta in work.py."""
from __future__ import annotations

from typing import Any

from plak.core import paths, ram
from plak.core.jobs import JobCancelled, JobContext, JobError, job
from plak.core.lang import t
from plak.core.models import Clip, Note, Track
from plak.core.workers import WorkerCancelled, workers

# con che strumento si riascoltano le note trascritte
LISTEN_WITH = {
    "bass": "bass.electric.finger", "guitar": "guitar.acoustic", "keys": "keys.rhodes", "strings": "strings.ensemble",
    "brass": "brass.ensemble", "winds": "winds.clarinet", "synth": "synth.poly", "pad": "pad.warm", "lead": "lead.sine", "vocals": "keys.rhodes",
    **{r: "drums.standard" for r in ("drums", "kick", "snare", "toms", "hihat", "cymbals")},
}
ROLES = {"organ": "keys", "accordion": "keys", "harpsichord": "keys", "keys": "keys", "piano": "piano", "strings": "strings", "winds": "winds",
         "brass": "brass", "guitar": "guitar", "bass": "bass", "drums": "drums", "choir": "pad", "synth": "synth", "pluck": "synth",
         "bell": "synth", "lead": "lead", "pad": "pad"}


def _role(instrument: str) -> str:
    return ROLES.get(instrument.split(".")[0], "other")


def _listen(ctx: JobContext, source: Track) -> float:
    """Annuncia l'ascolto e, la prima volta, prepara i trascrittori dicendolo. Restituisce da dove riparte la barra."""
    from . import transcribe_env

    begin = 0.01
    if source.kind == "audio" and not transcribe_env.ready():
        begin = 0.5
        transcribe_env.prepare(lambda value, message=None: ctx.progress(0.01 + 0.49 * value, message), ctx.cancelled)
    ctx.progress(begin, t("Analyzing “{name}”", name=source.name))
    return begin


def _compute(ctx: JobContext, target: str, begin: float = 0.01, **arguments: Any) -> dict[str, Any]:
    """Esegue `work.<target>` nel processo di lavoro sul progetto com'è adesso. La barra va da `begin` a 0,97."""
    from plak.core.handlers import settle

    if not ctx.project_id:
        raise JobError(t("Missing project"))
    settle(ctx.store, ctx.project_id, ctx.cancelled)
    project = ctx.store.get(ctx.project_id).json_dict()
    ram.only("trascrizione")  # i trascrittori nascono e muoiono col lavoro, ma sono grandi anche loro
    try:
        return workers.call(f"plak.music.work:{target}", {"project": project, "threads": paths.threads(), **arguments},
                            progress=lambda value, message=None: ctx.progress(begin + (0.97 - begin) * value, message), cancelled=ctx.cancelled)
    except WorkerCancelled:
        raise JobCancelled from None


def _source(ctx: JobContext, track_id: str) -> tuple[Track, int]:
    if not ctx.project_id:
        raise JobError(t("Missing project"))
    for i, track in enumerate(ctx.store.get(ctx.project_id).tracks):
        if track.id == track_id:
            return track, i
    raise JobError(t("Track “{id}” does not exist", id=track_id))


def _instrument(instrument_id: str):
    from plak.instruments import catalog

    try:
        return catalog.get(instrument_id)
    except (KeyError, ValueError) as exc:
        raise JobError(str(exc.args[0]) if exc.args else t("Instrument “{id}” does not exist", id=instrument_id)) from None


def _midi_track(name: str, role: str, instrument: str, made: dict[str, Any], origin: str, **more: Any) -> Track:
    clip = Clip(name=name, start=made["start"], duration=made["end"] - made["start"], notes=[Note.model_validate(n) for n in made["notes"]])
    return Track(name=name, kind="midi", role=role, instrument=instrument, origin=origin, clips=[clip], **more)


def _between(name: str, value: float, low: float, high: float) -> float:
    if not low <= value <= high:
        raise JobError(t("“{name}” must be between {low:g} and {high:g}, not {value:g}", name=name, low=low, high=high, value=value))
    return value


@job("transcribe", heavy=True)
def transcribe_job(ctx: JobContext, track_id: str, start: float | None = None, end: float | None = None, snap: float = 0.0) -> dict[str, Any]:
    source, index = _source(ctx, track_id)
    _between("snap", snap, 0, 1)
    made = _compute(ctx, "transcribe_track", _listen(ctx, source), track_id=track_id, start=start, end=end, snap=snap)
    # arriva muta: serve a leggere e modificare, e suonata insieme all'originale raddoppierebbe tutto
    track = _midi_track(t("{name} (notes)", name=source.name), source.role if source.role != "mix" else "other", LISTEN_WITH.get(source.role, "piano.grand"),
                        made, t("transcription of {name}", name=source.name), mute=True, gain_db=source.gain_db, pan=source.pan)
    ctx.store.apply(ctx.project_id, [{"op": "track.add", "track": track.json_dict(), "index": index + 1}],
                    label=t("Notes from “{name}”", name=source.name), author="sistema")
    return {"trackId": track.id, "notes": len(made["notes"])}


@job("convert", heavy=True)
def convert_job(ctx: JobContext, track_id: str, instrument: str, mute_original: bool = True, octave: int = 0, simplify: float = 0.0) -> dict[str, Any]:
    source, index = _source(ctx, track_id)
    info = _instrument(instrument)
    _between("octave", octave, -4, 4)
    _between("simplify", simplify, 0, 1)
    from . import convert

    if reason := convert.refusal(source.name, source.role, info):
        raise JobError(reason)
    made = _compute(ctx, "convert_track", _listen(ctx, source), track_id=track_id, instrument=info.id, octave=int(octave), simplify=float(simplify))
    ctx.progress(0.98, t("Notes handed to {instrument}", instrument=info.name))
    track = _midi_track(f"{source.name} → {info.name}", _role(info.id), info.id, made, t("conversion from {name}", name=source.name), gain_db=made["gainDb"], pan=source.pan)
    ops: list[dict[str, Any]] = [{"op": "track.add", "track": track.json_dict(), "index": index + 1}]
    if mute_original and not source.mute:
        ops.append({"op": "track.update", "trackId": source.id, "patch": {"mute": True}})
    ctx.store.apply(ctx.project_id, ops, label=t("“{track}” played by {instrument}", track=source.name, instrument=info.name), author="sistema")
    return {"trackId": track.id, "notes": len(made["notes"])}


@job("accompany", heavy=True)
def accompany_job(ctx: JobContext, instrument: str, style: str = "", start: float | None = None, end: float | None = None,
                  density: float = 0.5, octave: int = 0, seed: int | None = None) -> dict[str, Any]:
    info = _instrument(instrument)
    _between("density", density, 0, 1)
    _between("octave", octave, -4, 4)
    from . import accompany

    accompany.pick_style(style, info)  # uno stile sbagliato si dice subito
    ctx.progress(0.01, t("Reading the chords"))
    made = _compute(ctx, "accompany_project", instrument=info.id, style=style, start=start, end=end, density=float(density),
                    octave=int(octave), seed=seed)
    origin = t("accompaniment, {style}", style=t(accompany.STYLES[made["style"]].label))
    track = _midi_track(info.name, _role(info.id), info.id, made, origin, gain_db=made["gainDb"])
    ctx.store.apply(ctx.project_id, [{"op": "track.add", "track": track.json_dict()}], label=t("Accompaniment: {instrument}", instrument=info.name),
                    author="sistema")
    return {"trackId": track.id, "style": made["style"], "notes": len(made["notes"])}


@job("words", heavy=True)
def words_job(ctx: JobContext, track_id: str | None = None, language: str = "", again: bool = False) -> dict[str, Any]:
    """Le parole cantate, con l'istante di ognuna. Si ricordano per audio: la seconda volta è immediata."""
    from . import lyrics

    if not ctx.project_id:
        raise JobError(t("Missing project"))
    project = ctx.store.get(ctx.project_id)
    found = lyrics.singers(project, track_id)
    if not found:
        raise JobError(t("There is no recorded voice: separate the song into tracks first"))
    wanted = list(dict.fromkeys(c.asset_id for track in found for c in track.clips if c.asset_id))
    todo = [a for a in wanted if again or (lyrics.known(a) or {}).get("version") != lyrics.VERSION]
    for i, asset in enumerate(todo):
        begin, size = i / len(todo), 1 / len(todo)
        if not lyrics.ready():
            lyrics.prepare(lambda value, message=None: ctx.progress(0.5 * value, message), ctx.cancelled)
        ctx.progress(begin + 0.02 * size, t("Listening to the words"))
        data = lyrics.recognise(ctx.store.read_asset(project.id, asset), language, progress=lambda v: ctx.progress(begin + size * (0.05 + 0.93 * v), t("Listening to the words")),
                                cancelled=ctx.cancelled)
        lyrics.remember(asset, data)
    verses = lyrics.sheet(project, track_id)
    return {"lines": len(verses), "words": sum(len(v["words"]) for v in verses), "language": (lyrics.known(wanted[0]) or {}).get("language", "")}


@job("seam", heavy=True)
def seam_job(ctx: JobContext, at: float | None = None, around: float = 8.0, read: bool = True, cursor: float | None = None,
             points: list[float] | None = None, every: bool = False) -> dict[str, Any]:
    """Verifica di un passaggio (`remix.seam`). Senza `at` si guarda dove si incontrano i due brani del remix, se no `cursor`.
    `points`, or `every` joint of the song: {joints: [the same for each], left: [joints there was no time for]}."""
    from types import SimpleNamespace

    from plak.core import mixdown
    from plak.core.handlers import settle
    from plak.remix import joints, seam

    from . import lyrics

    if not ctx.project_id:
        raise JobError(t("Missing project"))
    _between("around", around, 1, 30)
    settle(ctx.store, ctx.project_id, ctx.cancelled)
    project = ctx.store.get(ctx.project_id)
    left: list[float] = []
    if every:
        found = joints.find(project, around)
        points, left = found[:joints.MOST], found[joints.MOST:]
        if not points:
            return {"joints": [], "left": []}
    several = bool(points)
    if not several:
        at = next((float(x) for x in (at, seam.meeting(project), cursor) if x is not None), None)
        if at is None:
            raise JobError(t("Which point? This project doesn’t show where two songs meet"))
        points = [at]
    if not all(0 <= x <= project.duration for x in points):
        raise JobError(t("The point is outside the song, which lasts {duration:.1f} s", duration=project.duration))
    begin = 0.02
    if any(lyrics.known(a) is None for x in points for a in seam.assets(project, x, around)):
        begin = 0.6
        words_job(SimpleNamespace(project_id=project.id, store=ctx.store, cancelled=ctx.cancelled, check=ctx.check,
                                  progress=lambda value, message=None: ctx.progress(begin * value, message)))
    ctx.progress(begin, t("Checking vocals, pauses and hits"))
    done = 0

    def render(*args: Any, **more: Any) -> Any:
        nonlocal done
        done += 1
        ctx.progress(begin + (0.95 - begin) * (1 - 0.92 ** (done / len(points))))
        return mixdown.render(*args, **more)

    def recognise(audio: Any, language: str) -> dict[str, Any]:
        ctx.progress(begin + (0.95 - begin) * 0.6, t("Reading the words again"))
        return lyrics.recognise(audio, language, cancelled=ctx.cancelled)

    made = joints.check(project, points, around, render, recognise if read else None)
    return {"joints": made, "left": left} if several else made[0]
