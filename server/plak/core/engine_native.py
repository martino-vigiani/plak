"""Il motore Rust dal lato Python: lo stesso DSP del browser, a blocchi e molto più veloce del tempo reale."""
from __future__ import annotations

import ctypes as C
import fcntl
import os
import shutil
import subprocess
import threading
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np

from . import lang
from .models import SAMPLE_RATE, Project

ReadPcm = Callable[[str, int, int], np.ndarray]

ENGINE_DIR = Path(__file__).resolve().parents[3] / "engine"
DYLIB = ENGINE_DIR / "target/release/libplak_engine.dylib"
BLOCK = 128
STEP = 64  # blocchi per giro (8192 frame, come un pezzo di PCM)

_lib: C.CDLL | None = None
_lock = threading.Lock()


class EngineError(RuntimeError):
    pass


def _stale() -> bool:
    if not DYLIB.exists():
        return True
    built = DYLIB.stat().st_mtime
    sources = [ENGINE_DIR / "Cargo.toml", *ENGINE_DIR.glob("src/**/*.rs")]
    return any(s.exists() and s.stat().st_mtime > built for s in sources)


def _build() -> None:
    cargo = shutil.which("cargo") or str(Path.home() / ".cargo/bin/cargo")
    (ENGINE_DIR / "target").mkdir(exist_ok=True)
    with open(ENGINE_DIR / "target/.plak-build.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # un altro processo può averlo appena fatto
        if not _stale():
            return
        env = {**os.environ, "PATH": f"{Path(cargo).parent}:{os.environ.get('PATH', '')}"}
        r = subprocess.run(["/bin/bash", str(ENGINE_DIR / "build.sh"), "native"], capture_output=True, text=True, env=env)
        if r.returncode == 127:     # no cargo, and the one in prebuilt/ comes from other sources
            raise EngineError(lang.t("The audio engine is not built and Rust is not installed"))
        if r.returncode != 0:
            raise EngineError(lang.t("Could not build the audio engine: {error}", error=r.stderr[-800:]))
        os.utime(DYLIB)  # cargo non lo tocca se il risultato è identico


def _signatures(lib: C.CDLL) -> None:
    p, z, d, i = C.c_void_p, C.c_size_t, C.c_double, C.c_int32
    for name, res, args in [
        ("oe_version", C.c_uint32, []),
        ("oe_id", d, [C.c_char_p, z]),
        ("oe_compile", p, [C.c_char_p, z, d]),
        ("oe_compiled_ptr", p, [p]),
        ("oe_compiled_len", z, [p]),
        ("oe_error_ptr", p, [p]),
        ("oe_error_len", z, [p]),
        ("oe_compiled_free", None, [p]),
        ("oe_new", p, [d]),
        ("oe_free", None, [p]),
        ("oe_apply", i, [p, p, z]),
        ("oe_start_exact", None, [p, d, d]),
        ("oe_preroll", z, [p]),
        ("oe_latency", z, [p]),
        ("oe_plan", z, [p, d]),
        ("oe_requests", C.POINTER(d), [p]),
        ("oe_chunk_frames", z, []),
        ("oe_chunk_ptr", C.POINTER(C.c_float), [p, d, C.c_uint32]),
        ("oe_chunk_ready", None, [p, d, C.c_uint32, z]),
        ("oe_render", None, [p, p, z]),
    ]:
        f = getattr(lib, name)
        f.restype, f.argtypes = res, args


def library() -> C.CDLL:
    """La dylib, compilata se manca o è più vecchia dei sorgenti."""
    global _lib
    with _lock:
        if _lib is None:
            if _stale():
                _build()
            lib = C.CDLL(str(DYLIB))
            _signatures(lib)
            _lib = lib
        return _lib


_SKIP = {
    "beats": True, "downbeats": True, "chords": True, "sections": True, "markers": True, "source": True,
    "tracks": {"__all__": {"clips": {"__all__": {"notes"}}, "instrument_params": True}},
}


def project_json(project: Project, track_ids: Sequence[str] | None = None, apply_master: bool = True) -> bytes:
    """Il progetto come lo legge il motore: contratto più `only` e `applyMaster`, senza note né analisi."""
    import json

    data = project.model_dump(by_alias=True, mode="json", exclude=_SKIP)
    for t, track in zip(data["tracks"], project.tracks):
        for c, clip in zip(t["clips"], track.clips):
            if clip.notes is not None:
                c["notes"] = []  # basta sapere che è suonata: la coda continua oltre `duration`
    data["applyMaster"] = apply_master
    if track_ids is not None:
        data["only"] = list(track_ids)
    return json.dumps(data, ensure_ascii=False, allow_nan=False).encode()


def _fill(lib: C.CDLL, engine: int, names: dict[float, str], read_pcm: ReadPcm, lookahead: int) -> None:
    size = lib.oe_chunk_frames()
    n = lib.oe_plan(engine, lookahead)
    if not n:
        return
    wanted = lib.oe_requests(engine)[: 2 * n]
    for asset, chunk in zip(wanted[::2], wanted[1::2]):
        ptr = lib.oe_chunk_ptr(engine, asset, int(chunk))
        if not ptr:
            continue
        dst = np.ctypeslib.as_array(ptr, (size, 2))
        src = np.asarray(read_pcm(names[asset], int(chunk) * size, size), dtype=np.float32)
        got = min(len(src), size)
        dst[:got] = src[:got]
        lib.oe_chunk_ready(engine, asset, int(chunk), got)


def render(
    project: Project,
    read_pcm: ReadPcm,
    start: float = 0.0,
    end: float | None = None,
    track_ids: Sequence[str] | None = None,
    apply_master: bool = True,
    tail: float = 0.0,
    progress: Callable[[float], None] | None = None,
) -> np.ndarray:
    """Rende [start, end) più `tail` secondi di sole code (strumenti ed effetti). Torna (frames, 2) float32.

    `track_ids` sceglie le tracce ignorando muto e solo; senza, valgono muto e solo del progetto.
    `read_pcm(asset_id, start_frame, frames)` può tornare meno frame a fine asset.
    `progress(0..1)` è chiamata circa ogni 0,17 s di musica: può sollevare per annullare.
    """
    lib = library()
    if end is None:
        end = max([project.duration, *(c.start + c.duration for t in project.tracks for c in t.clips)])
    first, last = round(start * SAMPLE_RATE), round(end * SAMPLE_RATE)
    frames = max(0, last - first) + max(0, round(tail * SAMPLE_RATE))
    out = np.zeros((frames, 2), dtype=np.float32)
    if frames == 0:
        return out

    names = {}
    for t in project.tracks:
        for c in t.clips:
            if a := c.render_asset_id or c.asset_id:
                raw = a.encode()
                names[lib.oe_id(raw, len(raw))] = a

    src = project_json(project, track_ids, apply_master)
    compiled = lib.oe_compile(src, len(src), float(SAMPLE_RATE))
    engine = lib.oe_new(float(SAMPLE_RATE))
    try:
        n = lib.oe_compiled_len(compiled)
        if n == 0:
            raise EngineError(C.string_at(lib.oe_error_ptr(compiled), lib.oe_error_len(compiled)).decode())
        if not lib.oe_apply(engine, lib.oe_compiled_ptr(compiled), n):
            raise EngineError(lang.t("The audio engine did not accept the project"))
        pre = lib.oe_preroll(engine)
        skip = pre + lib.oe_latency(engine)
        lib.oe_start_exact(engine, first - pre, last)
        buf = np.empty((STEP * BLOCK, 2), dtype=np.float32)
        done = -skip
        while done < frames:
            _fill(lib, engine, names, read_pcm, 2 * STEP * BLOCK)
            lib.oe_render(engine, buf.ctypes.data, STEP)
            a, b = max(done, 0), min(done + len(buf), frames)
            if b > a:
                out[a:b] = buf[a - done : b - done]
            done += len(buf)
            if progress:
                progress(min(1.0, max(0, done) / frames))
        return out
    finally:
        lib.oe_free(engine)
        lib.oe_compiled_free(compiled)
