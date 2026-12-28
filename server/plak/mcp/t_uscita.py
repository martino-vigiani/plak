"""Ascoltare, suonare nella dashboard, esportare, aspettare i lavori lunghi, leggere le guide."""
from __future__ import annotations

import base64
import os
import re
from typing import Any, Literal

import anyio.to_thread

from . import fmt, guides, tracks
from .app import tool
from .stdio import Context, Image, ToolError
from .studio import FINISHED, PATIENCE, check, pending, studio


def _measures(metrics: dict[str, Any]) -> str:
    """Una riga per gruppo; difetti a zero ed elenchi vuoti non si scrivono, e chi tace in quel tratto sta in fondo, tutto insieme."""
    rows, lone, silent = [], [], []
    for key, value in metrics.items():
        if isinstance(value, dict):
            inside = []
            for name, x in value.items():
                if key == "tracks" and str(x).startswith("muta"):
                    silent.append(fmt.clean(name, 40))
                    continue
                x = re.sub(r"(\d+) Hz–(\d+ Hz)", r"\1–\2", str(x)).replace(" dB, soprattutto ", ", ") if key == "tracks" else fmt.num(x, 2) if isinstance(x, float) else x
                inside.append(f"{fmt.clean(name, 60)} {fmt.clean(x, 120)}")
            if inside:
                rows.append(f"{'per traccia (LUFS, picco in dB, dove sta il suono)' if key == 'tracks' else key}: " + " · ".join(inside))
        elif value and _flat(value)[0] not in ("=0", "=-0"):
            lone += _flat(value, key)
    return "Misure: " + " · ".join(lone) + "".join(f"\n{r}" for r in rows) + (f"\nMute in questo tratto: {', '.join(silent)}" if silent else "")


def _flat(value: Any, prefix: str = "") -> list[str]:
    if isinstance(value, dict):
        return [line for k, v in value.items()
                for line in _flat(v, f"{prefix}.{fmt.clean(k, 60)}" if prefix else fmt.clean(k, 60))]
    if isinstance(value, float):
        value = fmt.num(value, 2)
    elif isinstance(value, str):
        value = fmt.clean(value, 160)
    elif isinstance(value, list) and value and all(isinstance(v, str) for v in value):
        value = "; ".join(fmt.clean(v, 120) for v in value[:8])
    elif isinstance(value, list):
        if len(value) > 12 or any(isinstance(v, (dict, list)) for v in value):
            text = fmt.clean(value[:6], 200)
            return [f"{prefix}: {text}" + (f" … ({len(value)} voci)" if len(value) > 6 else "")]
        value = "[" + " ".join(fmt.num(v, 2) if isinstance(v, float) else str(v) for v in value) + "]"
    return [f"{prefix}={value}"]


def _images(raw: Any, wanted: str) -> list[Image]:
    """Le onde dicono chi suona quando, e nelle misure non c'è; spettro e note si guardano se servono: ogni immagine resta nella conversazione."""
    if not isinstance(raw, dict):
        raw = dict(enumerate(raw or []))
    items = [] if wanted == "nessuna" else list(raw.values()) if wanted == "tutte" or "waveforms" not in raw else [raw["waveforms"]]
    out = []
    for item in items[:4]:
        data = item if isinstance(item, str) else next(
            (item[k] for k in ("data", "png", "base64", "image") if item.get(k)), "")
        if data:
            out.append(Image(data=base64.b64decode(data.split(",", 1)[-1]), format="png"))
    return out


@tool("listen_back", read=True)
async def ascolta(da: str = "", a: str = "", traccia: list[str] | None = None, confronta_con: str = "",
                  immagini: Literal["onde", "tutte", "nessuna"] = "onde", progetto: str = "") -> list[Any]:
    """Ascolta il risultato: volume, bande, note fuori tonalità, ritmo, chi suona e chi tace, problemi con il rimedio. Dopo ogni modifica che si sente, sul tratto toccato. Per la giuntura fra due voci: `check_transition`.

    da/a: la parte; vuoto = tutto. traccia: solo quelle. confronta_con: «originale» o una traccia. immagini: «onde» (chi suona quando), «tutte» aggiunge spettro e note, solo se ti servono."""
    def run() -> tuple[dict[str, Any], str, str]:
        pid = studio.project_id(progetto)
        project = studio.project(pid)
        grid = studio.grid(project)
        start, end = grid.span(da, a, studio.ui().get("playhead"))
        body: dict[str, Any] = {}
        if start is not None:
            body["start"] = start
        if end is not None:
            body["end"] = end
        if traccia:
            body["trackIds"] = [tracks.find(project, t, studio.selected())["id"] for t in traccia]
        if confronta_con:
            original = confronta_con.strip().lower() in ("originale", "original", "mix")
            body["compareTo"] = "original" if original else tracks.find(project, confronta_con)["id"]
        # Il demone aspetta da solo le rese in corso: si ascolta il progetto com'è scritto ora.
        report = studio.demone.post(f"/api/projects/{pid}/listen", body, timeout=320.0)
        _, note = studio.wait_renders(pid, 0)
        span = f"battute {grid.label(start or 0)}→{grid.label(end if end is not None else project['duration'])}"
        return report, span, note

    report, span, note = await anyio.to_thread.run_sync(run)
    lines = [f"Ascolto ({span})."]
    if note:
        lines.append(note)
    findings = report.get("findings") or []
    lines.append("Da sapere:" if findings else "Nessun problema segnalato.")
    for item in findings[:20]:
        lines.append(f"- {fmt.finding(item)}")
    lines.append(_measures(report.get("metrics") or {}))
    return ["\n".join(lines), *_images(report.get("images"), immagini)]


@tool("control_playback")
def suona(azione: Literal["play", "pausa", "vai", "loop", "togli_loop", "seleziona", "apri", "spartito"] = "play",
          da: str = "", a: str = "", traccia: str = "", progetto: str = "") -> str:
    """Comanda lo schermo, per far sentire o vedere all'utente: play (anche da un punto), pausa, vai a un punto, loop su un tratto (parte subito), togli_loop, seleziona una traccia, apri il progetto, spartito di una `traccia` a note. Per indicare un punto nella risposta basta un link."""
    project = studio.project(progetto)
    ui = studio.ui()
    grid = studio.grid(project)
    start, end = grid.span(da, a, ui.get("playhead"))
    pid = project["id"]
    if azione != "apri" and ui.get("projectId") != pid:
        studio.open(pid)

    delivered: list[bool] = []

    def send(command: str, **args: Any) -> None:
        delivered.append(studio.command(command, projectId=pid, **args))

    if azione == "apri":
        studio.current = pid
        send("open")
        said = "Progetto aperto"
    elif azione == "pausa":
        send("pause")
        said = "In pausa"
    elif azione == "seleziona":
        track = tracks.find(project, traccia or "selezionata", ui.get("trackId"))
        send("select", trackId=track["id"])
        said = f"Selezionata {fmt.quote(track['name'], 40)}"
    elif azione == "spartito":
        track = tracks.find(project, traccia or "selezionata", ui.get("trackId"))
        if track["kind"] != "midi" or track["role"] in ("drums", "kick", "snare", "toms", "hihat", "cymbals"):
            raise ToolError("Lo spartito c'è per le tracce a note: da una traccia audio prima si ricavano le note.")
        send("sheet", trackId=track["id"])
        said = f"Aperto lo spartito di {fmt.quote(track['name'], 40)}"
    elif azione == "togli_loop":
        send("loop", enabled=False)
        said = "Loop tolto"
    elif azione == "vai":
        if start is None:
            raise ToolError("Indica dove andare in `da`.")
        send("seek", time=start)
        said = f"Cursore a battuta {grid.label(start)}"
    elif azione == "loop":
        if start is None or end is None:
            raise ToolError("Indica il tratto: `da` e `a`, «battute 9-12» o il nome di una sezione.")
        send("loop", start=start, end=end, enabled=True)
        send("seek", time=start)
        send("play")
        said = f"Loop battute {grid.label(start)}→{grid.label(end)}"
    else:
        if start is not None:
            send("seek", time=start)
        send("play")
        said = "In riproduzione" + (f" da battuta {grid.label(start)}" if start is not None else "")
    if not any(delivered):
        return (f"La dashboard non è aperta, quindi non si sente niente: si apre su {studio.demone.base} "
                "(o con il comando `plak`).")
    return said + "."


@tool("export_song")
async def esporta(ctx: Context, formato: Literal["wav24", "wav32", "flac", "mp3", "m4a"] = "wav24",
                  da: str = "", a: str = "", tracce_separate: bool = False, lufs: float | None = None,
                  progetto: str = "") -> str:
    """Esporta il brano (o un tratto) in un file. `tracce_separate`: un file per traccia. `lufs`: porta il volume a quel livello (es. -14). Torna il percorso del file."""
    def start() -> dict[str, Any]:
        pid = studio.project_id(progetto)
        project, _ = studio.wait_renders(pid)
        first, last = studio.grid(project).span(da, a, studio.ui().get("playhead"))
        params: dict[str, Any] = {"format": formato, "stems": tracce_separate}
        for key, value in (("start", first), ("end", last), ("targetLufs", lufs)):
            if value is not None:
                params[key] = value
        return studio.start_job("export", params, pid)

    job = await anyio.to_thread.run_sync(start)
    job = await studio.follow(ctx, job["id"])
    check(job)
    return _result(job) if job["status"] == "done" else pending(job)


def _result(job: dict[str, Any]) -> str:
    result = job.get("result") or {}
    if job["type"] == "export" and result.get("path"):
        stems = result.get("stems") or []
        extra = f"\nTracce separate ({len(stems)}) nella cartella {fmt.quote(result.get('folder'))}." if stems else ""
        return (f"Esportato: {result['path']}\n{fmt.clock(result.get('duration') or 0)} · "
                f"{fmt.num(result.get('lufs') or 0)} LUFS · picco {fmt.num(result.get('peakDb') or 0, 2)} dBTP{extra}")
    if job["type"] == "seam":
        from .t_verifica import show

        return show(job)
    if job["type"] in ("dissolve", "join", "request.check"):
        from . import t_unisci

        return t_unisci.show(job)
    lines = [f"Lavoro finito ({job['type']})."]
    if pid := result.get("projectId"):
        born = job["type"] in ("import.url", "import.file", "remix") and job.get("chat") == os.environ.get("PLAK_CHAT_PROGETTO")
        studio.open(pid) if born else studio.worked(pid, show=True)     # in chat può essere un lavoro di un'altra conversazione
        lines.append(f"Progetto {pid}" + ("." if pid == studio.current else ", non quello su cui stai lavorando: per passarci `manage_projects` «apri»."))
    lines += [fmt.clean(line, 300) for line in _flat({k: v for k, v in result.items() if k != "projectId"})[:20]]
    lines.append("Controlla con `read_project`, poi `listen_back`.")
    return "\n".join(lines)


@tool("wait_for_job")
async def aspetta(ctx: Context, job: str = "", secondi: int = PATIENCE) -> str:
    """Aspetta un lavoro lungo (importazione, separazione, generazione, controllo…), al massimo `secondi`. Senza `job` segue quello in corso. Se non ha finito, richiamalo."""
    def which() -> str:
        if job:
            return job.strip()
        jobs = studio.demone.get("/api/jobs")
        jobs = jobs.get("jobs", []) if isinstance(jobs, dict) else jobs
        active = [j for j in jobs if j["status"] in ("running", "queued")]
        if not active:
            raise ToolError("Non ci sono lavori in corso. `read_project` per vedere il risultato.")
        return sorted(active, key=lambda j: (j.get("chat") != os.environ.get("PLAK_CHAT_PROGETTO"), j["status"] != "running", -j.get("created", 0)))[0]["id"]

    await anyio.to_thread.run_sync(studio.demone.ensure)
    job_id = await anyio.to_thread.run_sync(which)
    state = await studio.follow(ctx, job_id, max(1, min(secondi, PATIENCE)))
    if state["type"].startswith("attrezzo") and state["status"] in FINISHED:
        from .t_attrezzi import esito

        return esito(state)
    check(state)
    return await anyio.to_thread.run_sync(_result, state) if state["status"] == "done" else pending(state)


@tool("read_guide", read=True)
def guida(argomento: Literal["uso", "notazione", "batteria", "mix", "arrangiamento", "suoni", "neurale", "strumenti"], parte: str = "") -> str:
    """Le istruzioni di dettaglio: uso (il manuale di Plak: come si fa, scorciatoie, dove si trova), notazione delle note, griglie di batteria, mix e arrangiamento, suoni (crearne col codice), generazione neurale, famiglie di strumenti. `parte`: solo i capitoli che ne parlano («remix», «esportare», «spartito»): con «uso» indicala sempre."""
    return guides.read(argomento, parte)
