"""Creare musica: strumenti, parti scritte, beat, accompagnamenti, conversioni, generazione neurale."""
from __future__ import annotations

from typing import Any, Literal

import anyio.to_thread

from . import balance, fmt, instruments, tracks
from .timeline import fold
from .app import tool
from .stdio import Context, ToolError
from .studio import check, pending, studio


@tool("find_instruments", read=True)
def strumenti(cerca: str = "", famiglia: str = "") -> str:
    """Cerca uno strumento nel catalogo: «organo», «basso elettrico», «808». Senza argomenti elenca le famiglie. L'id serve a `write_part`, `add_accompaniment` e `convert_track`, che accettano anche una descrizione."""
    items = instruments.catalog()
    if famiglia:
        items = [i for i in items if fold(famiglia) in fold(i.get("family", ""))]
    if not cerca and not famiglia:
        counts: dict[str, int] = {}
        for item in items:
            counts[item.get("family", "?")] = counts.get(item.get("family", "?"), 0) + 1
        return ("Famiglie: " + ", ".join(f"{fmt.clean(k, 30)} ({v})" for k, v in counts.items())
                + ". Cerca con `cerca` o `famiglia`.")
    found = instruments.search(items, cerca) if cerca else items
    if not found:
        return f"Niente per {fmt.quote(cerca)}. Prova con la famiglia (senza argomenti le elenca)."
    more = f"\n… e altri {len(found) - 24}" if len(found) > 24 else ""
    return instruments.lines(found[:24]) + more


async def _job(ctx: Context, kind: str, params: dict[str, Any], pid: str) -> str:
    job = await anyio.to_thread.run_sync(studio.start_job, kind, params, pid)
    job = await studio.follow(ctx, job["id"])
    check(job)
    if job["status"] != "done":
        return pending(job)
    return await anyio.to_thread.run_sync(_new_track, pid, job.get("result") or {})


def _new_track(pid: str, result: dict[str, Any]) -> str:
    tracks_ = studio.project(pid)["tracks"]
    made = next((t for t in tracks_ if t["id"] == result.get("trackId")), tracks_[-1] if tracks_ else None)
    if not made:
        return "Fatto."
    notes = sum(len(c.get("notes") or []) for c in made["clips"])
    what = f"{made.get('instrument')}, {notes} note" if made["kind"] == "midi" else "audio"
    style = f", stile {fmt.clean(result['style'], 30)}" if result.get("style") else ""
    return (f"Fatto: {fmt.quote(made['name'], 40)} {made['id']} ({what}{style}), volume {fmt.db(made.get('gainDb') or 0)}.\n"
            "Prossimo passo: `listen_back`, poi regola con `mix_tracks`.")


def _span(project: dict[str, Any], da: str, a: str) -> dict[str, float]:
    start, end = studio.grid(project).span(da, a, studio.ui().get("playhead"))
    return {k: v for k, v in (("start", start), ("end", end)) if v is not None}


@tool("add_accompaniment")
async def accompagna(ctx: Context, strumento: str, stile: str = "", da: str = "", a: str = "",
                     densita: float = 0.5, ottava: int = 0, progetto: str = "") -> str:
    """Aggiunge uno strumento che accompagna il brano da solo, seguendone accordi, tonalità e tempo: organo sotto la voce, archi nel ritornello, basso, arpeggi, batteria. Per note decise da te: `write_part`.

    strumento: id o descrizione. stile: «pad», «arpeggio», «ballad», «ritmico»…, secondo lo strumento; vuoto = automatico. da/a: solo un tratto. densita 0-1. ottava -2..2."""
    def prepare() -> tuple[dict[str, Any], str]:
        project = studio.project(progetto)
        params: dict[str, Any] = {"instrument": instruments.resolve(strumento)["id"], **_span(project, da, a)}
        if stile:
            params["style"] = stile
        if densita != 0.5:
            params["density"] = densita
        if ottava:
            params["octave"] = ottava
        return params, project["id"]

    params, pid = await anyio.to_thread.run_sync(prepare)
    return await _job(ctx, "accompany", params, pid)


@tool("convert_track")
async def converti(ctx: Context, traccia: str, strumento: str = "", tieni_originale: bool = False,
                   ottava: int = 0, semplifica: float = 0.0, da: str = "", a: str = "", progetto: str = "") -> str:
    """Fa suonare una traccia da un altro strumento (chitarra → organo). Se è audio ne trascrive le note in una traccia nuova e zittisce l'originale; senza `strumento` ricava solo le note. Se è già a note il cambio è immediato.

    semplifica 0-1: toglie note spurie e abbellimenti. ottava -2..2. da/a valgono solo senza strumento."""
    def prepare() -> tuple[str, dict[str, Any], str]:
        project = studio.project(progetto)
        track = tracks.find(project, traccia, studio.selected())
        if track["kind"] == "midi":     # le note ci sono già: si cambia chi le suona
            if not strumento:
                raise ToolError(f"{fmt.quote(track['name'], 40)} ha già le sue note: leggile con `read_notes`.")
            return "", {"said": _swap(project, track, instruments.resolve(strumento), ottava, tieni_originale)}, project["id"]
        if not strumento:
            return "transcribe", {"trackId": track["id"], **_span(project, da, a)}, project["id"]
        params: dict[str, Any] = {"trackId": track["id"], "instrument": instruments.resolve(strumento)["id"],
                                  "muteOriginal": not tieni_originale}
        if ottava:
            params["octave"] = ottava
        if semplifica:
            params["simplify"] = semplifica
        return "convert", params, project["id"]

    kind, params, pid = await anyio.to_thread.run_sync(prepare)
    if not kind:
        return params["said"]
    return await _job(ctx, kind, params, pid)


def _swap(project: dict[str, Any], track: dict[str, Any], item: dict[str, Any], octave: int, keep: bool) -> str:
    """Un altro strumento suona le stesse note, all'ottava in cui gli stanno meglio (o a quella chiesta)."""
    low, high = item.get("low", 0), item.get("high", 127)
    drums = item.get("family") == "Batterie"
    pitches = [n["pitch"] + int(c.get("transpose") or 0) for c in track["clips"] for n in c.get("notes") or []]

    def outside(shift: int) -> int:
        return sum(not low <= p + 12 * shift <= high for p in pitches)

    if not octave and not drums:
        octave = min(range(-3, 4), key=lambda k: (outside(k), abs(k)))
    target, reference = track["id"], track["name"]
    heard = balance.levels(project["id"])
    if keep:
        before = {t["id"] for t in project["tracks"]}
        after = studio.apply(project["id"], [{"op": "track.duplicate", "trackId": target}], f"Copia di {track['name']}")
        track = next(t for t in after["tracks"] if t["id"] not in before)
        target = track["id"]
    ops: list[dict[str, Any]] = [{"op": "track.update", "trackId": target, "patch": {
        "instrument": item["id"], "instrumentParams": {}, **({"name": f"{track['name']} ({item['name']})"} if keep else {})}}]
    if octave:
        ops += [{"op": "clip.update", "trackId": target, "clipId": c["id"],
                 "patch": {"transpose": (c.get("transpose") or 0) + 12 * octave}} for c in track["clips"]]
    studio.apply(project["id"], ops, f"{track['name']} suonata da {item['name']}")
    name = f"{track['name']} ({item['name']})" if keep else track["name"]
    level = "" if drums else balance.match(project["id"], target, name, heard.get(reference))
    moved = f", {'su' if octave > 0 else 'giù'} di {abs(octave)} ottav{'a' if abs(octave) == 1 else 'e'}" if octave else ""
    left = f" {outside(octave)} note restano fuori dalla sua estensione e si spostano d'ottava." if outside(octave) else ""
    return (f"Fatto: {fmt.quote(track['name'], 40)} ora è suonata da {item['name']} ({item['id']}), stesse note{moved}{level}.{left}\n"
            "Prossimo passo: `listen_back`.")


MODES = {"nuova": "text", "simile": "similar", "strato": "layer", "rifai": "repaint", "continua": "extend",
         "stile": "restyle"}


@tool("generate_audio")
async def genera_neurale(ctx: Context, descrizione: str = "",
                         modo: Literal["nuova", "simile", "strato", "rifai", "continua", "stile"] = "nuova",
                         traccia: list[str] | None = None, da: str = "", a: str = "", secondi: float = 0,
                         quanto_diverso: float = 0.5, versioni: int = 1, parole: str = "", lingua: str = "",
                         seme: int | None = None, tieni_originale: bool = False, nuovo_progetto: bool = False,
                         bpm: float = 0, tonalita: str = "", progetto: str = "") -> str:
    """Audio nuovo da un modello neurale locale, che non si ritocca nota per nota: solo se l'utente lo chiede o per una parte cantata. Per tutto il resto `run_code` con `suoni`, `write_part`, `create_beat`. La prima volta leggi read_guide("neurale").

    descrizione: IN INGLESE, strumento voluto per primo, poi genere e atmosfera.
    modo: nuova · simile (variante) · strato (uno strumento in più) · rifai (rigenera da/a) · continua (allunga) · stile (stesso brano, altro stile).
    traccia: quelle che il modello ascolta (vuoto = tutte). secondi: max 240. quanto_diverso 0-1. versioni 1-4 (dalla seconda mute). parole: testo da cantare, con lingua «it», «en»…"""
    def prepare() -> tuple[dict[str, Any], str | None]:
        studio.demone.ensure()
        params: dict[str, Any] = {"mode": MODES[modo], "prompt": descrizione}
        pid = None
        if not (nuovo_progetto and modo == "nuova"):
            if progetto or studio.current or studio.ui().get("projectId") or studio.summaries():
                pid = studio.project_id(progetto)
        if pid:
            project = studio.project(pid)
            params.update(_span(project, da, a))
            if traccia:
                params["trackIds"] = [tracks.find(project, t, studio.selected())["id"] for t in traccia]
        elif modo != "nuova":
            raise ToolError("Questo modo lavora su un progetto esistente: indica `progetto`.")
        if quanto_diverso != 0.5:
            params["strength"] = quanto_diverso
        if parole.strip():
            params.update(lyrics=parole, instrumental=False, language=lingua or "unknown")
        if tieni_originale:
            params["muteOriginal"] = False
        for key, value in (("duration", secondi), ("bpm", bpm), ("key", tonalita), ("seed", seme)):
            if value or value == 0 and key == "seed":
                params[key] = value
        if versioni != 1:
            params["variations"] = versioni
        return params, pid

    params, pid = await anyio.to_thread.run_sync(prepare)
    job = await anyio.to_thread.run_sync(studio.start_job, "generate.neural", params, pid)
    job = await studio.follow(ctx, job["id"])
    check(job)
    if job["status"] != "done":
        return pending(job)
    return await anyio.to_thread.run_sync(_generated, job.get("result") or {}, pid)


def _generated(result: dict[str, Any], pid: str | None) -> str:
    asked, pid = pid, result.get("projectId") or pid or ""
    if pid != studio.current:
        studio.worked(pid, show=True) if pid == asked else studio.open(pid)
    project = studio.project(pid)
    grid = studio.grid(project)
    made = [t for t in project["tracks"] if t["id"] in (result.get("trackIds") or [])]
    names = ", ".join(f"{fmt.quote(t['name'], 50)} {t['id']}{' (muta)' if t.get('mute') else ''}" for t in made)
    span = f" (battute {grid.label(result['start'])}→{grid.label(result['end'])})" if "end" in result else ""
    seeds = ", ".join(str(s) for s in result.get("seeds") or [])
    return f"Generato{span}: {names or 'traccia nuova'}. Semi: {seeds}.\nProssimo passo: `listen_back`, poi `mix_tracks`."
