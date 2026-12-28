"""I lavori degli attrezzi: usarne uno su un progetto, e provarlo sul brano finto."""
from __future__ import annotations

import re
import threading
from collections import deque
from contextlib import nullcontext
from typing import Any

from plak.core.jobs import JobCancelled, JobContext, JobError, job
from plak.core.lang import t

_uno = threading.Lock()     # un attrezzo alla volta: ognuno può prendersi qualche GB


def _bench(ctx: JobContext, project: str, progress: Any = None, **more: Any) -> Any:
    from .ospite import Ospite

    return Ospite(ctx.store, project, progress or ctx.progress, annullato=ctx.cancelled, alone=getattr(ctx, "alone", None), **more)


def _turno(ctx: JobContext) -> None:
    while not _uno.acquire(timeout=0.2):
        ctx.check()


@job("attrezzo")
def attrezzo_job(ctx: JobContext, nome: str, parametri: dict[str, Any] | None = None, person: bool = False, copy: bool = False) -> dict[str, Any]:
    """`person`: started from the Tools window, by someone who reads the answer; otherwise it is Claude's. `copy`: on a copy of the song, thrown away afterwards."""
    from plak.core.draft import draft

    from . import recinto, scaffale

    if not ctx.project_id:
        raise JobError(t("Which project should the tool work on?"))
    a = scaffale.leggi(nome)
    valori = scaffale.valori(a["parametri"], parametri, a.get("alias"))
    _turno(ctx)
    try:
        if not a["serie"] and not (a["prova"] or {}).get("ok"):
            ctx.progress(0.01, t("Testing the tool"))
            esito = _prova(ctx, a)
            if not esito["ok"]:
                raise JobError(t("The tool “{name}” fails its own test: the project hasn’t been touched", name=nome), detail=esito["messaggio"])
        ctx.progress(0.03, t("Trying on a copy") if copy else t("Working"))
        with draft(ctx.store, ctx.project_id) if copy else nullcontext(ctx.project_id) as pid:
            ospite = _bench(ctx, pid, **({"autore": "utente"} if person else {}))
            try:
                fatto = recinto.esegui(a["codice"], "esegui", valori, ospite, secondi=a.get("seconds") or recinto.SECONDI, annullato=ctx.cancelled, name=nome, person=person)
            except BaseException as exc:
                tolto = not copy and bool(ospite.passi) and ctx.store.retract(pid, ospite.passi, t("Removed what “{name}” had left half done", name=nome))
                if not isinstance(exc, recinto.AttrezzoError):
                    raise
                scaffale.used(nome, a["codice"], parametri or {}, str(exc))
                if person and exc.said:
                    raise JobError(exc.said, detail=str(exc)) from exc
                messaggio = (t("The tool “{name}” didn’t work: the project is back as it was", name=nome) if tolto
                             else t("The tool “{name}” didn’t work", name=nome))
                raise JobError(messaggio, detail="\n".join(x for x in (str(exc), exc.detail) if x)) from exc
        scaffale.used(nome, a["codice"], parametri or {})
        return {"attrezzo": nome, "testo": fatto["testo"] or (t("Done##tool") if person else "Done."), "stampe": fatto["stampe"], "passi": len(ospite.passi),
                **({"copy": True, "revisions": [], "variants": []} if copy else {"revisions": ospite.passi, "variants": ospite.variants})}
    finally:
        _uno.release()


_written: deque[tuple[str, frozenset[str]]] = deque(maxlen=24)      # the latest programs that worked


def _again(code: str) -> int:
    """How many different programs almost like this one worked lately, this one included: from the third on it should be a tool. Said once."""
    words = frozenset(re.findall(r"\w+|[^\w\s]+", code))
    if any(code == old for old, _ in _written):
        return 0        # the same one, now on the real song
    alike = [x for x in _written if len(words & x[1]) >= 0.75 * len(words | x[1])]
    _written.append((code, words))
    if len(code) < 400 or len(alike) < 2:
        return 0
    for x in alike:
        _written.remove(x)
    return len(alike) + 1


@job("attrezzo.codice")
def codice_job(ctx: JobContext, codice: str, applica: bool = False) -> dict[str, Any]:
    """Un programmino usa e getta. Di base lavora su una brutta copia, che poi si butta: sul progetto vero solo con `applica`."""
    from plak.core.draft import draft

    from . import recinto, scaffale

    if not ctx.project_id:
        raise JobError(t("Which project should the program work on?"))
    if not isinstance(codice, str) or not codice.strip() or len(codice) > 60_000:
        raise JobError(t("The code is missing or too long"))
    seconds = scaffale.seconds_of(codice) or recinto.SECONDI
    _turno(ctx)
    try:
        ctx.progress(0.03, t("Working") if applica else t("Trying on a copy"))
        with nullcontext(ctx.project_id) if applica else draft(ctx.store, ctx.project_id) as pid:
            ospite = _bench(ctx, pid)
            try:
                fatto = recinto.esegui(codice, "codice", {}, ospite, secondi=seconds, annullato=ctx.cancelled)
            except BaseException as exc:
                tolto = applica and bool(ospite.passi) and ctx.store.retract(pid, ospite.passi, t("Removed what a program had left half done"))
                if not isinstance(exc, recinto.AttrezzoError):
                    raise
                raise JobError(t("{error}. The project is back as it was", error=exc) if tolto else str(exc), detail=exc.detail) from exc
        return {"testo": fatto["testo"], "stampe": fatto["stampe"], "passi": len(ospite.passi), "applicato": applica, **({"again": n} if (n := _again(codice)) else {}),
                **({"variants": ospite.variants} if ospite.variants and applica else {})}
    finally:
        _uno.release()


@job("attrezzo.prova")
def prova_job(ctx: JobContext, nome: str) -> dict[str, Any]:
    """Una prova andata male è un risultato, non un guasto: dice cosa correggere."""
    from . import scaffale

    a = scaffale.leggi(nome)
    _turno(ctx)
    try:
        return {"attrezzo": nome, **_prova(ctx, a)}
    finally:
        _uno.release()


def _prova(ctx: JobContext, a: dict[str, Any]) -> dict[str, Any]:
    from . import finto, recinto, scaffale

    if not scaffale.ha_prova(a["codice"]):
        return {"ok": True, "messaggio": t("It has no test.")}
    with finto.progetto(ctx.store, vuoto=scaffale.da_vuoto(a["codice"])) as pid:
        try:
            fatto = recinto.esegui(a["codice"], "prova", {}, _bench(ctx, pid, lambda *_: ctx.check()), secondi=a.get("seconds") or recinto.SECONDI,
                                   annullato=ctx.cancelled, name=a["nome"])
            esito = {"ok": True, "messaggio": "\n".join(x for x in (fatto["testo"], fatto["stampe"]) if x)}
        except JobCancelled:
            raise
        except recinto.AttrezzoError as exc:
            esito = {"ok": False, "messaggio": "\n".join(x for x in (str(exc), exc.detail) if x)}
    if not a["serie"]:
        scaffale.segna(a["nome"], a["codice"], esito["ok"], esito["messaggio"])
    return esito
