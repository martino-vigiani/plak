"""Installs the music model (ACE-Step 1.5 XL turbo) from “Disk space”: its environment, its code, its weights. Everything pinned, with a sha256.

It never starts by itself: only when a person asks for it. What stays in models/neural:
  venv/                               the worker's packages, kept compressed by macOS
  src/acestep/                        the official code, used as a library
  ace/xl-turbo/decoder-q8.safetensors the diffusion transformer in 8 bits, for MLX (4.5 GB)
  ace/xl-turbo/cond.safetensors       condition encoders and audio tokenizer, for PyTorch (1.6 GB)
  ace/vae, ace/Qwen3-Embedding-0.6B   audio decoder and text encoder (1.5 GB)

The two large files are put together here from what others published, only the stretches needed, straight in their final form: nothing is kept
twice, and the disk never holds more than what stays. The official checkpoint is in 32 bits (20 GB); Comfy-Org has the same rounded to 16.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

from plak.core import fetching, paths
from plak.core.errors import PlakError
from plak.core.lang import mark, t
from plak.media import weights
from plak.media.weights import Leggi, Peso, Pezzo, _hf

from . import client

LOCK = Path(__file__).with_name("requirements.lock")
WHAT = mark("the generated audio model")

# huggingface.co/ACE-Step now leads to ACE-Music. All of it MIT, the text encoder Apache 2.0.
_DIT = ("ACE-Music/acestep-v15-xl-turbo", "d4a0b288b83ebb7e25a8c0b32c573c22e134e8ee")
_SHARED = ("ACE-Music/Ace-Step1.5", "19671f406d603126926c1b7e2adc169acbcade22")
_BF16 = _hf("Comfy-Org/ACE-Step-1.5", "371bb1680f8c88d8c1083f6ffb6330d3d55bff76", "split_files/diffusion_models/acestep_v1.5_xl_turbo_bf16.safetensors")
_Q8 = [_hf("quantum-suite/ACE-Step-1.5-XL-Turbo-Quantum-MLX", "706b3f14cfb4cd9127d0c7f297cdba7701e22df0", f"q8/dit/model-0000{i}.safetensors") for i in range(1, 6)]
_CODE = "2e59c9d00d62c86ddb3d3b779203a20663f001f7"
CODE = f"https://codeload.github.com/ACE-Music/ACE-Step-1.5/tar.gz/{_CODE}"
CODE_SHA = "99f60fa82498d4ed83742232cf28925f08075fdb9dc897f5dfbfa293e9069874"

PACKAGES, UNPACKED = 295_000_000, 1_130_000_000        # what uv downloads, and how much it becomes
GROUP, BITS = 64, 8


# --- the two files put together here ---------------------------------------------------------

def _header(read: Leggi, url: str) -> list[tuple[str, dict, int, int]]:
    """The tensors of a remote safetensors file, in the order of their bytes."""
    n = struct.unpack("<Q", read(url, 0, 8))[0]
    table = json.loads(read(url, 8, 8 + n))
    table.pop("__metadata__", None)
    return sorted(((k, v, 8 + n + v["data_offsets"][0], 8 + n + v["data_offsets"][1]) for k, v in table.items()), key=lambda x: x[2])


def _assembled(groups: list[tuple[list[tuple[str, str, list[int], int]], object]], meta: dict | None = None) -> list[Pezzo]:
    """A safetensors file from groups of neighboring tensors (name, type, shape, length), each group with where its bytes come from."""
    table, at, pieces = {"__metadata__": meta} if meta else {}, 0, []
    for tensors, source in groups:
        start = at
        for name, kind, shape, size in tensors:
            table[name] = {"dtype": kind, "shape": shape, "data_offsets": [at, at + size]}
            at += size
        last = pieces[-1] if pieces else None
        if last and isinstance(source, tuple) and isinstance(last[1], tuple) and last[1][0] == source[0] and last[1][2] == source[1]:
            pieces[-1] = (last[0] + at - start, (source[0], last[1][1], source[2]))     # they touch in the source too: one request
        else:
            pieces.append((at - start, source))
    text = json.dumps(table, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 8)
    return [(8 + len(text), struct.pack("<Q", len(text)) + text), *pieces]


def _outside(read: Leggi) -> list:
    """The decoder's tensors outside its layers: they stay in 16 bits. The two convolutions have their axes in MLX's order."""
    out = []
    for name, v, a, b in _header(read, _BF16):
        if not name.startswith("decoder.") or name.startswith("decoder.layers."):
            continue
        name, shape, source = name.removeprefix("decoder."), v["shape"], (_BF16, a, b)
        if name.startswith(("proj_in.1.", "proj_out.1.")):
            axes = (0, 2, 1) if name.startswith("proj_in") else (1, 2, 0)
            name = name.replace(".1.", ".")
            if len(shape) == 3:
                source = lambda a=a, b=b, s=shape, axes=axes: np.frombuffer(read(_BF16, a, b), np.uint16).reshape(s).transpose(axes).tobytes()  # noqa: E731
                shape = [shape[i] for i in axes]
        out.append(([(name, v["dtype"], shape, b - a)], source))
    return out


def _decoder(read: Leggi) -> list[Pezzo]:
    """The layers already in 8 bits: the same bytes `_decoder_made_here` gives, checked against it, in half the download."""
    layers = [([(name.removeprefix("decoder."), v["dtype"], v["shape"], b - a)], (url, a, b))
              for url in _Q8 for name, v, a, b in _header(read, url) if name.startswith("decoder.layers.")]
    return _assembled(layers + _outside(read))


def _quantized(raw: bytes, shape: list[int]) -> bytes:
    import mlx.core as mx

    whole = mx.array(np.frombuffer(raw, np.uint16)).view(mx.bfloat16).reshape(shape)
    weight, scales, biases = mx.quantize(whole, GROUP, BITS)
    parts = np.array(biases.view(mx.uint16)), np.array(scales.view(mx.uint16)), np.array(weight)
    del whole, weight, scales, biases
    mx.clear_cache()
    return b"".join(p.tobytes() for p in parts)


def _decoder_made_here(read: Leggi) -> list[Pezzo]:
    """If those are gone: the 16-bit layers (8.3 GB), brought to 8 bits one matrix at a time as they arrive."""
    layers = []
    for name, v, a, b in _header(read, _BF16):
        if not name.startswith("decoder.layers."):
            continue
        name, shape = name.removeprefix("decoder."), v["shape"]
        if name.endswith("_proj.weight"):
            stem, (rows, columns) = name.removesuffix("weight"), shape
            side = [rows, columns // GROUP]
            layers.append(([(stem + "biases", "BF16", side, 2 * side[0] * side[1]), (stem + "scales", "BF16", side, 2 * side[0] * side[1]),
                            (name, "U32", [rows, columns // 4], rows * columns)], lambda a=a, b=b, s=shape: _quantized(read(_BF16, a, b), s)))
        else:
            layers.append(([(name, v["dtype"], shape, b - a)], (_BF16, a, b)))
    return _assembled(layers + _outside(read))


def _cond(read: Leggi) -> list[Pezzo]:
    return _assembled([([(name, v["dtype"], v["shape"], b - a)], (_BF16, a, b)) for name, v, a, b in _header(read, _BF16) if not name.startswith("decoder.")],
                      {"format": "pt"})


# --- the weights -----------------------------------------------------------------------------

def _file(source: tuple[str, str], name: str, sha: str, size: int, folder: str = "") -> Peso:
    return Peso(folder + name, _hf(*source, name), sha, size, "MIT", base="neural/ace")


DECODER = "xl-turbo/decoder-q8.safetensors"
_READY = Peso("xl-turbo/decoder-q8.ready", _Q8[0], "1c4c22923464144051330d86d46a064411d038c2a309b038cb584ee1ff1c1dc6", 4_523_742_424, "MIT", base="neural/ace", pezzi=_decoder)
_MADE = Peso("xl-turbo/decoder-q8.made", _BF16, "b3072fc49b8805ce5527dade9619a8158a1a652a4660f99db6e58c3e184326a5", 4_523_742_432, "MIT", base="neural/ace", pezzi=_decoder_made_here)
OTHERS = (
    _file(_DIT, "config.json", "e3665376d46477cbd3e76203cd4e241f11a6a6bb5f88464c49f3c6aae51a918b", 2_407, "xl-turbo/"),
    _file(_DIT, "silence_latent.pt", "a778e9dd942f5e8b2c09c55370782d318834432b03dabbcdf70e6ed49ad6358b", 3_841_215, "xl-turbo/"),
    _file(_SHARED, "vae/config.json", "14e019904df567f26df750317a70e2bd08f9f8f3c40ff4a24c97d1cd3f20ccd2", 425),
    _file(_SHARED, "vae/diffusion_pytorch_model.safetensors", "da17edb604c40deaf09e9b24974e590d1ca83a374070e5d0884cfa4bed9a99b0", 337_431_388),
    _file(_SHARED, "Qwen3-Embedding-0.6B/config.json", "bb23c1607cfe059a58d8f0196cf1cebb52082b1056b8e358a579da80a5759420", 1_359),
    _file(_SHARED, "Qwen3-Embedding-0.6B/model.safetensors", "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd", 1_191_586_416),
    _file(_SHARED, "Qwen3-Embedding-0.6B/tokenizer.json", "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a", 11_423_705),
    _file(_SHARED, "Qwen3-Embedding-0.6B/tokenizer_config.json", "443bfa629eb16387a12edbf92a76f6a6f10b2af3b53d87ba1550adfcf45f7fa0", 5_404),
    _file(_SHARED, "Qwen3-Embedding-0.6B/special_tokens_map.json", "76862e765266b85aa9459767e33cbaf13970f327a0e88d1c65846c2ddd3a1ecd", 613),
    _file(_SHARED, "Qwen3-Embedding-0.6B/added_tokens.json", "c0284b582e14987fbd3d5a2cb2bd139084371ed9acbae488829a1c900833c680", 707),
    _file(_SHARED, "Qwen3-Embedding-0.6B/vocab.json", "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910", 2_776_833),
    _file(_SHARED, "Qwen3-Embedding-0.6B/merges.txt", "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5", 1_671_853),
    Peso("xl-turbo/cond.safetensors", _BF16, "f6761fa42ab673a29216c4b64a8d48b42d540208567955b0e451faeb2443321d", 1_636_852_724, "MIT", base="neural/ace", pezzi=_cond),
)
WEIGHTS = (*OTHERS, _READY)
DOWNLOAD = PACKAGES + sum(p.size for p in WEIGHTS)


# --- the installation ------------------------------------------------------------------------

Tell = Callable[[int, int], None]
_one = threading.Lock()


def _signature() -> str:
    return hashlib.sha256(LOCK.read_bytes()).hexdigest()


def _packages_there() -> bool:
    done = client.root() / "venv/plak-ok"
    return done.is_file() and done.read_text() == _signature()


def _missing_weights() -> list[Peso]:
    return [p for p in WEIGHTS if not (weights.presente(p) or p is _READY and (weights.posto(p).with_name(Path(DECODER).name)).is_file())]


def _halfway(p: Peso) -> int:
    part = weights.posto(p)
    part = part.with_name(part.name + ".part")
    return part.stat().st_size if part.exists() else 0


def arrived() -> int:
    """Bytes already here from a download that was stopped."""
    return DOWNLOAD - (0 if _packages_there() else PACKAGES) - sum(p.size - min(p.size, _halfway(p)) for p in _missing_weights())


def prepare(progress: Callable[..., None] | None = None, cancelled: Callable[[], bool] | None = None) -> None:
    """Fetches what is missing. Stopped at any point, it resumes from there; `ok` is written last, and only then the model counts as installed."""
    with _one, fetching.fetching("neural") as tell:
        if client.available():
            return
        root = client.root()
        if not paths.ours(root):
            raise PlakError(t("The models are in a folder outside Plak's own: generated audio is not installed there"))
        say = progress or (lambda *_: None)
        root.mkdir(parents=True, exist_ok=True)
        _room()

        def arriving(got: int, _total: int = 0) -> None:
            tell(min(got, DOWNLOAD), DOWNLOAD)

        arriving(arrived())
        if not _packages_there():
            _packages(root, say, arriving, cancelled)
        _code(root)
        missing = _missing_weights()
        base = DOWNLOAD - sum(p.size for p in missing)
        rest = tuple(p for p in missing if p is not _READY)
        for sources in ([(rest,)] if rest else []) + ([((_READY,), (_MADE,))] if _READY in missing else []):
            size = sum(p.size for p in sources[0])
            weights.scarica_una(sources, WHAT, lambda v, _, base=base, size=size: say((base + v * size) / DOWNLOAD, _words(base + v * size)), cancelled,
                                lambda got, _, base=base: arriving(base + got))
            base += size
        for p in (_READY, _MADE):
            if weights.presente(p):
                os.replace(weights.posto(p), root / "ace" / DECODER)
        weights.butta((_READY, _MADE))
        say(1.0, t("Getting it ready"))
        (root / "ace/xl-turbo/ok").write_text(f"{_READY.sha256}\n")


def _words(got: float) -> str:
    return t("Download: {what}, first time only: {done} of {total} MB", what=t(WHAT), done=round(got / 1e6), total=round(DOWNLOAD / 1e6))


def _room() -> None:
    """Said before starting, not after an hour of download."""
    need = DOWNLOAD - arrived() + (0 if _packages_there() else int(1.5 * UNPACKED)) + 2_000_000_000
    free = shutil.disk_usage(client.root()).free
    if free < need:
        raise PlakError(t("Generated audio needs {need} GB free to install, and this Mac has {free}. Free up space and try again.", need=round(need / 1e9), free=round(free / 1e9)))


def _packages(root: Path, say: Callable[..., None], arriving: Callable[[int], None], cancelled: Callable[[], bool] | None) -> None:
    """The worker's environment. uv's cache stays in here until it is done: a stopped download resumes, and nothing is left elsewhere on the Mac."""
    uv = shutil.which("uv") or next((str(p) for p in (Path.home() / ".local/bin/uv", Path("/opt/homebrew/bin/uv")) if p.exists()), None)
    if uv is None:
        raise PlakError(t("Generated audio needs “uv” (https://docs.astral.sh/uv)"))
    venv, cache, before = root / "venv", root / ".uv", arrived()

    def moving() -> None:
        got = PACKAGES * min(1.0, sum(f.stat().st_size for f in _still(cache)) / UNPACKED)
        arriving(before + int(got))
        say((before + got) / DOWNLOAD, _words(before + got))

    for command in ([uv, "venv", "-q", "--clear", "--python", "3.12", str(venv)],
                    [uv, "pip", "sync", "-q", "--require-hashes", "--python", str(venv / "bin/python"), str(LOCK)]):
        _run(command, {**os.environ, "UV_CACHE_DIR": str(cache)}, moving, cancelled)
    shutil.rmtree(cache, ignore_errors=True)
    fetching.compact(venv)
    (venv / "plak-ok").write_text(_signature())


def _still(folder: Path) -> list[Path]:
    """The files of a folder someone else is writing in."""
    return [Path(at, n) for at, _, names in os.walk(folder) for n in names if os.path.isfile(os.path.join(at, n))]


def _run(command: list[str], env: dict[str, str], moving: Callable[[], None], cancelled: Callable[[], bool] | None) -> None:
    with tempfile.TemporaryFile("w+") as errors:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors, env=env)
        try:
            while child.poll() is None:
                if cancelled and cancelled():
                    raise weights.Annullato
                try:
                    moving()
                except OSError:
                    pass        # a file went away while it was being counted
                time.sleep(0.5)
        finally:
            if child.poll() is None:
                child.kill()
            child.wait()
        if child.returncode:
            errors.seek(0)
            raise PlakError(t("Could not set up generated audio: {detail}", detail=(errors.read().strip().splitlines() or [t("uv error")])[-1][:200]))


def _code(root: Path) -> None:
    """The official code, only the Python files. GitHub does not promise the same archive forever: what is checked is what is inside."""
    if (root / "src/acestep").exists():
        return
    import httpx

    try:
        reply = httpx.get(CODE, follow_redirects=True, timeout=30).raise_for_status()
    except httpx.HTTPError as e:
        raise PlakError(t("The model cannot be downloaded: check the connection and try again. It resumes where it stopped.")) from e
    fresh = root / "src.new"
    shutil.rmtree(fresh, ignore_errors=True)
    seen = hashlib.sha256()
    with tempfile.TemporaryFile() as f:
        f.write(reply.content)
        f.seek(0)
        with tarfile.open(fileobj=f) as archive:
            files = {m.name.split("/", 1)[-1]: m for m in archive.getmembers() if m.isfile()}
            for name in sorted(n for n in files if re.fullmatch(r"LICENSE|acestep/([\w-]+/)*\w+\.py", n)):
                data = archive.extractfile(files[name]).read()
                seen.update(f"{name} {len(data)}\n".encode() + data)
                (fresh / name).parent.mkdir(parents=True, exist_ok=True)
                (fresh / name).write_bytes(data)
    if seen.hexdigest() != CODE_SHA:
        shutil.rmtree(fresh)
        raise PlakError(t("The downloaded file {name} does not match the expected one. Try again.", name="ACE-Step-1.5"))
    shutil.rmtree(root / "src", ignore_errors=True)
    fresh.rename(root / "src")
