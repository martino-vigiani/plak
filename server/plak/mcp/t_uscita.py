"""Ascoltare, suonare nella dashboard, esportare, aspettare i lavori lunghi, leggere le guide."""
from __future__ import annotations

import base64
import os
import re
import time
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
        if key in ("vocals", "masking", "durationS", "dc", "notListed"):     # said on their own, or in the findings
            continue
        if isinstance(value, dict):
            inside = []
            for name, x in value.items():
                if key == "tracks" and str(x).startswith(("muta", "muted", "silent")):  # it
                    silent.append(fmt.clean(name, 40))
                    continue
                x = re.sub(r"(\d+) Hz–(\d+ Hz)", r"\1–\2", str(x)).replace(" dB, soprattutto ", ", ").replace(" dB, mostly ", ", ") if key == "tracks" else fmt.num(x, 2) if isinstance(x, float) else x  # it
                inside.append(f"{fmt.clean(name, 60)} {fmt.clean(x, 120)}")
            if inside:
                rows.append(f"{'per track (LUFS, peak in dB, where the sound sits)' if key == 'tracks' else key}: " + " · ".join(inside))
        elif value and _flat(value)[0] not in ("=0", "=-0"):
            lone += _flat(value, key)
    return "Measures: " + " · ".join(lone) + "".join(f"\n{r}" for r in rows) + (f"\nMuted in this stretch: {', '.join(silent)}" if silent else "")


def _vocals(rows: list[dict[str, Any]]) -> str:
    """One entry per section where somebody sings, next to the recording it was imported from."""
    db = lambda x: f"{round(x):+d}" if round(x) else "0"
    told = []
    for r in rows[:14]:
        worst = f", worst {db(r['worstDb'])} at {fmt.clock(r['worstAt'])}" if r["worstDb"] <= r["db"] - 1.5 else ""
        was = f", original {db(r['originalDb'])}" if r.get("originalDb") is not None else ""
        told.append(f"{fmt.clean(r['section'], 24)} {fmt.clock(int(r['start']))}: {db(r['db'])}{worst}{was}".strip())
    if more := rows[14:]:
        low = min(more, key=lambda r: r["worstDb"])
        told.append(f"{len(more)} more sung sections up to {fmt.clock(int(more[-1]['start']))}, lowest {db(low['worstDb'])} at {fmt.clock(low['worstAt'])}: listen there for them")
    return "Vocals vs backing while they sing, dB: " + " · ".join(told)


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
            return [f"{prefix}: {text}" + (f" … ({len(value)} items)" if len(value) > 6 else "")]
        value = "[" + " ".join(fmt.num(v, 2) if isinstance(v, float) else str(v) for v in value) + "]"
    return [f"{prefix}={value}"]


def _images(raw: Any, wanted: str) -> list[Image]:
    """Le onde dicono chi suona quando, e nelle misure non c'è; spettro e note si guardano se servono: ogni immagine resta nella conversazione."""
    if not isinstance(raw, dict):
        raw = dict(enumerate(raw or []))
    items = [] if wanted == "none" else list(raw.values()) if wanted == "all" or "waveforms" not in raw else [raw["waveforms"]]
    out = []
    for item in items[:4]:
        data = item if isinstance(item, str) else next(
            (item[k] for k in ("data", "png", "base64", "image") if item.get(k)), "")
        if data:
            out.append(Image(data=base64.b64decode(data.split(",", 1)[-1]), format="png"))
    return out


ROWS = 72
NOTES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")


def _steps(every: str, start: str, end: str, track: list[str] | None, project: str) -> str:
    """The table of `every`: short cells, because there are many."""
    pid = studio.project_id(project)
    found = studio.project(pid)
    grid = studio.grid(found)
    first, last = grid.span(start, end, studio.ui().get("playhead"))
    data = studio.demone.post(f"/api/projects/{pid}/timeline", {
        "every": every, **({"start": first} if first is not None else {}), **({"end": last} if last is not None else {}),
        **({"trackIds": [tracks.find(found, x, studio.selected())["id"] for x in track]} if track else {})}, timeout=320.0)
    if len(data["steps"]) > ROWS:
        raise ToolError(f"{len(data['steps'])} rows, at most {ROWS}: take a shorter stretch or a longer step, or compute on it with `o.timeline` in `run_code`.")
    at = {name: i for i, name in enumerate(data["measures"])}
    cell = lambda m, name: "·" if m[at[name]] <= -60 else f"{m[at[name]]:.0f}"

    def note(m: list[float]) -> str:
        pitch = int(m[at["pitch"]])
        return f" {NOTES[pitch % 12]}{pitch // 12 - 1}" if pitch >= 0 and m[at["sure"]] > 0.2 and m[at["level"]] > -50 else ""

    head = ["time", "bar", "section", "chord", "mix", "sub/low/mid/high", "hit", *(fmt.clean(x["name"], 18).replace("|", "/") for x in data["tracks"]), "words"]
    rows, section = [], ""
    for i, s in enumerate(data["steps"]):
        m = data["mix"][i]
        rows.append([f"{s['start']:.2f}", f"{s['bar']}.{s['beat']}" if s["beat"] else str(s["bar"]), fmt.clean(s["section"], 16) if s["section"] != section else "", fmt.clean(s["chord"], 8),
                     cell(m, "level"), "/".join(cell(m, b) for b in ("sub", "low", "mid", "high")), f"{m[at['onset']]:.1f}",
                     *(cell(x["data"][i], "level") + note(x["data"][i]) for x in data["tracks"]), fmt.clean(s["words"], 60)])
        section = s["section"]
    return "\n".join(["Levels in dB (RMS), · = silent; hit = how strong the strongest attack is; next to a level, the strongest note.", *("|".join(r).replace("\n", " ") for r in (head, *rows))])


@tool("listen_back", read=True)
async def ascolta(start: str = "", end: str = "", track: list[str] | None = None, compare_with: str = "",
                  images: Literal["waves", "all", "none"] = "waves", every: str = "", project: str = "") -> list[Any]:
    """Listens to the result: loudness, vocals against the backing, bands, out-of-key notes, rhythm, who plays, problems with their remedy. After every change that can be heard, on the stretch touched. For the join between two voices: `check_transition`.

    start/end: the part; empty = everything. track: only those. compare_with: “original” or a track. images: “waves” (who plays when), “all” adds spectrum and notes, only if you need them.
    every: instead of the report, the song instant by instant: one row per “bar”, “beat”, “1/2 beat” or number of seconds, with chord, words, bands, hits, and level and note of each track. For calculations on it, `o.timeline` in `run_code`."""
    if every:
        return [await anyio.to_thread.run_sync(lambda: _steps(every, start, end, track, project))]

    def run() -> tuple[dict[str, Any], str, str]:
        pid = studio.project_id(project)
        found = studio.project(pid)
        grid = studio.grid(found)
        first, last = grid.span(start, end, studio.ui().get("playhead"))
        body: dict[str, Any] = {}
        if first is not None:
            body["start"] = first
        if last is not None:
            body["end"] = last
        if track:
            body["trackIds"] = [tracks.find(found, x, studio.selected())["id"] for x in track]
        alone = ""
        if compare_with:
            original = compare_with.strip().lower() in ("original", "originale", "mix")  # it
            if original and not any(x.get("role") == "mix" for x in found["tracks"]):
                alone = "This project has no original recording to compare with: this is the song as it is."
            else:
                body["compareTo"] = "original" if original else tracks.find(found, compare_with)["id"]
        # Il demone aspetta da solo le rese in corso: si ascolta il progetto com'è scritto ora.
        report = studio.demone.post(f"/api/projects/{pid}/listen", body, timeout=320.0)
        _, note = studio.wait_renders(pid, 0)
        span = f"bars {grid.label(first or 0)}→{grid.label(last if last is not None else found['duration'])}"
        return report, span, " ".join(x for x in (alone, note) if x)

    report, span, note = await anyio.to_thread.run_sync(run)
    lines = [f"Listening ({span})."]
    if note:
        lines.append(note)
    findings = report.get("findings") or []
    if vocals := (report.get("metrics") or {}).get("vocals"):
        lines.append(_vocals(vocals))
    lines.append("Things to know:" if findings else "No problems reported.")
    for item in findings:
        lines.append(f"- {fmt.finding(item)}")
    if left := (report.get("metrics") or {}).get("notListed"):
        lines.append(f"- {len(left)} smaller ones without their fix: {' '.join(fmt.clean(x, 120) for x in left)}")
    lines.append(_measures(report.get("metrics") or {}))
    return ["\n".join(lines), *_images(report.get("images"), images)]


@tool("control_playback")
def suona(action: Literal["play", "pause", "seek", "loop", "unloop", "select", "open", "sheet"] = "play",
          start: str = "", end: str = "", track: str = "", project: str = "") -> str:
    """Controls the screen, to let the user hear or see: play (also from a point), pause, seek to a point, loop on a stretch (starts right away), unloop, select a track, open the project, sheet music of a `track` with notes. To point at a spot in your answer a link is enough."""
    found = studio.project(project)
    ui = studio.ui()
    grid = studio.grid(found)
    first, last = grid.span(start, end, ui.get("playhead"))
    pid = found["id"]
    if action != "open" and ui.get("projectId") != pid:
        studio.open(pid)

    delivered: list[bool] = []

    def send(command: str, **args: Any) -> None:
        delivered.append(studio.command(command, projectId=pid, **args))

    if action == "open":
        studio.current = pid
        send("open")
        said = "Project opened"
    elif action == "pause":
        send("pause")
        said = "Paused"
    elif action == "select":
        target = tracks.find(found, track or "selected", ui.get("trackId"))
        send("select", trackId=target["id"])
        said = f"Selected {fmt.quote(target['name'], 40)}"
    elif action == "sheet":
        target = tracks.find(found, track or "selected", ui.get("trackId"))
        if target["kind"] != "midi" or target["role"] in ("drums", "kick", "snare", "toms", "hihat", "cymbals"):
            raise ToolError("Sheet music is for tracks with notes: from an audio track, get the notes first.")
        send("sheet", trackId=target["id"])
        said = f"Opened the sheet music of {fmt.quote(target['name'], 40)}"
    elif action == "unloop":
        send("loop", enabled=False)
        said = "Loop removed"
    elif action == "seek":
        if first is None:
            raise ToolError("Say where to go in `start`.")
        send("seek", time=first)
        said = f"Cursor at bar {grid.label(first)}"
    elif action == "loop":
        if first is None or last is None:
            raise ToolError("Give the stretch: `start` and `end`, “bars 9-12” or the name of a section.")
        send("loop", start=first, end=last, enabled=True)
        send("seek", time=first)
        send("play")
        said = f"Loop bars {grid.label(first)}→{grid.label(last)}"
    else:
        if first is not None:
            send("seek", time=first)
        send("play")
        said = "Playing" + (f" from bar {grid.label(first)}" if first is not None else "")
    if not any(delivered):
        return (f"The dashboard is not open, so nothing is heard: it opens at {studio.demone.base} "
                "(or with the `plak` command).")
    return said + "."


@tool("export_song")
async def esporta(ctx: Context, format: Literal["wav24", "wav32", "flac", "mp3", "m4a"] = "wav24",
                  start: str = "", end: str = "", separate_tracks: bool = False, lufs: float | None = None,
                  project: str = "") -> str:
    """Exports the song (or a stretch) to a file. `separate_tracks`: one file per track. `lufs`: brings the loudness to that level (e.g. -14). Returns the file path."""
    def begin() -> dict[str, Any]:
        pid = studio.project_id(project)
        found, _ = studio.wait_renders(pid)
        first, last = studio.grid(found).span(start, end, studio.ui().get("playhead"))
        params: dict[str, Any] = {"format": format, "stems": separate_tracks}
        for key, value in (("start", first), ("end", last), ("targetLufs", lufs)):
            if value is not None:
                params[key] = value
        return studio.start_job("export", params, pid)

    job = await anyio.to_thread.run_sync(begin)
    job = await studio.follow(ctx, job["id"])
    check(job)
    return _result(job) if job["status"] == "done" else pending(job)


def _result(job: dict[str, Any], switch: bool = True) -> str:
    """`switch`: a project born from this job becomes the one worked on."""
    result = job.get("result") or {}
    if job["type"] == "export" and result.get("path"):
        stems = result.get("stems") or []
        extra = f"\nSeparate tracks ({len(stems)}) in the folder {fmt.quote(result.get('folder'))}." if stems else ""
        return (f"Exported: {result['path']}\n{fmt.clock(result.get('duration') or 0)} · "
                f"{fmt.num(result.get('lufs') or 0)} LUFS · peak {fmt.num(result.get('peakDb') or 0, 2)} dBTP{extra}")
    if job["type"] == "seam":
        from .t_verifica import show

        return show(job)
    if job["type"] in ("dissolve", "join", "request.check"):
        from . import t_unisci

        return t_unisci.show(job)
    if switch and job["type"] == "remix" and result.get("projectId") and job.get("chat") == os.environ.get("PLAK_CHAT_PROGETTO"):
        from .t_remix import _made

        return f"Job finished (remix). {_made(result)}"
    lines = [f"Job finished ({job['type']})."]
    if pid := result.get("projectId"):
        born = job["type"] in ("import.url", "import.file") and job.get("chat") == os.environ.get("PLAK_CHAT_PROGETTO")
        where = studio.arrived(pid) if born and (switch or os.environ.get("PLAK_CHAT_PROGETTO")) else studio.worked(pid, show=True) if switch else ""     # in chat può essere un lavoro di un'altra conversazione
        lines.append(f"Project {pid}" + (f". {where}" if where else "." if pid == studio.current else ", not the one you are working on: to switch to it `manage_projects` “open”."))
    lines += [fmt.clean(line, 300) for line in _flat({k: v for k, v in result.items() if k != "projectId"})[:20]]
    lines.append("Check with `read_project`, then `listen_back`.")
    return "\n".join(lines)


OLD = 1800      # a job of half an hour ago is no news


@tool("wait_for_job")
async def aspetta(ctx: Context, job: str = "", seconds: int = PATIENCE) -> str:
    """Waits for a long job (import, separation, generation, check…), at most `seconds`. Without `job` it follows the one running. If it has not finished, call it again."""
    def which() -> dict[str, Any] | None:
        if job:
            return {"id": job.strip()}
        jobs = studio.demone.get("/api/jobs")
        jobs = jobs.get("jobs", []) if isinstance(jobs, dict) else jobs
        active = [j for j in jobs if j["status"] in ("running", "queued")]
        mine = lambda j: j.get("chat") == os.environ.get("PLAK_CHAT_PROGETTO")
        if active:
            return sorted(active, key=lambda j: (not mine(j), j["status"] != "running", -j.get("created", 0)))[0]
        return max((j for j in jobs if mine(j) and j["status"] in FINISHED), key=lambda j: j.get("created", 0), default=None)

    await anyio.to_thread.run_sync(studio.demone.ensure)
    if (found := await anyio.to_thread.run_sync(which)) is None:
        return "Nothing is running, and this chat has no finished job."
    if not job and found["status"] in FINISHED and (found["status"] != "done" or found["id"] in studio.told or time.time() - found.get("created", 0) > OLD):
        made = (found.get("result") or {}).get("projectId")
        how = {"done": "finished well", "error": f"failed: {fmt.clean(found.get('error'), 200, quotes=True)}"}.get(found["status"], "was cancelled")
        return f"Nothing is running. The last job ({found['type']}) {how}{f', project {made}' if made else ''}."
    # an import goes on to its project once, and only for who was waiting for it: later the user may be back on another song
    switch = found["id"] not in studio.told and bool(job or found["status"] not in FINISHED or found["id"] in studio.left)
    state = await studio.follow(ctx, found["id"], max(1, min(seconds, PATIENCE)))
    if state["type"].startswith("attrezzo") and state["status"] in FINISHED:
        from .t_attrezzi import esito

        return esito(state)
    check(state)
    return await anyio.to_thread.run_sync(_result, state, switch) if state["status"] == "done" else pending(state)


@tool("read_guide", read=True)
def guida(topic: Literal["usage", "notation", "drums", "mix", "arrangement", "sounds", "neural", "tools"], part: str = "") -> str:
    """The detailed instructions: usage (Plak's manual: how to do things, shortcuts, where things are), note notation, drum grids, mix and arrangement, sounds (making them with code), neural generation, tools (the instrument families). `part`: only the chapters about it (“remix”, “export”, “sheet music”): with “usage” always give it."""
    return guides.read(topic, part)
