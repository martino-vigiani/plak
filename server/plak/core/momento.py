"""Com'è fatto un momento del brano: chi suona, quanto e quando, letto dall'audio vero. Serve a chi dovrà rifarlo altrove."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from .models import SAMPLE_RATE, Project


def take(project: dict[str, Any], start: float, end: float, path: str) -> dict[str, str]:
    """Gira nel processo di lavoro. Scrive in `path` il momento come suona e ne torna la mappa (`scena`)."""
    from . import mixdown

    p = Project.model_validate(project)
    text = scene(p, start, end, mixdown.render)
    audio = np.array(mixdown.render(p, start, end, tail=0.4))
    for edge, part in ((480, slice(None, None)), (int(0.4 * SAMPLE_RATE), slice(None, None, -1))):
        ramp = np.linspace(0, 1, min(edge, len(audio)), dtype=np.float32)[:, None]
        audio[part][:len(ramp)] *= ramp
    mixdown.write_file(Path(path), audio, "m4a", {})
    return {"scena": text}


def scene(p: Project, start: float, end: float, render) -> str:
    """Una cifra per movimento e per traccia, da una battuta prima a una dopo: i vuoti e le entrate si vedono."""
    from plak.attrezzi.serie.layer_map import LEGENDA, disegna, livelli
    from plak.mcp import fmt
    from plak.mcp.timeline import Grid

    grid = Grid(p.json_dict())
    first, last = grid.position(start)[0], grid.position(max(start, end - 0.05))[0]
    bars = [b for b in range(first - 1, last + 2) if b >= 1 and grid.bar_start(b) < p.duration - 0.1]
    per, edges = grid.beats_per_bar, []
    for b in bars:
        a, z = grid.bar_start(b), grid.bar_start(b + 1)
        edges += [a + (z - a) * k / per for k in range(per)]
    edges.append(grid.bar_start(bars[-1] + 1))
    rows = []
    solo = any(t.solo for t in p.tracks)
    for t in p.tracks:
        if t.mute or (solo and not t.solo) or not any(c.start < edges[-1] and c.start + c.duration > edges[0] for c in t.clips):
            continue
        audio = render(p, edges[0], edges[-1], track_ids=[t.id], apply_master=False)
        rows.append((fmt.clean(t.name, 40), livelli(audio, [e - edges[0] for e in edges])))
    lines = [f"Da {fmt.clock(start)} a {fmt.clock(end)} (battute {grid.label(start)}–{grid.label(end)}), {fmt.num(p.bpm)} bpm, {p.key or 'tonalità ignota'}, {per} movimenti a battuta.",
             f"Chi suona, un segno per movimento e «|» a ogni battuta, dalla {bars[0]} alla {bars[-1]} ({LEGENDA}):", *disegna(rows, per)]
    chords = []
    for b in bars:
        a, z = grid.bar_start(b), grid.bar_start(b + 1)
        inside = [c.name for c in p.chords if min(c.end, z) - max(c.start, a) > (z - a) * 0.2]
        chords.append(" ".join(n for i, n in enumerate(inside) if not i or n != inside[i - 1]) or "-")
    if p.chords:
        lines.append(f"Accordi: {' | '.join(chords)}")
    return "\n".join(lines)[:6000]
