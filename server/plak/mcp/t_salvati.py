"""I salvati (tracce e insiemi) e le tracce degli altri progetti: ritrovarle per nome, capirle, riusarne suono, parte o stile."""
from __future__ import annotations

import statistics
from collections import Counter
from typing import Any, Literal

from . import fmt, guard, tracks
from .app import tool
from .notes import describe_notes, pitch_name, timeline_notes
from .stdio import ToolError
from .studio import studio
from .timeline import Grid, fold
from .view import chords_by_bar, effect


def _others(text: str, where: str) -> list[dict[str, Any]]:
    """Tracce di tutti i progetti il cui nome (o quello del progetto, o lo strumento) somiglia a `text`."""
    found = []
    words = fold(text).split()
    recent = sorted(studio.summaries(), key=lambda p: -p.get("updated", 0))
    for info in [p for p in recent if not where or p["id"] == where or fold(where) in fold(p["name"])][:60]:
        project = studio.demone.get(f"/api/projects/{info['id']}")
        for t in project["tracks"]:
            if t["role"] != "mix" and all(w in fold(f"{t['name']} {t.get('instrument') or ''} {project['name']}") for w in words):
                exact = fold(t["name"]) == fold(text)
                found.append({"project": project, "track": t, "exact": exact})
    return sorted(found, key=lambda f: not f["exact"])


def _source(ref: str, where: str) -> dict[str, Any]:
    """Prima tra i salvati, poi in tutti i progetti."""
    if not ref:
        raise ToolError("Give `item`: the name of the saved item or of the track.")
    saved = studio.demone.get("/api/saved")
    whole, _, part = ref.partition("/")
    text, part = fold(whole.strip("«»“” ")), fold(part.strip("«»“” "))
    if not where:
        for test in (lambda s: s["id"] == whole.strip(), lambda s: fold(s["name"]) == text, lambda s: text in fold(f"{s['name']} {s['note']}")):
            if hits := [s for s in saved if test(s)]:
                return _saved(hits[0], part)
            if not part and (inside := [(s, q) for s in saved for q in s.get("pieces") or [] if test({"id": "", "note": "", **{k: q[k] for k in ("name", "note")}})]):
                return _saved(inside[0][0], fold(inside[0][1]["name"]))     # il pezzo di un insieme, chiamato per nome
    found = _others(ref, where)
    if not found:
        raise ToolError(f"I cannot find {fmt.quote(ref)} among the saved items or in the other projects. Look with action “search”.")
    exact = [f for f in found if f["exact"]] or found
    if len(exact) > 1 and not where and len({f["project"]["id"] for f in exact}) > 1:
        rows = "; ".join(f"{fmt.quote(f['track']['name'], 40)} in {fmt.quote(f['project']['name'], 40)}" for f in exact[:6])
        raise ToolError(f"There is more than one: {rows}. Give `from_project` too.")
    first = exact[0]
    return {"saved": None, "name": first["track"]["name"], "note": "", "from": first["project"]["name"], "project": first["project"], "track": first["track"]}


def _saved(found: dict[str, Any], part: str) -> dict[str, Any]:
    data = studio.demone.get(f"/api/saved/{found['id']}")
    out = {"saved": data["id"], "name": data["name"], "note": data["note"], "from": data["projectName"], "project": data["project"], "track": data["project"]["tracks"][0], "piece": None}
    if (notes := data.get("pieces")) is None:
        return out
    if not part:
        return {**out, "whole": data}
    rows = data["project"]["tracks"]
    track = next((t for t in rows if fold(t["name"]) == part or t["id"] == part), None) or next((t for t in rows if part in fold(t["name"])), None)
    if track is None:
        raise ToolError(f"{fmt.quote(data['name'])} has no such piece. It has: {', '.join(fmt.quote(t['name'], 40) for t in rows)}.")
    return {**out, "name": track["name"], "note": notes.get(track["id"], ""), "from": f"{data['name']}, {data['projectName']}", "track": track, "piece": track["id"]}


@tool("manage_saved", destructive=True)
def salvati(action: Literal["search", "study", "save", "use", "remove"] = "search", item: str = "", from_project: str = "",
            how: Literal["sound", "copy"] = "sound", onto: str = "", note: str = "", parts: dict[str, str] | None = None,
            start: str = "", end: str = "", project: str = "") -> str:
    """The user's saved items and the tracks of every other project: “look in my saved ones”, “use the style of the Chopin piano”, “redo the crazy moment here”.

    search: lists (with `item` also among the tracks of all projects). study: how `item` is made. remove.
    save ONE track: `item`, and `note` on what makes it beautiful.
    save A GROUP when the beauty is the whole (a moment, a transition, a mix, a style): ONE saved item, never the loose tracks. `item`=name, `start`/`end`=the stretch, `parts`={track: what it does there and how it is made}, `note`=text for an AI that will redo it on another song without having heard it (1,000–3,000 characters): what happens; why it works, the reasoning behind it; what sets that style apart; how to redo it, in steps counted in bars and beats with the real numbers, including what is not a track (gaps, levels, cuts); what to change and what not. Who plays on each beat and the audio are saved by themselves.
    use: brings `item` here. how=sound: same instrument and effects, on a track (`onto`) or a new empty one; how=copy: the same part, adapted to tempo and key. A piece of a group is “Group/Piece”; a whole group is copied from `start` on.
    Same style or moment in another song = study, then redo it with THIS song's chords and words: a copy is fine only if the chords match."""
    studio.demone.ensure()
    if action == "search":
        return _search(item, from_project)
    if action == "save":
        found = studio.project(project)
        if parts:
            return _save_whole(found, item, note, parts, start, end)
        track = tracks.find(found, item or "selected", studio.selected())
        made = studio.demone.post("/api/saved", {"projectId": found["id"], "trackId": track["id"], **({"note": note} if note else {})})
        return f"Saved {fmt.quote(made['name'], 60)} ({made['id']}): it can be found from every project."
    if action == "remove":
        return _unsave(item)
    source = _source(item, from_project)
    if action == "study":
        return _study_whole(source["whole"]) if source.get("whole") else _study(source)
    found = studio.project(project)
    if source.get("whole") or (start and source.get("piece")):
        return _use_whole(found, source, how, start)
    body: dict[str, Any] = {"projectId": found["id"], "how": how, "author": "claude"}
    body.update({"savedId": source["saved"]} if source["saved"] else {"fromProject": source["project"]["id"], "fromTrack": source["track"]["id"]})
    if source.get("piece"):
        body["fromTrack"] = source["piece"]
    if onto:
        if how == "copy":
            raise ToolError("A copy lands on a new track: drop `onto`.")
        body["onto"] = tracks.find(found, onto, studio.selected())["id"]
    made = studio.demone.post("/api/saved/use", body)
    track = next(t for t in studio.project(found["id"])["tracks"] if t["id"] == made["trackId"])
    if how == "copy":
        return f"Added {fmt.quote(track['name'], 60)} {track['id']}, brought to this song's tempo and key. The chords, though, are the ones from over there: `listen_back`, and if it clashes rewrite it in the same style."
    what = f"{fmt.quote(track['name'], 60)} {track['id']}"
    return (f"{what} now has the sound of {fmt.quote(source['name'], 60)}." if onto else
            f"Created {what}, empty, with the same sound ({track.get('instrument')}). Next: `write_part` on that track.")


def _save_whole(project: dict[str, Any], name: str, text: str, pieces: dict[str, str], since: str, until: str) -> str:
    start, end = studio.grid(project).span(since, until, studio.ui().get("playhead"))
    if start is None or end is None:
        raise ToolError("A group needs the stretch where it is heard: `start` and `end`.")
    if not name.strip() or len(text.strip()) < 200:
        raise ToolError("A group needs `item` (its name) and a real `note`: what happens, why it works, what sets it apart, how to redo it step by step.")
    ids: dict[str, str] = {}
    for ref, what in pieces.items():
        ids[tracks.find(project, ref, studio.selected())["id"]] = what
    made = studio.demone.post("/api/saved", {"projectId": project["id"], "name": name, "note": text, "pieces": ids, "start": start, "end": end})
    rows = ", ".join(fmt.quote(q["name"], 40) for q in made["pieces"])
    return f"Saved the group {fmt.quote(made['name'], 60)} ({made['id']}), {fmt.clock(made['start'])}–{fmt.clock(made['end'])}, holding {rows}. It can be found from every project."


def _use_whole(project: dict[str, Any], source: dict[str, Any], how: str, since: str) -> str:
    if how == "sound" and source.get("whole"):
        rows = ", ".join(fmt.quote(f"{source['name']}/{t['name']}", 90) for t in source["project"]["tracks"])
        raise ToolError(f"{fmt.quote(source['name'])} is a group: take the sound one piece at a time ({rows}).")
    at = studio.grid(project).time(since, studio.ui().get("playhead")) if since else None
    made = studio.demone.post("/api/saved/use", {"projectId": project["id"], "how": "copy", "author": "claude", "savedId": source["saved"],
                                                 **({"fromTrack": source["piece"]} if source.get("piece") else {}), **({"at": at} if at is not None else {})})
    new = {t["id"]: t["name"] for t in studio.project(project["id"])["tracks"]}
    rows = ", ".join(f"{fmt.quote(new[i], 40)} {i}" for i in made.get("trackIds") or [made["trackId"]])
    return (f"Added {rows}, at this song's tempo and key. These are only the pieces: the gaps, levels and cuts on what is already there have to be redone here, "
            "as the group's note says (action “study”). Then `listen_back`: if it clashes with these chords, rewrite the parts in the same style.")


def _unsave(ref: str) -> str:
    """Solo se l'ha chiesto l'utente e solo col nome esatto: un nome simile toglierebbe il salvato sbagliato."""
    items, text = studio.demone.get("/api/saved"), fold(ref.strip("«»“” "))
    hits = [s for s in items if s["id"] == ref] or [s for s in items if text and fold(s["name"]) == text]
    if len(hits) != 1:
        rows = "; ".join(f"{fmt.quote(s['name'], 40)} {s['id']} from {fmt.quote(s['projectName'], 30)}" for s in (hits or items)[:20])
        raise ToolError((f"There is more than one: give the id. {rows}" if hits else f"No saved item is called exactly {fmt.quote(ref)}. There are: {rows or 'none'}"))
    if not guard.may_unsave(hits[0]["id"], {s["id"]: s["name"] for s in items}):
        raise ToolError("In chat a saved item is removed only if the user asks for it in their last message, naming it in full and asking nothing else: ask them to confirm with that name.")
    studio.demone.request("DELETE", f"/api/saved/{hits[0]['id']}")
    return f"Removed the bookmark from {fmt.quote(hits[0]['name'])}. The track stays in its project; it can be put back from the dashboard for a month."


def _search(text: str, where: str) -> str:
    items = studio.demone.get("/api/saved")
    if text:
        items = [s for s in items if fold(text) in fold(f"{s['name']} {s['note']} {s.get('instrument') or ''} {s['projectName']} {' '.join(q['name'] for q in s.get('pieces') or [])}")]
    lines = ["Saved:" if items else "Nothing saved" + (f" with {fmt.quote(text)}." if text else ".")]
    for s in items[:40]:
        note = f" · note: {fmt.clean(s['note'], 160, quotes=True)}" if s["note"] else ""
        kind = f"group of {', '.join(fmt.quote(q['name'], 30) for q in s['pieces'])}" if s.get("pieces") else s.get("instrument") or "audio"
        lines.append(f"- {fmt.quote(s['name'], 60)} {s['id']} · {kind} · from {fmt.quote(s['projectName'], 40)}{note}")
    if text or where:
        found = _others(text, where)[:25]
        lines.append("In the other projects:" if found else "Nothing in the other projects.")
        lines += [f"- {fmt.quote(f['track']['name'], 60)} · {f['track'].get('instrument') or 'audio'} · in {fmt.quote(f['project']['name'], 40)}" for f in found]
    return "\n".join(lines) + "\nTo take up its style: action “study”."


def _study_whole(data: dict[str, Any]) -> str:
    """Il testo per intero, la mappa del momento e un rigo per pezzo: le note di un pezzo si chiedono a parte."""
    lines = [f"{fmt.quote(data['name'], 60)}, a group from {fmt.quote(data['projectName'], 60)}. Written by Claude when it was made:",
             *(fmt.clean(row, 4000, quotes=True) for row in data["note"].splitlines() if row.strip()), "", "What it really was like, measured:",
             *(fmt.clean(row, 400, quotes=True) if not row.startswith(" ") else "  " + fmt.clean(row, 400, quotes=True) for row in str(data.get("scena") or "").splitlines()), "",
             f"The pieces (for notes and effects: study “{fmt.clean(data['name'], 60)}/Piece”):"]
    names = {t["id"]: t["name"] for t in data["project"]["tracks"]}
    for t in data["project"]["tracks"]:
        fx = ", ".join(e["type"] for e in t.get("effects") or [])
        note = data["pieces"].get(t["id"], "")
        lines.append(f"- {fmt.quote(names[t['id']], 60)} · {t.get('instrument') or 'audio'} · volume {fmt.db(t.get('gainDb') or 0)}, pan {fmt.pan(t.get('pan') or 0)}{f' · {fx}' if fx else ''}"
                     + (f" · {fmt.clean(note, 600, quotes=True)}" if note else ""))
    return "\n".join(lines)


def _study(source: dict[str, Any]) -> str:
    project, track = source["project"], source["track"]
    names = {t["id"]: t["name"] for t in project["tracks"]}
    lines = [f"{fmt.quote(source['name'], 60)}, from {fmt.quote(source['from'], 60)}: {project['bpm']:g} bpm, {fmt.clean(project.get('key'), 20) or 'unknown key'}, volume {fmt.db(track.get('gainDb') or 0)}, pan {fmt.pan(track.get('pan') or 0)}."]
    if source["note"]:
        lines.append(f"The user's note: {fmt.clean(source['note'], 400, quotes=True)}")
    lines.append(f"Sound: {track.get('instrument') or 'audio'}" + (f" {track['instrumentParams']}" if track.get("instrumentParams") else ""))
    lines += [f"  {effect(e, names)}" for e in track.get("effects") or []]
    if track["kind"] != "midi":
        return "\n".join([*lines, "It is audio: there are no notes to read. You can reuse its effects (how=sound with `onto`) or the whole part (how=copy)."])
    notes = timeline_notes(track, 0.0, None)
    if not notes:
        return "\n".join([*lines, "It has no notes."])
    grid = Grid(project)
    lines += _character(notes, grid)
    # le battute più fitte dicono più di quelle iniziali
    bars = Counter(grid.position(n["start"])[0] for n in notes)
    first = max(bars, key=lambda b: sum(bars.get(b + k, 0) for k in range(8)))
    sample = {**project, "tracks": [track]}
    lines += [f"Chords under the example: {chords_by_bar(project, first, first + 7)}" if project.get("chords") else "",
              "Example (its 8 fullest bars):", describe_notes(sample, track, grid.bar_start(first), grid.bar_start(first + 8))]
    return "\n".join(line for line in lines if line)


def _character(notes: list[dict[str, Any]], grid: Grid) -> list[str]:
    pitches = sorted(n["pitch"] for n in notes)
    starts = Counter(round(n["start"], 2) for n in notes)
    bars = {grid.position(n["start"])[0] for n in notes}
    places = Counter(f"{grid.position(n['start'])[1]:.2f}".rstrip("0").rstrip(".") for n in notes)
    lengths = [n["duration"] / grid.beat for n in notes]
    forces = [n["velocity"] for n in notes]
    low, high = pitches[len(pitches) // 10], pitches[-1 - len(pitches) // 10]
    return [f"Register: mostly {pitch_name(low)}–{pitch_name(high)} (extremes {pitch_name(pitches[0])}–{pitch_name(pitches[-1])}).",
            f"Density: {len(notes) / max(1, len(bars)):.1f} notes per bar, {len(notes) / len(starts):.1f} at once; typical length {statistics.median(lengths):.2g} beats.",
            f"Most used onsets (beat): {', '.join(k for k, _ in places.most_common(8))}.",
            f"Velocity: from {min(forces):.2f} to {max(forces):.2f}, average {statistics.fmean(forces):.2f}."]
