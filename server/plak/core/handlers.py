"""I lavori del modulo core."""
from __future__ import annotations

from typing import Any

from . import files, paths
from .jobs import JobCancelled, JobContext, JobError, job
from .lang import t
from .mixdown import FORMATS
from .workers import WorkerCancelled, workers


def settle(store: Any, project_id: str, cancelled=None, timeout: float = 900) -> None:
    """Aspetta le rese in corso, così si esporta e si ascolta il progetto com'è scritto."""
    if store.renderer is None:
        return
    if not store.renderer.wait(project_id, timeout, cancelled):
        if cancelled and cancelled():
            raise JobCancelled
        raise JobError(t("The tracks are not ready yet: rendering is taking too long"))


@job("export")
def export_job(
    ctx: JobContext, format: str = "wav24", start: float | None = None, end: float | None = None,
    stems: bool = False, target_lufs: float | None = None,
) -> dict[str, Any]:
    if format not in FORMATS:
        raise JobError(t("Unknown format “{format}”: {formats}", format=format, formats=", ".join(FORMATS)))
    if target_lufs is not None and not -40 <= target_lufs <= -5:
        raise JobError(t("“targetLufs” must be between -40 and -5 (use -14 for streaming)"))
    if not ctx.project_id:
        raise JobError(t("There is no project to export"))
    ctx.progress(0.01, t("Preparing tracks"))
    ctx.store.get_json(ctx.project_id)
    settle(ctx.store, ctx.project_id, ctx.cancelled)
    project = ctx.store.get(ctx.project_id)
    broken = ctx.store.render_errors(ctx.project_id)
    for track in project.tracks:
        for clip in track.clips:
            if clip.id in broken and not track.mute and not clip.muted:
                raise JobError(t("“{name}” is not ready: {reason}", name=track.name, reason=broken[clip.id]))
    if project.duration <= 0:
        raise JobError(t("The project is empty: there is nothing to export"))
    if (start or 0) < 0 or (start or 0) >= min(end or project.duration, project.duration):
        raise JobError(t("Invalid range: the project runs from 0 to {end} s", end=f"{project.duration:.1f}"))
    work = paths.cache_dir() / f"export-{ctx.job.id}"
    try:
        return workers.call(
            "plak.core.mixdown:export_files",
            {"project": project.json_dict(), "work": str(work), "format": format, "start": start, "end": end,
             "stems": bool(stems), "target_lufs": target_lufs},
            progress=lambda value, message=None: ctx.progress(value, message), cancelled=ctx.cancelled,
        )
    except WorkerCancelled:
        raise JobCancelled from None
    finally:
        files.remove(work, paths.cache_dir())
