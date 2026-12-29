"""Scrivere musica: parti in notazione compatta, batteria a griglia, beat completi."""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace
from typing import Any, Literal

from plak.core.lang import t

from . import balance, fmt, labels, levels, slicing, tracks
from . import instruments as library
from .app import tool
from .stdio import ToolError
from .studio import studio
from .timeline import Grid, fold

DEFAULT_KIT = "drums.standard"
ELEMENTS = "drums, kick, percussion, bass, chords, pad, arp, melody, noise"
PARTS = {"drums": ("kick", "drums", "perc"), "kick": ("kick",), "percussion": ("perc",), "perc": ("perc",), "bass": ("bass",),
         "chords": ("chords",), "pad": ("pad",), "arp": ("arp",), "arpeggio": ("arp",), "melody": ("melody",),
         "noise": ("texture",), "vinyl": ("texture",), "rain": ("texture",),
         "batteria": ("kick", "drums", "perc"), "cassa": ("kick",), "percussioni": ("perc",), "basso": ("bass",),  # it
         "accordi": ("chords",), "tappeto": ("pad",), "melodia": ("melody",), "rumore": ("texture",),  # it
         "vinile": ("texture",), "pioggia": ("texture",)}  # it
# Gli stili di un giro di accordi: quelli che la notazione conosce con un altro nome.
CHORD_STYLES = {"sustained": "tenute", "quarters": "quarti", "eighths": "ottavi", "offbeat": "levare", "bass": "basso"}  # it


def _parse(project: dict[str, Any], text: str, at: float, **options: Any):
    from plak.music.notation import parse_part  # numpy solo quando serve

    try:
        return parse_part(text, float(project.get("bpm") or 120), beats=project.get("beats") or None,
                          downbeats=project.get("downbeats") or None,
                          time_signature=tuple(project.get("timeSignature") or (4, 4)), at=at, **options)
    except ValueError as error:
        raise ToolError(str(error)) from None


def _unique(project: dict[str, Any], name: str) -> str:
    taken = {fold(t["name"]) for t in project["tracks"]}
    candidate, number = name, 2
    while fold(candidate) in taken:
        candidate, number = f"{name} {number}", number + 1
    return candidate


def _drum_track(project: dict[str, Any]) -> dict[str, Any] | None:
    """La batteria suonata a note in cui riscrivere, se ce n'è una sola ovvia."""
    found = [t for t in project["tracks"] if t["kind"] == "midi" and t.get("role") == "drums"]
    named = [t for t in found if fold(t["name"]) in ("drums", "batteria")]  # it
    return (named or (found if len(found) == 1 else []) or [None])[0]


def _write(text: str, *, project: dict[str, Any], instrument: str, at: str, track: str, bars: int,
           mode: str, label: str, drums_only: bool, below: float | None, **options: Any) -> str:
    grid = Grid(project)
    target = tracks.find(project, track, studio.selected()) if track else None
    start, end = grid.span(at, "", studio.ui().get("playhead"))
    start = start or 0.0
    if end is not None and not bars:  # una sezione, «bars 9-16»: si ripete fino a riempirli
        bars = max(1, round((end - start) / grid.bar_length))
    part = _parse(project, text, start, bars=bars or None, **options)
    if part.first_bar and not at:  # testo di `read_notes`: torna alle sue battute
        start = grid.bar_start(part.first_bar)
        part = _parse(project, text, start, bars=bars or None, **options)
    if drums_only and part.kind != "batteria":  # it
        raise ToolError("This does not look like a drum grid. Example: “kick: x...x...x...x...” on one line and "
                        "“snare: ....x.......x...” on the next. For notes and chords use `write_part`.")
    if not part.notes:
        raise ToolError("The text has no notes (only rests).")

    drums = part.kind == "batteria"  # it
    if target is None and drums and not label:
        target = _drum_track(project)
    if target is not None and target["kind"] != "midi":
        raise ToolError(f"{fmt.quote(target['name'], 40)} is audio: notes cannot be written there. Drop `track` to "
                        "create a new one.")
    item = library.resolve(instrument) if instrument else None
    if target is None and item is None:
        if not drums:
            raise ToolError("For a new track give `instrument` (search it with `find_instruments`).")
        item = library.resolve(DEFAULT_KIT)

    if "@" not in text:     # a force written by hand is a choice, all at the default one is not
        from plak.music import accents
        from plak.music.notation import Clock

        clock = Clock(float(project.get("bpm") or 120), project.get("beats") or None, project.get("downbeats") or None, tuple(project.get("timeSignature") or (4, 4)), at=start)
        played = item["id"] if item else target.get("instrument") or ""
        beat = lambda seconds: clock.grid.beat(start + seconds)
        part.notes = accents.drums(part.notes, beat, played) if drums else accents.pitched(part.notes, lambda s: clock.grid.in_bar(beat(s)), grid.beats_per_bar, played)
    end = start + part.duration
    label_name = fmt.clean(label, 40, quotes=True)
    clip = {"name": label_name, "start": round(start, 6), "duration": part.duration,
            "notes": [n.json_dict() for n in part.notes]}
    ops: list[dict[str, Any]] = []
    if target is None:
        name = _unique(project, label_name or (t("Drums") if drums else item["name"]))
        ops.append({"op": "track.add", "track": {
            "name": name, "kind": "midi", "role": "drums" if drums else library.role(item),
            "instrument": item["id"], "clips": [clip]}})
    else:
        name = target["name"]
        if item and item["id"] != target.get("instrument"):
            ops.append({"op": "track.update", "trackId": target["id"], "patch": {"instrument": item["id"]}})
        before = target.get("clips") or []
        kept = before if mode == "overlay" else slicing.erase(before, start, end)
        ops += slicing.ops(target["id"], before, [*kept, clip])
    if part.chords and not project.get("chords"):
        ops.append({"op": "project.update", "patch": {"chords": [
            {**c.json_dict(), "start": round(c.start + start, 6), "end": round(c.end + start, 6)}
            for c in part.chords]}})
    history = (t("Added track {name}", name=name) if target is None else
               t("Added notes to {name}", name=name) if mode == "overlay" else t("Rewrote notes in {name}", name=name))
    move = target is None or below is not None     # an existing track keeps the volume someone chose
    with levels.turn if move else nullcontext():
        after = studio.apply(project["id"], ops, history)
        written = next((x for x in after["tracks"] if target and x["id"] == target["id"]), None) or next(
            x for x in after["tracks"] if x["name"] == name)
        level = levels.place(project["id"], written["id"], start, end, below, move)
    span = f"{grid.label(start)}→{grid.label(end)}"
    lines = [f"Written to {fmt.quote(written['name'], 40)} {written['id']} ({written.get('instrument')}): "
             f"{len(part.notes)} {'hits' if drums else 'notes'}, bars {span}."]
    if part.chords:
        names = [c.name for c in part.chords]
        lines.append("Chords: " + " ".join(n for i, n in enumerate(names) if i == 0 or n != names[i - 1])[:120])
    if str(written.get("instrument")) == "organ.church.pedal":
        manuals = [x for x in after["tracks"] if str(x.get("instrument")).startswith("organ.church.") and x["id"] != written["id"]
                   and (x.get("instrumentParams") or {}).get("pedale") != 0]
        if manuals:
            lines.append(f"The manuals ({', '.join(fmt.quote(x['name'], 40) for x in manuals)}) already double the bass on the pedal: "
                         "with a real pedal track switch it off, `edit_project` track.update patch {instrumentParams:{pedale:0}}.")
    if drums:
        others = [x for x in after["tracks"] if x["id"] != written["id"] and x["kind"] == "midi"
                  and x.get("role") in ("kick", "drums") and not x.get("mute")
                  and any(not c.get("muted") and c["start"] < end - 0.01 and c["start"] + c["duration"] > start + 0.01 for c in x["clips"])]
        if others:
            lines.append("Also playing in the same stretch: "
                         + ", ".join(fmt.quote(x["name"], 40) for x in others) + " (check for doubles).")
    known = item or next((x for x in library.catalog() if x["id"] == written.get("instrument")), None)
    lines += [x for x in (level, levels.remarks(project["id"], written["id"], start, end, known)) if x]
    lines.append(f"Next: `listen_back` bars {span}, once the parts that go together are written.")
    return "\n".join(lines)


@tool("write_part")
def scrivi_parte(music: str, instrument: str = "", start: str = "", track: str = "", bars: int = 0,
                 style: str = "", octave: int = 0, swing: float = 50,
                 mode: Literal["replace", "overlay"] = "replace", name: str = "",
                 below: float | None = None, project: str = "") -> str:
    """Writes notes or a chord progression: a melody, a bass line, a piano. Syntax: read_guide("notation").

    music: “C4:1 E4:.5 G4 | …” (durations in quarter notes), “Am7 | F | C | G”, or the “b9 1:C4/1” lines from `read_notes`.
    instrument: id or description, for a new track. track: writes into an existing one; in that stretch “replace” removes what was there.
    start: where it begins; “bars 9-16” repeats until they are filled. bars: repeats or cuts to N.
    style (chords only): sustained, quarters, eighths, offbeat, stab, charleston, arpeggio, ballad, alberti, bass. octave -2..2. swing 50-75.
    below: how many LU under everything else there, measured: 4 up front, 8 accompaniment, 11 bed. Empty: the level of its kind; a track already there keeps its own."""
    return _write(music, project=studio.project(project), instrument=instrument, at=start, track=track, bars=bars,
                  mode=mode, label=name, drums_only=False, below=below, style=CHORD_STYLES.get(style.strip().lower(), style),
                  octave=octave, swing=swing)


@tool("write_drums")
def scrivi_batteria(grid: str, start: str = "", bars: int = 0, track: str = "", kit: str = "",
                    swing: float = 50, mode: Literal["replace", "overlay"] = "replace",
                    name: str = "", below: float | None = None, project: str = "") -> str:
    """Writes drums as a grid, one piece per line, 16 cells = 1 bar:
    kick: x.....x.x.......
    snare: ....x.......x...
    hat: x.x.x.x.x.x.x.x.
    x hit, X accent, g ghost, . rest, “|” separates bars.

    Rewrites the drum track or creates it (with `name`, another one). “replace” redoes the whole stretch; to add a piece use “overlay”. start/bars/below as in `write_part`. kit: e.g. “drums.lofi”. swing 50-75."""
    return _write(grid, project=studio.project(project), instrument=kit, at=start, track=track, bars=bars,
                  mode=mode, label=name, drums_only=True, below=below, swing=swing)


def _wanted(elements: list[str] | None) -> set[str] | None:
    if not elements:
        return None
    out: set[str] = set()
    for word in elements:
        if fold(word) not in PARTS:
            raise ToolError(f"Unknown element {fmt.quote(word, 30)}. Choose from: {ELEMENTS}.")
        out.update(PARTS[fold(word)])
    return out


@tool("create_beat")
def crea_beat(genre: str, bpm: float = 0, key: str = "", bars: int = 8,
              elements: list[str] | None = None, instruments: dict[str, str] | None = None,
              seed: int | None = None, variant: int = 0, name: str = "", project: str = "") -> str:
    """Composes a complete multitrack beat (drums, bass, chords, melody…) with effects, listens to it and sets the volumes (about -14 LUFS).

    genre: boombap, lofi, trap, drill, house, techno, dnb, reggaeton, afrobeat, pop, rock, jazz, bossanova, funk, disco, synthwave, ambient; also with a mood (“dark trap”). Empty bpm and key = typical of the genre. bars: above 8 adds intro, parts, break and ending (32 = a short song).
    instruments: part → instrument, e.g. {"melody": "tenor sax"}.
    elements: only some parts among drums, kick, percussion, bass, chords, pad, arp, melody, noise. seed: same seed, same beat; with variant=1, 2… same chords, instruments and form but new motif, bass and drums.
    project: empty = new project (with `name`); a name or id = adds the tracks to it, at its tempo."""
    from plak.music import patterns  # numpy solo quando serve

    wanted = _wanted(elements)
    studio.demone.ensure()
    chosen: dict[str, str] = {}
    for word, ref in (instruments or {}).items():
        parts = _wanted([word]) or set()
        part = "drums" if "drums" in parts else min(parts)
        chosen[part] = library.resolve(ref)["id"]
        if wanted is not None:
            wanted |= parts
    target = studio.project(project) if project else None
    if target and target["tracks"]:
        bpm, key = bpm or float(target.get("bpm") or 0), key or target.get("key") or ""
    try:
        beat = patterns.make(genre, bpm=bpm or None, key=key, bars=bars, seed=seed, instruments=chosen, variant=variant)
    except ValueError as error:
        raise ToolError(str(error)) from None

    missing = ""
    if wanted is not None:
        kept = [x for x in beat.tracks if x.part in wanted]
        if not kept:
            raise ToolError("This genre has none of the requested elements. It has: "
                            + ", ".join(x.name for x in beat.tracks) + ".")
        ids = {x.id for x in kept}  # un duck che ascolta una traccia tolta non ha senso
        for track in kept:
            track.effects = [e for e in track.effects if e["type"] != "duck" or e["params"].get("source") in ids]
        absent = [w for w in elements or [] if not {x.part for x in kept} & set(PARTS[fold(w)])]
        missing = f"The genre has no: {', '.join(fmt.clean(w, 30) for w in absent)}." if absent else ""
        beat = replace(beat, tracks=kept)

    new = target is None
    if new:
        title = fmt.clean(name, 60, quotes=True) or f"{beat.name} {beat.bpm:g}"
        target = studio.demone.post("/api/projects", {"name": title, "bpm": beat.bpm, "key": beat.key})
    for track in beat.tracks:
        track.name = _unique(target, track.name)
    ops = beat.ops(include_bpm=new or not target["tracks"])
    for field, current in (("chords", target.get("chords")), ("sections", target.get("sections"))):
        if current:  # quelli del progetto comandano
            ops[0]["patch"].pop(field, None)
    if not new and target["tracks"]:
        ops[0]["patch"].pop("key", None)
    if not ops[0]["patch"]:
        ops = ops[1:]
    studio.apply(target["id"], ops, labels.beat(beat.name, beat.key, new))
    if new:
        studio.open(target["id"])

    lines = [f"{'Created the project' if new else 'Added to'} {fmt.quote(target['name'], 60)} ({target['id']}).",
             beat.summary()]
    if missing:
        lines.append(missing)
    if target.get("downbeats"):
        lines.append("Warning: the song has its own analyzed grid, while this beat starts at 0 at a constant "
                     "tempo. To follow the song better use `add_accompaniment`.")
    said, findings = balance.beat(target["id"], {x.name: x.part for x in beat.tracks}, beat.genre, new)
    if said:
        lines.append(said)
    lines += [f"- {f}" for f in findings[:4]]
    lines.append("Next: `listen_back` (images and measurements); to change a part use `write_part` or `write_drums`.")
    return "\n".join(lines)
