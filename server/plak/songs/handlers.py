"""The `songs.find` job: which songs go with this one, where and how."""
from __future__ import annotations

import re
import threading
from contextlib import suppress
from typing import Any

from plak.core.errors import PlakError
from plak.core.jobs import JobContext, JobError, job
from plak.core.lang import t
from plak.core.models import Project

from . import library, match

EACH = 2                # songs by the same artist in one answer: the choice must be a choice
AT_ONCE = 6             # artists learned in one go, half a minute each
FIRST = 16              # songs measured before answering: the most promising. The others follow by themselves, without a word
_later = threading.Lock()
_free = threading.Event()         # nobody is waiting for an answer
_free.set()
_unknown: set[str] = set()      # names in the user's projects that are not artists: channels, nicknames


def _voices(p: Project) -> list[dict[str, Any]]:
    from plak.music import lyrics

    return match.mine(lyrics.sheet(p))


def _own(ctx: JobContext) -> list[str]:
    """The artists of the songs in Plak. Remixes repeat them."""
    names = []
    for p in ctx.store.list_projects():
        source = p.get("source") or {}
        if source.get("url") and not p.get("parent") and (name := (source.get("artist") or "").strip()):
            names.append(re.sub(r"\s*(?:-\s*Topic|VEVO|Official)\s*$", "", name, flags=re.I))
    return list(dict.fromkeys(n for n in names if library.tight(n) not in _unknown))


def _learn(ctx: JobContext, names: list[str], strict: bool) -> list[str]:
    """The artists still unknown, one after the other. Returns what to say about them."""
    said, todo = [], library.missing(names)[:AT_ONCE]

    for i, name in enumerate(todo):
        text = t("Learning the songs of {name}", name=name[:60])
        ctx.progress(0.9 * i / len(todo), text)
        try:
            shelf = library.learn(name, lambda x, i=i: ctx.progress(0.9 * (i + x) / len(todo), text), exact=not strict)
        except library.SongsError as e:
            if strict:
                said.append(str(e))
            elif not library.shelf_of(name):
                _unknown.add(library.tight(name))
            continue
        if strict and library.tight(shelf["name"]) != library.tight(name):
            said.append(f"“{name[:60]}” → {shelf['name']}")
    return said


def _measure(ctx: JobContext, songs: list[dict[str, Any]]) -> None:
    """Tempo and key of these songs, one at a time in the queue of the heavy jobs."""
    _free.clear()
    try:
        for i, x in enumerate(songs):
            ctx.progress(0.75 + 0.2 * i / len(songs), t("Measuring tempo and key"))
            library.remember(x["id"], *ctx.alone(lambda x=x: library.measure(x["id"])))
    finally:
        _free.set()


def _go_on(ctx: JobContext) -> None:
    """The songs still without a tempo, after the answer: the next one will be better. If something goes wrong it is for another time."""
    def work() -> None:
        with _later, suppress(Exception):
            while _free.wait() and (left := next((x for x in library.songs() if x.get("lines") and not x.get("measured")), None)):
                library.remember(left["id"], *ctx.alone(lambda x=left: library.measure(x["id"])))

    if not _later.locked():
        threading.Thread(target=work, name="songs", daemon=True).start()


def _shown(m: dict[str, Any]) -> dict[str, Any]:
    return {"kind": m["kind"], "what": m["what"], **{k: {x: m[k][x] for x in ("t", "end", "text")} for k in ("one", "two")}}


@job("songs.find")
def find(ctx: JobContext, project: str = "", artists: list[str] | None = None, words: list[str] | None = None, song: str = "",
         start: float = 0, end: float = 0, limit: int = 5) -> dict[str, Any]:
    """`project`: the song to go with. `artists`: only these, learned first if they are new. `words`: who sings them. `song`: the lines of one song.
    `start`/`end`: a stretch, of `song` if there is one, else of the project."""
    limit, end = max(1, min(int(limit), 12)), end or 1e9
    if song:
        ctx.progress(0.1, t("Looking for {name}", name=song[:60]))
        found = library.find_title(song) or library.learn_title(song)
        if not found.get("measured"):
            _measure(ctx, [found])
            found = library.find_title(song) or found
        rows = [r for r in found["lines"] if start - 0.5 <= r[0] <= end and r[1]]
        return {"song": {k: found.get(k) for k in ("title", "artists", "duration", "bpm", "key")}, "lines": rows, "known": bool(found["lines"])}

    wanted = [a.strip() for a in artists or [] if a.strip()]
    mine = ctx.store.get(project) if project else None
    own = _own(ctx)
    notes = _learn(ctx, wanted or own, strict=bool(wanted))
    if len(wanted) > AT_ONCE:
        notes.append(t("Only {n} new artists at a time: ask again for the others", n=AT_ONCE))
    ctx.progress(0.72, t("Comparing the songs"))
    pool = [x for x in library.songs(wanted or None) if x.get("lines")]
    if not pool:
        raise JobError(". ".join(notes) or t("I don't know any songs yet: say which artists to look at"))
    if not words and not mine:
        raise PlakError(t("Open a song to match, or say which words to look for"))
    texts = {x["id"]: match.verses(x["lines"]) for x in pool}
    rare = match.Rarity(list(texts.values()))
    bpm, key = (mine.bpm, mine.key or "") if mine else (0, "")
    voice = _voices(mine) if mine else []
    here = [v for v in voice if start - 0.5 <= v["t"] <= end]

    met: dict[int, tuple[float, dict[str, Any]]] = {}      # what the words say, before the music
    for x in pool:
        theirs = texts[x["id"]]
        if words:
            if lines := match.said(theirs, words):
                met[x["id"]] = (sum(1 + rare.of(w.split()[0]) for w in lines[0]["hits"]) + 0.1 * min(5, len(lines)), {"lines": [{k: v for k, v in r.items() if k != "hits"} for r in lines[:3]]})
        elif not (voice and match.is_same_song(voice, theirs)):
            found = match.meetings(here, theirs, rare)
            met[x["id"]] = (0.2 + match.worth(match.best(found)), {"meet": found})
    first = sorted((x for x in pool if x["id"] in met and not x.get("measured")), key=lambda x: (-met[x["id"]][0], -x["rank"]))[:FIRST]
    if first:
        _measure(ctx, first)
        pool = [x for x in library.songs(wanted or None) if x["id"] in texts]
    if not words:
        like = match.flows(match.shape(voice, match.beat_of(bpm)), [match.shape(texts[x["id"]], match.beat_of(x.get("bpm") or 0)) for x in pool], (start, end))
        for i, x in enumerate(pool):
            if x["id"] in met:
                meet = match.best(met[x["id"]][1]["meet"] + ([like[i]] if i in like else []))
                met[x["id"]] = (0.2 + match.worth(meet), {"meet": [_shown(m) for m in meet]})
    rows = [(*met[x["id"]], x) for x in pool if x["id"] in met]
    _go_on(ctx)

    out, count = [], {}
    for score, x, more in sorted(((s * (0.45 + 0.55 * match.suits(match.tempo(bpm, x.get("bpm") or 0), match.move(key, x.get("key") or ""))) if mine else s, x, more)
                                  for s, more, x in rows), key=lambda r: (-r[0], -r[1]["rank"])):
        who = library.tight(x["artists"][0])
        if count.get(who, 0) < (EACH if len(wanted) != 1 else limit):
            count[who] = count.get(who, 0) + 1
            out.append({"title": x["title"], "artists": x["artists"][:4], "duration": x["duration"], "bpm": x.get("bpm") or 0, "key": x.get("key") or "",
                        "tempo": match.tempo(bpm, x.get("bpm") or 0), "move": match.move(key, x.get("key") or "") if mine else None, "score": round(score, 2), **more})
        if len(out) == limit:
            break
    known = {library.tight(s["name"]) for s in library.shelves()}
    near = [n for s in library.shelves() if not wanted or library.shelf_of(s["name"]) in [library.shelf_of(w) for w in wanted] for n in s["near"] if library.tight(n) not in known]
    return {"songs": out, "of": len(pool), "artists": sorted(s["name"] for s in library.shelves() if s["name"]), "heard": bool(voice), "notes": notes,
            "near": sorted(dict.fromkeys(near), key=lambda n: -near.count(n))[:6]}
