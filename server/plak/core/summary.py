"""Riassunto di un progetto per la schermata iniziale, con la forma d'onda in miniatura.

Sta in `summary.json` accanto al progetto e si rifà solo quando `project.json` cambia. Finché un progetto ha modifiche
che stanno solo nel giornale, il riassunto si fa da quello in memoria (Store.list_projects).
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np

from . import assets
from .files import read_json, write_json
from .models import SAMPLE_RATE, Project

POINTS = 200
FORMAT = 3  # cambia quando cambia cosa c'è nel riassunto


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
        "audio": sorted({c.asset_id for t in project.tracks for c in t.clips if c.asset_id}), "remix": any(t.origin == "remix" for t in project.tracks),
    }


def with_songs(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each project with `songs`: the ids of the songs a remix is made from. Nothing is written in the projects: a remix shares the
    audio of its songs, and one put together by hand says them in its name (“One x Two”)."""
    known = {p["id"]: p for p in found}

    def root(p: dict[str, Any]) -> str:
        seen = {p["id"]}
        while (up := (p["parent"] or {}).get("id")) in known and up not in seen:
            seen.add(up)
            p = known[up]
        return p["id"]

    # A song is where a family starts, and is not a remix itself.
    songs = [p for p in found if root(p) == p["id"] and not p["remix"]]
    named = [(q["id"], {_words(q["name"]), _words(q["source"]["title"])}) for q in songs]
    out = []
    for p in found:
        own, audio, made = root(p), set(p["audio"]), set()
        if p["remix"]:
            made = {q["id"] for q in songs if not audio.isdisjoint(q["audio"])}
        # The title of a video can have an “x” too, between two artists: only a name given here counts.
        parts = re.split(r"\s[x×]\s", p["name"], flags=re.IGNORECASE)
        if len(parts) > 1 and (p["parent"] or not p["source"]["url"]):
            for said in map(_words, parts):
                hits = [i for i, names in named if len(said) >= 4 and any(n == said or n.startswith(said + " ") for n in names)]
                if len(hits) == 1:
                    made.add(hits[0])
        out.append({k: v for k, v in p.items() if k not in ("audio", "remix")} | {"songs": [q["id"] for q in songs if q["id"] in made and q["id"] != own]})
    return out


def _words(text: str) -> str:
    plain = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", plain))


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
