"""Cosa va reso e con che nome. L'id della resa è l'hash del contenuto: stesso contenuto, stesso asset.

Per questo annullare una modifica ritrova subito l'audio di prima, senza rifarlo.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from .models import Clip, Track

# Da alzare quando cambia il suono prodotto a parità di note (strumenti, stretch).
RENDER_VERSION = 2
PREFIX = "ast_r"


@dataclass(frozen=True, slots=True)
class RenderSpec:
    """Tutto ciò che determina l'audio di una clip resa."""
    asset_id: str                     # id dell'asset prodotto
    kind: str                         # "midi" | "audio"
    payload: dict[str, Any] = field(compare=False, hash=False)


def needs_render(track: Track, clip: Clip) -> bool:
    if track.kind == "midi":
        return bool(clip.notes) and bool(track.instrument)
    return clip.asset_id is not None and (clip.transpose != 0 or clip.stretch != 1)


def _source(instrument: str | None) -> str:
    """Da dove viene il suono dello strumento: se si installa una libreria migliore, la resa vecchia non vale più."""
    try:
        from plak.instruments import catalog

        found = catalog.strumento(instrument)
        return f"{found.motore}:{found.dove}"
    except Exception:
        return ""


def spec_for(track: Track, clip: Clip) -> RenderSpec | None:
    """None se la clip suona l'audio originale (o non suona nulla)."""
    if not needs_render(track, clip):
        return None
    if track.kind == "midi":
        # Contano solo le note: spostare, accorciare o dividere una clip non la fa rifare.
        shift = int(clip.transpose)
        notes = [
            [min(127, max(0, n.pitch + shift)), round(n.start, 5), round(n.duration, 5), round(n.velocity, 4)]
            for n in clip.notes or []
        ]
        payload = {"instrument": track.instrument, "params": track.instrument_params, "notes": notes, "source": _source(track.instrument)}
    else:
        # Si rende l'audio intero: tutte le clip tagliate dalla stessa traccia condividono la resa.
        payload = {
            "asset": clip.asset_id, "semitones": round(clip.transpose, 6), "ratio": round(clip.stretch, 9),
            "formants": track.role == "vocals" and clip.transpose != 0,
        }
    text = json.dumps([RENDER_VERSION, track.kind, payload], sort_keys=True, separators=(",", ":"))
    return RenderSpec(PREFIX + hashlib.sha256(text.encode()).hexdigest()[:24], track.kind, payload)
