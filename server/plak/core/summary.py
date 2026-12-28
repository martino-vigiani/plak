"""Riassunto di un progetto per la schermata iniziale, con la forma d'onda in miniatura.

Sta in `summary.json` accanto al progetto e si rifà solo quando `project.json` cambia. Finché un progetto ha modifiche
che stanno solo nel giornale, il riassunto si fa da quello in memoria (Store.list_projects).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from . import assets
from .files import read_json, write_json
from .models import SAMPLE_RATE, Project

POINTS = 200
FORMAT = 2  # cambia quando cambia cosa c'è nel riassunto


def summary(folder: Path) -> dict[str, Any]:
    stamp = (folder / "project.json").stat().st_mtime_ns
    cached = read_json(folder / "summary.json")
    if isinstance(cached, dict) and cached.get("stamp") == stamp and cached.get("format") == FORMAT:
        return cached["summary"]
    out = describe(folder, Project.model_validate_json((folder / "project.json").read_bytes()))
    write_json(folder / "summary.json", {"stamp": stamp, "format": FORMAT, "summary": out})
    return out


def describe(folder: Path, project: Project) -> dict[str, Any]:
    return {
        "id": project.id, "name": project.name, "updated": project.updated, "bpm": project.bpm, "key": project.key,
        "duration": project.duration, "trackCount": len(project.tracks), "source": project.source.json_dict(),
        "parent": project.parent.json_dict() if project.parent else None,
        "overview": _overview(folder / "assets", project),
    }


def _overview(folder: Path, project: Project) -> list[float]:
    if project.duration <= 0:
        return []
    # la traccia del mix originale racconta già tutto il brano
    tracks = [t for t in project.tracks if t.role == "mix" and t.clips] or project.tracks
    energy = np.zeros(POINTS)
    step = project.duration / POINTS
    level = assets.LEVELS[-1]
    for track in tracks:
        for clip in track.clips:
            asset_id = clip.render_asset_id or clip.asset_id
            if not asset_id or clip.muted:
                continue
            try:
                rms = assets.read_peaks(folder / f"{asset_id}.peaks", level)["rms"] / 255.0
            except (OSError, ValueError):
                continue
            first, last = int(clip.start / step), min(POINTS, int(np.ceil((clip.start + clip.duration) / step)))
            for i in range(first, last):
                t0 = i * step - clip.start + clip.offset
                a = max(0, int(t0 * SAMPLE_RATE / level))
                b = max(a + 1, int(np.ceil((t0 + step) * SAMPLE_RATE / level)))
                part = rms[a:b]
                if len(part):
                    energy[i] += float(np.mean(part ** 2)) * 10 ** (clip.gain_db / 10)
    peak = energy.max()
    return [round(float(v), 3) for v in np.sqrt(energy / peak)] if peak > 0 else []
