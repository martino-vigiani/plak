"""L'ambiente dei trascrittori: un venv e i pesi in models/transcribe, preparati al primo uso.

I modelli girano solo lì, in un processo che nasce e muore con la richiesta.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from plak.core import paths
from plak.core.errors import PlakError
from plak.core.fetching import fetching
from plak.core.lang import mark, t
from plak.media.processo import scambio

HERE = Path(__file__).resolve().parent
LOCK, WORKER, FAST = HERE / "transcribe.lock", HERE / "transcribe_worker.py", HERE / "transcribe_fast.py"
# YourMT3+ (YPTF.MoE+Multi noPS), Apache 2.0. Un solo file, a revisione bloccata.
_NAME = "mc13_256_g4_all_v7_mt3f_sqr_rms_moe_wf4_n8k2_silu_rope_rp_b36_nops"
MT3_URL = ("https://huggingface.co/spaces/mimbres/YourMT3/resolve/5e66c1ea173a8186e0d20432b841d3180cc015b5/"
           f"amt/logs/2024/{_NAME}/checkpoints/last.ckpt")
MT3_SHA = "ae38e415c79efd5592dcb9b658cdb99ddb11d4c4e1eaa364cab04a052473fc25"

Progress = Callable[..., None] | None
_preparing = threading.Lock()


class TranscriptionError(PlakError):
    pass


def _root() -> Path:
    return paths.models_dir() / "transcribe"


def _python() -> Path:
    return _root() / "venv/bin/python"


def _checkpoint() -> Path:
    return _root() / "yourmt3" / _NAME / "last.ckpt"


def _signature() -> str:
    return hashlib.sha256(LOCK.read_bytes()).hexdigest()


def signature() -> str:
    """Cambia quando cambiano i modelli o il modo di usarli: chi ricorda gli ascolti lo usa come versione."""
    return hashlib.sha256(LOCK.read_bytes() + WORKER.read_bytes() + FAST.read_bytes()).hexdigest()[:16]


def ready() -> bool:
    mark = _root() / "venv/plak-ok"
    return mark.is_file() and mark.read_text() == _signature() and _checkpoint().is_file()


def prepare(progress: Progress = None, cancelled: Callable[[], bool] | None = None) -> None:
    """Crea il venv e scarica i pesi se mancano: circa 1,2 GB di librerie e 0,55 GB di modello."""
    with _preparing:
        if ready():
            return
        with fetching("notes") as tell:
            say = progress or (lambda *_: None)
            root = _root()
            root.mkdir(parents=True, exist_ok=True)
            mark = root / "venv/plak-ok"
            if not (mark.is_file() and mark.read_text() == _signature()):
                say(0.0, t("Setting up transcription, first time only (about 1.8 GB)"))
                uv = shutil.which("uv") or next((str(p) for p in (Path.home() / ".local/bin/uv", Path("/opt/homebrew/bin/uv")) if p.exists()), None)
                if uv is None:
                    raise TranscriptionError(t("Transcription needs “uv” (https://docs.astral.sh/uv)"))
                for command in ([uv, "venv", "-q", "--clear", "--python", "3.12", str(root / "venv")],
                                [uv, "pip", "install", "-q", "--no-deps", "--python", str(_python()), "-r", str(LOCK)]):
                    _install(command, cancelled)
                mark.write_text(_signature())
            if not _checkpoint().is_file():
                _download(MT3_URL, _checkpoint(), MT3_SHA, mark("the transcription model"), say, cancelled, tell)


def _install(command: list[str], cancelled: Callable[[], bool] | None) -> None:
    with tempfile.TemporaryFile("w+") as errors:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors)
        try:
            while child.poll() is None:
                if cancelled and cancelled():
                    raise TranscriptionError(t("Canceled"))
                time.sleep(0.1)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
        if child.returncode:
            errors.seek(0)
            raise TranscriptionError(t("Could not set up transcription: {detail}", detail=(errors.read().strip().splitlines() or [t("uv error")])[-1][:200]))


def _download(url: str, target: Path, sha: str, what: str, say: Callable[..., None], cancelled: Callable[[], bool] | None, tell: Callable[[int, int], None]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=20) as reply, open(part, "wb") as out:
            total, got, message = int(reply.headers.get("Content-Length") or 0), 0, None
            while block := reply.read(1 << 20):
                if cancelled and cancelled():
                    raise TranscriptionError(t("Canceled"))
                out.write(block)
                digest.update(block)
                got += len(block)
                tell(got, total)
                if total and (message is None or got == total or got // 10_000_000 != (got - len(block)) // 10_000_000):
                    message = t("Download: {what}, first time only: {done} of {total} MB", what=t(what), done=round(got / 1e6), total=round(total / 1e6))
                say(0.4 + 0.6 * (got / total if total else 0.5), message)
        if digest.hexdigest() != sha:
            raise TranscriptionError(t("The downloaded model is corrupted: try again"))
        os.replace(part, target)
    except OSError as exc:
        raise TranscriptionError(t("Model not downloaded: {error}", error=exc)) from exc
    finally:
        part.unlink(missing_ok=True)


def alone() -> str:
    """`-I`: conta solo il suo ambiente. Ignora anche PYTHONDONTWRITEBYTECODE, con cui le prove non scrivono nei modelli veri: si ripete qui."""
    return "-IB" if os.environ.get("PYTHONDONTWRITEBYTECODE") else "-I"


def run(audio: np.ndarray, engines: dict[str, dict[str, Any]], progress: Progress = None,
        cancelled: Callable[[], bool] | None = None, threads: int | None = None) -> dict[str, dict[str, np.ndarray]]:
    """Esegue i motori sull'audio (48 kHz). Restituisce le uscite grezze, motore per motore.
    `threads`: da dire quando chi chiama è un processo di lavoro, che per sé ha un core solo."""
    if not ready():
        prepare(progress, cancelled)
    engines = {name: dict(options) for name, options in engines.items()}
    if "multi" in engines:
        engines["multi"]["checkpoint"] = str(_checkpoint())
    order = list(engines)
    weight = {"piano": 5.0, "multi": 5.0, "poly": 0.4, "mono": 0.4, "drums": 1.0}
    total = sum(weight[n] for n in order)
    with tempfile.TemporaryDirectory(prefix="trascrivi-", dir=paths.cache_dir()) as folder, scambio(*np.shape(audio)) as (nome, dove):
        box = Path(folder)
        dove[:] = audio
        (box / "job.json").write_text(json.dumps({"audio": nome, "shape": np.shape(audio), "engines": engines, "out": str(box / "out.npz")}))
        with open(box / "err.txt", "w+") as errors:
            # stdin aperto: se questo processo muore, il trascrittore se ne accorge ed esce
            child = subprocess.Popen([str(_python()), alone(), str(WORKER), str(box / "job.json")], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=errors, text=True,
                                     env={**os.environ, "PLAK_THREADS": str(threads or paths.threads()), "HF_HUB_OFFLINE": "1"})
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
