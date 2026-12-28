"""Stato della sessione: quale progetto si sta toccando, come leggerlo, cambiarlo, aspettarlo."""
from __future__ import annotations

import os
import time
from typing import Any

import anyio
import anyio.to_thread

from . import fmt, labels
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


class Studio:
    def __init__(self) -> None:
        self.demone = Demone()
        # Nella chat della dashboard il progetto di partenza è quello della conversazione.
        self.current: str | None = os.environ.get("PLAK_CHAT_PROGETTO") or None
        self._ui_seen: str | None = self.current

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
        self.current = project_id
        if show and not os.environ.get("PLAK_CHAT_PROGETTO"):
            # nella chat di un progetto si cambia schermata solo a risposta finita (agent/runner.py), o sparirebbe sotto gli occhi
            self.command("open", projectId=project_id)

    def worked(self, project_id: str, show: bool = False) -> None:
        """Fuori dalla chat si resta sul progetto appena toccato. In chat `progetto` vale per quella chiamata e basta: se no la modifica dopo,
        che non lo ripete, finirebbe di là senza dirlo. Lì si cambia aprendo un progetto o creandolo."""
        if not os.environ.get("PLAK_CHAT_PROGETTO"):
            self.open(project_id, show)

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
            raise ToolError("Non c'è nessun progetto. Creane uno con `create_beat`, `import_song` o "
                            "`manage_projects` (azione «crea»).")
        raise ToolError(f"Quale progetto? Indicalo in `progetto`: {describe(projects[:8])}.")

    def _lookup(self, ref: str) -> str:
        projects = self.summaries()
        text = fold(ref.strip("«» "))
        for test in (lambda p: p["id"] == ref,
                     lambda p: fold(p["name"]) == text,
                     lambda p: text in fold(p["name"])):
            found = [p for p in projects if test(p)]
            if len(found) == 1:
                return found[0]["id"]
            if found:
                raise ToolError(f"Più progetti corrispondono a {fmt.quote(ref)}: {describe(found)}. Indica l'id.")
        raise ToolError(f"Nessun progetto {fmt.quote(ref)}. Ci sono: {describe(projects[:12]) or 'nessuno'}.")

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
            raise ToolError("Non c'è niente da cambiare.")
        self.worked(project_id)
        return self.demone.post(f"/api/projects/{project_id}/ops",
                                {"ops": ops, "label": labels.tidy(label), "author": "claude"})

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
            note = f"Attenzione: {states.count('pending')} clip non sono ancora pronte, si sente la versione prima."
        if "error" in states:
            silent = [f"{fmt.quote(t['name'], 40)} ({t.get('instrument') or 'audio'})" for t in project["tracks"]
                      if any(c.get("renderStatus") == "error" for c in t["clips"])]
            note += (f" NON SUONANO, quindi mancano da quello che senti: {', '.join(silent)}. Di solito lo strumento "
                     "non è installato (scripts/install-instruments.py): in attesa usane un altro.")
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
                return job
            await anyio.sleep(pause)
            pause = min(pause * 1.3, 2.0)  # i lavori lunghi non si interrogano di continuo


def pending(job: dict[str, Any]) -> str:
    """Il job non è finito entro l'attesa: come proseguire."""
    percent = round(float(job.get("progress") or 0) * 100)
    what = fmt.clean(job.get("message") or "in corso", 80)
    state = "in coda" if job["status"] == "queued" else f"{percent}%"
    return (f"Ancora in corso ({state}, {what}). Chiama `wait_for_job` con job=\"{job['id']}\" "
            "per seguirlo: va avanti anche da solo.")


def check(job: dict[str, Any]) -> None:
    if job["status"] == "error":
        raise ToolError(f"Il lavoro non è riuscito: {fmt.clean(job.get('error') or job.get('message'), 300, quotes=True)}")
    if job["status"] == "cancelled":
        raise ToolError("Il lavoro è stato annullato.")


def describe(projects: list[dict[str, Any]]) -> str:
    return ", ".join(f"{fmt.quote(p['name'], 40)} ({p['id']})" for p in projects)


studio = Studio()
