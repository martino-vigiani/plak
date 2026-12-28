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
            return pending(state) + " Poi rifai la stessa richiesta."
    return None


def _row(v: dict[str, Any], grid: Grid) -> str:
    doubt = " (?)" if v.get("sure", 1) < 0.6 else ""
    return f"{stamp(v['start'])}-{stamp(v['end'])} b{grid.label(v['start'])} {fmt.clean(v['text'], 200, quotes=True)}{doubt}"


@tool("read_lyrics")
async def parole(ctx: Context, progetto: str = "", traccia: str = "", cerca: str = "", da: str = "", a: str = "", rime_con: str = "",
                 lingua: str = "", rifai: bool = False) -> str:
    """Il testo cantato, verso per verso, coi tempi al centesimo. La prima volta ascolta la voce (circa un minuto), poi è immediato. (?) = parola incerta.

    cerca: dove si dicono quelle parole e quante volte, anche scritte o sentite male; i tempi vanno bene per `remix_songs` e `edit_clips`. da/a: solo un tratto.
    rime_con: un altro progetto: i versi dei due che finiscono in rima, buoni per passare da un testo all'altro.
    lingua: «it», «en»… solo se l'ha sbagliata, con rifai=true."""
    def ready(ref: str) -> tuple[dict[str, Any], str, dict[str, Any] | None]:
        project = studio.project(ref)
        track = tracks.find(project, traccia, studio.selected())["id"] if traccia and ref == progetto else ""
        got = heard(project["id"], track)
        if got["known"] and not (rifai and ref == progetto):
            return project, track, None
        params: dict[str, Any] = {k: v for k, v in (("trackId", track), ("language", lingua), ("again", rifai)) if v}
        return project, track, studio.start_job("words", params, project["id"])

    await anyio.to_thread.run_sync(studio.demone.ensure)
    found = [await anyio.to_thread.run_sync(ready, ref) for ref in ([progetto, rime_con] if rime_con else [progetto])]
    for _, _, job in found:
        if job:
            state = await studio.follow(ctx, job["id"])
            check(state)
            if state["status"] != "done":
                return pending(state) + " Poi richiama `read_lyrics` con gli stessi argomenti."

    def show() -> str:
        project, track, _ = found[0]
        grid = studio.grid(project)
        got = heard(project["id"], track, cerca)
        if not got["lines"]:
            return "In questa voce non sento parole."
        if rime_con:
            return _rhymes(project, got["lines"], found[1][0])
        if cerca:
            hits, cut, exact = got["found"], got.get("cut") or [], _exact(got["lines"], cerca)
            if exact:
                hits = [h for h in hits if 0.6 <= h["like"] < 1]    # il resto somiglia per caso
            if not hits and not cut and not exact:
                raise ToolError(f"Non sento niente di simile a {fmt.quote(cerca, 80)}. Leggi il testo intero senza `cerca`: le parole possono essere state capite in un altro modo.")
            said = f"Detto proprio così {len(exact)} volt{'a' if len(exact) == 1 else 'e'}: " + ", ".join(f"{stamp(s)}-{stamp(e)} b{grid.label(s)}" for s, e in exact[:40]) if exact else "" if hits else "Nel montaggio di adesso non si dice."
            if hits:
                said += ("\nSimili:\n" if exact else "Dove si dice, dal più simile:\n") + "\n".join(f"- {_row(h, grid)} · somiglianza {round(h['like'] * 100)}%" for h in hits)
            if cut:
                said += "\nNella registrazione c'è, ma il montaggio l'ha tagliata (`join_phrases` la rimette):\n" + "\n".join(
                    f"- «{h['text']}» in {fmt.quote(h['track'], 40)}, cadrebbe a {stamp(max(0.0, h['start']))} · somiglianza {round(h['like'] * 100)}%" for h in cut)
            return said
        start, end = grid.span(da, a, studio.ui().get("playhead")) if da or a else (None, None)
        rows = [v for v in got["lines"] if (start is None or v["end"] > start) and (end is None or v["start"] < end)]
        return f"Testo di {fmt.quote(project['name'], 60)} (lingua {got['language']}), inizio-fine, battuta:\n" + "\n".join(_row(v, grid) for v in rows[:160])

    return await anyio.to_thread.run_sync(show)


def _exact(verses: list[dict[str, Any]], wanted: str) -> list[tuple[float, float]]:
    """Tutte le volte che si dicono proprio quelle parole: per contarle non bastano le più simili."""
    from plak.music.lyrics import bare

    words = [(w["start"], w["end"], p) for v in verses for w in v.get("words") or [] for p in bare(w["text"]).split()]
    goal = bare(wanted).split()
    return [(words[i][0], words[i + len(goal) - 1][1]) for i in range(len(words) - len(goal) + 1) if goal and [w[2] for w in words[i:i + len(goal)]] == goal]


def _rhymes(one: dict[str, Any], first: list[dict[str, Any]], two: dict[str, Any]) -> str:
    from plak.music import lyrics

    found = lyrics.rhymes(first, heard(two["id"])["lines"])
    if not found:
        return "Nessuna rima chiara fra i versi dei due brani. Leggi i due testi: può bastare un'assonanza o lo stesso tema."
    a, b = studio.grid(one), studio.grid(two)
    rows = [f"- «-{r['sound']}»: {_row(r['first'], a)} ↔ {_row(r['second'], b)}" for r in found]
    return (f"Rime fra {fmt.quote(one['name'], 40)} e {fmt.quote(two['name'], 40)}:\n" + "\n".join(rows)
            + "\nScegli quelle che stanno bene anche nel senso e nel punto del brano, e falle sentire con `remix_songs` tipo «prove».")
