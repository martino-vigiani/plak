"""Gli attrezzi su misura: Claude se li scrive, li prova, li usa, e propone ciò che meriterebbe di stare in Plak."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import anyio.to_thread

from . import fmt, guard
from .app import tool
from .stdio import Context, ToolError
from .studio import pending, studio

GUIDA = Path(__file__).resolve().parent / "TOOLS.md"
# I campi di una proposta: come li dice Claude e come li vuole `/api/proposte`.
FIELDS = {"what": "cosa", "missing": "mancava", "how": "come", "example": "esempio", "tool": "attrezzo"}  # it
STATES = {"nuova": "new", "vista": "seen", "mandata": "opened on GitHub by the user", "fatta": "done"}  # it


@tool("custom_tools", destructive=True)
async def attrezzi(ctx: Context, action: Literal["list", "read", "create", "edit", "test", "try", "run", "delete", "suggest", "suggestions"] = "list",
                   name: str = "", code: str = "", params: dict[str, Any] | None = None, project: str = "") -> str:
    """Ready-made tools, and the ones you make yourself: saved Python, to reuse. For example `solo_chops` (rhythmic stops, gate), `stutter_repeat`, `tape_stop`, `word_echo`, `reverse_in`, `make_vocal_space`, `fit_duration` (shortens or lengthens the song), `isolate_phrase`, `check_pitch`, `drums_to_instrument` (the drum hits played by a piano, strings…), `straighten_grid`, `fit_base_to_voice` (a backing on the chords and bars of whoever sings over it). For a small program to use only once: `run_code`.

    run: runs it on the project with `params`; try: the same on a copy, thrown away. The user can also run them alone from Tools. list: all of them, one line each; with `name` explains the parameters of that one: read it before “run”.
    read: the code of `name`; without a name, the guide to writing one, to read before “create”. create: saves `code` and tests it; without code goes back to the last version that worked. edit: corrects a few lines, `params` = {exact text there: new text}, and tests it: never send the whole code again for a fix. With `project`, “create” and “edit” also try it on a copy of that song, “create” with `params`. test. delete. suggestions: the ones already left.
    suggest: if Plak lacks a feature, leaves it written: `name` = title, `params` = {what, missing, how, example, tool}. Only the user can send it to Plak's authors, as a public GitHub issue: no names of people or projects."""
    await anyio.to_thread.run_sync(studio.demone.ensure)
    if action in ("create", "edit", "test"):
        def prepare() -> tuple[dict[str, Any], bool]:
            _need(name)
            before = _one(name) if action == "test" else studio.demone.post("/api/attrezzi", {"nome": name, **({"changes": params or {}} if action == "edit" else {"codice": code} if code else {})})
            return studio.start_job("attrezzo.prova", {"nome": name}), before["prima"]

        job, before = await anyio.to_thread.run_sync(prepare)
        job = await studio.follow(ctx, job["id"])
        if job["status"] not in ("done", "error", "cancelled"):
            return pending(job)
        said = esito(job, before)
        if not project or not (job.get("result") or {}).get("ok"):
            return said
        try:
            return f"“{name}” is saved and its test passes. On the song: {await _use(ctx, name, params if action == 'create' else None, project, True)}"
        except ToolError as exc:
            return f"“{name}” is saved and its test passes, but on a copy of the song it stopped: {exc}"
    if action in ("run", "try"):
        return await _use(ctx, name, params, project, action == "try")
    return await anyio.to_thread.run_sync(lambda: _now(action, name, params))


async def _use(ctx: Context, name: str, params: dict[str, Any] | None, project: str, copy: bool) -> str:
    def begin() -> dict[str, Any]:
        _need(name)
        pid = studio.project_id(project)
        if not copy:
            studio.worked(pid)
        return studio.start_job("attrezzo", {"nome": name, "parametri": params or {}, **({"copy": True} if copy else {})}, pid)

    job = await studio.follow(ctx, (await anyio.to_thread.run_sync(begin))["id"])
    return esito(job) if job["status"] in ("done", "error", "cancelled") else pending(job)


def _now(action: str, name: str, params: dict[str, Any] | None) -> str:
    """Le azioni che rispondono subito, senza un lavoro."""
    if action == "list":
        return _detail(_one(name)) if name else _list()
    if action == "read":
        if not name:
            return GUIDA.read_text()
        a = _one(name)
        return f"{_detail(a)}\n\n```python\n{a['codice']}\n```"
    if action == "delete":
        a = _one(name)
        if not guard.may_discard(a["nome"]):
            raise ToolError("In chat a tool is deleted only if the user asks for it in their last message, by its name and asking nothing else.")
        studio.demone.request("DELETE", f"/api/attrezzi/{quote(a['nome'], safe='')}")
        return f"Deleted “{a['nome']}”. It stays in the tools trash for a month."
    if action == "suggest":
        data = {FIELDS.get(k, k): v for k, v in (params or {}).items()}
        p = studio.demone.post("/api/proposte", {"titolo": name, "dati": data})
        return (f"Suggestion {fmt.quote(p['titolo'], 120)} " + ("saved" if p["volte"] == 1 else f"already there: now asked {p['volte']} times")
                + ". The user sees it among the steps and in Tools, Ideas tab, and can open it on GitHub from there: no need to mention it in your answer.")
    every = studio.demone.get("/api/proposte")
    return "\n".join(f"- {fmt.quote(p['titolo'], 120)} · {STATES.get(p['stato'], p['stato'])}" + (f" · asked {p['volte']} times" if p["volte"] > 1 else "") + f": {fmt.clean(p['come'], 200)}"
                     for p in every[:40]) or "No suggestions."


def _need(name: str) -> None:
    if not name:
        raise ToolError("Give `name`.")


def _one(name: str) -> dict[str, Any]:
    _need(name)
    return studio.demone.get(f"/api/attrezzi/{quote(name, safe='')}")


def _brief(a: dict[str, Any]) -> str:
    state = "" if a["serie"] or (a["prova"] or {}).get("ok") else " · its test fails" if a["prova"] else " · not tested yet"
    if a.get("failed"):
        state += " · failed the last time"
    elif a.get("uses", 0) > 2:
        state += f" · used {a['uses']} times"
    return f"- {a['nome']}{f'({", ".join(a["parametri"])})' if a['parametri'] else ''}{state}: {fmt.clean(a.get('description_en') or a['descrizione'], 200)}"


def _detail(a: dict[str, Any]) -> str:
    """Con i parametri spiegati."""
    values = "; ".join(f"{k}={fmt.clean(repr(p['valore']), 40)}" + (f" ({about})" if (about := ", ".join(x for x in (fmt.clean(p["spiega"], 120), _accepts(p)) if x)) else "")  # it
                       for k, p in a["parametri"].items())
    failed = a.get("failed")
    return (_brief(a) + (f"\n  Parameters: {values}" if values else "")
            + (f"\n  The last time it stopped, with {fmt.clean(repr(failed['params']), 300)}: {fmt.clean(failed['error'], 400, quotes=True)}" if failed else ""))


def _accepts(p: dict[str, Any]) -> str:
    """What a parameter takes, beyond its explanation: a range, a choice, a track, a point or a stretch of the song."""
    if p.get("choices"):
        return "one of " + ", ".join(fmt.clean(str(c), 40) for c in p["choices"])
    if p.get("range"):
        return "{:g} to {:g}".format(*p["range"])
    start = p["valore"]  # it
    return {"track": "a track" + (", “all” = every one" if start == "all" else "" if start else ", empty = every one"),
            "tracks": "one or more tracks, comma separated", "moment": "a time: “bar 9”, “chorus”, “1:23”", "stretch": "a stretch: “bar 9 - bar 12”, “chorus 2”; empty = the whole song", "song": "another project, name or id"}.get(p.get("kind") or "", "")


def _list() -> str:
    every = studio.demone.get("/api/attrezzi")
    mine, builtin = [a for a in every if not a["serie"]], [a for a in every if a["serie"]]
    rows = ["Custom-made:", *map(_brief, mine)] if mine else ["Custom-made: none yet."]
    return "\n".join([*rows, *(["Built in (you can read them and copy them under another name):", *map(_brief, builtin)] if builtin else []),
                      "What each parameter wants: “list” with `name`."])


def _text(text: Any, limit: int) -> str:
    """Più righe, ognuna ripulita."""
    out = "\n".join(fmt.clean(r, 10**6, quotes=True) for r in str(text or "").splitlines())
    return out if len(out) <= limit else f"{out[:limit]}… (cut: it was {len(out)} characters, have it return only what you need)"


def _made(done: dict[str, Any]) -> str:
    """The variants a tool left: the user compares them, this song has not changed."""
    return "".join(f"\nMade the variant “{fmt.clean(v['name'], 80)}” (project {v['id']}): this song is as it was." for v in done.get("variants") or [])


def esito(job: dict[str, Any], before: bool = False) -> str:
    """Il risultato di un lavoro degli attrezzi, usato anche da `wait_for_job`."""
    done = job.get("result") or {}
    if job["status"] == "cancelled":
        raise ToolError("The job was cancelled.")
    if job["status"] == "error":
        fix = "\nIf it is one of yours and the fault is in the code, correct it now with “edit”." if job["type"] == "attrezzo" else ""
        raise ToolError(f"{fmt.clean(job.get('error'), 400, quotes=True)}\n{_text(job.get('detail'), 5000)}".strip() + fix)
    if job["type"] == "attrezzo.codice":
        steps = done.get("passi") or 0
        changes = ("The project has not changed." if not steps else f"Done on the real project: {steps} steps in the history." if done.get("applicato")
                   else f"This was a trial on a copy ({steps} changes): the real project has NOT changed. If it is right, run the same code with apply=true.") + _made(done)
        if n := done.get("again"):
            changes += f"\nThis is program number {n} almost alike: if it will be needed again make it a tool (`custom_tools` “create”), with what changes each time in PARAMETERS."
        return "\n".join(x for x in (_text(done.get("testo"), 8000), done.get("stampe") and f"Printed:\n{_text(done['stampe'], 4000)}", changes) if x)
    if job["type"] == "attrezzo.prova":
        if done.get("ok"):
            return f"“{done['attrezzo']}” is saved and its test passes." + (f"\n{_text(done['messaggio'], 2000)}" if done.get("messaggio") else "") + "\nIt can now be used with action “run”."
        back = "\nThe previous version worked: “create” without code brings it back." if before else ""
        return f"“{done['attrezzo']}” is saved but its test does NOT pass. Correct the lines that are wrong with “edit”.\n{_text(done.get('messaggio'), 5000)}{back}"
    steps = done.get("passi") or 0
    changes = (f"This was a trial on a copy ({steps} changes): the real project has NOT changed. If it is right, “run” with the same `params`." if done.get("copy") else "The project has not changed." if not steps else f"Changes in the history: {steps} (`undo_changes` removes them). Now `listen_back`.") + _made(done)
    return "\n".join(x for x in (_text(done.get("testo"), 8000), done.get("stampe") and f"Printed: {_text(done['stampe'], 2000)}", changes) if x)
