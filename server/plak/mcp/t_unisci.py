"""Unire bene: sciogliere una base nell'altra, attaccare una voce all'altra, controllare ciò che l'utente ha chiesto."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import anyio.to_thread

from . import fmt, tracks
from .app import tool
from .stdio import Context, ToolError
from .studio import check, pending, studio
from .t_parole import stamp

# Ciò che dice Claude (in inglese) → ciò che i lavori si aspettano.
CURVES = {"smooth": "dolce", "straight": "dritta"}  # it
WAYS = {"rises": "cresce", "falls": "cala", "silent": "tace", "plays": "suona", "steady": "costante", "louder": "louder", "quieter": "quieter"}  # it
EVERYTHING = ("everything", "all", "the mix", "the whole mix", "whole mix")
# tipo detto da Claude: (tipo del lavoro, campi che servono, campi in più), ognuno {nome inglese: nome del lavoro}
EXPECTED = {
    "follows": ("segue", {"after": "prima", "then": "poi"}, {"within": "entro"}),  # it
    "heard": ("si_sente", {"text": "testo"}, {"start": "da", "end": "a"}),  # it
    "not_heard": ("non_si_sente", {"text": "testo"}, {"start": "da", "end": "a"}),  # it
    "level": ("livello", {"what": "cosa", "start": "da", "end": "a", "how": "come"}, {"at_least": "almeno"}),  # it
    "together": ("insieme", {"one": "uno", "other": "altro", "start": "da", "end": "a"}, {}),  # it
    "same": ("uguale", {}, {"start": "da", "end": "a", "tracks": "tracce"}),  # it
    "code": ("codice", {"text": "testo", "code": "codice"}, {}),  # it
}



async def _run(ctx: Context, kind: str, params: Any) -> str:
    """`params`: dal progetto agli argomenti del lavoro."""
    def start() -> dict[str, Any]:
        studio.demone.ensure()
        project = studio.project(params.ref)
        return studio.start_job(kind, params(project), project["id"])

    job = await studio.follow(ctx, (await anyio.to_thread.run_sync(start))["id"])
    check(job)
    return await anyio.to_thread.run_sync(show, job) if job["status"] == "done" else pending(job)


def _for(ref: str):
    """Segna di quale progetto si parla."""
    def tag(fn):
        fn.ref = ref
        return fn
    return tag


@tool("dissolve_beats")
async def dissolvi(ctx: Context, from_beat: str, to_beat: str, start: str, full: str, back: str = "", end: str = "", hold_db: float | None = None,
                   curve: Literal["smooth", "straight"] = "smooth", filter: bool = True, swap_bass: str = "", together: float | None = None, project: str = "") -> str:
    """Dissolves one backing track into the other inside a project that already has both (a remix): the first leaves while the second comes in, and the voices are not touched. Applies it, measures bar by bar and says whether the fade is really heard. For voices there is `join_phrases`.

    from_beat / to_beat: the song's name in the remix (“Old Fashion”), or tracks separated by commas. start: where the second begins to come in; full: where the first is gone. To be noticeable it takes 4-8 bars; under 2 it is a hard cut.
    back / end: to return to the first backing, where the return begins and ends. hold_db: how much of the first stays underneath (-12); empty = it disappears.
    together: for how many seconds the two backings must be heard on equal terms (“no break”: 6-10); the stretch from `start` to `full` must be more than a quarter longer than that.
    filter: the second opens from dull to full while it comes in. The basses swap over one bar, in the middle or at `swap_bass`.
    Replaces the fades already there, including those of `remix_songs`, and lengthens cut clips."""
    @_for(project)
    def params(found: dict[str, Any]) -> dict[str, Any]:
        grid, head = studio.grid(found), studio.ui().get("playhead")
        out: dict[str, Any] = {"first": from_beat, "second": to_beat, "curve": CURVES[curve], "sweep": filter}
        for key, value in (("start", start), ("full", full), ("back", back), ("end", end), ("swap", swap_bass)):
            if value:
                out[key] = grid.time(value, head)
        if hold_db is not None:
            out["keep"] = hold_db
        if together:
            out["together"] = max(0.0, min(together, 120.0))
        return out

    return await _run(ctx, "dissolve", params)


@tool("join_phrases")
async def attacca(ctx: Context, after: str = "", then: str = "", until: str = "", breath: float | None = None, first_voice: str = "", second_voice: str = "",
                  carry_beat: bool = True, project: str = "") -> str:
    """One voice finishes a word and another starts its own right away: after “cut a finger” → “heading out”. For two voices already in the same project (a remix). Moves the second staying in time, removes what overlaps, listens again on a copy and applies only if it is understandable. If the second voice has its backing under it, the backing follows. Dissolve the backings afterwards, with `dissolve_beats`.

    after: the last words of the first voice, as sung; then: the first words of the second. Both empty = proposes pairs that rhyme. until: where the second stops (empty = goes on as it was).
    breath: minimum seconds between the two (empty = as close as the beat allows). carry_beat: false = only the voice moves. first_voice / second_voice: the track, if the same words are in several voices."""
    if bool(after) != bool(then):
        raise ToolError("Both are needed: the words that end (`after`) and the ones that start (`then`). With neither, I propose pairs.")

    @_for(project)
    def params(found: dict[str, Any]) -> dict[str, Any]:
        clean = lambda x: x.strip("«»\"“”' ")  # noqa: E731
        out: dict[str, Any] = {"first": clean(after), "then": clean(then), "until": clean(until), "band": carry_beat}
        for key, ref in (("voice_first", first_voice), ("voice_then", second_voice)):
            if ref:
                out[key] = tracks.find(found, ref, studio.selected())["id"]
        if breath is not None:
            out["breath"] = max(0.0, min(breath, 10.0))
        return out

    return await _run(ctx, "join", params)


@tool("check_request")
async def richiesta(ctx: Context, action: Literal["set", "check"] = "check", request: str = "", expected: list[dict[str, Any]] | None = None, project: str = "") -> str:
    """Checks that the result is what the user asked for, not just that it sounds clean. `set` before touching anything: the request in their words and the measurable expectations; it says how things are now and which expectations prove nothing. `check` when the work is done, once the changes have gone through: measures and listens again point by point.

    Use it for requests with a precise spot, some words, a before and after, or something that must not change. expected, 1 to 12, about what must be heard and not the steps you will take:
    - {type:"follows", after:"cut a finger", then:"heading out", within:1}: the second words come right after the first (within: seconds)
    - {type:"heard"|"not_heard", text, start?, end?}: sung words
    - {type:"level", what, start, end, how, at_least?}: a track, a song of the remix or “everything”. how: "louder"|"quieter" than before the work (1 dB or more; at_least changes it); "rises"|"falls" from the start of the stretch to its end (3 dB, at_least); "steady" (within 4 dB, at_least); "silent" (under -50 dB); "plays" (over -45 dB for 80% of it: only that there is sound, not that it is good)
    - {type:"together", one, other, start, end}: two backings or tracks are heard together for at least half the stretch
    - {type:"same", start?, end?, tracks?}: notes, clips, volumes and effects there are as before the user's message
    - {type:"code", text, code}: Python as in `run_code`; the last line is True if fine, or [True, numbers]
    In a new project (a remix just made) set it there."""
    if action == "set" and not expected:
        raise ToolError("To set it, give `expected`, and `request` in the user's words.")
    rows = [_expectation(e, i) for i, e in enumerate(expected or [], 1)] if action == "set" else []
    if len(rows) > 12:
        raise ToolError("Give 1 to 12 expectations.")

    @_for(project)
    def params(found: dict[str, Any]) -> dict[str, Any]:
        return {"action": "fissa", "request": request, "expects": rows, **({"since": told} if (told := _told()) else {})} if action == "set" else {"action": "controlla"}  # it

    return await _run(ctx, "request.check", params)


def _told() -> float | None:
    """When the user's last message arrived: the chat writes it down then (`agent/claude.py`, `tell`)."""
    try:
        return Path(os.environ["PLAK_CHAT_TESTO"]).stat().st_mtime
    except (KeyError, OSError):
        return None


def _expectation(e: dict[str, Any], number: int) -> dict[str, Any]:
    """Un'attesa coi nomi che il lavoro conosce. Una scritta coi nomi di prima passa com'è: la controlla il lavoro."""
    if "tipo" in e:
        return e
    kind = e.get("type")
    if kind not in EXPECTED:
        raise ToolError(f"Expectation {number}: `type` is one of {', '.join(EXPECTED)}.")
    internal, need, more = EXPECTED[kind]
    given = {k: v for k, v in e.items() if k != "type" and v not in (None, "")}
    if lost := [k for k in need if k not in given]:
        raise ToolError(f"Expectation {number} ({kind}): missing {', '.join(lost)}.")
    if odd := [k for k in given if k not in need and k not in more]:
        raise ToolError(f"Expectation {number} ({kind}): unknown {', '.join(sorted(odd))}.")
    if kind == "level":
        if given["how"] not in WAYS:
            raise ToolError(f"Expectation {number}: `how` is one of {', '.join(WAYS)}.")
        given["how"] = WAYS[given["how"]]
        if str(given["what"]).strip().lower() in EVERYTHING:
            given["what"] = "tutto"  # it
    names = {**need, **more}
    return {"tipo": internal, **{names[k]: v for k, v in given.items()}}  # it


# --- le risposte ---

def show(job: dict[str, Any]) -> str:
    return {"dissolve": _blend, "join": _join, "request.check": _asked}[job["type"]](job["result"], job["projectId"])


def _blend(r: dict[str, Any], pid: str) -> str:
    grid = studio.grid(studio.project(pid))
    when = lambda t: f"{stamp(t)} (b{grid.label(t)})"  # noqa: E731
    last = r["end"] if r.get("end") is not None else r["full"]
    lines = [f"Fade {'redone' if r['again'] else 'done'}: from {when(r['start'])} to {when(r['full'])}" + (f", return from {when(r['back'])} to {when(last)}" if r.get("back") is not None else "") + ".",
             f"Goes out: {', '.join(r['first'])}. Comes in: {', '.join(r['second'])}.", "Bar: first backing | second | everything (dB)"]
    lines += [f"b{grid.label(x['start'])}: {x['a']:.0f} | {x['b']:.0f} | {x['mix']:.0f}" for x in r["rows"][:40]]
    lines.append(f"They are heard together for {fmt.num(r['together'], 1)} s; the total swings by {fmt.num(r['swing'], 1)} dB.")
    if r.get("wanted") and r["together"] < 0.8 * r["wanted"]:
        lines.append(f"Warning: {fmt.num(r['wanted'], 1)} s were needed. One backing is much quieter than the other: look at the columns and even it out with `mix_tracks`.")
    elif not r.get("wanted") and r["together"] < 2 * grid.bar_length:
        lines.append("Warning: that is little, by ear it sounds like a hard cut. Redo it with `together` (seconds) and a longer stretch.")
    if r["swing"] > 6:
        lines.append("Warning: the level changes a lot along the stretch. Check whether one backing is quieter to begin with and even it out with `mix_tracks`.")
    lines += [f"Note: {fmt.clean(n, 200, quotes=True)}." for n in r["notes"]]
    link = f"plak:{stamp(max(0, r['start'] - 4))}-{stamp(last + 4)}"
    return "\n".join([*lines, f"To play it to the user: `{link}`; backings only: `{link}?solo={','.join(r['ids'])}`."])


def _join(r: dict[str, Any], pid: str) -> str:
    if "pairs" in r:
        rows = [f"- {fmt.clean(x['a'], 40)} {stamp(x['first']['end'])} {fmt.clean(x['first']['text'], 80, quotes=True)} → {fmt.clean(x['b'], 40)} {stamp(x['second']['start'])} {fmt.clean(x['second']['text'], 80, quotes=True)} (rhyme in -{x['sound']})"
                for x in r["pairs"]]
        return "\n".join(["Pairs that can lock together (end of the first voice → start of the second):", *rows]) if rows else "I find no clear rhymes between the two voices: read the lyrics with `read_lyrics` and pick the words yourself."
    one, two = fmt.quote(r["first"], 60), fmt.quote(r["then"], 60)
    if not r["applied"]:
        return (f"Not applied: tried on a copy, {fmt.clean(r['seen']['why'], 200, quotes=True)}. What is heard there: {fmt.quote(r['seen'].get('heard') or 'nothing', 300)}. "
                "Try `breath` 0.2, one word more or less, or another pair (with no arguments I propose some).")
    grid = studio.grid(studio.project(pid))
    lines = [f"Done and listened again: {one} ends at {stamp(r['end'])}, after {fmt.num(max(0.0, r['gap']), 2)} s {two} comes in at {stamp(r['start'])} (b{grid.label(r['start'])}); it sings until {stamp(r['stop'])}.",
             f"What is heard: {fmt.quote(r['seen']['heard'], 300)}."]
    if r.get("restored"):
        lines.append(f"{one} had been cut away: brought back by lengthening its clip.")
    if abs(r["beats"]) > 0.01:
        lines.append(f"The second voice moved by {fmt.num(r['beats'], 2)} beats ({r['step']})" + (f" and its backing with it: {', '.join(r['band'])}." if r.get("band") else
                     f". The backing stayed where it was: {r['stays']}." if r.get("stays") else ": if its backing plays under there, listen that the chords still agree."))
        if r.get("band") and not r["square"]:
            lines.append("These are not whole bars: where they play together, the downbeats of the two backings do not fall together. Listen to the passage; if it clashes, keep short the stretch where the drums overlap.")
    lines += [f"Removed from {fmt.quote(x['track'], 40)} because it overlapped: {fmt.quote(x['text'], 160)}." for x in r["removed"]]
    if not r["exact"]:
        lines.append("Warning: for one of the two words the edge is the one in the lyrics, not in the sound: listen to the entrance.")
    return "\n".join([*lines, f"To play it to the user: `plak:{stamp(max(0, r['end'] - 4))}-{stamp(r['start'] + 4)}`."])


def _asked(r: dict[str, Any], pid: str) -> str:
    def row(x: dict[str, Any], sign: str = "") -> str:
        return f"{sign or ('✓' if x['ok'] else '✗')} {fmt.clean(x['text'], 200)}: {fmt.clean(x['saw'], 400)}" + (f" [{fmt.clean(x['note'], 240)}]" if x.get("note") else "")

    rows, held = r["rows"], r.get("held", [])
    if r["action"] != "fissa":  # it
        bad = sum(not x["ok"] for x in rows)
        head = "The song was still changing while this was measured, so it proves nothing: check again when the other work is over." if r.get("late") else "All as asked." if not bad else f"{bad} of {len(rows)} {'does' if bad == 1 else 'do'} not hold: fix and check again. If it cannot be done, tell the user in plain words."
        lines = [f"Request: {fmt.quote(r['request'], 300)}. {head}", *map(row, rows)]
        if lost := [x for x in held if not x["ok"]]:
            lines += ["Asked in earlier messages and not true now. If this request does not undo them, put them back or tell the user:", *(row(x) + ("" if x["was"] else " (it was not met before either)") for x in lost)]
        elif held and not r.get("late"):
            lines.append(f"Earlier requests still hold ({len(held)}).")
        return "\n".join(lines)
    part = {k: [x for x in rows if x["state"] == k] for k in ("reach", "done", "keep", "broken")}
    lines = ["Request set. How things are now:"]
    for key, title, sign in (("reach", "To achieve (✗ is normal now):", ""), ("done", "Already true: they only show that nothing gets lost. One that is what the user asked for does not measure it: change it.", ""),
                             ("keep", "To keep, compared at the end with the song as it was when the user wrote:", "="), ("broken", "Cannot be measured as written: correct them and set again, unless they are about something you are still to make.", "✗")):
        if part[key]:
            lines += [title, *(f"= {fmt.clean(x['text'], 200)}" if key == "keep" else row(x, sign) for x in part[key])]
    if not part["reach"] and not part["broken"] and not r.get("born"):       # in a song made for this request the work is done already
        lines.append("Warning: nothing here is still to achieve, so a “check” would pass with no work done. Add what will be different when they have what they asked for.")
    elif part["reach"] and all(x["sound"] for x in part["reach"]):
        lines.append("Warning: “plays” only proves there is sound. Add what makes it what they asked for: where it is silent, how loud against the rest, which notes or chords.")
    if r.get("early"):
        lines.append(f"Warning: already changed since their message ({', '.join(fmt.quote(x, 40) for x in r['early'][-3:])}): what is ✓ may be your own work, and “to keep” looks at the song before that.")
    if held:
        lines.append(f"From earlier requests, checked too: {fmt.clean('; '.join(x['text'] for x in held), 400)}.")
    return "\n".join([*lines, "When the work is done: action “check”."])
