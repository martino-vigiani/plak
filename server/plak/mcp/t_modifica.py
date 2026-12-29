"""Modifiche: operazioni grezze e le scorciatoie di tutti i giorni."""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from plak.core.lang import number, t
from plak.core.names import SECTION_WORDS, section_kind

from . import balance, fmt, labels, slicing, tracks
from .app import tool
from .stdio import ToolError
from .studio import studio
from .t_parole import heard, stamp
from .view import effect as effect_text
from .view import header

EFFECT_WORDS = {
    "eq": ("eq", "equalizer", "equalization", "equalizzatore", "equalizzazione"),     # it
    "filter": ("filter", "high pass", "high-pass", "highpass", "low pass", "low-pass", "lowpass", "filtro", "passa alto", "passa basso"),     # it
    "compressor": ("compressor", "compression", "compressore", "compressione"),     # it
    "saturation": ("saturation", "warmth", "distortion", "saturazione", "calore", "distorsione"),     # it
    "reverb": ("reverb", "space", "riverbero", "spazio"),     # it
    "delay": ("delay", "echo", "eco", "ritardo"),     # it
    "chorus": ("chorus", "coro"),     # it
    "tremolo": ("tremolo",),
    "crush": ("crush", "bitcrusher", "lofi", "lo-fi"),
    "width": ("width", "stereo width", "stereo", "larghezza", "ampiezza"),     # it
    "duck": ("duck", "ducking", "sidechain", "pumping", "pompaggio"),     # it
}
_WHOLE = ("all", "all tracks", "everything", "*", "tutte", "tutto")     # it
_PLAYED = (" played by ", " suonata da ")      # it: le voci di storico, nella lingua di quando sono state scritte  # it
_COPY = ("Copy of ", "Copia di ")      # it


def _target(project: dict[str, Any], ref: str) -> str:
    """Id di traccia o «master» per gli effetti."""
    if str(ref).strip().lower() == "master":
        return "master"
    return tracks.find(project, ref, studio.selected())["id"]


def _named(op: dict[str, Any]) -> dict[str, Any]:
    """The other ways Claude writes the track of an operation."""
    op = dict(op)
    if op.get("op") == "marker.add" and isinstance(op.get("marker"), dict):
        op["marker"] = {**op["marker"], "by": "claude"}
    ref = op.get("trackId") or op.pop("track_id", None) or op.pop("traccia", None)  # it
    if not ref and isinstance(op.get("track"), str):      # in `track.add` è la traccia intera, non un nome
        ref = op.pop("track")
    return {**op, "trackId": ref} if ref else op


@tool("edit_project")
def modifica(operations: list[dict[str, Any]], label: str, project: str = "") -> str:
    """Raw operations on the project, all or none, in a single undo step: for what `mix_tracks`, `set_effect`, `edit_clips`, `set_tempo_and_key` and `write_part` don't do (automations, fades of one clip, markers, several changes together). `label`: what changes, short and in plain words, in the user's language: the user reads it.

    Each operation is {"op": ..., ...}. trackId and target accept the track name; target also "master". Times in seconds.
    project.update{patch:{name,key,sections,chords}}
    track.add{track:{name,kind:"audio"|"midi",role,instrument,clips:[{start,duration,notes:[{pitch,start,duration,velocity}]}]},index?}
    track.update{trackId,patch:{name,gainDb,pan,mute,solo,role,color,instrument,instrumentParams}} · track.remove|duplicate{trackId} · track.move{trackId,index}
    clip.add{trackId,clip} · clip.update{trackId,clipId,patch:{start,offset,duration,gainDb,fadeIn,fadeOut,muted,transpose,stretch,name,notes}} · clip.remove{trackId,clipId} · clip.split{trackId,clipId,time,newId?} · clip.duplicate{trackId,clipId,times,gap?}
    notes.set{trackId,clipId,notes} · notes.edit{trackId,clipId,add?,update?,remove?} (start relative to the clip)
    effect.add{target,effect:{type,params},index?} · effect.update{target,effectId,patch:{enabled,params}} · effect.remove{target,effectId} · effect.move{target,effectId,index}
    automation.set{trackId,param:"gainDb"|"pan"|"<effectId>.<param>",points:[{time,value}]} (empty = remove)
    master.update{patch:{gainDb,limiter,ceilingDb}}
    marker.add{marker:{start,end?,text}} · marker.update{markerId,patch} · marker.remove{markerId}"""
    song = studio.project(project)
    ops = tracks.resolve([_named(op) for op in operations], song, _target)
    after = studio.apply(song["id"], ops, label)
    count = "1 operation" if len(ops) == 1 else f"{len(ops)} operations"
    return (f"Done: {fmt.quote(label)} ({count}, revision {after['revision']}). "
            f"{header(after)}")


class Regolazione(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track: str = Field(description="Track name or id, or “master” (volume only)")
    volume_db: float | None = Field(None, description="Absolute volume in dB (0 = as recorded)")
    change_db: float | None = Field(None, description="Change from now, e.g. -3")
    pan: float | None = Field(None, ge=-1, le=1, description="-1 left, 0 center, 1 right")
    mute: bool | None = None
    solo: bool | None = None
    name: str | None = Field(None, description="New name")
    start: str = Field("", description="Only in a stretch (“chorus”, “bars 9-12” with 12 included, “0:40”): with change_db, volume_db or mute")
    end: str = Field("", description="End of the stretch, if `start` is not enough")


@tool("mix_tracks")
def mixa(changes: list[Regolazione] | None = None, lufs: float | None = None, project: str = "") -> str:
    """Volume, pan, mute, solo and name of one or more tracks in one go, in the whole song or only in a stretch (start/end): there it turns down, turns up or mutes without clicks at the edges. `lufs`: then brings the song to that loudness (e.g. -14) with the master, listening again."""
    song = studio.project(project)
    ops: list[dict[str, Any]] = []
    done: list[str] = []
    named: list[tuple[str | None, dict[str, Any], float]] = []
    grid, head = studio.grid(song), studio.ui().get("playhead")
    clips = {x["id"]: x.get("clips") or [] for x in song["tracks"]}
    zones: list[str] = []
    zone_labels: list[str] = []
    touched: list[tuple[str, float, float | None]] = []        # each track is measured where it changed
    sung = ""
    empty: list[str] = []       # chi lì non ha niente si salta: le altre regolazioni valgono lo stesso
    lanes: dict[str, list[dict[str, float]]] = {}
    for item in changes or []:
        master = item.track.strip().lower() == "master"
        track = None if master else tracks.find(song, item.track, studio.selected())
        now = (song["master"] if master else track).get("gainDb") or 0
        if item.start or item.end:
            if track is None:
                raise ToolError("A stretch is set on tracks, not on the master.")
            points, note = _sung(song, grid, head, item.start, item.end)
            sung += note if note not in sung else ""
            stretch = grid.span(*points, head)
            zone, label, after, points = _zone(track, clips[track["id"]], lanes.get(track["id"]), item, now, *stretch, grid)
            if after is None:
                empty.append(zone)
                continue
            clips[track["id"]] = after
            if points:
                lanes[track["id"]] = points
            touched.append((track["id"], *stretch))
            zones.append(zone)
            zone_labels.append(label)
            continue
        patch: dict[str, Any] = {}
        said: list[str] = []
        volume = item.volume_db
        if item.change_db is not None:
            volume = (now if volume is None else volume) + item.change_db
        if volume is not None:
            patch["gainDb"] = round(volume, 2)
            said.append(f"volume {fmt.db(now)} → {fmt.db(volume)}")
        if not master:
            if item.pan is not None:
                patch["pan"] = item.pan
                said.append(f"pan {fmt.pan(item.pan)}")
            for key, value, on, off in (("mute", item.mute, "muted", "audible"), ("solo", item.solo, "solo", "no longer solo")):
                if value is not None:
                    patch[key] = value
                    said.append(on if value else off)
            if item.name:
                patch["name"] = item.name
                said.append(f"now called {fmt.quote(item.name, 40)}")
        if not patch:
            raise ToolError(f"There is nothing to change for {fmt.quote(item.track)}" +
                            (" (on the master only the volume)." if master else "."))
        named.append((None if master else track["name"], patch, now))
        if "gainDb" in patch or "mute" in patch:
            touched.append(("master" if master else track["id"], 0.0, None))
        if master:
            ops.append({"op": "master.update", "patch": patch})
            done.append("master: " + ", ".join(said))
        else:
            ops.append({"op": "track.update", "trackId": track["id"], "patch": patch})
            done.append(f"{fmt.quote(track['name'], 40)}: " + ", ".join(said))
    for track in song["tracks"]:
        ops += slicing.ops(track["id"], track.get("clips") or [], clips[track["id"]])
    # prima del volume di traccia, che sposta con sé i punti
    ops = [{"op": "automation.set", "trackId": k, "param": "gainDb", "points": v} for k, v in lanes.items()] + ops
    done += zones
    if empty and not done:
        raise ToolError("; ".join(empty) + ".")
    if not ops and lufs is None:
        raise ToolError("Give the changes, or `lufs` for the loudness of the whole song.")
    ear = ""
    if ops:
        studio.apply(song["id"], ops, labels.join(([labels.mix(named)] if named else []) + zone_labels[:2]))
        if touched:     # a name, a pan or a solo is not a level
            ear = studio.heard(song, list(dict.fromkeys(touched)))
    said = "Done. " + "; ".join(done) + "." if done else "Done."
    said += (f" Skipped: {'; '.join(empty)}." if empty else "") + sung
    if lufs is None:
        return said + ear
    if not -40 <= lufs <= -6:
        raise ToolError("`lufs` goes from -40 to -6; for normal listening -14.")
    return f"{said}{ear}\n{balance.reach(song['id'], lufs)[0]}"


GLIDE = 0.008       # s: the engine glides between the volumes of two touching clips in the 5 ms after the cut


def _edges(clips: list[dict[str, Any]], start: float, end: float) -> tuple[float, float]:
    """Where to cut to change only this stretch: a glide after `end` would fall on the first hit of what follows, so the cut comes just before.
    A cut already made that way is used again, not doubled."""
    made = lambda x: next((c["start"] for c in clips if x - GLIDE - 1e-3 <= c["start"] < x - 1e-3), None)  # noqa: E731
    goes_on = end - start > 0.1 and any(c["start"] < end - 0.05 and c["start"] + c["duration"] > end + 0.05 for c in clips)
    first, last = made(start), made(end)
    return start if first is None else first, last if last is not None else end - GLIDE if goes_on else end


def _zone(track: dict[str, Any], clips: list[dict[str, Any]], points: list[dict[str, float]] | None, item: Regolazione, now: float,
          start: float | None, end: float | None, grid) -> tuple[str, str, list[dict[str, Any]] | None, list[dict[str, float]]]:
    """Nell'audio il tratto diventa una clip a sé, più piano, più forte o muta: il motore raccorda i volumi dove le clip si toccano.
    Nelle parti a note cambia l'automazione del volume, così le note tenute non si spezzano.
    Torna (cosa dire a Claude, voce di storico, clip nuove o None se lì non c'è niente, punti di automazione)."""
    if start is None or end is None or end <= start:
        raise ToolError("Say where the stretch starts and ends (`start`, `end`), or use “bars 9-12” / a section name.")
    change, level = item.change_db, item.volume_db
    if change is None and level is None and item.mute is None or item.pan is not None or item.solo is not None or item.name:
        raise ToolError("In a stretch you can set only `change_db`, `volume_db` and `mute`; for effects and pan that change over time there is `automation.set` in `edit_project`.")
    notes = track["kind"] == "midi"
    touched = any(c["start"] < end - slicing.EPS and c["start"] + c["duration"] > start + slicing.EPS for c in clips)
    out: list[dict[str, Any]] = []
    first, last = (start, end) if notes or item.mute or change is None and level is None else _edges(clips, start, end)      # a mute leaves nothing behind
    for clip in clips if notes else slicing.split(clips, [first, last]):
        if slicing.within(clip, first, last):
            clip = dict(clip)
            if notes:
                if item.mute is False:
                    clip["muted"] = False
                out.append(clip)
                continue
            if change is not None or level is not None:
                gain = (clip.get("gainDb") or 0) + change if change is not None else level - now
                clip["gainDb"] = round(min(24.0, max(-60.0, gain)), 2)
            if item.mute is not None:
                clip["muted"] = item.mute
        out.append(clip)
    if notes:
        points = slicing.lane(points or (track.get("automation") or {}).get("gainDb") or [], now, start, end,
                              change=change or 0.0, level=level if change is None else None, mute=item.mute)
    bars = f"{grid.label(start)}→{grid.label(end)}"
    if not touched:
        return f"{fmt.quote(track['name'], 40)} has nothing at bars {bars}", "", None, []
    # la stessa cosa due volte: per Claude in inglese, nello storico nella lingua dell'utente
    how, shown = [], []
    if change:
        how.append(f"{abs(change):g} dB {'quieter' if change < 0 else 'louder'}")
        size = number(abs(change), 2)
        shown.append(t("{size} dB quieter", size=size) if change < 0 else t("{size} dB louder", size=size))
    elif change is None and level is not None:
        how.append(f"at {fmt.db(level)}")
        shown.append(t("at {level}", level=f"{'+' if level > 0 else ''}{number(level)} dB"))
    if item.mute is not None:
        how.append("muted" if item.mute else "audible again")
        shown.append(t("muted##track") if item.mute else t("audible again"))
    label = t("“{name}” {how} at bars {bars}", name=fmt.clean(track["name"], 40), how=labels.join(shown) if shown else t("unchanged##track"), bars=bars)
    return f"{fmt.quote(track['name'], 40)} {' and '.join(how) or 'unchanged'} at bars {bars}", label, out, points


def _effect_type(name: str) -> str:
    text = name.strip().lower()
    for kind, words in EFFECT_WORDS.items():
        if text in words:
            return kind
    raise ToolError(f"Unknown effect {fmt.quote(name)}. Available: {', '.join(EFFECT_WORDS)}.")


@tool("set_effect")
def effetto(track: str, type: str, params: dict[str, float | str] | None = None,
            action: Literal["set", "add", "remove", "off", "on"] = "set",
            project: str = "") -> str:
    """Effects on a track (name) or on “master”: reverb, delay, EQ, filter, compressor, warmth… `set` changes the effect of that type or adds it; `add` puts in another one.

    type and params (those not given stay as they were):
    eq: lowGain, lowFreq, midGain, midFreq, midQ, highGain, highFreq · filter: mode(hp|lp|bp), freq, q
    compressor: threshold, ratio, attackMs, releaseMs, kneeDb, makeupDb · saturation: drive 0-1, mix
    reverb: space(room|hall|plate|cathedral), mix 0-1, decay s, predelayMs, damping · delay: timeMs, feedback, mix, pingpong 0|1
    chorus: rate, depth, mix · tremolo: rate, depth · crush: bits, rateHz, mix · width: width 0-2
    duck: source (the track that drives it, e.g. the kick), amountDb, attackMs, releaseMs"""
    song = studio.project(project)
    kind = _effect_type(type)
    target = _target(song, track)
    found = next((x for x in song["tracks"] if x["id"] == target), None)
    chain = (found or song["master"]).get("effects") or []
    where = fmt.quote(found["name"], 40) if found else "master"
    values = dict(params or {})
    if values.get("source"):
        values["source"] = tracks.find(song, str(values["source"]))["id"]
    if kind == "duck" and action in ("set", "add") and not values.get("source") \
            and not any(f["type"] == "duck" for f in chain):
        raise ToolError("`duck` needs `source`: the track to make room for (e.g. the kick or the vocals).")
    same = [f for f in chain if f["type"] == kind]
    if action in ("remove", "off", "on"):
        if not same:
            raise ToolError(f"There is no {kind} on {where}.")
        if action == "remove":
            ops = [{"op": "effect.remove", "target": target, "effectId": f["id"]} for f in same]
        else:
            ops = [{"op": "effect.update", "target": target, "effectId": f["id"],
                    "patch": {"enabled": action == "on"}} for f in same]
    elif action == "set" and same:
        patch: dict[str, Any] = {"enabled": True}
        if values:
            patch["params"] = values
        ops = [{"op": "effect.update", "target": target, "effectId": same[-1]["id"], "patch": patch}]
    else:
        ops = [{"op": "effect.add", "target": target, "effect": {"type": kind, "params": values}}]
    names = {x["id"]: x["name"] for x in song["tracks"]}
    act = "adjust" if action == "set" and same else action
    after = studio.apply(song["id"], ops, labels.effect(act, kind, found["name"] if found else None, names.get(values.get("source"))))
    holder = next((x for x in after["tracks"] if x["id"] == target), after["master"])
    names = {x["id"]: x["name"] for x in after["tracks"]}
    chain_text = " | ".join(effect_text(f, names) for f in holder.get("effects") or []) or "none"
    return f"Done. Effects on {where}: {chain_text}{studio.heard(song, [(target, 0.0, None)])}"


def _sung(song: dict[str, Any], grid: Any, head: float | None, *points: str) -> tuple[list[str], str]:
    """Points written as sung words («cut a finger», «after cut a finger») become seconds, in the breath beside the word; the others stay as they are.
    Then which words were taken, for the reply. Only words really sung: a section that isn't there must not cut at a word that looks like it."""
    out, said = [], []
    for text in points:
        plain = text.strip()
        try:
            if re.search(r"[^\W\d_]{2}", plain):
                grid.span(plain, "", head)
        except ToolError as exc:
            after = re.match(r"(?:after|dopo)\s+", plain, re.I)  # it
            words = plain[after.end() if after else 0:]
            got = heard(song["id"], find=words.strip("«»“”\"' "))
            if not got["known"]:
                raise ToolError(f"{exc} If these are sung words, first `read_lyrics`.") from None
            same = [h for h in got.get("found") or [] if h["like"] >= 0.9]
            if not same:
                raise ToolError(f"{exc} It isn't sung either: for sung words use the ones `read_lyrics` gives.") from None
            times = ", ".join(f"{stamp(h['start'])}-{stamp(h['end'])}" for h in same[:8])
            if words[:1] not in "«“\"'" and section_kind(words) in SECTION_WORDS:     # in quotes it can only be the word
                raise ToolError(f"{exc} The word is also sung, at {times}: if you mean that, give the time.") from None
            if len(same) > 1:
                raise ToolError(f"{fmt.quote(words, 60)} is sung {len(same)} times: give the time of the right one: {times}.") from None
            at, every = same[0]["end" if after else "start"], [w for v in got["lines"] for w in v["words"]]
            gap = min((w["start"] - at if after else at - w["end"] for w in every if (w["start"] > at - 0.02 if after else w["end"] < at + 0.02)), default=1.0)
            plain = f"{max(0.0, at + (1 if after else -1) * min(0.03, max(0.0, gap / 2))):.3f}"
            said.append(f"{'after ' if after else ''}{fmt.quote(same[0]['text'], 60)} = {stamp(float(plain))}")
        out.append(plain)
    return out, f" Sung words found: {', '.join(said)}." if said else ""


def _words(song: dict[str, Any], chosen: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The words sung by these tracks, if somebody has read the lyrics. To be asked before an edit: after it the times have moved and a word cut short is gone."""
    voices = {x["id"] for x in chosen if x.get("role") == "vocals" and not x.get("mute")}
    try:
        return [w for v in heard(song["id"])["lines"] if v.get("trackId") in voices | {None} for w in v["words"]] if voices else []
    except (ToolError, KeyError):
        return []


def _halved(words: list[dict[str, Any]], edges: list[float]) -> str:
    """The sung words an edit cuts in two."""
    cut = list(dict.fromkeys(f"“{fmt.clean(w['text'], 30)}” ({stamp(w['start'])}-{stamp(w['end'])}) at {stamp(e)}"
                             for e in edges for w in words if w["start"] + 0.04 < e < w["end"] - 0.04))
    return f"\nIt cuts a sung word in half: {'; '.join(cut[:4])}. Unless they want that, undo and use the edge of the word." if cut else ""


_PITCH = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11,
          "do": 0, "re": 2, "mi": 4, "fa": 5, "sol": 7, "la": 9, "si": 11}


def _key(text: str) -> tuple[int, bool]:
    """«A minor», «Am», «la minore», «F# maggiore» → (classe d'altezza, è minore)."""     # it
    match = re.fullmatch(r"\s*(do|re|mi|fa|sol|la|si|[a-g])\s*(#|b|♯|♭|sharp|flat|diesis|bemolle)?\s*"     # it
                         r"(m|min|minor|minore|maj|major|maggiore)?\s*", text.lower())     # it
    if not match:
        raise ToolError(f"Key not understood: {fmt.quote(text)}. Examples: “A minor”, “F# major”, “Am”.")
    pitch = _PITCH[match.group(1)]
    pitch += {"#": 1, "♯": 1, "sharp": 1, "diesis": 1, "b": -1, "♭": -1, "flat": -1, "bemolle": -1}.get(match.group(2) or "", 0)     # it
    return pitch % 12, match.group(3) in ("m", "min", "minor", "minore")     # it


@tool("set_tempo_and_key")
def tempo_e_tonalita(bpm: float = 0, key: str = "", semitones: int = 0, correct: bool = False,
                     project: str = "") -> str:
    """Changes the speed (bpm) and/or pitch of the whole song: audio is stretched or transposed, notes are rewritten, drums are not transposed.

    semitones: +2 = a whole step up. key: alternatively, the target key (same mode). correct=true: only changes the label, if bpm or key had been detected wrong."""
    song = studio.project(project)
    ops: list[dict[str, Any]] = []
    if correct:
        patch = {k: v for k, v in (("bpm", bpm), ("key", key)) if v}
        ops = [{"op": "project.update", "patch": patch}] if patch else []
    else:
        if key and not semitones:
            if not song.get("key"):
                raise ToolError("The current key is unknown: give `semitones`, or first `correct=true`.")
            (now, now_minor), (goal, goal_minor) = _key(song["key"]), _key(key)
            if now_minor != goal_minor:
                raise ToolError(f"The song is in {song['key']}: transposing does not change the mode "
                                "(from minor to major the parts must be rewritten).")
            semitones = (goal - now + 6) % 12 - 6
            if semitones == 0:
                raise ToolError(f"The song is already in {song['key']}.")
        if bpm and abs(bpm - song["bpm"]) > 0.001:
            ops.append({"op": "project.setTempo", "bpm": bpm})
        if semitones:
            ops.append({"op": "project.transpose", "semitones": semitones})
    if not ops:
        raise ToolError("Give bpm, semitones or key (different from the current ones).")
    after = studio.apply(song["id"], ops, t("Fixed tempo and key") if correct else labels.tempo(song["bpm"], bpm if ops[0]["op"] == "project.setTempo" else 0, semitones))
    return (f"Done. Before: {fmt.num(song['bpm'])} bpm {song.get('key') or '?'}; now {header(after)}.\n"
            "Audio clips are reprocessed in a few seconds.")


@tool("edit_clips")
def taglia(track: str, action: Literal["split", "duplicate", "move", "mute", "unmute", "delete", "shorten", "repeat"],
           start: str, end: str = "", to: str = "", times: int = 1, overlap: bool = False,
           project: str = "") -> str:
    """Works on a piece of one track (or of “all”): cut, repeat, move, remove. To turn it down: `mix_tracks`.

    start/end: end=“bar 13” stops where bar 13 begins. A section or “bars 9-12” (12 included) in `start` is enough by itself. Sung words are fine too: “cut a finger” = where they begin, “after cut a finger” = where they end.
    split: cuts at `start` (and at `end`). duplicate: copies the piece right after it or at `to`, `times` times. move: takes it to `to`. duplicate and move replace what is at the destination, unless overlap=true. delete: leaves the gap. shorten: takes the stretch out of the whole song and closes the gap, with grid, sections, chords, markers and automations (“remove the intro”). repeat: the opposite, in the whole song: the stretch is heard again right after itself, or at `to`, `times` more times, and the rest moves back (“do the chorus twice”)."""
    song = studio.project(project)
    head = studio.ui().get("playhead")
    grid = studio.grid(song)
    (start, end, to), sung = _sung(song, grid, head, start, end, to)
    if action == "split":
        begin = grid.time(start, head)
        stop = grid.time(end, head) if end else None
    else:
        begin, stop = grid.span(start, end, head)
        if stop is None:
            raise ToolError("Say where the piece ends (`end`), or use “bars 9-12” / a section name in `start`.")
    whole = track.strip().lower() in _WHOLE
    if action == "shorten":
        if not whole:
            raise ToolError("“shorten” applies to the whole song: track=“all”. On a single track the others would end up out of time.")
        if begin <= 0.01 and stop >= song["duration"] - 0.01:
            raise ToolError("That would leave nothing of the song.")
        words = _words(song, song["tracks"])
        done = studio.apply(song["id"], slicing.ripple(song, begin, stop),
                            labels.cut(action, [], t("bars {start}→{end}", start=grid.label(begin), end=grid.label(stop))))
        return (f"Removed bars {grid.label(begin)}→{grid.label(stop)} ({fmt.clock(begin)}–{fmt.clock(stop)}) and closed the gap: the song lasts {fmt.clock(done['duration'])} "
                f"and the joint is at {fmt.clock(begin)}. Grid, sections and chords moved along."
                + sung + _halved(words, [begin, stop]))
    if action == "repeat":
        if not whole:
            raise ToolError("“repeat” applies to the whole song: track=“all”. To repeat a piece of one track over what follows: “duplicate”.")
        if not 1 <= times <= 16:
            raise ToolError("`times` goes from 1 to 16.")
        at = grid.time(to, head) if to else stop
        room = (stop - begin) * times
        words = _words(song, song["tracks"])
        done = studio.apply(song["id"], slicing.insert(song, begin, stop, at, times),
                            labels.cut(action, [], t("bars {start}→{end}", start=grid.label(begin), end=grid.label(stop))))
        return (f"Bars {grid.label(begin)}→{grid.label(stop)} are heard again at {fmt.clock(at)}–{fmt.clock(at + room)}" + (f", {times} times" if times > 1 else "")
                + f"; what came after {fmt.clock(at)} now starts at {fmt.clock(at + room)}. The song lasts {fmt.clock(done['duration'])}. Grid, sections and chords moved along."
                + sung + _halved(words, [begin, stop, at]))
    if whole:
        chosen = song["tracks"]
    else:
        chosen = [tracks.find(song, track, studio.selected())]
    target = grid.time(to, head) if to else stop
    if action == "move" and not to:
        raise ToolError("To move, give `to`.")
    if not 1 <= times <= 64:
        raise ToolError("`times` goes from 1 to 64.")
    ops: list[dict[str, Any]] = []
    for one in chosen:
        before = one.get("clips") or []
        if action == "split":
            after = slicing.split(before, [begin] + ([stop] if stop is not None else []))
        elif action in ("mute", "unmute"):
            after = [dict(c, muted=action == "mute") if slicing.within(c, begin, stop) else c
                     for c in slicing.split(before, [begin, stop])]
        elif action == "delete":
            after = slicing.erase(before, begin, stop)
        else:
            count = times if action == "duplicate" else 1
            new = slicing.copies(before, begin, stop, target, count)
            after = slicing.erase(before, begin, stop) if action == "move" else before
            if new and not overlap:
                after = slicing.erase(after, target, target + (stop - begin) * count)
            after = after + new
        ops += slicing.ops(one["id"], before, after)
    if not ops:
        raise ToolError(f"There is nothing to change there ({fmt.clock(begin)}"
                        f"{' → ' + fmt.clock(stop) if stop is not None else ''}).")
    who = "all tracks" if len(chosen) > 1 else chosen[0]["name"]
    if stop is not None:
        span, shown = f"bars {grid.label(begin)}→{grid.label(stop)}", t("bars {start}→{end}", start=grid.label(begin), end=grid.label(stop))
    else:
        span, shown = f"bar {grid.label(begin)}", t("bar {bar}", bar=grid.label(begin))
    edges = [begin] + ([stop] if stop is not None else [])
    if action in ("duplicate", "move") and not overlap:     # what was at the destination is replaced
        edges += [target, target + (stop - begin) * (times if action == "duplicate" else 1)]
    words = _words(song, chosen)
    after_project = studio.apply(song["id"], ops, labels.cut(action, [x["name"] for x in chosen], shown))
    into = f" to bar {grid.label(target)}" + (f" ×{times}" if times > 1 else "") if action in ("duplicate", "move") else ""
    return (f"Done: {action} {fmt.quote(who, 40)} {span}{into}. The song lasts {fmt.clock(after_project['duration'])}."
            + sung + _halved(words, edges))


def _groups(entries: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Un comando solo può scrivere più passi (crea e poi pareggia i volumi): si annullano insieme. Dal più vecchio."""
    out: list[list[dict[str, Any]]] = []
    follows_always, loud = balance.written(*balance.FOLLOWS), balance.written(balance.LOUD)
    for e in entries:
        label, last = str(e.get("label")), str(out[-1][-1].get("label")) if out else ""
        follows = (label in follows_always or label in loud and label == last
                   or (any(x in label for x in _PLAYED) and last.startswith(_COPY)))
        # a job writes its track as Plak, and the level set right after it is Claude's: still one command
        mine = out and (e.get("author") == out[-1][-1].get("author") or label in follows_always and out[-1][-1].get("author") == "sistema")     # it
        if mine and follows:
            out[-1].append(e)
        else:
            out.append([e])
    return out


@tool("undo_changes")
def annulla(steps: int = 1, redo: bool = False, project: str = "") -> str:
    """Undoes the last changes (Claude's or the user's), or redoes them with redo=true. `steps`: how many; it says which ones it took off, and `manage_forks` “tree” lists them. To keep them elsewhere instead of losing them: `manage_forks` “move”."""
    pid = studio.project_id(project)
    history = studio.demone.get(f"/api/projects/{pid}/history")
    history = history.get("history", []) if isinstance(history, dict) else history
    queue = _groups([e for e in history if bool(e.get("undone")) == redo])
    if not queue:
        raise ToolError("There is nothing to " + ("redo." if redo else "undo."))
    said = []
    after: dict[str, Any] = {}
    for group in (queue if redo else queue[::-1])[:max(1, min(steps, 30))]:
        for _ in group:
            after = studio.demone.post(f"/api/projects/{pid}/{'redo' if redo else 'undo'}")
        who = group[0].get("author")
        author = "" if who == "claude" else f" (by {({'utente': 'the user', 'sistema': 'Plak'}).get(who, who)})"     # it
        said.append(fmt.quote(group[0]["label"], 60) + author)
    return f"{'Redone' if redo else 'Undone'}: {', '.join(said)}.\nNow: {header(after)}, {len(after['tracks'])} tracks."
