"""La riga <dashboard> aggiunta a ogni messaggio: cosa ha davanti l'utente."""
from __future__ import annotations

import re
from typing import Any

from plak.core.lang import t
from plak.mcp import marks
from plak.mcp.fmt import clean, clock
from plak.mcp.studio import normalize_ui
from plak.mcp.timeline import Grid

from . import helpers


def quoted(value: object, limit: int) -> str:
    """Nomi presi da file e video: su una riga sola e senza i segni che aprono o chiudono un blocco."""
    return clean(value, limit).replace("<", "‹").replace(">", "›")


MARKS = 6
ALL_SAVED = "tutti"       # «@bookmarks» # it


def silent(tracks: list[dict[str, Any]]) -> str:
    """Why a part may not be heard, when it is because of the buttons: people ask it as “I hear nothing”."""
    def those(found: list[dict[str, Any]]) -> str:
        return ", ".join(f"“{quoted(x['name'], 40)}”" for x in found[:MARKS]) + (f" and {len(found) - MARKS} more" if len(found) > MARKS else "")

    # The original mix lies muted under its separated tracks from the import on: it says nothing.
    solo, off = [x for x in tracks if x.get("solo")], [x for x in tracks if x.get("mute") and (x.get("role") != "mix" or len(tracks) == 1)]
    empty = [x for x in tracks if not x.get("mute") and sum(c["duration"] for c in x.get("clips", []) if c.get("muted")) > 0.8 * sum(c["duration"] for c in x.get("clips", []))]
    parts = [f"{what} {those(found)}" for what, found in (("soloed (only this is heard):", solo), ("muted:", off), ("with nearly all its clips muted:", empty)) if found]
    return f"Tracks {'; '.join(parts)}." if parts else ""


def render(ui: dict[str, Any], project: dict[str, Any] | None, verses: list[dict[str, Any]] | None = None) -> str:
    if not project:
        return "<dashboard>No project open (start screen).</dashboard>"
    parts = [f"Open project: “{quoted(project['name'], 60)}” ({project['id']}), {project['bpm']:g} bpm, "
             f"{quoted(project.get('key'), 16) or 'unknown key'}."]
    if parent := project.get("parent"):
        parts.append(f"It is a variant of “{quoted(parent.get('song'), 60)}”, born from {parent['id']}.")
    grid, here = Grid(project), ui.get("projectId") == project["id"]
    if here:
        track = next((t for t in project["tracks"] if t["id"] == ui.get("trackId")), None)
        if track:
            parts.append(f"Selected track: “{quoted(track['name'], 40)}” ({track['id']}).")
        else:
            parts.append("No track selected.")
        if ui.get("playhead") is not None:
            head = float(ui["playhead"])
            parts.append(f"Cursor at {clock(head)} (bar {grid.label(head)}).")
        if loop := ui.get("loop"):
            parts.append(f"Loop from bar {grid.label(loop['start'])} to {grid.label(loop['end'])}.")
        if ui.get("playing"):
            parts.append("It is playing.")
    if quiet := silent(project["tracks"]):
        parts.append(quiet)
    if left := project.get("markers"):
        near = marks.nearest(left, float(ui.get("playhead") or 0) if here else 0.0, MARKS)
        more = f" ({len(left) - MARKS} more in `read_project`)" if len(left) > MARKS else ""
        parts.append("Markers: " + "; ".join(marks.line(n, m, grid, verses or [], quoted) for n, m in near) + more + ".")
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
    songs = {p["id"]: p for p in store.list_projects()} if "progetto" in kinds else {}  # it
    kept = {s["id"]: s for s in saved.listing()} if "salvato" in kinds else {}  # it
    kit = {a["nome"] for a in scaffale.elenco()} if "attrezzo" in kinds else set()  # it
    project = store.get(project_id).model_dump() if project_id and kinds & {"traccia", "punto"} else {"tracks": [], "markers": []}  # it
    crew = {h["name"] for h in helpers.listing()} if "helper" in kinds else set()
    lines, good = [], []
    for tag in tags:
        kind, key, what = tag["kind"], tag["id"], ""
        if kind == "progetto" and (song := songs.get(key)):  # it
            what = f"project “{quoted(song['name'], 60)}” ({key})"
        elif kind == "salvato" and key == ALL_SAVED:
            rows = "; ".join(f"“{quoted(s['name'], 60)}” ({s['id']}, from “{quoted(s['projectName'], 40)}”)" for s in list(kept.values())[:40])
            what = f"all of the user's saved items: {rows}. Pick the relevant ones and study them with `manage_saved`" if rows else "the user's saved items: none yet"
        elif kind == "salvato" and (one := kept.get(key)):
            inside = ", ".join(f"“{quoted(q['name'], 40)}”" for q in one.get("pieces") or [])
            what = f"{f'saved set, made of {inside}:' if inside else 'saved item'} “{quoted(one['name'], 60)}” ({key})"
        elif kind == "helper" and key in crew:
            what = f"your helper `{key}`: hand it this task with `Agent`"
        elif kind == "attrezzo" and key == "search_web":
            what = "the web: search online and read the pages you need"
        elif kind == "attrezzo" and key in kit:
            what = f"custom tool `{key}`: use it with `custom_tools`"
        elif kind == "traccia" and (track := next((t for t in project["tracks"] if t["id"] == key), None)):  # it
            what = f"track “{quoted(track['name'], 40)}” ({key})"
        elif kind == "punto" and project_id:  # it
            mark = next((m for m in project.get("markers") or [] if m["id"] == key), None)
            span = _SPAN.fullmatch(key)
            if mark or span:
                start, end = (mark["start"], mark.get("end")) if mark else (float(span[1]), float(span[2]))
                grid = Grid(project)
                what = f"from {clock(start)} to {clock(end)} (bars {grid.label(start)}–{grid.label(end)})" if end else f"point at {clock(start)} (bar {grid.label(start)})"
                what = f"marker {key}, {what}" if mark else what
        if what:
            lines.append(f"@{quoted(tag['name'], 60)} = {what}")
            good.append(tag)
    return (f"<references>\n{chr(10).join(lines)}\n</references>" if lines else ""), good


KIT = 40


def kit() -> str:
    """Claude's own tools, once at the start of a conversation: knowing they are there it uses them again, instead of writing them again. The most used first."""
    from plak.attrezzi import scaffale

    own = sorted((a for a in scaffale.elenco() if not a["serie"] and (a["prova"] or {}).get("ok")), key=lambda a: -a["uses"])
    if not own:
        return ""
    more = f"\n({len(own) - KIT} more in “list”)" if len(own) > KIT else ""
    return "<own_tools>\nMade by you in earlier work, ready with `custom_tools` “run” (parameters: “list” with `name`):\n" + "\n".join(f"{a['nome']}: {quoted(a['descrizione'], 90)}" for a in own[:KIT]) + more + "\n</own_tools>"


def asked(project_id: str | None) -> str:
    """La richiesta che Claude si è fissato: resta davanti finché non ne fissa un'altra."""
    from plak.core.store import store
    from plak.remix import asked as wishes

    if not project_id or not (data := wishes.load(store, project_id)):
        return ""
    setting = data.get("action") in ("fissa", "set")  # it
    held = f"\nStill true from before: {quoted(kept, 400)}" if (kept := wishes.still(data)) else ""
    if not setting and data.get("rows") and all(r["ok"] for r in data["rows"]):
        return f"<request>\nWritten down with `check_request`: “{quoted(data['request'], 600)}”. At the last check all expectations were met ({len(data['rows'])}): if they now ask for something else, this one is closed.{held}\n</request>"
    rows = "\n".join(f"{'✓' if r['ok'] else '✗'} {quoted(r['text'], 200)}" for r in data.get("rows", []))
    when = "as it was before you started" if setting else "at the last check"
    return f"<request>\nWritten down with `check_request`: “{quoted(data['request'], 600)}”. Expectations, {when}:\n{rows}{held}\n</request>"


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
                raise ValueError(t("The chat’s project no longer exists."))
            if response.status_code == 200:
                project = response.json()
                if project.get("markers"):
                    words = await client.get(f"/api/projects/{project_id}/words")
                    verses = words.json()["lines"] if words.status_code == 200 else []
    names = {t["id"]: t["name"] for t in (project or {}).get("tracks", [])}
    return render(ui, project, verses), names
