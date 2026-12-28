"""La riga <dashboard> aggiunta a ogni messaggio: cosa ha davanti l'utente."""
from __future__ import annotations

import re
from typing import Any

from plak.mcp import marks
from plak.mcp.fmt import clean, clock
from plak.mcp.studio import normalize_ui
from plak.mcp.timeline import Grid


def quoted(value: object, limit: int) -> str:
    """Nomi presi da file e video: su una riga sola e senza i segni che aprono o chiudono un blocco."""
    return clean(value, limit).replace("<", "‹").replace(">", "›")


MARKS = 6
ALL_SAVED = "tutti"       # «@bookmarks»


def render(ui: dict[str, Any], project: dict[str, Any] | None, verses: list[dict[str, Any]] | None = None) -> str:
    if not project:
        return "<dashboard>Nessun progetto aperto (schermata iniziale).</dashboard>"
    parts = [f"Progetto aperto: «{quoted(project['name'], 60)}» ({project['id']}), {project['bpm']:g} bpm, "
             f"{quoted(project.get('key'), 16) or 'tonalità ignota'}."]
    if parent := project.get("parent"):
        parts.append(f"È una variante di «{quoted(parent.get('song'), 60)}», nata da {parent['id']}.")
    grid, here = Grid(project), ui.get("projectId") == project["id"]
    if here:
        track = next((t for t in project["tracks"] if t["id"] == ui.get("trackId")), None)
        if track:
            parts.append(f"Traccia selezionata: «{quoted(track['name'], 40)}» ({track['id']}).")
        else:
            parts.append("Nessuna traccia selezionata.")
        if ui.get("playhead") is not None:
            head = float(ui["playhead"])
            parts.append(f"Cursore a {clock(head)} (battuta {grid.label(head)}).")
        if loop := ui.get("loop"):
            parts.append(f"Loop da battuta {grid.label(loop['start'])} a {grid.label(loop['end'])}.")
        if ui.get("playing"):
            parts.append("Sta suonando.")
    if left := project.get("markers"):
        near = marks.nearest(left, float(ui.get("playhead") or 0) if here else 0.0, MARKS)
        more = f" (altri {len(left) - MARKS} in `read_project`)" if len(left) > MARKS else ""
        parts.append("Segnaposti: " + "; ".join(marks.line(n, m, grid, verses or [], quoted) for n, m in near) + more + ".")
    return f"<dashboard>{' '.join(parts)}</dashboard>"


_SPAN = re.compile(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)")


def tagged(text: str, tags: list[dict[str, str]], project_id: str | None) -> tuple[str, list[dict[str, str]]]:
    """Ciò che l'utente ha indicato con «@»: il blocco per Claude e le voci buone, da tenere col messaggio.
    Vale solo ciò che esiste davvero ed è ancora scritto nel testo."""
    from plak.attrezzi import scaffale
    from plak.core import saved
    from plak.core.store import store

    tags = [t for t in tags if f"@{t['name']}" in text]
    if not tags:
        return "", []
    kinds = {t["kind"] for t in tags}
    songs = {p["id"]: p for p in store.list_projects()} if "progetto" in kinds else {}
    kept = {s["id"]: s for s in saved.listing()} if "salvato" in kinds else {}
    kit = {a["nome"] for a in scaffale.elenco()} if "attrezzo" in kinds else set()
    project = store.get(project_id).model_dump() if project_id and kinds & {"traccia", "punto"} else {"tracks": [], "markers": []}
    lines, good = [], []
    for tag in tags:
        kind, key, what = tag["kind"], tag["id"], ""
        if kind == "progetto" and (song := songs.get(key)):
            what = f"progetto «{quoted(song['name'], 60)}» ({key})"
        elif kind == "salvato" and key == ALL_SAVED:
            rows = "; ".join(f"«{quoted(s['name'], 60)}» ({s['id']}, da «{quoted(s['projectName'], 40)}»)" for s in list(kept.values())[:40])
            what = f"tutti i salvati dell'utente: {rows}. Scegli quelli che c'entrano e studiali con `manage_saved`" if rows else "i salvati dell'utente: per ora nessuno"
        elif kind == "salvato" and (one := kept.get(key)):
            inside = ", ".join(f"«{quoted(q['name'], 40)}»" for q in one.get("pieces") or [])
            what = f"{f'insieme salvato, fatto di {inside}:' if inside else 'salvato'} «{quoted(one['name'], 60)}» ({key})"
        elif kind == "attrezzo" and key == "search_web":
            what = "la rete: cerca online e leggi le pagine che servono"
        elif kind == "attrezzo" and key in kit:
            what = f"attrezzo `{key}`: usalo con `custom_tools`"
        elif kind == "traccia" and (track := next((t for t in project["tracks"] if t["id"] == key), None)):
            what = f"traccia «{quoted(track['name'], 40)}» ({key})"
        elif kind == "punto" and project_id:
            mark = next((m for m in project.get("markers") or [] if m["id"] == key), None)
            span = _SPAN.fullmatch(key)
            if mark or span:
                start, end = (mark["start"], mark.get("end")) if mark else (float(span[1]), float(span[2]))
                grid = Grid(project)
                what = f"da {clock(start)} a {clock(end)} (battute {grid.label(start)}–{grid.label(end)})" if end else f"punto a {clock(start)} (battuta {grid.label(start)})"
                what = f"segnaposto {key}, {what}" if mark else what
        if what:
            lines.append(f"@{quoted(tag['name'], 60)} = {what}")
            good.append(tag)
    return (f"<riferimenti>\n{chr(10).join(lines)}\n</riferimenti>" if lines else ""), good


def asked(project_id: str | None) -> str:
    """La richiesta che Claude si è fissato: resta davanti finché non ne fissa un'altra."""
    from plak.core.store import store
    from plak.remix import asked as wishes

    if not project_id or not (data := wishes.load(store, project_id)):
        return ""
    if data.get("action") != "fissa" and data.get("rows") and all(r["ok"] for r in data["rows"]):
        return f"<richiesta>\nFissata con `check_request`: «{quoted(data['request'], 600)}». All'ultimo controllo le attese erano rispettate tutte ({len(data['rows'])}): se adesso chiede altro, questa è chiusa.\n</richiesta>"
    rows = "\n".join(f"{'✓' if r['ok'] else '✗'} {quoted(r['text'], 200)}" for r in data.get("rows", []))
    when = "com'era prima di cominciare" if data.get("action") == "fissa" else "all'ultimo controllo"
    return f"<richiesta>\nFissata con `check_request`: «{quoted(data['request'], 600)}». Attese, {when}:\n{rows}\n</richiesta>"


async def build(port: int, project_id: str | None) -> tuple[str, dict[str, str]]:
    """Legge dal demone stesso (loopback): la riga <dashboard> e i nomi delle tracce per le etichette."""
    import httpx

    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=10) as client:
        ui_response = await client.get("/api/ui")
        ui = normalize_ui(ui_response.json()) if ui_response.status_code == 200 else {}
        project, verses = None, []
        if project_id:
            response = await client.get(f"/api/projects/{project_id}")
            if response.status_code == 404:
                raise ValueError("Il progetto della chat non esiste più.")
            if response.status_code == 200:
                project = response.json()
                if project.get("markers"):
                    words = await client.get(f"/api/projects/{project_id}/words")
                    verses = words.json()["lines"] if words.status_code == 200 else []
    names = {t["id"]: t["name"] for t in (project or {}).get("tracks", [])}
    return render(ui, project, verses), names
