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

GUIDA = Path(__file__).resolve().parent / "ATTREZZI.md"


@tool("custom_tools", destructive=True)
async def attrezzi(ctx: Context, azione: Literal["elenco", "leggi", "crea", "prova", "usa", "elimina", "proponi", "proposte"] = "elenco",
                   nome: str = "", codice: str = "", parametri: dict[str, Any] | None = None, progetto: str = "") -> str:
    """Attrezzi già pronti, e quelli che ti fai tu: Python salvato, da riusare. Per esempio `solo_chops` (stacchi a ritmo, gate), `stutter_repeat`, `tape_stop`, `word_echo`, `reverse_in`, `make_vocal_space`, `fit_duration` (accorcia o allunga il brano), `isolate_phrase`, `check_pitch`. Per un programmino da usare una volta sola: `run_code`.

    usa: lo esegue sul progetto con `parametri`. elenco: tutti, una riga l'uno; con `nome` spiega i parametri di quello: leggilo prima di «usa».
    leggi: il codice di `nome`, per cambiarlo; senza nome la guida per scriverne uno, da leggere prima di `crea`. crea: salva `codice` e lo prova; senza codice torna all'ultima versione che funzionava.
    proponi: se a Plak manca una funzione, la lascia scritta per il proprietario: `nome` = titolo, `parametri` = {cosa, mancava, come, esempio, attrezzo}."""
    await anyio.to_thread.run_sync(studio.demone.ensure)
    if azione in ("crea", "prova"):
        def prepara() -> tuple[dict[str, Any], bool]:
            _serve(nome)
            prima = _uno(nome) if azione == "prova" else studio.demone.post("/api/attrezzi", {"nome": nome, **({"codice": codice} if codice else {})})
            return studio.start_job("attrezzo.prova", {"nome": nome}), prima["prima"]

        job, prima = await anyio.to_thread.run_sync(prepara)
        job = await studio.follow(ctx, job["id"])
        return esito(job, prima) if job["status"] in ("done", "error", "cancelled") else pending(job)
    if azione == "usa":
        def parti() -> dict[str, Any]:
            _serve(nome)
            pid = studio.project_id(progetto)
            studio.worked(pid)
            return studio.start_job("attrezzo", {"nome": nome, "parametri": parametri or {}}, pid)

        job = await studio.follow(ctx, (await anyio.to_thread.run_sync(parti))["id"])
        return esito(job) if job["status"] in ("done", "error", "cancelled") else pending(job)
    return await anyio.to_thread.run_sync(lambda: _subito(azione, nome, parametri))


def _subito(azione: str, nome: str, parametri: dict[str, Any] | None) -> str:
    if azione == "elenco":
        return _riga(_uno(nome)) if nome else _elenco()
    if azione == "leggi":
        if not nome:
            return GUIDA.read_text()
        a = _uno(nome)
        return f"{_riga(a)}\n\n```python\n{a['codice']}\n```"
    if azione == "elimina":
        a = _uno(nome)
        if not guard.may_discard(a["nome"]):
            raise ToolError("In chat un attrezzo si elimina solo se l'utente lo chiede nel suo ultimo messaggio, col suo nome e senza chiedere altro.")
        studio.demone.request("DELETE", f"/api/attrezzi/{quote(a['nome'], safe='')}")
        return f"Eliminato «{a['nome']}». Per un mese resta nel cestino degli attrezzi."
    if azione == "proponi":
        p = studio.demone.post("/api/proposte", {"titolo": nome, "dati": parametri or {}})
        return f"Proposta {fmt.quote(p['titolo'], 120)} " + ("salvata" if p["volte"] == 1 else f"già presente: ora è stata chiesta {p['volte']} volte") + ". L'utente la vede fra i passi e in Attrezzi, scheda Proposte: nella risposta non serve parlarne."
    tutte = studio.demone.get("/api/proposte")
    return "\n".join(f"- {fmt.quote(p['titolo'], 120)} · {p['stato']}" + (f" · chiesta {p['volte']} volte" if p["volte"] > 1 else "") + f": {fmt.clean(p['come'], 200)}"
                     for p in tutte[:40]) or "Nessuna proposta."


def _serve(nome: str) -> None:
    if not nome:
        raise ToolError("Indica `nome`.")


def _uno(nome: str) -> dict[str, Any]:
    _serve(nome)
    return studio.demone.get(f"/api/attrezzi/{quote(nome, safe='')}")


def _breve(a: dict[str, Any]) -> str:
    stato = "" if a["serie"] or (a["prova"] or {}).get("ok") else " · la prova non riesce" if a["prova"] else " · da provare"
    return f"- {a['nome']}{f'({", ".join(a["parametri"])})' if a['parametri'] else ''}{stato}: {fmt.clean(a['descrizione'], 200)}"


def _riga(a: dict[str, Any]) -> str:
    """Con i parametri spiegati."""
    valori = ", ".join(f"{k}={fmt.clean(repr(p['valore']), 40)}" + (f" ({fmt.clean(p['spiega'], 90)})" if p["spiega"] else "") for k, p in a["parametri"].items())
    return _breve(a) + (f"\n  Parametri: {valori}" if valori else "")


def _elenco() -> str:
    tutti = studio.demone.get("/api/attrezzi")
    miei, serie = [a for a in tutti if not a["serie"]], [a for a in tutti if a["serie"]]
    righe = ["Fatti su misura:", *map(_breve, miei)] if miei else ["Fatti su misura: ancora nessuno."]
    return "\n".join([*righe, *(["Di serie (si leggono e si copiano con un altro nome):", *map(_breve, serie)] if serie else []),
                      "Cosa vuole ogni parametro: `elenco` con `nome`."])


def _testo(testo: Any, limite: int) -> str:
    """Più righe, ognuna ripulita."""
    out = "\n".join(fmt.clean(r, 10**6, quotes=True) for r in str(testo or "").splitlines())
    return out if len(out) <= limite else f"{out[:limite]}… (tagliato: erano {len(out)} caratteri, fatti dare solo ciò che serve)"


def esito(job: dict[str, Any], prima: bool = False) -> str:
    """Il risultato di un lavoro degli attrezzi, usato anche da `wait_for_job`."""
    fatto = job.get("result") or {}
    if job["status"] == "cancelled":
        raise ToolError("Il lavoro è stato annullato.")
    if job["status"] == "error":
        raise ToolError(f"{fmt.clean(job.get('error'), 400, quotes=True)}\n{_testo(job.get('detail'), 5000)}".strip())
    if job["type"] == "attrezzo.codice":
        passi = fatto.get("passi") or 0
        cambi = ("Il progetto non è cambiato." if not passi else f"Fatto sul progetto vero: {passi} passi nello storico." if fatto.get("applicato")
                 else f"Era una prova su una copia ({passi} modifiche): il progetto vero NON è cambiato. Se va bene, lo stesso codice con applica=true.")
        return "\n".join(x for x in (_testo(fatto.get("testo"), 8000), fatto.get("stampe") and f"Stampato:\n{_testo(fatto['stampe'], 4000)}", cambi) if x)
    if job["type"] == "attrezzo.prova":
        if fatto.get("ok"):
            return f"«{fatto['attrezzo']}» è salvato e la prova riesce." + (f"\n{_testo(fatto['messaggio'], 2000)}" if fatto.get("messaggio") else "") + "\nOra si può usare con azione «usa»."
        dopo = "\nLa versione di prima funzionava: «crea» senza codice la rimette." if prima else ""
        return f"«{fatto['attrezzo']}» è salvato ma la prova NON riesce. Va corretto e ricreato.\n{_testo(fatto.get('messaggio'), 5000)}{dopo}"
    passi = fatto.get("passi") or 0
    cambi = "Il progetto non è cambiato." if not passi else f"Modifiche nello storico: {passi} (`undo_changes` le toglie). Ora `listen_back`."
    return "\n".join(x for x in (_testo(fatto.get("testo"), 8000), fatto.get("stampe") and f"Stampato: {_testo(fatto['stampe'], 2000)}", cambi) if x)
