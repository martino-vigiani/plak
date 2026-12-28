"""Le parole cantate: leggerle coi tempi, cercarle, trovare rime con un altro brano."""
from __future__ import annotations

from typing import Any

import anyio.to_thread

from . import fmt, tracks
from .app import tool
from .stdio import Context, ToolError
from .studio import check, pending, studio
from .timeline import Grid


def heard(pid: str, track: str = "", find: str = "") -> dict[str, Any]:
    return studio.demone.get(f"/api/projects/{pid}/words", params={k: v for k, v in (("track", track), ("find", find)) if v})


def stamp(seconds: float) -> str:
    return f"{int(seconds // 60)}:{seconds % 60:05.2f}"


async def listened(ctx: Context, ids: list[str], *, strict: bool = True) -> str | None:
    """Fa leggere le parole dei progetti che non le hanno ancora. Restituisce cosa dire se serve altro tempo. `strict`: senza parole non si va avanti."""
    for pid in ids:
        if (await anyio.to_thread.run_sync(heard, pid))["known"]:
            continue
        try:
            job = await anyio.to_thread.run_sync(studio.start_job, "words", {}, pid)
            state = await studio.follow(ctx, job["id"])
            check(state)
        except ToolError:
            if strict:
                raise
            continue
        if state["status"] != "done":
            return pending(state) + " Then make the same request again."
    return None


def _row(v: dict[str, Any], grid: Grid) -> str:
    doubt = " (?)" if v.get("sure", 1) < 0.6 else ""
    return f"{stamp(v['start'])}-{stamp(v['end'])} b{grid.label(v['start'])} {fmt.clean(v['text'], 200, quotes=True)}{doubt}"


@tool("read_lyrics")
async def parole(ctx: Context, project: str = "", track: str = "", search: str = "", start: str = "", end: str = "", rhymes_with: str = "",
                 language: str = "", again: bool = False) -> str:
    """The sung lyrics, line by line, with times to the hundredth. The first time it listens to the voice (about a minute), then it is immediate. (?) = uncertain word.

    search: where those words are said and how many times, even if written or heard wrong; the times work for `remix_songs` and `edit_clips`. start/end: only a stretch.
    rhymes_with: another project: the lines of the two that end in rhyme, good for passing from one lyric to the other.
    language: «it», «en»… only if it got it wrong, with again=true."""
    def ready(ref: str) -> tuple[dict[str, Any], str, dict[str, Any] | None]:
        song = studio.project(ref)
        voice = tracks.find(song, track, studio.selected())["id"] if track and ref == project else ""
        got = heard(song["id"], voice)
        if got["known"] and not (again and ref == project):
            return song, voice, None
        params: dict[str, Any] = {k: v for k, v in (("trackId", voice), ("language", language), ("again", again)) if v}
        return song, voice, studio.start_job("words", params, song["id"])

    await anyio.to_thread.run_sync(studio.demone.ensure)
    found = [await anyio.to_thread.run_sync(ready, ref) for ref in ([project, rhymes_with] if rhymes_with else [project])]
    for _, _, job in found:
        if job:
            state = await studio.follow(ctx, job["id"])
            check(state)
            if state["status"] != "done":
                return pending(state) + " Then call `read_lyrics` again with the same arguments."

    def show() -> str:
        song, voice, _ = found[0]
        grid = studio.grid(song)
        got = heard(song["id"], voice, search)
        if not got["lines"]:
            return "I hear no words in this voice."
        if rhymes_with:
            return _rhymes(song, got["lines"], found[1][0])
        if search:
            hits, cut, exact = got["found"], got.get("cut") or [], _exact(got["lines"], search)
            if exact:
                hits = [h for h in hits if 0.6 <= h["like"] < 1]    # il resto somiglia per caso
            if not hits and not cut and not exact:
                raise ToolError(f"I hear nothing like {fmt.quote(search, 80)}. Read the whole lyrics without `search`: the words may have been understood differently.")
            said = f"Said exactly like that {len(exact)} time{'' if len(exact) == 1 else 's'}: " + ", ".join(f"{stamp(s)}-{stamp(e)} b{grid.label(s)}" for s, e in exact[:40]) if exact else "" if hits else "It is not said in the current edit."
            if hits:
                said += ("\nSimilar:\n" if exact else "Where it is said, closest first:\n") + "\n".join(f"- {_row(h, grid)} · likeness {round(h['like'] * 100)}%" for h in hits)
            if cut:
                said += "\nIt is in the recording, but the edit cut it out (`join_phrases` puts it back):\n" + "\n".join(
                    f"- “{h['text']}” in {fmt.quote(h['track'], 40)}, it would fall at {stamp(max(0.0, h['start']))} · likeness {round(h['like'] * 100)}%" for h in cut)
            return said
        begin, stop = grid.span(start, end, studio.ui().get("playhead")) if start or end else (None, None)
        rows = [v for v in got["lines"] if (begin is None or v["end"] > begin) and (stop is None or v["start"] < stop)]
        return f"Lyrics of {fmt.quote(song['name'], 60)} (language {got['language']}), start-end, bar:\n" + "\n".join(_row(v, grid) for v in rows[:160])

    return await anyio.to_thread.run_sync(show)


def _exact(verses: list[dict[str, Any]], wanted: str) -> list[tuple[float, float]]:
    """Tutte le volte che si dicono proprio quelle parole: per contarle non bastano le più simili."""     # it
    from plak.music.lyrics import bare

    words = [(w["start"], w["end"], p) for v in verses for w in v.get("words") or [] for p in bare(w["text"]).split()]
    goal = bare(wanted).split()
    return [(words[i][0], words[i + len(goal) - 1][1]) for i in range(len(words) - len(goal) + 1) if goal and [w[2] for w in words[i:i + len(goal)]] == goal]


def _rhymes(one: dict[str, Any], first: list[dict[str, Any]], two: dict[str, Any]) -> str:
    from plak.music import lyrics

    found = lyrics.rhymes(first, heard(two["id"])["lines"])
    if not found:
        return "No clear rhyme between the lines of the two songs. Read both lyrics: an assonance or the same theme may be enough."
    a, b = studio.grid(one), studio.grid(two)
    rows = [f"- “-{r['sound']}”: {_row(r['first'], a)} ↔ {_row(r['second'], b)}" for r in found]
    return (f"Rhymes between {fmt.quote(one['name'], 40)} and {fmt.quote(two['name'], 40)}:\n" + "\n".join(rows)
            + "\nPick the ones that also fit in meaning and in their place in the song, and let them be heard with `remix_songs` type “previews”.")
