"""Runs in a process of its own (the daemon never imports it): audio -> activations or raw notes.

usage: python -m plak.music.transcribe_worker <request.json>
Request: {audio: name of the shared memory (media/servizio.py), float32 at 48 kHz, shape: [frames, 2], engines: {"piano"|"multi"|"poly"|"mono"|"drums": {options}},
files: name -> where it is, out: .npz file}. The output has keys "engine.name". The music (decoding, tidying) stays out of here: this only computes.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import BinaryIO

THREADS = max(1, int(os.environ.get("PLAK_THREADS") or 4))
for _name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_name, str(THREADS))
# From the M5 on, MLX multiplies 32-bit matrices with units that keep three digits: enough to change some notes. This asks for all of them.
os.environ.setdefault("MLX_ENABLE_TF32", "0")

import mlx.core as mx  # noqa: E402
import numpy as np  # noqa: E402
import soxr  # noqa: E402

from plak.media.servizio import condivisa  # noqa: E402

SR = 48_000


def progress(engine: str, value: float) -> None:
    print(json.dumps({"engine": engine, "progress": round(min(1.0, value), 3)}), flush=True)


def poly(audio: np.ndarray, files: dict[str, str]) -> dict[str, np.ndarray]:
    """basic-pitch: how much each of 88 keys sounds, and how much it is being struck."""
    from .onnx_mlx import Net

    net = Net(_content(files, "poly.onnx").read())
    sr, hop, frames, side = 22_050, 256, 172, 15
    size = sr * 2 - hop
    step = size - 2 * side * hop
    x = np.concatenate([np.zeros(side * hop, np.float32), soxr.resample(audio.mean(1), SR, sr, "HQ").astype(np.float32)])
    parts: dict[str, list[np.ndarray]] = {n: [] for n in net.outputs}
    times, starts = [], range(0, len(x), step)
    for i, at in enumerate(starts):
        window = x[at:at + size]
        window = np.pad(window, (0, size - len(window)))[None, :, None]
        for name, value in net(**{net.inputs[0]: window}).items():
            parts[name].append(value[0, side:frames - side])
        times.append((at + np.arange(frames - 2 * side) * hop) / sr)
        if i % 8 == 0:
            progress("poly", i / len(starts))
    t = np.concatenate(times)
    keep = t < len(audio) / SR
    order = np.argsort(t[keep], kind="stable")          # the last row of a window and the first of the next touch: time order guaranteed
    note, onset = (np.concatenate(parts[f"StatefulPartitionedCall:{n}"])[keep][order] for n in (1, 2))      # as in basic_pitch.inference
    return {"times": t[keep][order], "note": note, "onset": onset}


def _content(files: dict[str, str], name: str) -> BinaryIO:
    path = Path(files[name])
    if path.name == name:
        return open(path, "rb")
    from .transcribe_env import content         # an earlier version's file, in a folder where nothing is written

    return content(name, str(path))


def _tensors(files: dict[str, str], name: str) -> dict[str, mx.array]:
    if Path(files[name]).name == name:
        return mx.load(files[name])
    return mx.load(_content(files, name), format="safetensors")


def piano(audio: np.ndarray, files: dict[str, str]) -> dict[str, np.ndarray]:
    """Transkun V2: notes with onset, end and force."""
    from .transcribe_piano import RATE, Transkun

    x = soxr.resample(audio, SR, RATE, "HQ").astype(np.float32)
    return {"notes": Transkun(_tensors(files, "piano.safetensors"))(x, lambda v: progress("piano", v))}


def multi(audio: np.ndarray, files: dict[str, str]) -> dict[str, np.ndarray]:
    """YourMT3+ (YPTF.MoE): copes with strings, brass and several instruments together. It says no force."""
    from .transcribe_multi import RATE, YourMT3

    x = soxr.resample(audio.mean(1), SR, RATE, "HQ").astype(np.float32)
    rows = YourMT3(_tensors(files, "multi.safetensors"))(x, lambda v: progress("multi", v))
    return {"notes": np.column_stack([rows, np.full(len(rows), 0.7)])}


def mono(audio: np.ndarray, files: dict[str, str], octave_up: bool = False) -> dict[str, np.ndarray]:
    """SwiftF0: pitch, confidence and level every 16 ms. `octave_up` reads the audio at twice the speed: the model does not go below
    47 Hz and a bass does (low E = 41 Hz)."""
    from .onnx_mlx import Net

    net, k = Net(_content(files, "mono.onnx").read()), 2 if octave_up else 1
    hop, window, before, after = 256, 512, 11, 10       # frames computed at a time, and those around them that count
    mx.set_cache_limit(64 << 20)
    x = soxr.resample(audio.mean(1).astype(np.float32), SR * k, 16_000)
    n = max(1, len(x) // hop)
    pitch, sure = [], []
    for start in range(0, n, window):
        end, left = min(start + window, n), max(0, start - before)
        piece = x[left * hop:(end + after) * hop] if end < n else x[left * hop:]
        out = net(audio=piece[None], fmin=np.array(46.875, np.float32), fmax=np.array(2093.75, np.float32))
        pitch.append(out["pitch"][0, start - left:end - left])
        sure.append(out["confidence"][0, start - left:end - left])
    hops = x[:n * hop].reshape(n, -1)
    confidence = np.concatenate(sure).astype(np.float64)
    confidence[np.abs(hops).max(1) < 1e-3] = 0          # in digital silence the model answers at random
    power = np.zeros(n)
    for column in hops.T:                               # in this order, and the times below as a product: the notes are decided on
        power += np.square(column, dtype=np.float64)    # exact ties between 16 and 10 ms, where the last bit moves an onset
    around = power + np.r_[0.0, power[:-1]]             # 32 ms around the beginning of each frame
    return {"times": np.arange(n) * 0.016 * k, "hz": np.concatenate(pitch).astype(np.float64) / k, "confidence": confidence,
            "db": 20 * np.log10(np.maximum(np.sqrt(around / 512), 1e-7))}


def drums(audio: np.ndarray, files: dict[str, str]) -> dict[str, np.ndarray]:
    """ADTOF: activations at 100 Hz for kick, snare, toms, hi-hat, cymbals."""
    from .transcribe_drums import HOP, RATE, Adtof

    x = soxr.resample(audio.mean(1), SR, RATE, "HQ").astype(np.float32)
    out = Adtof(_tensors(files, "drums.safetensors"))(x, lambda v: progress("drums", v))
    return {"activation": out, "times": np.arange(len(out)) * HOP / RATE}


ENGINES = {"piano": piano, "multi": multi, "poly": poly, "mono": mono, "drums": drums}


def _watch_parent() -> None:
    """Whoever called keeps stdin open: if it dies or cancels, leave at once."""
    while os.read(0, 1024):
        pass
    os._exit(3)


def main() -> None:
    request = json.loads(Path(sys.argv[1]).read_text())
    threading.Thread(target=_watch_parent, daemon=True).start()
    mx.set_cache_limit(256 << 20)       # or Metal keeps gigabytes already used
    frames, channels = request["shape"]
    audio = np.frombuffer(condivisa(request["audio"], 4 * frames * channels), np.float32).reshape(frames, channels)
    out: dict[str, np.ndarray] = {}
    for name, options in request["engines"].items():
        progress(name, 0.0)
        for key, value in ENGINES[name](audio, request["files"], **options).items():
            out[f"{name}.{key}"] = value
        mx.clear_cache()
        progress(name, 1.0)
    np.savez(request["out"], **out)
    print(json.dumps({"done": True}), flush=True)
    os._exit(0)                         # taking Metal down costs more than it is worth


if __name__ == "__main__":
    main()
