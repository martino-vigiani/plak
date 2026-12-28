"""The models that write notes: small files in models/transcribe, fetched the first time, and a process that is born and dies with the request.

The networks are rewritten in MLX (transcribe_*.py), which Plak already has: there is no Python environment of their own any more. Up to
December 2026 there was one, 1.3 GB, and a training checkpoint three times its weights: whoever has them gets the new files from those,
without downloading, and only when the new ones are verified do the old ones go.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import pickle
import subprocess
import sys
import tempfile
import threading
import zipfile
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, BinaryIO

import numpy as np

from plak.core import files, paths
from plak.core.errors import PlakError
from plak.core.fetching import fetching
from plak.core.lang import mark, t
from plak.media import weights
from plak.media.processo import scambio
from plak.media.weights import Peso

from . import checkpoint

HERE = Path(__file__).resolve().parent
_PACKAGES = "venv/lib/python3.12/site-packages/"        # where the old environment kept what we still use
_PYPI = "https://files.pythonhosted.org/packages/"

Progress = Callable[..., None] | None
_preparing = threading.Lock()


class TranscriptionError(PlakError):
    pass


@dataclass(frozen=True)
class Piece:
    file: str                   # inside models/transcribe
    sha: str                    # of that file: it says that both the download and the conversion are right
    weight: Peso                # what is downloaded
    old: str                    # where earlier versions had it
    member: str = ""            # what to take, when the download is a package
    table: str = ""             # where the tensors are, when it is a PyTorch file to convert


def _weight(name: str, url: str, sha: str, size: int, license_: str, **more: Any) -> Peso:
    return Peso(name, url, sha, size, license_, base="transcribe", **more)


_MT3 = "mc13_256_g4_all_v7_mt3f_sqr_rms_moe_wf4_n8k2_silu_rope_rp_b36_nops"
PIECES = (
    # YourMT3+ (YPTF.MoE+Multi noPS). Two thirds of the checkpoint are what training needs to resume: those stretches are not downloaded.
    Piece("multi.safetensors", "db0345079d80b019231f399e3db5cf8434b2691ba8eecbb2886fdc8483c66e78", _weight(
        "yourmt3.tratti", f"https://huggingface.co/spaces/mimbres/YourMT3/resolve/5e66c1ea173a8186e0d20432b841d3180cc015b5/amt/logs/2024/{_MT3}/checkpoints/last.ckpt",
        "8554a99982a5610d4c8b0b2acaf056e1797e21698b970fe922e2b210574affb7", 197_717_484, "Apache 2.0",
        tratti=tuple(map(tuple, json.loads((HERE / "yourmt3.json").read_text())))), f"yourmt3/{_MT3}/last.ckpt", table="state_dict"),
    Piece("piano.safetensors", "89002561b71482933cbde217969846afde1fe62c05002ca148dde6382c7a7ec7", _weight(
        "transkun-2.0.1.whl", _PYPI + "a2/1f/1e04ac0f04583d593ecca935270401404ad45e88c9db7b249b67bde20a1b/transkun-2.0.1-py3-none-any.whl",
        "7d7f5bf88b0d21f7da0415b089cff3bcbcbdda04e1a3c9719964947942c859fe", 50_758_783, "MIT"),
        _PACKAGES + "transkun/pretrained/2.0.pt", "transkun/pretrained/2.0.pt", "state_dict"),
    Piece("drums.safetensors", "2d255b71526e16534d7d19f214648d88ea78f0c81d30fa25de113c1ce8092b1b", _weight(
        "adtof.pth", "https://raw.githubusercontent.com/xavriley/ADTOF-pytorch/85c192e78f716ea0b111cc8a5ee4a8f6a3a4f8a9/src/adtof_pytorch/data/adtof_frame_rnn_pytorch_weights.pth",
        "1bc986e596ec47ba0b44916f87cd4a39f0b2bec23596df3fb5d0e87749217320", 3_617_805, "CC BY-NC-SA 4.0 (the original, by Mickael Zehren; the port declares none)"),
        _PACKAGES + "adtof_pytorch/data/adtof_frame_rnn_pytorch_weights.pth", table="model_weights"),
    Piece("poly.onnx", "2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec", _weight(
        "basic_pitch-0.4.0.whl", _PYPI + "99/0e/3a36d22562daeb0ae3c78ac78da3f8dba96543c5576ed57d4acb8ddbab5b/basic_pitch-0.4.0-py2.py3-none-any.whl",
        "738adb503aae7fdfc7d1e1511aa0ce35052315f260a19531ef4c356708425db0", 758_279, "Apache 2.0"),
        _PACKAGES + "basic_pitch/saved_models/icassp_2022/nmp.onnx", "basic_pitch/saved_models/icassp_2022/nmp.onnx"),
    Piece("mono.onnx", "6385e8c2ebc3872e82c9ff5946228de44cd3be77a750ea53698b7dbfe94b0a22", _weight(
        "swift_f0-0.3.0.whl", _PYPI + "07/21/ac6c76119a776e4281da61e22828f992bb2e34b74edfcd3987dca97a6180/swift_f0-0.3.0-py3-none-any.whl",
        "d7240c7c94b1d3e8f0e0cd2701b79be89a0f23a19cd5f944895a6518ecad72f3", 116_429, "MIT"),
        _PACKAGES + "swift_f0/model.onnx", "swift_f0/model.onnx"),
)
WEIGHTS = tuple(p.weight for p in PIECES)
_OLD = ("venv", "yourmt3")


def _root() -> Path:
    return paths.models_dir() / "transcribe"


@lru_cache(1)
def signature() -> str:
    """Changes when the models change, or the way they are used: who remembers what was heard uses it as a version."""
    code = sorted(HERE.glob("transcribe_*.py")) + [HERE / "onnx_mlx.py", HERE / "rfft.py"]
    return hashlib.sha256("".join(p.sha for p in PIECES).encode() + b"".join(f.read_bytes() for f in code)).hexdigest()[:16]


@lru_cache(32)
def _same(path: Path, sha: str, *_: int) -> bool:
    return weights.sha256(path) == sha


def _good(p: Piece) -> bool:
    """Whole, and of the version this code wants. The content is read once, and again only if the file changes."""
    path = _root() / p.file
    try:
        now = path.stat()
        return _same(path, p.sha, now.st_ino, now.st_size, now.st_mtime_ns)
    except OSError:
        return False


def _missing() -> list[Piece]:
    return [p for p in PIECES if not _good(p)]


def ready() -> bool:
    """Nothing to download. The files of an earlier version count: they become the new ones in a couple of seconds, or are read as they are."""
    return all((_root() / p.old).is_file() for p in _missing())


def _write(p: Piece, source: Path, out: BinaryIO) -> None:
    """What the network reads, out of what was downloaded or of what an earlier version had."""
    with weights.Ritaglio(source, p.weight.tratti) if source.suffix == ".tratti" else open(source, "rb") as f:
        if p.member and source.suffix == ".whl":
            f = io.BytesIO(zipfile.ZipFile(f).read(p.member))
        if p.table:
            with zipfile.ZipFile(f) as z:
                checkpoint.save(out, z, checkpoint.tensors(z, p.table))
        else:
            out.write(f.read())


_WRONG = (ValueError, KeyError, StopIteration, EOFError, pickle.UnpicklingError, zipfile.BadZipFile)       # not the file it should be


def _make(p: Piece, source: Path) -> bool:
    """`source` becomes the file in its place. False if it is not what was expected."""
    target = _root() / p.file
    part = target.with_name(target.name + ".new")
    try:
        with open(part, "wb") as out:
            _write(p, source, out)
            out.flush()
            os.fsync(out.fileno())
        if weights.sha256(part) != p.sha:
            return False
        os.replace(part, target)
        return True
    except _WRONG:
        return False
    finally:
        part.unlink(missing_ok=True)


def content(file: str, path: str) -> io.BytesIO:
    """For the worker: `file` out of the one an earlier version left at `path`, without writing anything."""
    p, out = next(p for p in PIECES if p.file == file), io.BytesIO()
    try:
        _write(p, Path(path), out)
        right = hashlib.sha256(out.getbuffer()).hexdigest() == p.sha
    except _WRONG:
        right = False
    if not right:
        raise TranscriptionError(t("The downloaded model is corrupted: try again"))
    out.seek(0)
    return out


def _from_old() -> None:
    for p in _missing():
        if (_root() / p.old).is_file():
            _make(p, _root() / p.old)


def to_renew() -> bool:
    """There is still something of the earlier version: `renew` makes the new files from it, and frees about 1.7 GB."""
    return paths.ours(_root()) and any((_root() / name).is_dir() for name in _OLD)


def renew() -> None:
    """No network. If an old file is not what it should be the new one is downloaded when it is needed: nobody else reads the old one."""
    with _preparing:
        if not paths.ours(_root()):
            return
        _from_old()
        _tidy()
    if to_renew():
        raise OSError("the files of the earlier version could not be removed")


def _tidy() -> None:
    """The earlier version, now that nobody reads it."""
    for name in _OLD:
        if (_root() / name).is_dir():
            files.remove(_root() / name, _root())


def prepare(progress: Progress = None, cancelled: Callable[[], bool] | None = None) -> None:
    """Fetches what is missing or is not right, about 250 MB in all. It resumes where it stopped."""
    with _preparing:
        if not _missing():
            return
        if not paths.ours(_root()):
            if ready():
                return
            raise TranscriptionError(t("The models are in a folder outside Plak's own: {what} is not installed there", what=t("the transcription model")))
        say = progress or (lambda *_: None)
        try:
            _root().mkdir(parents=True, exist_ok=True)
            _from_old()
            if missing := _missing():
                with fetching("notes") as tell:
                    weights.scarica_tutti([p.weight for p in missing], mark("the transcription model"), lambda v, m=None: say(0.95 * v, m), cancelled, tell)
                    say(0.95, t("Preparing the model, first time only"))
                    for p in missing:
                        source = weights.posto(p.weight)
                        if not _make(p, source):
                            source.unlink(missing_ok=True)
                            raise TranscriptionError(t("The downloaded model is corrupted: try again"))
                        weights.butta((p.weight,))
            _tidy()
        except weights.Annullato:
            raise TranscriptionError(t("Canceled")) from None
        except OSError as exc:
            raise TranscriptionError(t("Model not downloaded: {error}", error=exc)) from exc


def run(audio: np.ndarray, engines: dict[str, dict[str, Any]], progress: Progress = None,
        cancelled: Callable[[], bool] | None = None, threads: int | None = None) -> dict[str, dict[str, np.ndarray]]:
    """Runs the engines on the audio (48 kHz) and gives back their raw outputs, engine by engine.
    `threads`: for a caller that is a worker process, which for itself has a single core."""
    if _missing():
        prepare(progress, cancelled)
    old = {p.file: str(_root() / p.old) for p in _missing()}
    places = {p.file: old.get(p.file, str(_root() / p.file)) for p in PIECES}
    order = list(engines)
    weight = {"piano": 5.0, "multi": 5.0, "poly": 0.4, "mono": 0.4, "drums": 1.0}
    total = sum(weight[n] for n in order)
    with tempfile.TemporaryDirectory(prefix="trascrivi-", dir=paths.cache_dir()) as folder, scambio(*np.shape(audio)) as (nome, dove):
        box = Path(folder)
        dove[:] = audio
        (box / "job.json").write_text(json.dumps({"audio": nome, "shape": np.shape(audio), "engines": engines, "files": places, "out": str(box / "out.npz")}))
        with open(box / "err.txt", "w+") as errors:
            # stdin stays open: if this process dies, the transcriber notices and leaves
            child = subprocess.Popen([sys.executable, "-m", "plak.music.transcribe_worker", str(box / "job.json")], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=errors, text=True, env={**os.environ, "PLAK_THREADS": str(threads or paths.threads())})
            finished, done = False, dict.fromkeys(order, 0.0)
            try:
                for line in child.stdout:
                    if cancelled and cancelled():
                        raise TranscriptionError(t("Canceled"))
                    try:
                        said = json.loads(line)
                    except ValueError:
                        continue
                    if said.get("engine") in done:
                        done[said["engine"]] = said["progress"]
                        if progress:
                            progress(sum(weight[n] * v for n, v in done.items()) / total)
                    finished |= bool(said.get("done"))
                child.wait()
            finally:
                if child.poll() is None:
                    child.kill()
                with suppress(BrokenPipeError):
                    child.stdin.close()
                child.wait()
            if child.returncode or not finished:
                errors.seek(0)
                tail = [r for r in errors.read().strip().splitlines() if r.strip()]
                raise TranscriptionError(t("Transcription failed: {detail}", detail=(tail or [t("process interrupted")])[-1][:300]))
        out: dict[str, dict[str, np.ndarray]] = {n: {} for n in order}
        with np.load(box / "out.npz") as data:
            for key in data.files:
                name, _, field = key.partition(".")
                out[name][field] = data[key]
    return out
