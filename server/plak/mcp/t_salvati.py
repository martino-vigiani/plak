"""I salvati (tracce e insiemi) e le tracce degli altri progetti: ritrovarle per nome, capirle, riusarne suono, parte o stile."""
from __future__ import annotations

import statistics
from collections import Counter
from typing import Any, Literal

from . import fmt, guard, tracks
from .app import tool
from .notes import describe_notes, pitch_name, timeline_notes
from .stdio import ToolError
from .studio import studio
from .timeline import Grid, fold
from .view import chords_by_bar, effect


def _others(text: str, where: str) -> list[dict[str, Any]]:
    """Tracce di tutti i progetti il cui nome (o quello del progetto, o lo strumento) somiglia a `text`."""
    found = []
    words = fold(text).split()
    recent = sorted(studio.summaries(), key=lambda p: -p.get("updated", 0))
    for info in [p for p in recent if not where or p["id"] == where or fold(where) in fold(p["name"])][:60]:
        project = studio.demone.get(f"/api/projects/{info['id']}")
        for t in project["tracks"]:
            if t["role"] != "mix" and all(w in fold(f"{t['name']} {t.get('instrument') or ''} {project['name']}") for w in words):
                exact = fold(t["name"]) == fold(text)
                found.append({"project": project, "track": t, "exact": exact})
    return sorted(found, key=lambda f: not f["exact"])


def _source(ref: str, where: str) -> dict[str, Any]:
    """Prima tra i salvati, poi in tutti i progetti."""
    if not ref:
        raise ToolError("Indica `cosa`: il nome del salvato o della traccia.")
    saved = studio.demone.get("/api/saved")
    whole, _, part = ref.partition("/")
    text, part = fold(whole.strip("«» ")), fold(part.strip("«» "))
    if not where:
        for test in (lambda s: s["id"] == whole.strip(), lambda s: fold(s["name"]) == text, lambda s: text in fold(f"{s['name']} {s['note']}")):
            if hits := [s for s in saved if test(s)]:
                return _saved(hits[0], part)
            if not part and (inside := [(s, q) for s in saved for q in s.get("pieces") or [] if test({"id": "", "note": "", **{k: q[k] for k in ("name", "note")}})]):
                return _saved(inside[0][0], fold(inside[0][1]["name"]))     # il pezzo di un insieme, chiamato per nome
    found = _others(ref, where)
    if not found:
        raise ToolError(f"Non trovo {fmt.quote(ref)} né tra i salvati né negli altri progetti. Guarda con azione «cerca».")
    exact = [f for f in found if f["exact"]] or found
    if len(exact) > 1 and not where and len({f["project"]["id"] for f in exact}) > 1:
        rows = "; ".join(f"{fmt.quote(f['track']['name'], 40)} in {fmt.quote(f['project']['name'], 40)}" for f in exact[:6])
        raise ToolError(f"Ce n'è più di una: {rows}. Indica anche `da_progetto`.")
    first = exact[0]
    return {"saved": None, "name": first["track"]["name"], "note": "", "from": first["project"]["name"], "project": first["project"], "track": first["track"]}


def _saved(found: dict[str, Any], part: str) -> dict[str, Any]:
    data = studio.demone.get(f"/api/saved/{found['id']}")
    out = {"saved": data["id"], "name": data["name"], "note": data["note"], "from": data["projectName"], "project": data["project"], "track": data["project"]["tracks"][0], "piece": None}
    if (notes := data.get("pieces")) is None:
        return out
    if not part:
        return {**out, "whole": data}
    rows = data["project"]["tracks"]
    track = next((t for t in rows if fold(t["name"]) == part or t["id"] == part), None) or next((t for t in rows if part in fold(t["name"])), None)
    if track is None:
        raise ToolError(f"In {fmt.quote(data['name'])} quel pezzo non c'è. Ci sono: {', '.join(fmt.quote(t['name'], 40) for t in rows)}.")
    return {**out, "name": track["name"], "note": notes.get(track["id"], ""), "from": f"{data['name']}, {data['projectName']}", "track": track, "piece": track["id"]}


@tool("manage_saved", destructive=True)
def salvati(azione: Literal["cerca", "studia", "salva", "usa", "togli"] = "cerca", cosa: str = "", da_progetto: str = "",
            come: Literal["suono", "copia"] = "suono", su: str = "", nota: str = "", pezzi: dict[str, str] | None = None,
            da: str = "", a: str = "", progetto: str = "") -> str:
    """I salvati dell'utente e le tracce di ogni altro progetto: «guarda tra i miei salvati», «usa lo stile del Piano alla Chopin», «rifai qui il momento assurdo».

    cerca: elenca (con `cosa` anche tra le tracce di tutti i progetti). studia: com'è fatto `cosa`. togli.
    salva UNA traccia: `cosa`, e `nota` su cosa la rende bella.
    salva UN INSIEME quando il bello è l'insieme (un momento, un passaggio, un mix, uno stile): UN solo salvato, mai le tracce sciolte. `cosa`=nome, `da`/`a`=il tratto, `pezzi`={traccia: cosa fa lì e come è fatta}, `nota`=testo per un'AI che dovrà rifarlo su un altro brano senza averlo sentito (1.000–3.000 caratteri): cosa succede; perché funziona, il ragionamento che c'era dietro; cosa distingue quello stile; come si rifà, a passi contati in battute e movimenti coi numeri veri, compreso ciò che non è una traccia (vuoti, volumi, tagli); cosa cambiare e cosa no. Chi suona a ogni movimento e l'audio si salvano da soli.
    usa: porta `cosa` qui. come=suono: stesso strumento ed effetti, su una traccia (`su`) o una nuova vuota; come=copia: la stessa parte, adattata a tempo e tonalità. Un pezzo di un insieme è «Insieme/Pezzo»; un insieme intero si copia da `da` in poi.
    Stesso stile o momento in un altro brano = studia, poi rifallo con gli accordi e le parole di QUESTO brano: la copia va bene solo se gli accordi coincidono."""
    studio.demone.ensure()
    if azione == "cerca":
        return _search(cosa, da_progetto)
    if azione == "salva":
        project = studio.project(progetto)
        if pezzi:
            return _save_whole(project, cosa, nota, pezzi, da, a)
        track = tracks.find(project, cosa or "selezionata", studio.selected())
        made = studio.demone.post("/api/saved", {"projectId": project["id"], "trackId": track["id"], **({"note": nota} if nota else {})})
        return f"Salvata {fmt.quote(made['name'], 60)} ({made['id']}): si ritrova da ogni progetto."
    if azione == "togli":
        return _unsave(cosa)
    source = _source(cosa, da_progetto)
    if azione == "studia":
        return _study_whole(source["whole"]) if source.get("whole") else _study(source)
    project = studio.project(progetto)
    if source.get("whole") or (da and source.get("piece")):
        return _use_whole(project, source, come, da)
    body: dict[str, Any] = {"projectId": project["id"], "how": "sound" if come == "suono" else "copy", "author": "claude"}
    body.update({"savedId": source["saved"]} if source["saved"] else {"fromProject": source["project"]["id"], "fromTrack": source["track"]["id"]})
    if source.get("piece"):
        body["fromTrack"] = source["piece"]
    if su:
        if come == "copia":
            raise ToolError("La copia arriva su una traccia nuova: togli `su`.")
        body["onto"] = tracks.find(project, su, studio.selected())["id"]
    made = studio.demone.post("/api/saved/use", body)
    track = next(t for t in studio.project(project["id"])["tracks"] if t["id"] == made["trackId"])
    if come == "copia":
        return f"Aggiunta {fmt.quote(track['name'], 60)} {track['id']}, portata al tempo e alla tonalità di questo brano. Gli accordi però sono quelli di là: `listen_back`, e se stona riscrivila nello stesso stile."
    what = f"{fmt.quote(track['name'], 60)} {track['id']}"
    return (f"{what} ora ha il suono di {fmt.quote(source['name'], 60)}." if su else
            f"Creata {what} vuota, con lo stesso suono ({track.get('instrument')}). Prossimo passo: `write_part` su quella traccia.")


def _save_whole(project: dict[str, Any], name: str, text: str, pieces: dict[str, str], da: str, a: str) -> str:
    start, end = studio.grid(project).span(da, a, studio.ui().get("playhead"))
    if start is None or end is None:
        raise ToolError("Un insieme vuole il tratto in cui si sente: `da` e `a`.")
    if not name.strip() or len(text.strip()) < 200:
        raise ToolError("Un insieme vuole `cosa` (il nome) e una `nota` vera: cosa succede, perché funziona, cosa lo distingue, come si rifà a passi.")
    ids: dict[str, str] = {}
    for ref, what in pieces.items():
        ids[tracks.find(project, ref, studio.selected())["id"]] = what
    made = studio.demone.post("/api/saved", {"projectId": project["id"], "name": name, "note": text, "pieces": ids, "start": start, "end": end})
    rows = ", ".join(fmt.quote(q["name"], 40) for q in made["pieces"])
    return f"Salvato l'insieme {fmt.quote(made['name'], 60)} ({made['id']}), {fmt.clock(made['start'])}–{fmt.clock(made['end'])}, con dentro {rows}. Si ritrova da ogni progetto."


def _use_whole(project: dict[str, Any], source: dict[str, Any], come: str, da: str) -> str:
    if come == "suono" and source.get("whole"):
        rows = ", ".join(fmt.quote(f"{source['name']}/{t['name']}", 90) for t in source["project"]["tracks"])
        raise ToolError(f"{fmt.quote(source['name'])} è un insieme: il suono si prende un pezzo alla volta ({rows}).")
    at = studio.grid(project).time(da, studio.ui().get("playhead")) if da else None
    made = studio.demone.post("/api/saved/use", {"projectId": project["id"], "how": "copy", "author": "claude", "savedId": source["saved"],
                                                 **({"fromTrack": source["piece"]} if source.get("piece") else {}), **({"at": at} if at is not None else {})})
    new = {t["id"]: t["name"] for t in studio.project(project["id"])["tracks"]}
    rows = ", ".join(f"{fmt.quote(new[i], 40)} {i}" for i in made.get("trackIds") or [made["trackId"]])
    return (f"Aggiunte {rows}, al tempo e alla tonalità di questo brano. Sono solo i pezzi: vuoti, volumi e tagli di ciò che c'è già vanno rifatti qui, "
            "come dice il testo dell'insieme (azione «studia»). Poi `listen_back`: se con questi accordi stona, riscrivi le parti nello stesso stile.")


def _unsave(ref: str) -> str:
    """Solo se l'ha chiesto l'utente e solo col nome esatto: un nome simile toglierebbe il salvato sbagliato."""
    items, text = studio.demone.get("/api/saved"), fold(ref.strip("«» "))
    hits = [s for s in items if s["id"] == ref] or [s for s in items if text and fold(s["name"]) == text]
    if len(hits) != 1:
        rows = "; ".join(f"{fmt.quote(s['name'], 40)} {s['id']} da {fmt.quote(s['projectName'], 30)}" for s in (hits or items)[:20])
        raise ToolError((f"Ce n'è più di uno: indica l'id. {rows}" if hits else f"Nessun salvato si chiama esattamente {fmt.quote(ref)}. Ci sono: {rows or 'nessuno'}"))
    if not guard.may_unsave(hits[0]["id"], {s["id"]: s["name"] for s in items}):
        raise ToolError("In chat un salvato si toglie solo se l'utente lo chiede nel suo ultimo messaggio, nominandolo per intero e senza chiedere altro: chiedigli conferma con quel nome.")
    studio.demone.request("DELETE", f"/api/saved/{hits[0]['id']}")
    return f"Tolto il segnalibro a {fmt.quote(hits[0]['name'])}. La traccia nel suo progetto resta; dalla dashboard si può rimettere per un mese."


def _search(text: str, where: str) -> str:
    items = studio.demone.get("/api/saved")
    if text:
        items = [s for s in items if fold(text) in fold(f"{s['name']} {s['note']} {s.get('instrument') or ''} {s['projectName']} {' '.join(q['name'] for q in s.get('pieces') or [])}")]
    lines = ["Salvati:" if items else "Nessun salvato" + (f" con {fmt.quote(text)}." if text else ".")]
    for s in items[:40]:
        note = f" · nota: {fmt.clean(s['note'], 160, quotes=True)}" if s["note"] else ""
        kind = f"insieme di {', '.join(fmt.quote(q['name'], 30) for q in s['pieces'])}" if s.get("pieces") else s.get("instrument") or "audio"
        lines.append(f"- {fmt.quote(s['name'], 60)} {s['id']} · {kind} · da {fmt.quote(s['projectName'], 40)}{note}")
    if text or where:
        found = _others(text, where)[:25]
        lines.append("Negli altri progetti:" if found else "Negli altri progetti niente.")
        lines += [f"- {fmt.quote(f['track']['name'], 60)} · {f['track'].get('instrument') or 'audio'} · in {fmt.quote(f['project']['name'], 40)}" for f in found]
    return "\n".join(lines) + "\nPer riprenderne lo stile: azione «studia»."


def _study_whole(data: dict[str, Any]) -> str:
    """Il testo per intero, la mappa del momento e un rigo per pezzo: le note di un pezzo si chiedono a parte."""
    lines = [f"{fmt.quote(data['name'], 60)}, un insieme da {fmt.quote(data['projectName'], 60)}. Scritto da Claude quando è nato:",
             *(fmt.clean(row, 4000, quotes=True) for row in data["note"].splitlines() if row.strip()), "", "Com'era davvero, misurato:",
             *(fmt.clean(row, 400, quotes=True) if not row.startswith(" ") else "  " + fmt.clean(row, 400, quotes=True) for row in str(data.get("scena") or "").splitlines()), "",
             f"I pezzi (per note ed effetti: studia «{fmt.clean(data['name'], 60)}/Pezzo»):"]
    names = {t["id"]: t["name"] for t in data["project"]["tracks"]}
    for t in data["project"]["tracks"]:
        fx = ", ".join(e["type"] for e in t.get("effects") or [])
        note = data["pieces"].get(t["id"], "")
        lines.append(f"- {fmt.quote(names[t['id']], 60)} · {t.get('instrument') or 'audio'} · volume {fmt.db(t.get('gainDb') or 0)}, pan {fmt.pan(t.get('pan') or 0)}{f' · {fx}' if fx else ''}"
                     + (f" · {fmt.clean(note, 600, quotes=True)}" if note else ""))
    return "\n".join(lines)


def _study(source: dict[str, Any]) -> str:
    project, track = source["project"], source["track"]
    names = {t["id"]: t["name"] for t in project["tracks"]}
    lines = [f"{fmt.quote(source['name'], 60)}, da {fmt.quote(source['from'], 60)}: {project['bpm']:g} bpm, {fmt.clean(project.get('key'), 20) or 'tonalità ignota'}, volume {fmt.db(track.get('gainDb') or 0)}, pan {fmt.pan(track.get('pan') or 0)}."]
    if source["note"]:
        lines.append(f"Nota dell'utente: {fmt.clean(source['note'], 400, quotes=True)}")
    lines.append(f"Suono: {track.get('instrument') or 'audio'}" + (f" {track['instrumentParams']}" if track.get("instrumentParams") else ""))
    lines += [f"  {effect(e, names)}" for e in track.get("effects") or []]
    if track["kind"] != "midi":
        return "\n".join([*lines, "È audio: non ci sono note da leggere. Se ne possono riusare gli effetti (come=suono con `su`) o l'intera parte (come=copia)."])
    notes = timeline_notes(track, 0.0, None)
    if not notes:
        return "\n".join([*lines, "Non ha note."])
    grid = Grid(project)
    lines += _character(notes, grid)
    # le battute più fitte dicono più di quelle iniziali
    bars = Counter(grid.position(n["start"])[0] for n in notes)
    first = max(bars, key=lambda b: sum(bars.get(b + k, 0) for k in range(8)))
    sample = {**project, "tracks": [track]}
    lines += [f"Accordi sotto l'esempio: {chords_by_bar(project, first, first + 7)}" if project.get("chords") else "",
              "Esempio (le sue 8 battute più piene):", describe_notes(sample, track, grid.bar_start(first), grid.bar_start(first + 8))]
    return "\n".join(line for line in lines if line)


def _character(notes: list[dict[str, Any]], grid: Grid) -> list[str]:
    pitches = sorted(n["pitch"] for n in notes)
    starts = Counter(round(n["start"], 2) for n in notes)
    bars = {grid.position(n["start"])[0] for n in notes}
    places = Counter(f"{grid.position(n['start'])[1]:.2f}".rstrip("0").rstrip(".") for n in notes)
    lengths = [n["duration"] / grid.beat for n in notes]
    forces = [n["velocity"] for n in notes]
    low, high = pitches[len(pitches) // 10], pitches[-1 - len(pitches) // 10]
    return [f"Registro: soprattutto {pitch_name(low)}–{pitch_name(high)} (estremi {pitch_name(pitches[0])}–{pitch_name(pitches[-1])}).",
            f"Densità: {len(notes) / max(1, len(bars)):.1f} note a battuta, {len(notes) / len(starts):.1f} insieme per volta; durata tipica {statistics.median(lengths):.2g} movimenti.",
            f"Attacchi più usati (movimento): {', '.join(k for k, _ in places.most_common(8))}.",
            f"Forza: da {min(forces):.2f} a {max(forces):.2f}, media {statistics.fmean(forces):.2f}."]
