"""Audio → note. Ogni ruolo usa il metodo che ha misurato meglio (vedi METHODS), poi una pulizia musicale.

F1 sugli attacchi (±50 ms) nelle prove di dicembre 2026, da capo a fondo su spezzoni di 25 s:
  piano 0,97 · piano elettrico 0,95 · chitarre 0,86-0,98 · ottoni 0,95 · archi 0,81 · organo 0,81 (ruolo keys)
  basso 0,92-1,00 · sax 0,93 · flauto 0,54 (0,87 a ±100 ms: attacchi morbidi)
  voce vera (vocadito, 40 brani) 0,62 · batteria vera (MDB Drums) 0,86 a 5 classi
Tempi su 4 minuti (M5, 3 thread): chitarra e simili 30-40 s, piano 17 s, basso, voce e batteria sotto i 4 s.
"""
from __future__ import annotations

import hashlib
import json
import os
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from plak.core import paths
from plak.core.models import SAMPLE_RATE, Note

from . import decode, transcribe_env
from .theory import scale_pcs
from .timegrid import Grid

FUSE = {"piano": {}, "multi": {}, "poly": {}}
# ruolo → (motori, decodifica)
METHODS: dict[str, tuple[dict[str, dict[str, Any]], str]] = {
    "piano": ({"piano": {}}, "piano"),
    "keys": ({"piano": {}}, "piano"),
    "bass": ({"mono": {"octave_up": True}}, "bass"),
    "vocals": ({"mono": {}}, "mono"),
    "lead": ({"mono": {}}, "mono"),
    "winds": ({"mono": {}}, "mono"),
    **{r: ({"drums": {}}, "drums") for r in ("drums", "kick", "snare", "toms", "hihat", "cymbals")},
}
ONLY = {"kick": (36,), "snare": (38,), "toms": (41, 45, 47, 50), "hihat": (42, 46), "cymbals": (49, 51)}
QUIET = -55.0  # dB sotto il picco della traccia: lì c'è solo il residuo della separazione


def transcribe(audio: np.ndarray, role: str, analysis: dict[str, Any] | None = None, *, snap: float = 0.0,
               progress: Callable[..., None] | None = None, cancelled: Callable[[], bool] | None = None,
               threads: int | None = None) -> list[Note]:
    """Note con tempi in secondi dall'inizio di `audio`. `analysis`: bpm, beats, key (tempi dallo stesso inizio).
    `snap` 0..1: quanto avvicinare gli attacchi ai sedicesimi (0 = come suonato)."""
    rows = rows_of(audio, role, analysis, snap=snap, progress=progress, cancelled=cancelled, threads=threads)
    return [Note(pitch=int(p), start=round(float(s), 4), duration=round(float(e - s), 4), velocity=round(float(v), 3))
            for s, e, p, v in rows]


def rows_of(audio: np.ndarray, role: str, analysis: dict[str, Any] | None = None, *, snap: float = 0.0,
            progress: Callable[..., None] | None = None, cancelled: Callable[[], bool] | None = None,
            threads: int | None = None) -> np.ndarray:
    audio = np.asarray(audio, np.float32)
    if audio.ndim == 1:
        audio = np.repeat(audio[:, None], 2, 1)
    first, last = _sounding(audio)
    if last - first < 0.1 * SAMPLE_RATE:
        return decode.EMPTY
    piece = np.array(audio[first:last])
    peak = float(np.abs(piece).max())
    piece *= 0.7 / peak  # i modelli conoscono livelli normali; la forza è comunque relativa alla traccia
    engines, how = METHODS.get(role, (FUSE, "fuse"))
    raw = _recall(piece, engines) or _remember(piece, engines, transcribe_env.run(piece, engines, progress, cancelled, threads))
    if how == "drums":
        rows = decode.drums(piece, raw["drums"])
        if role in ONLY:
            rows = rows[np.isin(rows[:, 2], ONLY[role])]
    elif how == "bass":
        rows = decode.mono(piece, raw["mono"], low=23, high=67, plucked=True)
    elif how == "mono":
        rows = decode.mono(piece, raw["mono"], low=36, high=93, plucked=False)
    elif how == "piano":
        rows = raw["piano"]["notes"]
    else:
        rows = decode.fuse(raw["piano"]["notes"], raw["multi"]["notes"], decode.poly(raw["poly"]), raw["poly"])
    rows = tidy(rows, piece, drums=how == "drums", key=(analysis or {}).get("key") or "", harmonics=how in ("fuse", "piano"))
    rows = rows.copy()
    rows[:, :2] += first / SAMPLE_RATE
    if snap > 0 and len(rows):
        a = analysis or {}
        rows = to_grid(rows, Grid(a.get("bpm") or 120, a.get("beats"), a.get("downbeats")), snap)
    return rows


def _memory(piece: np.ndarray, engines: dict[str, dict[str, Any]]) -> Path:
    mark = hashlib.blake2b(piece.tobytes(), digest_size=16)
    mark.update((json.dumps(engines, sort_keys=True) + transcribe_env.signature()).encode())
    folder = paths.cache_dir() / "transcribe"
    folder.mkdir(exist_ok=True)
    return folder / f"{mark.hexdigest()}.npz"


def _recall(piece: np.ndarray, engines: dict[str, dict[str, Any]]) -> dict[str, dict[str, np.ndarray]] | None:
    path = _memory(piece, engines)
    try:
        with np.load(path) as data:
            out: dict[str, dict[str, np.ndarray]] = {}
            for key in data.files:
                name, _, field = key.partition(".")
                out.setdefault(name, {})[field] = data[key]
        os.utime(path)
        return out
    except (OSError, ValueError, zipfile.BadZipFile):
        return None


def _remember(piece: np.ndarray, engines: dict[str, dict[str, Any]], raw: dict[str, dict[str, np.ndarray]]) -> dict[str, dict[str, np.ndarray]]:
    path = _memory(piece, engines)
    part = path.with_name(f"{path.stem}.{os.getpid()}.part.npz")
    np.savez_compressed(part, **{f"{n}.{k}": v.astype(np.float32) if v.ndim == 2 and v.shape[1] > 4 else v for n, d in raw.items() for k, v in d.items()})
    os.replace(part, path)      # quanti se ne tengono lo dice core/pulizia.py
    return raw


def _sounding(audio: np.ndarray, block: int = 4800) -> tuple[int, int]:
    """Il tratto che suona, con un po' di margine: il silenzio non si trascrive."""
    n = len(audio) // block
    if n == 0:
        return 0, len(audio)
    level = np.abs(audio[:n * block]).max(1).reshape(n, block).max(1)
    loud = np.flatnonzero(level > max(1e-4, level.max() * 10 ** (QUIET / 20)))
    if not len(loud):
        return 0, 0
    return max(0, (loud[0] - 2) * block), min(len(audio), (loud[-1] + 5) * block)


def tidy(rows: np.ndarray, audio: np.ndarray, *, drums: bool = False, key: str = "", harmonics: bool = True) -> np.ndarray:
    """Toglie quello che un musicista non avrebbe suonato: residui, armoniche, frammenti."""
    if not len(rows):
        return decode.EMPTY
    rows = rows[np.lexsort((rows[:, 2], rows[:, 0]))].copy()
    levels = _around(audio, rows[:, 0])
    top = np.percentile(levels, 95)
    keep = levels > top - 42
    if drums:
        return rows[keep]
    length = rows[:, 1] - rows[:, 0]
    typical = float(np.median(rows[:, 3]))
    weak = rows[:, 3] < 0.55 * typical
    keep &= ~(weak & (length < 0.06))
    if scale := scale_pcs(key):  # la tonalità decide solo sui casi già dubbi: brevi, deboli e fuori scala
        keep &= ~(weak & (length < 0.12) & ~np.isin(rows[:, 2] % 12, scale))
    if harmonics:
        for i, (start, end, pitch, force) in enumerate(rows):
            below = np.isin(pitch - rows[:, 2], (12, 19, 24, 28)) & (np.abs(rows[:, 0] - start) < 0.04)
            keep[i] &= not (below & (rows[:, 3] > 2.2 * force) & (rows[:, 1] >= end - 0.05)).any()
    rows = rows[keep]
    rows[:, 1] = np.maximum(rows[:, 1], rows[:, 0] + 0.05)
    return rows


def _around(audio: np.ndarray, times: np.ndarray) -> np.ndarray:
    """Livello in dB nei 60 ms dopo ogni tempo."""
    x = audio.mean(1).astype(np.float64)
    total = np.r_[0.0, np.cumsum(x * x)]
    a = np.clip((times * SAMPLE_RATE).astype(int), 0, len(x) - 1)
    b = np.minimum(a + int(0.06 * SAMPLE_RATE), len(x))
    return 10 * np.log10((total[b] - total[a]) / np.maximum(b - a, 1) + 1e-12)


def to_grid(rows: np.ndarray, grid: Grid, amount: float, reach: float = 0.055) -> np.ndarray:
    """Avvicina gli attacchi alla griglia che calza meglio in quel movimento (sedicesimi o terzine)."""
    out = rows.copy()
    beat = np.array([grid.beat(s) for s in rows[:, 0]])
    whole = np.floor(beat + 0.06)
    options = {4: np.round(beat * 4) / 4, 3: np.round(beat * 3) / 3}
    target = options[4].copy()
    for w in np.unique(whole):
        here = whole == w
        error = {k: np.abs(v[here] - beat[here]).mean() for k, v in options.items()}
        if here.sum() >= 2 and error[3] < 0.6 * error[4]:
            target[here] = options[3][here]
    moved = np.array([grid.time(b) for b in target]) - rows[:, 0]
    moved = np.where(np.abs(moved) <= reach, moved * min(1.0, amount), 0.0)
    out[:, 0] = np.maximum(0, rows[:, 0] + moved)
    out[:, 1] = np.maximum(out[:, 0] + 0.03, rows[:, 1] + moved)
    return out[np.lexsort((out[:, 2], out[:, 0]))]
