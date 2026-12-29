"""Creare musica: strumenti, parti scritte, beat, accompagnamenti, conversioni, generazione neurale."""
from __future__ import annotations

import os
from typing import Any, Literal

import anyio.to_thread

from plak.core.lang import t

from . import balance, fmt, instruments, levels, tracks
from .timeline import fold
from .app import tool
from .stdio import Context, ToolError
from .studio import check, pending, studio

# Gli stili di `accompany` come li dice Claude (in inglese) e come li chiama il lavoro; quelli uguali passano così.
STYLES = {"sustained": "sostenuto", "chorale": "corale", "strings": "archi", "strum": "pennate", "bass": "basso",  # it
          "counterpoint": "contrappunto", "drums": "batteria"}  # it


@tool("find_instruments", read=True)
def strumenti(query: str = "", family: str = "") -> str:
    """Search the instrument catalog: “electric bass”, “808”. With no arguments it lists the families. The tools that write parts take the id, or a description."""
    items = instruments.catalog()
    if family:
        items = [i for i in items if instruments.in_family(i, family)]
    if not query and not family:
        counts: dict[str, int] = {}
        for item in items:
            name = instruments.family_name(item)
            counts[name] = counts.get(name, 0) + 1
        return ("Families: " + ", ".join(f"{fmt.clean(k, 30)} ({v})" for k, v in counts.items())
                + ". Search with `query` or `family`.")
    found = instruments.search(items, query) if query else items
    if not found:
        return f"Nothing for {fmt.quote(query or family)}. Try the family (no arguments lists them)."
    more = f"\n… and {len(found) - 24} more" if len(found) > 24 else ""
    return instruments.lines(found[:24]) + more


async def _job(ctx: Context, kind: str, params: dict[str, Any], pid: str, below: float | None = None) -> str:
    job = await anyio.to_thread.run_sync(studio.start_job, kind, params, pid)
    job = await studio.follow(ctx, job["id"])
    check(job)
    if job["status"] != "done":
        return pending(job)
    return await anyio.to_thread.run_sync(_new_track, pid, job.get("result") or {}, below, kind == "accompany")


def _new_track(pid: str, result: dict[str, Any], below: float | None, new: bool) -> str:
    tracks_ = studio.project(pid)["tracks"]
    made = next((t for t in tracks_ if t["id"] == result.get("trackId")), tracks_[-1] if tracks_ else None)
    if not made:
        return "Done."
    notes = sum(len(c.get("notes") or []) for c in made["clips"])
    what = f"{made.get('instrument')}, {notes} notes" if made["kind"] == "midi" else "audio"
    said = result.get("style")
    style = f", style {fmt.clean(next((k for k, v in STYLES.items() if v == said), said), 30)}" if said else ""
    return "\n".join([f"Done: {fmt.quote(made['name'], 40)} {made['id']} ({what}{style}).", *_heard(pid, made, below, new), "Next: `listen_back`."])


def _heard(pid: str, made: dict[str, Any], below: float | None, new: bool = False, matched: bool = True) -> list[str]:
    """Where a part that was not written by hand came out: its level against the rest, and what is weak in its notes. `new`: it goes where its kind belongs;
    one that takes the place of another stays as loud as that was (`matched`)."""
    if made["kind"] != "midi" or not made["clips"] or made.get("mute"):     # notes only taken down from a recording stay muted
        return []
    start, end = min(c["start"] for c in made["clips"]), max(c["start"] + c["duration"] for c in made["clips"])
    item = next((i for i in instruments.catalog() if i["id"] == made.get("instrument")), None)
    return [x for x in (levels.place(pid, made["id"], start, end, below, new, "as loud as the original" if matched else "volume untouched", behind=new), levels.remarks(pid, made["id"], start, end, item)) if x]


def _span(project: dict[str, Any], start: str, end: str) -> dict[str, float]:
    first, last = studio.grid(project).span(start, end, studio.ui().get("playhead"))
    return {k: v for k, v in (("start", first), ("end", last)) if v is not None}


@tool("add_accompaniment")
async def accompagna(ctx: Context, instrument: str, style: str = "", start: str = "", end: str = "",
                     density: float = 0.5, octave: int = 0, below: float | None = None, project: str = "") -> str:
    """Adds an instrument that accompanies the song on its own, following its chords, key and tempo: strings in the chorus, bass, arpeggios, drums. For notes you choose: `write_part`.

    style: “pad”, “arpeggio”, “ballad”, “strum”…; empty = what suits the instrument. start/end: only a stretch. density 0-1. octave, below: as in `write_part`."""
    def prepare() -> tuple[dict[str, Any], str]:
        found = studio.project(project)
        params: dict[str, Any] = {"instrument": instruments.resolve(instrument)["id"], **_span(found, start, end)}
        if style:
            params["style"] = STYLES.get(style.strip().lower(), style)
        if density != 0.5:
            params["density"] = density
        if octave:
            params["octave"] = octave
        return params, found["id"]

    params, pid = await anyio.to_thread.run_sync(prepare)
    return await _job(ctx, "accompany", params, pid, below)


@tool("convert_track")
async def converti(ctx: Context, track: str, instrument: str = "", keep_original: bool = False,
                   octave: int = 0, simplify: float = 0.0, start: str = "", end: str = "", below: float | None = None, project: str = "") -> str:
    """Has a track played by another instrument (guitar → organ). If it is audio, transcribes its notes into a new track and mutes the original; without `instrument` it only extracts the notes, of a stretch too (start/end).

    simplify 0-1: removes spurious notes and ornaments. octave, below: as in `write_part`; empty = as loud as the original."""
    def prepare() -> tuple[str, dict[str, Any], str]:
        found = studio.project(project)
        source = tracks.find(found, track, studio.selected())
        if source["kind"] == "midi":     # le note ci sono già: si cambia chi le suona
            if not instrument:
                raise ToolError(f"{fmt.quote(source['name'], 40)} already has its notes: read them with `read_notes`.")
            return "", {"said": _swap(found, source, instruments.resolve(instrument), octave, keep_original, below)}, found["id"]
        if not instrument:
            return "transcribe", {"trackId": source["id"], **_span(found, start, end)}, found["id"]
        params: dict[str, Any] = {"trackId": source["id"], "instrument": instruments.resolve(instrument)["id"],
                                  "muteOriginal": not keep_original}
        if octave:
            params["octave"] = octave
        if simplify:
            params["simplify"] = simplify
        return "convert", params, found["id"]

    kind, params, pid = await anyio.to_thread.run_sync(prepare)
    if not kind:
        return params["said"]
    return await _job(ctx, kind, params, pid, below)


def _swap(project: dict[str, Any], track: dict[str, Any], item: dict[str, Any], octave: int, keep: bool, below: float | None = None) -> str:
    """Un altro strumento suona le stesse note, all'ottava in cui gli stanno meglio (o a quella chiesta)."""
    low, high = item.get("low", 0), item.get("high", 127)
    drums = item["id"].startswith("drums.") and item["id"] != "drums.percussion"
    pitches = [n["pitch"] + int(c.get("transpose") or 0) for c in track["clips"] for n in c.get("notes") or []]

    def outside(shift: int) -> int:
        return sum(not low <= p + 12 * shift <= high for p in pitches)

    if not octave and not drums:
        octave = min(range(-3, 4), key=lambda k: (outside(k), abs(k)))
    target, reference = track["id"], track["name"]
    heard = balance.levels(project["id"])
    if keep:
        before = {x["id"] for x in project["tracks"]}
        after = studio.apply(project["id"], [{"op": "track.duplicate", "trackId": target}], t("Copy of {name}", name=track["name"]))
        track = next(x for x in after["tracks"] if x["id"] not in before)
        target = track["id"]
    ops: list[dict[str, Any]] = [{"op": "track.update", "trackId": target, "patch": {
        "instrument": item["id"], "instrumentParams": {}, **({"name": f"{track['name']} ({item['name']})"} if keep else {})}}]
    if octave:
        ops += [{"op": "clip.update", "trackId": target, "clipId": c["id"],
                 "patch": {"transpose": (c.get("transpose") or 0) + 12 * octave}} for c in track["clips"]]
    studio.apply(project["id"], ops, t("{track} played by {instrument}", track=track["name"], instrument=item["name"]))
    name = f"{track['name']} ({item['name']})" if keep else track["name"]
    level = "" if drums else balance.match(project["id"], target, name, heard.get(reference))
    moved = f", {'up' if octave > 0 else 'down'} {abs(octave)} octave{'' if abs(octave) == 1 else 's'}" if octave else ""
    left = f" {outside(octave)} notes stay outside its range and move by an octave." if outside(octave) else ""
    now = next(x for x in studio.project(project["id"])["tracks"] if x["id"] == target)
    return "\n".join([f"Done: {fmt.quote(track['name'], 40)} is now played by {instruments.english(item)} ({item['id']}), same notes{moved}{level}.{left}", *_heard(project["id"], now, below, matched=bool(level)), "Next: `listen_back`."])


MODES = {"new": "text", "similar": "similar", "layer": "layer", "redo": "repaint", "continue": "extend",
         "style": "restyle"}


@tool("generate_audio")
async def genera_neurale(ctx: Context, description: str = "",
                         mode: Literal["new", "similar", "layer", "redo", "continue", "style"] = "new",
                         track: list[str] | None = None, start: str = "", end: str = "", seconds: float = 0,
                         variation: float = 0.5, versions: int = 1, lyrics: str = "", language: str = "",
                         seed: int | None = None, keep_original: bool = False, new_project: bool = False,
                         bpm: float = 0, key: str = "", project: str = "") -> str:
    """New audio from an optional local model, which cannot be edited note by note: only if the user asks for it, or for new words sung by a voice, which nothing else here can do. For everything else `run_code` with `sounds`, `write_part`, `create_beat`. Not installed? It says how to offer it. The first time read_guide("neural").

    description: IN ENGLISH, the wanted instrument first, then genre and mood.
    mode: new · similar (a variant) · layer (one more instrument) · redo (regenerates start/end) · continue (extends) · style (same song, another style).
    track: the ones the model listens to (empty = all). seconds: max 240. variation 0-1. versions 1-4 (from the second on, muted). lyrics: text to sing, with language “it”, “en”…"""
    def prepare() -> tuple[dict[str, Any], str | None]:
        studio.demone.ensure()
        params: dict[str, Any] = {"mode": MODES[mode], "prompt": description}
        pid = None
        if not (new_project and mode == "new"):
            if project or studio.current or studio.ui().get("projectId") or studio.summaries():
                pid = studio.project_id(project)
        if pid:
            found = studio.project(pid)
            params.update(_span(found, start, end))
            if track:
                params["trackIds"] = [tracks.find(found, x, studio.selected())["id"] for x in track]
        elif mode != "new":
            raise ToolError("This mode works on an existing project: give `project`.")
        if variation != 0.5:
            params["strength"] = variation
        if lyrics.strip():
            params.update(lyrics=lyrics, instrumental=False, language=language or "unknown")
        if keep_original:
            params["muteOriginal"] = False
        for name, value in (("duration", seconds), ("bpm", bpm), ("key", key), ("seed", seed)):
            if value or value == 0 and name == "seed":
                params[name] = value
        if versions != 1:
            params["variations"] = versions
        return params, pid

    params, pid = await anyio.to_thread.run_sync(prepare)
    if offer := await anyio.to_thread.run_sync(_offer):
        return offer
    job = await anyio.to_thread.run_sync(studio.start_job, "generate.neural", params, pid)
    job = await studio.follow(ctx, job["id"])
    check(job)
    if job["status"] != "done":
        return pending(job)
    return await anyio.to_thread.run_sync(_generated, job.get("result") or {}, pid)


def _offer() -> str:
    """The model is optional and takes gigabytes: whoever is using Plak decides, with a click. Empty = it is there."""
    if "neural" not in (studio.demone.get("/api/health").get("missing") or {}):
        return ""
    size = next((m["download"] for m in studio.demone.get("/api/models") if m["id"] == "neural"), 0)
    where = "`[download the model](plak:models)`, a link that opens the window with the button" if os.environ.get("PLAK_CHAT") \
        else f"in the dashboard ({studio.demone.base}), “Disk space” in the menu with the three dots"
    return (f"Nothing was generated: the model that makes new audio is not on this Mac. It is optional{f', a {size / 1e9:.0f} GB download' if size else ''}, and only the user can start it.\n"
            "Everything you can make without it (notes, beats, instruments, sounds from code, the voices already in the songs), make now, without mentioning the model. "
            f"If something they asked for really needs it, say in one sentence what is left out and that they can get it, with the size: {where}. If they say no, don't bring it up again.")


def _generated(result: dict[str, Any], pid: str | None) -> str:
    asked, pid = pid, result.get("projectId") or pid or ""
    if pid != studio.current:
        studio.worked(pid, show=True) if pid == asked else studio.open(pid)
    project = studio.project(pid)
    grid = studio.grid(project)
    made = [x for x in project["tracks"] if x["id"] in (result.get("trackIds") or [])]
    names = ", ".join(f"{fmt.quote(x['name'], 50)} {x['id']}{' (muted)' if x.get('mute') else ''}" for x in made)
    span = f" (bars {grid.label(result['start'])}→{grid.label(result['end'])})" if "end" in result else ""
    seeds = ", ".join(str(s) for s in result.get("seeds") or [])
    return f"Generated{span}: {names or 'new track'}. Seeds: {seeds}.\nNext: `listen_back`, then `mix_tracks`."
