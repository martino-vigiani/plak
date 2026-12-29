"""Remix di due brani."""
from __future__ import annotations

import re
from typing import Any, Literal

import anyio.to_thread

from plak.core.lang import t

from . import fmt, tracks
from .app import tool
from .stdio import Context, ToolError
from .studio import check, pending, studio
from .t_parole import heard, listened, stamp
from .timeline import fold

EXACT = re.compile(r"\s*(?:\d+:\d{1,2}[.,]\d+|\d+[.,]\d+\s*(?:s|sec|seconds?|secondi)?)\s*")     # al centesimo: non si arrotonda alla battuta  # it
# Ciò che dice Claude (in inglese) → ciò che il lavoro `remix` si aspetta. I nomi italiani di prima passano ancora.
TYPES = {"overlay": "sovrapponi", "transition": "passaggio", "alternate": "alterna", "weave": "intreccio", "ideas": "idee", "previews": "prove"}  # it
STYLES = {"smooth": "morbido", "filter": "filtro", "echo": "eco", "bridge": "ponte", "cut": "taglio"}  # it
VOICES = {"alternate": "alterna", "both": "insieme"}  # it
EFFECTS = {"open": "apre", "breathe": "respiro", "build": "salita", "close": "chiude"}  # it
SCENE = ("name", "bars", "base", "drums", "voice", "hook", "effect", "turn")
STARTS = ("base_start", "voice1_start", "voice2_start")
OLD_SCENE = {"nome": "name", "battute": "bars", "batteria": "drums", "voce": "voice", "gancio": "hook", "effetto": "effect", "turno": "turn",  # it
             "base_da": "base_start", "voce1_da": "voice1_start", "voce2_da": "voice2_start"}  # it
OLD_VERSION = {"dopo": "after", "attacca": "then", "battute": "bars", "sposta": "shift", "nome": "name"}  # it


def _english(row: dict[str, Any], old: dict[str, str]) -> dict[str, Any]:
    return {old.get(k, k): v for k, v in row.items()}


def _parts(names: list[str], project: dict[str, Any]) -> list[str]:
    """«voce» → vocals; il nome di una traccia sua → id."""
    out = []
    for name in names:
        named = next((t["id"] for t in project["tracks"] if fold(t["name"]) == fold(name) or t["id"] == name), None)
        role = next((r for r, words in tracks.ROLE_WORDS.items() if fold(name) in words), None)
        out.append(role or named or tracks.find(project, name)["id"])
    return out


def _where(project: dict[str, Any], text: str, *, end: bool, bars: float = 0) -> tuple[float, bool]:
    """(secondi, preciso?). Parole cantate («taglia un dito», anche senza virgolette) → la fine o l'inizio della frase. `bars`: how many will be sung
    from there. Of words sung more than once, the first with enough to sing after them: the start of the chorus, not its
    third line nor the last one of the song."""
    plain = str(text).strip()
    quoted = plain[:1] in "«\"“'" and plain[-1:] in "»\"”'"
    if not quoted:
        try:
            return studio.grid(project).time(plain), bool(EXACT.fullmatch(plain))
        except ToolError:
            if not re.search(r"[a-zà-ù]{2}", plain.lower()):  # it
                raise
    words = plain.strip("«»\"“”' ")
    got = heard(project["id"], find=words)
    hits = got.get("found") or []
    name = fmt.quote(project["name"], 40)
    if not hits or hits[0]["like"] < 0.6:
        near = "; ".join(f"{stamp(h['start'])}-{stamp(h['end'])} {fmt.clean(h['text'], 80, quotes=True)}" for h in hits[:4])
        raise ToolError(f"I don't hear {fmt.quote(words, 80)} in {name}" + (f". Closest: {near}" if near else "") + ". Read the lyrics with `read_lyrics` and use its words, or its times.")
    if bars:
        size, said = bars * studio.grid(project).bar_length, [w["start"] for v in got.get("lines") or [] for w in v["words"]]
        same = {h["start"]: (h, sum(h["start"] <= t < h["start"] + size for t in said)) for h in hits if h["like"] >= hits[0]["like"] - 0.05}
        hits = [h for _, (h, n) in sorted(same.items()) if n >= 0.6 * max(n for _, n in same.values())]
    return hits[0]["end" if end else "start"], True


def _words_in(*points: str) -> bool:
    """Se fra i punti c'è qualcosa che non è un tempo, serve il testo."""
    time = r"\s*(?:[\d:.,\s]+(?:s|sec|seconds?|secondi)?|(?:bars?|battuta|batt\.?|b)\s*[\d.:]+|start|end|here|cursor|playhead|inizio|fine|qui|cursore)\s*"  # it
    return any(p and not re.fullmatch(time, str(p), re.I) for p in points)


def _versions(a: dict[str, Any], b: dict[str, Any], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for i, row in enumerate(rows):
        r = _english(row, OLD_VERSION)
        after, then = str(r.get("after") or ""), str(r.get("then") or "")
        if not after or not then:
            raise ToolError(f"Version {i + 1}: it needs `after` (the end, in the first song) and `then` (the start, in the second).")
        out.append({"voiceOut": _where(a, after, end=True)[0], "voiceIn": _where(b, then, end=False)[0], "bars": int(r.get("bars") or 8),
                    "nudge": int(r.get("shift") or 0), "name": str(r.get("name") or f"{i + 1}. {fmt.clean(after, 14)} / {fmt.clean(then, 14)}")})
    return out


def _by_rhyme(a: dict[str, Any], b: dict[str, Any]) -> list[dict[str, Any]]:
    """Senza indicazioni: le rime migliori, in punti lontani fra loro, con abbastanza musica prima e dopo."""
    from plak.music import lyrics

    found, out = lyrics.rhymes(heard(a["id"])["lines"], heard(b["id"])["lines"], limit=60), []
    room = 8 * studio.grid(b).bar_length
    for r in found:
        end, start = r["first"]["end"], r["second"]["start"]
        if end < room or start > b["duration"] - room or any(abs(end - v["voiceOut"]) < 10 or abs(start - v["voiceIn"]) < 5 for v in out):
            continue
        out.append({"voiceOut": end, "voiceIn": start, "bars": 8, "name": t("{n}. rhyme in -{sound}", n=len(out) + 1, sound=r["sound"])})
        if len(out) == 3:
            return out
    if not out:
        raise ToolError("No rhymes clear enough to try on my own: read both lyrics with `read_lyrics` and give `versions`.")
    return out


def _scenes(a: dict[str, Any], b: dict[str, Any], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for i, given in enumerate(rows):
        r = _english(given, OLD_SCENE)
        wrong = set(r) - {*SCENE, *STARTS}
        if wrong:
            raise ToolError(f"Scene {i + 1}: unknown {', '.join(sorted(wrong))}. See `read_guide(\"usage\", part=\"remix\")`.")
        row = {k: v for k, v in r.items() if k in SCENE}
        for key, values in (("voice", VOICES), ("effect", EFFECTS)):
            if isinstance(row.get(key), str):
                row[key] = values.get(row[key], row[key])
        if r.get("base_start"):
            row["baseAt"] = _where(b if str(r.get("base")) == "2" else a, r["base_start"], end=False)[0]
        voices = {n: _where(p, r[f"voice{n}_start"], end=False, bars=float(r.get("bars") or 8))[0] for n, p in (("1", a), ("2", b)) if r.get(f"voice{n}_start")}
        out.append({**row, **({"voiceAt": voices} if voices else {})})
    return out


@tool("remix_songs")
async def remix(ctx: Context, second: str = "", first: str = "", type: Literal["overlay", "transition", "alternate", "weave", "ideas", "previews", "report"] = "overlay",
                from_second: list[str] | None = None, style: Literal["smooth", "filter", "echo", "bridge", "cut"] = "smooth",
                bars: int = 0, first_point: str = "", second_point: str = "", shift: int = 0, versions: list[dict[str, Any]] | None = None,
                scenes: list[dict[str, Any]] | None = None, bpm: float = 0, semitones: int | None = None, name: str = "") -> str:
    """Joins two songs already imported and separated into a NEW project (the originals stay): aligns tempo, bars, key and loudness. Empty `first` = the open one. To touch up a remix already made: `join_phrases` (voices), `dissolve_beats` (backing tracks).

    type:
    - overlay: backing of the first + `from_second` (“vocals”, or track names).
    - transition: from the first you arrive at the second. With sung words at the points (“cut a finger” → “heading out”) the first voice ends there, the second comes in right after, the backings dissolve. Without words: `style` (bridge = drums only).
    - previews: 1-5 short transitions one after another, for the user to pick by ear. versions: [{after, then, bars?, shift?, name?}]; empty = the best rhymes.
    - weave: a real remix, for “a remix” with no other word: in every scene one singer, whole verses, over the other's backing, with both melodies together, fitted to the same chords and levelled. It comes back already measured, joints listened to. Plans the scenes itself; to set them, `scenes`: [{name, bars, base, drums, voice, effect, base_start, voice1_start, voice2_start}]; base 1 or 2, drums 1, 2, both or empty, voice 1, 2, alternate, both; effect open, breathe, build, close; starts: sung words or a time in that song (more in read_guide("usage", part="remix")).
    - alternate: one piece each, `bars` long.
    - ideas: creates nothing: similar melodies, clean verses, rhymes. Without `second`: which of the user's other songs fit, by tempo and key.
    - report: how mixed a remix already made (`first`) is, or if it is one song after the other. If the track names don't say the song, `from_second` = those of the second.
    first_point / second_point: a time, a section or sung words. Empty = decided from the chords. shift: the second comes in that many beats earlier (-) or later (+): for “a bit earlier”, “a bit later”.
    bars: transition length, 8 if empty. semitones: for the second, empty = automatic."""
    if type == "report":
        return await _report(ctx, first, from_second)
    if not second:
        if type == "ideas":
            return await anyio.to_thread.run_sync(_candidates, first)
        raise ToolError("Give `second`. To choose it among the user's songs: type “ideas” without `second`.")
    mode = TYPES[type]

    def prepare() -> tuple[dict[str, Any], dict[str, Any]]:
        studio.demone.ensure()
        a, b = studio.project(first), studio.project(second)
        if a["id"] == b["id"]:
            raise ToolError("Two different songs are needed: give `first` too, or import the second with `import_song`.")
        return a, b

    a, b = await anyio.to_thread.run_sync(prepare)
    asked = [first_point, second_point, *(str(_english(v, OLD_VERSION).get(k) or "") for v in versions or [] for k in ("after", "then")),
             *(str(_english(s, OLD_SCENE).get(k) or "") for s in scenes or [] for k in STARTS)]
    if type in ("ideas", "previews", "weave") or _sung([a, b], asked):
        strict = type == "previews" or _sung([a, b], asked)
        if waiting := await listened(ctx, [a["id"], b["id"]], strict=strict):
            return waiting

    def build() -> dict[str, Any]:
        params: dict[str, Any] = {"first": a["id"], "second": b["id"], "mode": mode, "style": STYLES[style]}
        if from_second:
            params["take"] = _parts(from_second, b)
        if type == "previews":
            params["versions"] = _versions(a, b, versions) if versions else _by_rhyme(a, b)
        elif type == "weave" and scenes:
            params["scenes"] = _scenes(a, b, scenes)
        elif first_point or second_point:
            points = [_where(p, where, end=end) if where else None for p, where, end in ((a, first_point, True), (b, second_point, False))]
            if type == "transition" and any(x and x[1] for x in points):
                if None in points:
                    raise ToolError("To switch on a word both points are needed: where the first ends and where the second comes in.")
                params["voiceOut"], params["voiceIn"], params["nudge"] = points[0][0], points[1][0], shift
            else:
                params.update({k: x[0] for k, x in zip(("outAt", "inAt"), points) if x})
        for key, value in (("bars", bars), ("bpm", bpm), ("name", name)):
            if value:
                params[key] = value
        if semitones is not None:
            params["semitones"] = semitones
        return params

    params = await anyio.to_thread.run_sync(build)
    job = await anyio.to_thread.run_sync(studio.start_job, "remix", params, None)
    job = await studio.follow(ctx, job["id"])
    check(job)
    if job["status"] != "done":
        return pending(job)
    if type == "ideas":
        return await anyio.to_thread.run_sync(_ideas, a, b, job["result"])
    return await anyio.to_thread.run_sync(_made, job["result"])


def _sung(projects: list[dict[str, Any]], points: list[str]) -> bool:
    """Se qualche punto è una frase cantata: non un tempo e non una sezione di nessuno dei due."""
    return any(p and _words_in(p) and not any(studio.grid(x).sections(p) for x in projects) for p in points)


def _ideas(a: dict[str, Any], b: dict[str, Any], r: dict[str, Any]) -> str:
    from plak.music import lyrics

    one, two = fmt.quote(a["name"], 40), fmt.quote(b["name"], 40)
    spot = lambda x: f"{stamp(x['at'])}{' ' + fmt.clean(x['section'], 20) if x['section'] else ''}"  # noqa: E731
    lines = [f"{one} (1) and {two} (2) at {fmt.num(r['bpm'])} bpm, the second at {r['semitones']:+d} semitones" + (" (same notes)." if r["distance"] == 0 else " (close keys)." if r["distance"] == 1 else ".")]
    lines.append("Melodies that resemble each other, to lock one backing onto the other (above 30% it is clearly heard):")
    lines += [f"- {round(p['like'] * 100)}%: 1 at {spot(p['first'])} ↔ 2 at {spot(p['second'])}" for p in r["pairs"]] or ["- none"]
    for n, own in enumerate(r["voices"], 1):
        clean = [v for v in own if v["clean"] and v["sung"] > 0.6]
        lines.append(f"Verses of {n} that start and end clean: " + (", ".join(spot(v) for v in clean[:10]) or "none for sure"))
    rhymes = lyrics.rhymes(heard(a["id"])["lines"], heard(b["id"])["lines"], 6)
    if rhymes:
        lines.append("Rhymes from one lyric to the other:")
        lines += [f"- “-{x['sound']}”: 1 {stamp(x['first']['end'])} {fmt.clean(x['first']['text'], 70, quotes=True)} ↔ 2 {stamp(x['second']['start'])} {fmt.clean(x['second']['text'], 70, quotes=True)}" for x in rhymes]
    return "\n".join(lines) + "\nThen: `remix_songs` type “weave” (also with your own `scenes`), or “previews” to let the user hear several transitions."


UNDER = -3              # dB against the backing: a voice that stays there is not understood
CLOSE, FAR = 12, 4       # % of tempo change that still sounds natural; semitones a voice can move


def _move(a: str, b: str) -> int | None:
    """The fewest semitones that bring `b` on the notes of `a`, or all but one (as `remix/match.py`, which would load numpy here)."""
    from plak.music.theory import parse_key, scale_pcs

    if not parse_key(a) or not parse_key(b):
        return None
    one, two = set(scale_pcs(a)), scale_pcs(b)
    return min((s for s in range(-6, 7) if len(one & {(x + s) % 12 for x in two}) >= 6), key=abs)


def _candidates(first: str) -> str:
    """The user's other songs, the ones that fit best first: tempo change (80 on 160 counts as the same) and semitones to share the notes."""
    studio.demone.ensure()
    a = studio.project(first)
    rows, off = [], []
    source = lambda p: (p.get("source") or {}).get("url") or p["name"]  # noqa: E731
    seen = {source(a)}
    for p in sorted(studio.summaries(), key=lambda p: bool(p.get("parent"))):
        if p["id"] == a["id"] or p.get("parent") or source(p) in seen or not p.get("trackCount") or not p.get("bpm") or re.search(r" (?:×|→) ", p["name"]):
            continue        # forks and remixes repeat a song that is already in the list
        seen.add(source(p))
        tempo = min((a["bpm"] / p["bpm"] / k * 100 - 100 for k in (0.5, 1, 2)), key=abs)
        move = _move(a.get("key") or "", p.get("key") or "")
        if len({x["name"].split(" · ", 1)[1] for x in studio.project(p["id"])["tracks"] if " · " in x["name"]}) > 1:
            continue        # a remix under another name: its tracks say which song they come from
        text = (f"{fmt.quote(p['name'], 60)} {p['id']}: {fmt.num(p['bpm'])} bpm, {fmt.clean(p.get('key') or 'key unknown', 16)}: "
                f"{'same tempo' if abs(tempo) < 0.5 else f'{abs(tempo):.0f}% ' + ('faster' if tempo > 0 else 'slower')}"
                + (", key fits" if move == 0 else f", {move:+d} semitones" if move is not None else "") + ("" if p["trackCount"] > 1 else ", still to separate"))
        fits = abs(tempo) <= CLOSE and abs(move or 0) <= FAR
        (rows if fits else off).append((abs(tempo) + 3 * abs(move or 0), text))
    head = f"To go with {fmt.quote(a['name'], 60)} ({fmt.num(a['bpm'])} bpm, {a.get('key') or 'key unknown'}), the second song changed to match it:"
    if not rows and not off:
        return "There is no other song in Plak: ask which one, or look for one with `find_songs`."
    listed = lambda items: "\n".join(f"- {x}" for _, x in sorted(items)[:6])  # noqa: E731
    if not rows:
        return f"None of the user's songs fits (tempo within {CLOSE}% and at most {FAR} semitones). The least far:\n{listed(off)}\nTell them, and ask before forcing one; `find_songs` looks outside Plak."
    return f"{head}\n{listed(rows)}" + (f"\nToo far in tempo or key: {len(off)}." if off else "")


async def _report(ctx: Context, first: str, names: list[str] | None) -> str:
    def start() -> dict[str, Any]:
        studio.demone.ensure()
        p = studio.project(first)
        return studio.start_job("remix.report", {"second": [tracks.find(p, x)["id"] for x in names or []]}, p["id"])

    job = await studio.follow(ctx, (await anyio.to_thread.run_sync(start))["id"])
    check(job)
    return pending(job) if job["status"] != "done" else mixed(job["result"].get("mixture")) or "The two songs can't be told apart here: give `from_second`, the tracks of the second one."


def mixed(m: dict[str, Any] | None) -> str:
    """Is it a remix? In numbers, and what to do when it is not."""
    if not m:
        return ""
    share = lambda x: f"{round(100 * x)}%"  # noqa: E731
    names = [fmt.quote(n, 30) if n else f"the {nth} song" for n, nth in zip(m["songs"], ("first", "second"))]     # in the order of the tracks: not the 1 and 2 of the scenes
    over = [f"{names[i]} sings over the backing of {names[1 - i]} for {share(m['over'][i])} of its lines" for i in (0, 1) if m["sung"][i]]
    said = (f"How mixed it is: the two backings play together {share(m['together'])} of the time; {'; '.join(over) or 'nobody sings'}; the voice changes {m['changes']} times"
            + (f", {m['whole']} turns out of {m['turns']} are whole verses" if m["turns"] else "") + ".")
    if m["kind"] == "queue":
        said += (" It is ONE SONG AFTER THE OTHER: fine only if they asked for just a transition. For a remix, before answering: a whole verse of one over the other's backing "
                 "(type “weave”, or `scenes` with base 1 and voice 2), or the backings dissolving over 8-16 bars (`dissolve_beats`).")
    elif m["kind"] == "ping-pong":
        said += f" The voices swap too often, usually every {fmt.num(m['bars'])} bars: unless they asked for it, give each one whole verses (`scenes` with voice 1 or 2 for 8-16 bars)."
    return said


def _made(result: dict[str, Any]) -> str:
    pid = result["projectId"]
    studio.open(pid)
    project = studio.project(pid)
    grid = studio.grid(project)
    shift, tempo = result["semitones"], result["tempo"]
    said = [f"{fmt.num(result['bpm'])} bpm", f"the second {'faster' if tempo > 0 else 'slower'} by {fmt.num(abs(tempo))}%" if abs(tempo) >= 0.1 else "same tempo",
            f"the second shifted by {shift:+d} semitones" if shift else "keys already compatible" if result.get("distance") in (0, 1) else "keys left as they were"]
    rows = "\n".join(f"- {fmt.quote(x['name'], 50)} {x['id']}{' (muted)' if x['mute'] else ''}" for x in project["tracks"])
    notes = "".join(f"\nWarning: {fmt.clean(n, 160, quotes=True)}." for n in result.get("notes") or [])
    if (result.get("distance") or 0) > 1:
        notes += "\nWarning: the keys stay far apart, listen for clashes."
    head = f"Created {fmt.quote(project['name'], 60)} {pid}, and you now work on it: {', '.join(said)}."
    notes += "\n" + how if (how := mixed(result.get("mixture"))) else ""
    if result.get("versions"):
        tries = "\n".join(f"- {fmt.clean(v['name'], 40)}: from {stamp(v['start'])}, they meet at {stamp(v['meet'])}, {_gap(v['gap'])}" for v in result["versions"])
        return (f"{head} Versions to compare, one after another:\n{tries}{notes}\n"
                "Play them to the user and ask which to keep; then `remix_songs` type “transition” with those points makes the whole song.")
    if acts := result.get("scenes"):
        from .t_verifica import told

        who = ", ".join(f"{i} = {fmt.quote(n, 30)}" for i, n in enumerate(result.get("songs") or [], 1)) or "1 and 2 = the two songs"
        heard = {round(f["start"], 1): f for f in result.get("fronts") or []}
        shown = "\n".join(_scene(x, heard.get(round(x["start"], 1), {}), 240 / result["bpm"]) for x in acts)
        checked = "\n" + told(project, result["joints"], result.get("left")) if result.get("joints") else ""
        buried = [x for x in acts if x["voices"] and heard.get(round(x["start"], 1), {}).get("voice", 0) <= UNDER]
        checked += "".join(f"\n- [medium] {stamp(x['start'])}: for the whole scene the voice stays {-heard[round(x['start'], 1)]['voice']:.0f} dB under the backing. "
                           "Fix: another verse with `scenes`, or `mix_tracks` with the backing lower there." for x in buried)
        return (f"{head} Running order ({who}; times after “from” are in their own song):\n{shown}{notes}{checked}\n"
                "All of this is already measured and listened to: don't do it again. To touch it up: volumes `mix_tracks`, a voice `join_phrases` or `edit_clips`, then `check_transition` on that point. "
                f"Redo it with `scenes` only to change who does what.\n{rows}")
    bar = grid.label(result["meet"])
    if "gap" in result:
        return (f"{head} The voice switches at {stamp(result['meet'])} (bar {bar}), {_gap(result['gap'])}.{notes}\n{rows}\n"
                "“Earlier” or “later”: redo with `shift` (-2 / +2 beats).")
    return (f"{head} The two songs meet at bar {bar}.{notes}\n{rows}\n"
            "The muted parts are ready to switch back on. If the point is not convincing redo with `first_point`/`second_point`.")


def _scene(s: dict[str, Any], heard: dict[str, Any], bar: float) -> str:
    """One scene in a line: who plays, what is laid over it, what is sung, how it sits. In its last bar a voice that dies away is not one that is covered."""
    base, hook = s["base"], s.get("hook")
    said = f"- {stamp(s['start'])} {fmt.clean(s['name'], 30)}, {s['bars']} bars: backing {f'{base['song']} from {stamp(max(0, base['at']))}' if base else 'none'}"
    if hook:
        moved = f", moved by {', '.join(f'{x:+d}' for x in hook['moved'])} semitones in places" if hook["moved"] else ""
        said += f" + melody of {hook['song']}, fitted to its chords ({round(hook['fit'] * 100)}%{moved})"
    elif "bare" in s:
        said += " alone: no part of the other melody sits on these chords" + (f" (the one before fades out under the first {fmt.num(s['bare'])} bars)" if s["bare"] else "")
    if "bassOf" in s:
        said += f"; its song has no bass: {f'the one of {s['bassOf']} follows its chords' if s['bassOf'] else 'none here, no part of the other one follows its chords'}"
    if s.get("drumsOf"):
        said += f"; drums of {s['drumsOf']} only, the two sets do not land together"
    voices = s["voices"][:6]
    said += "; " + " / ".join(f"{v['song']} sings {fmt.quote(v['words'], 120)} from {stamp(v['at'])}" for v in voices) if voices else "; no voice"
    if s.get("choir"):
        said += " (at the same time: the pauses of 1 have no room for the line you asked of 2)"
    if voices and "voice" in heard:
        said += f"; voice {heard['voice']:+.0f} dB over the backing" + (f", {heard['worst']:+.0f} at {stamp(heard['worstAt'])}" if heard["worst"] < min(-5, heard["voice"] - 2) and heard["worstAt"] < s["start"] + (s["bars"] - 1) * bar else "")
    for what, want, got, lost in s.get("asked") or []:
        said += f"; you asked {what} from {stamp(want)}: " + (
            "it found no room" if got is None else f"it starts at {stamp(got)}" + (f", WITHOUT {fmt.quote(lost, 80)}: no room for it here" if lost else ", the nearest bar it can start from" if what == "base" else ""))
    return said + "."


def _gap(seconds: float) -> str:
    return "one voice right after the other" if seconds < 0.15 else f"{fmt.num(seconds, 1)} s of breath between the two voices"
