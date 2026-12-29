"""Stato della sessione: quale progetto si sta toccando, come leggerlo, cambiarlo, aspettarlo."""
from __future__ import annotations

import os
import time
from typing import Any

import anyio
import anyio.to_thread

from . import fmt, helper, labels
from .daemon import Demone
from .stdio import Context, ToolError
from .timeline import Grid, fold

FINISHED = ("done", "error", "cancelled")
# Quanto uno strumento aspetta un lavoro prima di dire «ancora in corso». In chat un po' di più: richiamarlo costa un giro intero, ma un
# messaggio scritto intanto dall'utente si legge solo fra uno strumento e l'altro.
PATIENCE = 90 if os.environ.get("PLAK_CHAT") else 50


def normalize_ui(data: Any) -> dict[str, Any]:
    data = data or {}
    data = data.get("ui") or data
    if data.get("connected") is False:  # nessuna finestra aperta: lo stato rimasto è vecchio
        return {}

    def pick(*keys: str) -> Any:
        return next((data[k] for k in keys if data.get(k) is not None), None)

    loop = pick("loop", "loopRange")
    if isinstance(loop, (list, tuple)) and len(loop) == 2:
        loop = {"start": loop[0], "end": loop[1]}
    if not isinstance(loop, dict) or loop.get("enabled") is False:
        loop = None
    return {
        "projectId": pick("projectId", "project"),
        "trackId": pick("trackId", "selectedTrackId", "selectedTrack"),
        "playhead": pick("playhead", "time", "position"),
        "loop": loop,
        "playing": pick("playing", "isPlaying"),
    }


def matching(projects: list[dict[str, Any]], ref: str) -> list[dict[str, Any]]:
    """The projects `ref` may mean: by id, by name, then by a piece of the name."""
    text = fold(ref.strip("«»“” "))
    for test in (lambda p: p["id"] == ref, lambda p: fold(p["name"]) == text, lambda p: text in fold(p["name"])):
        if found := [p for p in projects if test(p)]:
            return found
    return []


class Studio:
    def __init__(self) -> None:
        self.demone = Demone()
        # Nella chat della dashboard il progetto di partenza è quello della conversazione.
        self.current: str | None = os.environ.get("PLAK_CHAT_PROGETTO") or None
        self._ui_seen: str | None = self.current
        self.told: set[str] = set()      # jobs whose end has been reported here, and those left while they ran
        self.left: set[str] = set()

    # --- dashboard ---

    def ui(self) -> dict[str, Any]:
        """Stato della dashboard con nomi di campo uniformi; vuoto se non è aperta."""
        try:
            return normalize_ui(self.demone.get("/api/ui"))
        except ToolError:
            return {}

    def command(self, command: str, **args: Any) -> bool:
        """Inoltra un comando alla dashboard. Falso se nessuna finestra l'ha ricevuto."""
        try:
            return bool(self.demone.post("/api/ui/command", {"command": command, **args}).get("ok"))
        except ToolError:
            return False

    # --- progetti ---

    def summaries(self) -> list[dict[str, Any]]:
        data = self.demone.get("/api/projects")
        return data.get("projects", []) if isinstance(data, dict) else data

    def open(self, project_id: str, show: bool = True) -> None:
        if helper.MODE:     # two helpers of the same kind share this process: each says its project on every call
            return
        self.current = project_id
        if show and not os.environ.get("PLAK_CHAT_PROGETTO"):
            # nella chat di un progetto si cambia schermata solo a risposta finita (agent/runner.py), o sparirebbe sotto gli occhi
            self.command("open", projectId=project_id)

    def worked(self, project_id: str, show: bool = False) -> None:
        """Fuori dalla chat si resta sul progetto appena toccato. In chat `progetto` vale per quella chiamata e basta: se no la modifica dopo,
        che non lo ripete, finirebbe di là senza dirlo. Lì si cambia aprendo un progetto o creandolo."""
        if not os.environ.get("PLAK_CHAT_PROGETTO") and not helper.MODE:
            self.open(project_id, show)

    def arrived(self, project_id: str) -> str:
        """An imported song. In the chat of a song that has something in it the work stays there (the import is often half of a remix, and the
        next calls would change the wrong song); otherwise it moves. Gives the sentence that says which."""
        here = self.current if os.environ.get("PLAK_CHAT_PROGETTO") else None
        if here and here != project_id and (mine := self.demone.get(f"/api/projects/{here}"))["tracks"]:
            return f"You still work on {fmt.quote(mine['name'], 40)} ({here}): for the new song give project=\"{project_id}\" on every call, or `manage_projects` “open” it."
        self.open(project_id)
        return "You now work on it."

    def project_id(self, ref: str = "") -> str:
        """Id del progetto: quello indicato, se no quello aperto nella dashboard o l'ultimo usato."""
        if ref:
            return self._lookup(ref)
        if self.current and os.environ.get("PLAK_CHAT_PROGETTO"):
            return self.current     # mentre Claude lavora l'utente può guardare altro: non si finisce a modificare quello
        shown = self.ui().get("projectId")
        if shown and shown != self._ui_seen:  # l'utente ha cambiato progetto nella dashboard
            self._ui_seen = self.current = shown
        if self.current:
            return self.current
        if shown:
            return shown
        projects = self.summaries()
        if len(projects) == 1:
            return projects[0]["id"]
        if not projects:
            raise ToolError("There is no project. Make one with `create_beat`, `import_song` or "
                            "`manage_projects` (action “create”).")
        raise ToolError(f"Which project? Give it in `project`: {describe(projects[:8])}.")

    def _lookup(self, ref: str) -> str:
        projects = self.summaries()
        if found := matching(projects, ref):
            if len(found) == 1:
                return found[0]["id"]
            raise ToolError(f"Several projects match {fmt.quote(ref)}: {describe(found)}. Give the id.")
        raise ToolError(f"No project {fmt.quote(ref)}. There are: {describe(projects[:12]) or 'none'}.")

    def project(self, ref: str = "") -> dict[str, Any]:
        pid = self.project_id(ref)
        try:
            return self.demone.get(f"/api/projects/{pid}")
        except ToolError:
            if pid == self.current and not ref:  # eliminato altrove
                self.current = self._ui_seen = None
                return self.demone.get(f"/api/projects/{self.project_id()}")
            raise

    def verses(self, project: dict[str, Any]) -> list[dict[str, Any]]:
        """Le parole cantate già note, solo se c'è un segnaposto a cui servono."""
        if not project.get("markers"):
            return []
        try:
            return self.demone.get(f"/api/projects/{project['id']}/words").get("lines") or []
        except ToolError:
            return []

    def apply(self, project_id: str, ops: list[dict[str, Any]], label: str) -> dict[str, Any]:
        if not ops:
            raise ToolError("There is nothing to change.")
        self.worked(project_id)
        return self.demone.post(f"/api/projects/{project_id}/ops",
                                {"ops": ops, "label": labels.tidy(label), "author": "claude"})

    def heard(self, project: dict[str, Any], parts: list[tuple[str, float, float | None]]) -> str:
        """What the change just made does to the ear, for each (track or “master”, start, end): `project` is how it was. Empty if it can't be measured:
        a change that went through is not an error because of this."""
        try:
            job = self.start_job("change.heard", {"parts": [list(p) for p in parts[:4]], "since": project["revision"]}, project["id"])
            deadline = time.monotonic() + 25
            while job["status"] not in FINISHED and time.monotonic() < deadline:
                time.sleep(0.15)
                job = self.job(job["id"])
            result = job.get("result") or {}
            if result.get("pending"):
                return "\nNot measured: clips are still being rendered."
            rows = result.get("rows") or []
            return "\n" + "\n".join(_ear(self.project(project["id"]), r) for r in rows) if rows else ""
        except (ToolError, KeyError, TypeError):
            return ""

    def selected(self) -> str | None:
        return self.ui().get("trackId")

    def grid(self, project: dict[str, Any]) -> Grid:
        return Grid(project)

    # --- attese ---

    def wait_renders(self, project_id: str, seconds: float = 40.0) -> tuple[dict[str, Any], str]:
        """Aspetta che le clip in resa siano pronte: senza, si ascolterebbe l'audio di prima."""
        deadline = time.monotonic() + seconds
        while True:
            project = self.demone.get(f"/api/projects/{project_id}")
            states = [c.get("renderStatus") for t in project["tracks"] for c in t["clips"]]
            if "pending" not in states or time.monotonic() > deadline:
                break
            time.sleep(0.5)
        note = ""
        if "pending" in states:
            note = f"Warning: {states.count('pending')} clips are not ready yet, you hear the previous version."
        if "error" in states:
            silent = [f"{fmt.quote(t['name'], 40)} ({t.get('instrument') or 'audio'})" for t in project["tracks"]
                      if any(c.get("renderStatus") == "error" for c in t["clips"])]
            note += (f" NOT PLAYING, so they are missing from what you hear: {', '.join(silent)}. Usually the instrument "
                     "is not installed (scripts/install-instruments.py): use another one meanwhile.")
        return project, note.strip()

    def start_job(self, kind: str, params: dict[str, Any], project_id: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"type": kind, "params": params}
        if project_id:
            body["projectId"] = project_id
        if chat := os.environ.get("PLAK_CHAT_PROGETTO"):
            body["chat"] = chat         # la conversazione che l'ha chiesto
        data = self.demone.post("/api/jobs", body)
        return data.get("job", data)

    def job(self, job_id: str) -> dict[str, Any]:
        data = self.demone.get(f"/api/jobs/{job_id}")
        return data.get("job", data)

    async def follow(self, ctx: Context | None, job_id: str, seconds: float = PATIENCE) -> dict[str, Any]:
        """Segue un job per al massimo `seconds`, con notifiche di avanzamento MCP."""
        deadline = time.monotonic() + seconds
        sent, pause = -1.0, 0.5
        while True:
            job = await anyio.to_thread.run_sync(self.job, job_id)
            progress = round(float(job.get("progress") or 0) * 100, 1)
            if ctx is not None and progress > sent:
                try:
                    await ctx.report_progress(progress, 100, job.get("message") or None)
                except ValueError:
                    pass  # chiamata fuori da una richiesta MCP
                sent = progress
            if job["status"] in FINISHED or time.monotonic() >= deadline:
                (self.told if job["status"] in FINISHED else self.left).add(job_id)
                return job
            await anyio.sleep(pause)
            pause = min(pause * 1.3, 2.0)  # i lavori lunghi non si interrogano di continuo


def _ear(project: dict[str, Any], r: dict[str, Any]) -> str:
    """«Voce»: +3.0 dB, now 2.6 dB above everything else (it was 0.4 below), at bars 9, 25 and 41."""
    name = "The song" if r["id"] == "master" else next((fmt.quote(x["name"], 40) for x in project["tracks"] if x["id"] == r["id"]), "It")
    side = lambda x: f"{fmt.num(abs(x))} dB {'above' if x >= 0 else 'below'}"  # noqa: E731
    (was, now), grid = r["level"], Grid(project)
    bars = list(dict.fromkeys(grid.label(x).split('.')[0] for x in r["at"]))
    where = f" Measured at bar{'s' if len(bars) > 1 else ''} {', '.join(bars)}."
    if now <= -65:
        return f"{name} {'is silent there now' if was > -65 else 'was silent there and still is: nothing changes to the ear'}.{where}"
    if was <= -65:
        return f"{name} is heard there now" + (f", {side(r['rest'][1])} everything else" if r["rest"] else "") + f".{where}"
    said = [f"{now - was:+.1f} dB"] if abs(now - was) >= 0.5 else []
    said += [f"{band} {v:+.0f} dB" for band, v in r["tone"].items()]
    if abs(r["gaps"]) >= 2:
        said.append(f"the gaps between sounds {abs(r['gaps']):.0f} dB {'fuller' if r['gaps'] > 0 else 'emptier'}")
    rest = f"; now {side(r['rest'][1])} everything else (was {side(r['rest'][0])})" if r["rest"] and abs(now - was) >= 0.5 else ""
    return f"{name} to the ear: {', '.join(said) or 'hardly any change'}{rest}.{where}"


def pending(job: dict[str, Any]) -> str:
    """Il job non è finito entro l'attesa: come proseguire."""
    percent = round(float(job.get("progress") or 0) * 100)
    what = fmt.clean(job.get("message") or "running", 80)
    state = "queued" if job["status"] == "queued" else f"{percent}%"
    return (f"Still running ({state}, {what}). Call `wait_for_job` with job=\"{job['id']}\" "
            "to follow it: it goes on by itself too.")


def check(job: dict[str, Any]) -> None:
    if job["status"] == "error":
        raise ToolError(f"The job failed: {fmt.clean(job.get('error') or job.get('message'), 300, quotes=True)}")
    if job["status"] == "cancelled":
        raise ToolError("The job was cancelled.")


def describe(projects: list[dict[str, Any]]) -> str:
    return ", ".join(f"{fmt.quote(p['name'], 40)} ({p['id']})" for p in projects)


studio = Studio()
