"""Unire bene: sciogliere una base nell'altra, attaccare una voce all'altra, controllare ciò che l'utente ha chiesto."""
from __future__ import annotations

from typing import Any, Literal

import anyio.to_thread

from . import fmt, tracks
from .app import tool
from .stdio import Context, ToolError
from .studio import check, pending, studio
from .t_parole import stamp


async def _run(ctx: Context, kind: str, params: Any) -> str:
    """`params`: dal progetto agli argomenti del lavoro."""
    def start(ref: str = "") -> dict[str, Any]:
        studio.demone.ensure()
        project = studio.project(params.ref)
        return studio.start_job(kind, params(project), project["id"])

    job = await studio.follow(ctx, (await anyio.to_thread.run_sync(start))["id"])
    check(job)
    return await anyio.to_thread.run_sync(show, job) if job["status"] == "done" else pending(job)


def _for(ref: str):
    """Segna di quale progetto si parla."""
    def mark(fn):
        fn.ref = ref
        return fn
    return mark


@tool("dissolve_beats")
async def dissolvi(ctx: Context, da_base: str, a_base: str, inizio: str, pieno: str, ritorno: str = "", fine: str = "", tieni_db: float | None = None,
                   curva: Literal["dolce", "dritta"] = "dolce", filtro: bool = True, scambio_bassi: str = "", insieme: float | None = None, progetto: str = "") -> str:
    """Scioglie una base nell'altra dentro a un progetto che le ha già tutte e due (un remix): la prima se ne va mentre la seconda entra, e le voci non si toccano. Applica, misura battuta per battuta e dice se la dissolvenza si sente davvero. Per le voci c'è `join_phrases`.

    da_base / a_base: il nome del brano nel remix («Old Fashion»), o tracce separate da virgole. inizio: dove comincia a entrare la seconda; pieno: dove la prima è sparita. Perché si noti servono 4-8 battute; sotto 2 è uno stacco.
    ritorno / fine: per tornare alla prima base, dove comincia e dove finisce il ritorno. tieni_db: quanto della prima resta sotto (-12); vuoto = sparisce.
    insieme: per quanti secondi le due basi devono sentirsi alla pari («nessuno stacco»: 6-10); il tratto da `inizio` a `pieno` dev'essere più lungo di un quarto.
    filtro: la seconda si apre da cupa a piena mentre entra. I bassi si scambiano su una battuta, al centro o in `scambio_bassi`.
    Sostituisce le dissolvenze che ci sono già lì, comprese quelle di `remix_songs`, e allunga le clip tagliate."""
    @_for(progetto)
    def params(project: dict[str, Any]) -> dict[str, Any]:
        grid, head = studio.grid(project), studio.ui().get("playhead")
        out: dict[str, Any] = {"first": da_base, "second": a_base, "curve": curva, "sweep": filtro}
        for key, value in (("start", inizio), ("full", pieno), ("back", ritorno), ("end", fine), ("swap", scambio_bassi)):
            if value:
                out[key] = grid.time(value, head)
        if tieni_db is not None:
            out["keep"] = tieni_db
        if insieme:
            out["together"] = max(0.0, min(insieme, 120.0))
        return out

    return await _run(ctx, "dissolve", params)


@tool("join_phrases")
async def attacca(ctx: Context, dopo: str = "", attacca: str = "", fino_a: str = "", respiro: float | None = None, voce_prima: str = "", voce_seconda: str = "",
                  porta_base: bool = True, progetto: str = "") -> str:
    """Una voce finisce una parola e un'altra attacca subito la sua: dopo «taglia un dito» → «esco». Per due voci già nello stesso progetto (un remix). Sposta la seconda restando a tempo, toglie ciò che si accavalla, riascolta su una copia e applica solo se si capisce. Se la seconda voce ha sotto la sua base, la base la segue. Le basi si sciolgono dopo, con `dissolve_beats`.

    dopo: le ultime parole della prima voce, com'è cantata; attacca: le prime della seconda. Vuoti tutti e due = propone coppie che fanno rima. fino_a: dove smette la seconda (vuoto = continua com'era).
    respiro: secondi minimi fra le due (vuoto = il più vicino a tempo). porta_base: falso = si sposta solo la voce. voce_prima / voce_seconda: la traccia, se le stesse parole ci sono in più voci."""
    if bool(dopo) != bool(attacca):
        raise ToolError("Servono tutte e due: le parole che finiscono (`dopo`) e quelle che partono (`attacca`). Senza nessuna delle due propongo io delle coppie.")

    @_for(progetto)
    def params(project: dict[str, Any]) -> dict[str, Any]:
        clean = lambda x: x.strip("«»\"“”' ")  # noqa: E731
        out: dict[str, Any] = {"first": clean(dopo), "then": clean(attacca), "until": clean(fino_a), "band": porta_base}
        for key, ref in (("voice_first", voce_prima), ("voice_then", voce_seconda)):
            if ref:
                out[key] = tracks.find(project, ref, studio.selected())["id"]
        if respiro is not None:
            out["breath"] = max(0.0, min(respiro, 10.0))
        return out

    return await _run(ctx, "join", params)


@tool("check_request")
async def richiesta(ctx: Context, azione: Literal["fissa", "controlla"] = "controlla", richiesta: str = "", attese: list[dict[str, Any]] | None = None, progetto: str = "") -> str:
    """Controlla che il risultato sia quello che l'utente ha chiesto, non solo che suoni pulito. `fissa` prima di toccare: la richiesta con le sue parole e le attese misurabili; dice anche com'è adesso. `controlla` a lavoro finito: misura e riascolta punto per punto.

    Serve per richieste con un punto preciso, delle parole, un prima e un dopo, o qualcosa che non deve cambiare. attese, da 1 a 12, su ciò che si deve sentire e non sui passi che farai:
    - {tipo:"segue", prima:"taglia un dito", poi:"esco", entro:1}: dopo le prime parole vengono subito le seconde (entro: secondi)
    - {tipo:"si_sente"|"non_si_sente", testo, da?, a?}: parole cantate
    - {tipo:"livello", cosa, da, a, come:"cresce"|"cala"|"tace"|"suona"|"costante"}: una traccia, un brano del remix o «tutto»
    - {tipo:"insieme", uno, altro, da, a}: due basi o tracce si sentono insieme per almeno metà del tratto
    - {tipo:"uguale", da?, a?, tracce?}: lì non è cambiato niente da quando hai fissato
    - {tipo:"codice", testo, codice}: Python come in `run_code`; l'ultima riga è True se va bene, o [True, numeri]
    In un progetto nuovo (un remix appena creato) si fissa lì."""
    if azione == "fissa" and not (richiesta.strip() and attese):
        raise ToolError("Per fissare servono `richiesta` (con le parole dell'utente) e `attese`.")

    @_for(progetto)
    def params(project: dict[str, Any]) -> dict[str, Any]:
        return {"action": azione, "request": richiesta, "expects": attese} if azione == "fissa" else {"action": azione}

    return await _run(ctx, "request.check", params)


# --- le risposte ---

def show(job: dict[str, Any]) -> str:
    return {"dissolve": _blend, "join": _join, "request.check": _asked}[job["type"]](job["result"], job["projectId"])


def _blend(r: dict[str, Any], pid: str) -> str:
    grid = studio.grid(studio.project(pid))
    when = lambda t: f"{stamp(t)} (b{grid.label(t)})"  # noqa: E731
    last = r["end"] if r.get("end") is not None else r["full"]
    lines = [f"Dissolvenza {'rifatta' if r['again'] else 'fatta'}: da {when(r['start'])} a {when(r['full'])}" + (f", ritorno da {when(r['back'])} a {when(last)}" if r.get("back") is not None else "") + ".",
             f"Esce: {', '.join(r['first'])}. Entra: {', '.join(r['second'])}.", "Battuta: prima base | seconda | tutto (dB)"]
    lines += [f"b{grid.label(x['start'])}: {x['a']:.0f} | {x['b']:.0f} | {x['mix']:.0f}" for x in r["rows"][:40]]
    lines.append(f"Si sentono insieme per {fmt.num(r['together'], 1)} s; il totale oscilla di {fmt.num(r['swing'], 1)} dB.")
    if r.get("wanted") and r["together"] < 0.8 * r["wanted"]:
        lines.append(f"Attenzione: ne servivano {fmt.num(r['wanted'], 1)}. Una base è molto più piano dell'altra: guarda le colonne e pareggiala con `mix_tracks`.")
    elif not r.get("wanted") and r["together"] < 2 * grid.bar_length:
        lines.append("Attenzione: è poco, all'orecchio sembra uno stacco. Rifalla con `insieme` (secondi) e un tratto più lungo.")
    if r["swing"] > 6:
        lines.append("Attenzione: il volume cambia molto lungo il tratto. Guarda se una base è più piano in partenza e pareggiala con `mix_tracks`.")
    lines += [f"Nota: {fmt.clean(n, 200, quotes=True)}." for n in r["notes"]]
    link = f"plak:{stamp(max(0, r['start'] - 4))}-{stamp(last + 4)}"
    return "\n".join([*lines, f"Da far sentire: `{link}`; solo le basi: `{link}?solo={','.join(r['ids'])}`."])


def _join(r: dict[str, Any], pid: str) -> str:
    if "pairs" in r:
        rows = [f"- {fmt.clean(x['a'], 40)} {stamp(x['first']['end'])} {fmt.clean(x['first']['text'], 80, quotes=True)} → {fmt.clean(x['b'], 40)} {stamp(x['second']['start'])} {fmt.clean(x['second']['text'], 80, quotes=True)} (rima in -{x['sound']})"
                for x in r["pairs"]]
        return "\n".join(["Coppie che possono agganciarsi (fine della prima voce → inizio della seconda):", *rows]) if rows else "Fra le due voci non trovo rime chiare: leggi i testi con `read_lyrics` e scegli tu le parole."
    one, two = fmt.quote(r["first"], 60), fmt.quote(r["then"], 60)
    if not r["applied"]:
        return (f"Non applicato: provato su una copia, {fmt.clean(r['seen']['why'], 200, quotes=True)}. Lì si sente: {fmt.quote(r['seen'].get('heard') or 'niente', 300)}. "
                "Prova con `respiro` 0.2, con una parola in più o in meno, o con un'altra coppia (senza argomenti ne propongo io).")
    grid = studio.grid(studio.project(pid))
    lines = [f"Fatto e riascoltato: {one} finisce a {stamp(r['end'])}, dopo {fmt.num(max(0.0, r['gap']), 2)} s attacca {two} a {stamp(r['start'])} (b{grid.label(r['start'])}); canta fino a {stamp(r['stop'])}.",
             f"Si sente: {fmt.quote(r['seen']['heard'], 300)}."]
    if r.get("restored"):
        lines.append(f"{one} era tagliata via: rimessa allungando la sua clip.")
    if abs(r["beats"]) > 0.01:
        lines.append(f"La seconda voce si è spostata di {fmt.num(r['beats'], 2)} movimenti ({r['step']})" + (f" e con lei la sua base: {', '.join(r['band'])}." if r.get("band") else
                     f". La base è rimasta dov'era: {r['stays']}." if r.get("stays") else ": se la sua base suona lì sotto, ascolta che gli accordi tornino."))
        if r.get("band") and not r["square"]:
            lines.append("Non sono battute intere: dove suonano insieme, i battere delle due basi non cadono insieme. Ascolta il passaggio; se stona, tieni corto il tratto in cui le batterie si sovrappongono.")
    lines += [f"Tolto da {fmt.quote(x['track'], 40)} perché si accavallava: {fmt.quote(x['text'], 160)}." for x in r["removed"]]
    if not r["exact"]:
        lines.append("Attenzione: di una delle due parole il bordo è quello del testo, non del suono: ascolta l'attacco.")
    return "\n".join([*lines, f"Da far sentire: `plak:{stamp(max(0, r['end'] - 4))}-{stamp(r['start'] + 4)}`."])


def _asked(r: dict[str, Any], pid: str) -> str:
    rows = [f"{'✓' if x['ok'] else '✗'} {fmt.clean(x['text'], 200)}: {fmt.clean(x['saw'], 400)}" for x in r["rows"]]
    if r["action"] == "fissa":
        return "\n".join(["Richiesta fissata. Com'è adesso, prima di toccare:", *rows,
                          "Se una cosa da ottenere è già ✓, o l'attesa non misura ciò che voleva l'utente, correggila e fissa di nuovo. A lavoro finito: azione «controlla»."])
    bad = sum(not x["ok"] for x in r["rows"])
    head = "Tutto come chiesto." if not bad else f"{bad} su {len(rows)} non {'torna' if bad == 1 else 'tornano'}: correggi e ricontrolla. Se non si può, dillo all'utente con parole semplici."
    return "\n".join([f"Richiesta: {fmt.quote(r['request'], 300)}. {head}", *rows])
