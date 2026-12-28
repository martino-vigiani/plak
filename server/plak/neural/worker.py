"""Processo del modello musicale. Gira nel venv neurale, parla JSON a righe su stdin/stdout.

  → {"id": "...", "op": "generate", "runs": [{...}, ...], "out": "/cartella"}
  ← {"id": "...", "event": "progress", "value": 0.42, "message": "Composizione"}
  ← {"id": "...", "event": "done", "files": ["/cartella/0.npy", ...], "seconds": 31.2, "peakGb": 11.4}
  ← {"id": "...", "event": "cancelled"}  oppure  {"id": "...", "event": "error", "error": "..."}
  → {"op": "cancel", "id": "..."}   → {"op": "quit"}

Ogni voce di "runs" sono gli argomenti di Engine.run; "source" e "reference" sono percorsi .npy.
Si chiude da solo dopo PLAK_NEURAL_IDLE secondi (60) o quando il demone chiude stdin.
"""
from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import traceback
from pathlib import Path

# Plak’s server, only for `plak.core.lang` (standard library). Ahead of site-packages: no other `plak` may answer.
sys.path.insert(1, os.environ.get("PLAK_SERVER") or str(Path(__file__).resolve().parents[2]))
from plak.core.lang import t  # noqa: E402

# Le librerie stampano su stdout: il canale vero si mette da parte e stdout diventa stderr.
channel = os.fdopen(os.dup(1), "w", buffering=1)
os.dup2(2, 1)
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("LOGURU_LEVEL", "WARNING")
# Metal dà blocchi da 1 GB anche a chi ne chiede 10 MB: oltre i 10 MB, blocchi su misura
os.environ.setdefault("PYTORCH_ALLOC_CONF", "mps_large_alloc_threshold_mb:10")

IDLE = float(os.environ.get("PLAK_NEURAL_IDLE", 60))
jobs: queue.Queue = queue.Queue()
cancelled: set[str] = set()


def send(**message) -> None:
    channel.write(json.dumps(message, ensure_ascii=False) + "\n")
    channel.flush()


def listen() -> None:
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if message.get("op") == "cancel":
            cancelled.add(message.get("id"))
        else:
            jobs.put(message)
    # Il demone non c'è più: inutile finire il lavoro.
    os._exit(0)


def generate(engine, job: dict, head: float) -> dict:
    import mlx.core as mx
    import numpy as np
    from engine import Cancelled

    ident, runs = job["id"], job["runs"]
    began = time.monotonic()

    def report(value: float, message: str) -> None:
        if ident in cancelled:
            raise Cancelled
        send(id=ident, event="progress", value=round(value, 4), message=message)

    mx.reset_peak_memory()
    files = []
    for k, run in enumerate(runs):
        run = dict(run)
        for name in ("source", "reference"):
            if run.get(name):
                run[name] = np.load(run[name])
        label = t("Composing") if len(runs) == 1 else t("Composing version {k} of {n}", k=k + 1, n=len(runs))

        def at(part: float) -> float:
            return head + (1 - head) * (k + part) / len(runs)

        blocks = {"done": 0}

        def on_step(i: int, n: int) -> None:
            report(at(0.05 + 0.75 * i / n), label)

        def on_decode() -> None:
            blocks["done"] += 1
            report(at(min(0.99, 0.80 + 0.03 * blocks["done"])), t("Preparing the audio"))

        report(at(0.0), label)
        audio = engine.run(**run, on_step=on_step, on_decode=on_decode)[0]
        path = Path(job["out"]) / f"{k}.npy"
        np.save(path, audio)
        files.append(str(path))
    return {"files": files, "seconds": round(time.monotonic() - began, 2),
            "peakGb": round(mx.get_peak_memory() / 1e9, 2)}


def main() -> None:
    threading.Thread(target=listen, daemon=True).start()
    engine = None
    while True:
        try:
            job = jobs.get(timeout=IDLE)
        except queue.Empty:
            break
        if job.get("op") == "quit":
            break
        ident = job.get("id")
        if ident in cancelled:
            send(id=ident, event="cancelled")
            continue
        try:
            head = 0.0
            if engine is None:
                send(id=ident, event="progress", value=0.0, message=t("Starting the model"))
                from engine import Engine
                engine = Engine(Path(os.environ["PLAK_NEURAL_MODELS"]))
                head = 0.2
            result = generate(engine, job, head)
            send(id=ident, event="done", **result)
        except Exception as error:
            traceback.print_exc()
            send(id=ident, event="error", error=str(error) or type(error).__name__)
        except BaseException as stop:
            if type(stop).__name__ != "Cancelled":
                raise
            send(id=ident, event="cancelled")
        if engine is not None:
            engine.free_cache()
    os._exit(0)


if __name__ == "__main__":
    main()
