"""I lavori che cambiano un remix già fatto: sciogliere due basi, attaccare una voce all'altra, controllare la richiesta."""
from __future__ import annotations

import time
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

from plak.core import lang
from plak.core.jobs import JobContext, JobError, job

# l'etichetta della dissolvenza, com'è stata scritta nelle due lingue: per riconoscere quella di prima
BLENDS = ("Dissolvenza: {}", "Crossfade: {}")  # it
CURVES = {"smooth": "dolce", "straight": "dritta"}
ACTIONS = {"set": "fissa", "check": "controlla"}


def _read(ctx: JobContext, share: float) -> None:
    """Il testo delle voci, se manca."""
    from plak.music import lyrics
    from plak.music.handlers import words_job

    p = ctx.store.get(ctx.project_id)
    if any(lyrics.known(c.asset_id) is None for t in lyrics.singers(p, None) for c in t.clips if c.asset_id):
        words_job(SimpleNamespace(project_id=p.id, store=ctx.store, cancelled=ctx.cancelled, check=ctx.check,
                                  progress=lambda value, message=None: ctx.progress(share * value, message)))


@job("dissolve")
def dissolve_job(ctx: JobContext, first: str, second: str, start: float, full: float, back: float | None = None, end: float | None = None,
                 keep: float | None = None, curve: str = "dolce", sweep: bool = True, swap: float | None = None, together: float = 0.0) -> dict[str, Any]:
    from plak.core import mixdown
    from plak.core.handlers import settle

    from . import blend

    if not ctx.project_id:
        raise JobError(lang.t("No project"))
    curve = CURVES.get(curve, curve)
    ctx.progress(0.05, lang.t("Preparing the crossfade"))
    p = ctx.store.get(ctx.project_id)
    a, b = blend.group(p, first), blend.group(p, second)
    pair = f"{first[:30]} → {second[:30]}"
    label = lang.t("Crossfade: {pair}", pair=pair)
    done = [h for h in ctx.store.history(p.id) if not h.get("undone")]
    again = bool(done) and done[-1]["label"] in (label, *(x.format(pair) for x in BLENDS))       # rifatta con altri punti: la prova di prima si toglie, se no si sommano
    if again:
        ctx.store.retract(p.id, [done[-1]["revision"]], label)
        p = ctx.store.get(p.id)
        a, b = blend.group(p, first), blend.group(p, second)
    try:
        longer, more, told = blend.reach(p, a, b, start, full, back, end, lambda asset: ctx.store.asset_info(p.id, asset).duration)
        a, b = ([t for t in longer.tracks if t.id in {x.id for x in side}] for side in (a, b))
        ops, notes = blend.plan(longer, a, b, start, full, back, end, keep_a=keep, curve=curve, sweep=sweep, swap=swap, together=together)
        for side, note in ((a, lang.mark("the outgoing backing is already silent in its own song for {seconds} s of this stretch: to hear the crossfade, pick another point or put another part of that backing here")),
                           (b, lang.mark("the incoming backing is already silent in its own song for {seconds} s of this stretch: to hear the crossfade, pick another point or put another part of that backing here"))):
            if (mute := blend.quiet(longer, side, start, full, mixdown.render)) > 0.3 * (full - start):
                told.append(lang.t(note, seconds=f"{mute:.1f}"))
        ops, notes = more + ops, told + notes
    except BaseException:
        if again:
            ctx.store.redo(p.id)
        raise
    ctx.check()
    p = ctx.store.apply(p.id, ops, label=label, author="claude")
    settle(ctx.store, p.id, ctx.cancelled)
    ctx.progress(0.5, lang.t("Listening back bar by bar"))
    seen = blend.measure(p, [t.id for t in a], [t.id for t in b], start, end if end is not None else full, mixdown.render)
    return {"start": start, "full": full, "back": back, "end": end, "first": [t.name for t in a], "second": [t.name for t in b], "ids": [t.id for t in (*a, *b)],
            "notes": notes, "again": again, "wanted": together, **seen}


@job("join", heavy=True)
def join_job(ctx: JobContext, first: str = "", then: str = "", until: str = "", breath: float | None = None, voice_first: str | None = None, voice_then: str | None = None,
             band: bool = True) -> dict[str, Any]:
    """Prima su una copia, che si riascolta: sul progetto arriva solo un aggancio che si capisce."""
    from plak.core.draft import draft
    from plak.core.handlers import settle

    from . import joined

    if not ctx.project_id:
        raise JobError(lang.t("No project"))
    _read(ctx, 0.5)
    p = ctx.store.get(ctx.project_id)
    if not first or not then:
        return {"pairs": joined.pairs(p)}
    ctx.progress(0.55, lang.t("Finding the two words in the audio"))
    skip = 0.0
    for turn in range(2):
        made = joined.plan(p, first, then, until=until, breath=breath, voice_first=voice_first, voice_then=voice_then, skip=skip, band=band, cancelled=ctx.cancelled)
        ctx.progress(0.75 + 0.1 * turn, lang.t("Listening back to the join"))
        with draft(ctx.store, p.id) as copy:
            ctx.store.apply(copy, made["ops"], label="prova", author="sistema")
            settle(ctx.store, copy, ctx.cancelled)
            seen = joined.check(ctx.store.get(copy), made, ctx.cancelled)
        if not (skip := joined.stuck(made, seen)):
            break
    ctx.check()
    if seen["ok"]:
        if ctx.store.get(p.id).revision != p.revision:
            raise JobError(lang.t("The project changed while the join was being prepared: it has to be redone"))
        ctx.store.apply(p.id, made["ops"], label=lang.t("Join: “{first}” / “{then}”", first=made["first"][-24:], then=made["then"][:24]), author="claude")
    return {**{k: v for k, v in made.items() if k != "ops"}, "applied": seen["ok"], "seen": seen}


def _made(ctx: JobContext) -> list[tuple[int, bool]]:
    """The changes in force: a finished render moves the revision, not these."""
    return [(h["revision"], h["undone"]) for h in ctx.store.history(ctx.project_id)]


def _busy(ctx: JobContext) -> bool:
    """Something may still change the song. The heavy jobs are waited for by getting in line behind them."""
    from plak.core.jobs import REGISTRY

    manager = getattr(ctx, "_manager", None)
    return bool(manager) and any(j.project_id == ctx.project_id and j.status in ("queued", "running") and j.type in REGISTRY and not REGISTRY[j.type].heavy
                                 and j.type not in ("request.check", "export") for j in manager.list())


def _quiet(ctx: JobContext, longest: float = 30) -> bool:
    """Waits for the changes still on their way (a job, or a call sent together with this one). False if they are not over yet. Never from the heavy queue:
    a light job may be in line there (`JobContext.alone`)."""
    end = time.monotonic() + longest
    while True:
        busy, made = _busy(ctx), _made(ctx)
        time.sleep(0.3)
        ctx.check()
        if not busy and _made(ctx) == made:
            return True
        if time.monotonic() > end:
            return False


def _start(ctx: JobContext, since: float | None) -> tuple[int, list[str]]:
    """The revision to compare with later, and what was already changed: the song as it was when the user wrote, even if this comes after the first changes."""
    p = ctx.store.get(ctx.project_id)
    done = [h for h in ctx.store.history(p.id) if since and p.created < since < h["time"] and h["author"] == "claude" and not h["undone"]]
    return (done[0]["revision"] - 1 if done else p.revision), [h["label"] for h in done]


@job("request.check")       # it waits as a light job, and measures in the queue of the heavy ones
def check_job(ctx: JobContext, action: str = "controlla", request: str = "", expects: list[dict[str, Any]] | None = None, since: float | None = None) -> dict[str, Any]:
    """`since`: when the user's message arrived."""
    from plak.attrezzi.handlers import codice_job
    from plak.core import mixdown
    from plak.core.draft import draft
    from plak.core.handlers import settle

    from . import asked

    if not ctx.project_id:
        raise JobError(lang.t("No project"))
    action, before = ACTIONS.get(action, action), asked.load(ctx.store, ctx.project_id)
    setting, early = action == "fissa", []
    if setting:
        request, wants = " ".join(request.split())[:1200], asked.valid(expects)
        again = bool(before) and (before.get("since") == since if since else request in ("", before["request"]))
        if not (request := request or (before["request"] if again else "")):
            raise JobError(lang.t("The user’s request is missing"))
        revision, early = _start(ctx, since)
        data = {"projectId": ctx.project_id, "revision": revision, "request": request, "expects": wants, "since": since, "held": asked.hold(before, wants, again)}
    elif not (data := before):
        raise JobError(lang.t("No request is pinned here: the “set” action comes first"))
    held = [] if setting else data.get("held", [])
    every = [*data["expects"], *(h["expect"] for h in held)]

    def run(code: str) -> str:
        return codice_job(SimpleNamespace(store=ctx.store, project_id=ctx.project_id, progress=lambda *_: None, check=ctx.check, cancelled=ctx.cancelled), code)["testo"]

    compare = not setting and any(e["tipo"] in ("uguale", "livello") for e in data["expects"])

    def measure() -> tuple[list[tuple[int, bool]], list[dict[str, Any]]]:
        if any(e["tipo"] in asked.SUNG for e in every):
            _read(ctx, 0.4)
        made = _made(ctx)
        settle(ctx.store, ctx.project_id, ctx.cancelled)
        with draft(ctx.store, data["projectId"], data["revision"]) if compare else nullcontext() as old:
            exam = asked.Exam(ctx.store.get(ctx.project_id), mixdown.render, before=lambda: ctx.store.get(old) if old else None, run=run, cancelled=ctx.cancelled)
            rows = []
            for i, e in enumerate(every):
                ctx.check()
                ctx.progress(0.4 + 0.58 * i / len(every), lang.t("Checking the request"))
                rows.append(exam.look(e))
        if setting:
            exam.plan(data["expects"], rows)
        return made, rows

    for _ in range(2):          # changed while it was being measured: once more
        quiet = _quiet(ctx)
        made, rows = getattr(ctx, "alone", lambda work: work())(measure)
        late = _busy(ctx) or _made(ctx) != made
        if not late or not quiet:
            break
    rows, promised = rows[:len(data["expects"])], rows[len(data["expects"]):]
    data = {**data, "rows": rows, "checked": time.time(), "action": action}
    if setting or not late:         # a measure of a song still changing is not the last word on it
        asked.save(ctx.project_id, data)
    return {"action": action, "request": data["request"], "rows": rows, "ok": not late and all(r["ok"] for r in rows), "late": late, "early": early, "born": bool(since and ctx.store.get(ctx.project_id).created > since),
            "held": [{**r, "was": h["was"]} for h, r in zip(held, promised)] if held else [{"text": asked.tell(h["expect"])} for h in data.get("held", [])]}
