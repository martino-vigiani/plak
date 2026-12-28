"""Gira nel venv dei trascrittori (mai importato dal demone): audio → attivazioni o note grezze.

uso: python -I transcribe_worker.py <richiesta.json>
Richiesta: {audio: nome della memoria comune (media/servizio.py), float32 a 48 kHz, shape: [frames, 2], engines: {"piano"|"multi"|"poly"|"mono"|"drums": {opzioni}}, out: file .npz}
Uscita: un .npz con chiavi «motore.nome».
La musica (decodifica, pulizia) sta fuori da qui: questo file fa solo inferenza.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

THREADS = max(1, int(os.environ.get("PLAK_THREADS") or 4))
for _name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_name, str(THREADS))

# Metal dà blocchi da 1 GB anche a chi ne chiede 10 MB: oltre i 10 MB, blocchi su misura
os.environ.setdefault("PYTORCH_ALLOC_CONF", "mps_large_alloc_threshold_mb:10")

import numpy as np  # noqa: E402
import soxr  # noqa: E402

_here = os.path.dirname(os.path.abspath(__file__))
sys.path[:] = [_here, *sys.path, os.path.join(_here, "../media")]  # con -I la cartella dello script non c'è
from servizio import condivisa  # noqa: E402

SR = 48_000


OUT = sys.stdout  # le librerie stampano: il canale verso Plak resta questo


def progress(engine: str, value: float) -> None:
    OUT.write(json.dumps({"engine": engine, "progress": round(min(1.0, value), 3)}) + "\n")  # una riga intera: scrivono in due
    OUT.flush()


def _gpu(wanted: str) -> str:
    """Metal per i modelli in torch: stesso risultato della CPU (scarto 3e-6 s), tempo e calore minori."""
    if wanted:
        return wanted
    import torch

    return "mps" if torch.backends.mps.is_available() else "cpu"


def tidy_gpu() -> None:
    """Metal si tiene la memoria già usata, che si somma a quella del modello dopo: fra i due torna al Mac."""
    import gc

    import torch

    gc.collect()
    if torch.backends.mps.is_available():
        torch.mps.empty_cache()


def session(path: str):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = THREADS
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(path, options, providers=["CPUExecutionProvider"])


def poly(audio: np.ndarray, **_) -> dict[str, np.ndarray]:
    """basic-pitch in ONNX: attivazioni di nota e di attacco, 88 tasti."""
    from importlib.util import find_spec
    from pathlib import Path

    root = Path(find_spec("basic_pitch").submodule_search_locations[0])
    net = session(str(root / "saved_models/icassp_2022/nmp.onnx"))
    sr, hop, frames, side = 22_050, 256, 172, 15
    size = sr * 2 - hop
    step = size - 2 * side * hop
    x = soxr.resample(audio.mean(1), SR, sr, "HQ").astype(np.float32)
    x = np.concatenate([np.zeros(side * hop, np.float32), x])
    names = [o.name for o in net.get_outputs()]
    parts: dict[str, list[np.ndarray]] = {n: [] for n in names}
    times = []
    starts = range(0, len(x), step)
    for i, at in enumerate(starts):
        window = x[at:at + size]
        window = np.pad(window, (0, size - len(window)))[None, :, None]
        for name, value in zip(names, net.run(names, {net.get_inputs()[0].name: window})):
            parts[name].append(value[0, side:frames - side])
        times.append((at + np.arange(frames - 2 * side) * hop) / sr)
        if i % 8 == 0:
            progress("poly", i / len(starts))
    t = np.concatenate(times)
    keep = t < len(audio) / SR
    # l'ultima uscita di ogni finestra e la prima della seguente si toccano: ordine di tempo garantito
    order = np.argsort(t[keep], kind="stable")
    joined = {n: np.concatenate(v)[keep][order] for n, v in parts.items()}
    contour = next(n for n, v in joined.items() if v.shape[1] == 264)
    eighty = [n for n in names if n != contour]
    # StatefulPartitionedCall:1 = note, :2 = attacchi (vedi basic_pitch.inference)
    note = next(n for n in eighty if n.endswith(":1"))
    onset = next(n for n in eighty if n.endswith(":2"))
    return {"times": t[keep][order], "note": joined[note], "onset": joined[onset]}


def piano(audio: np.ndarray, device: str = "", **_) -> dict[str, np.ndarray]:
    """Transkun V2: note con attacco, fine e forza."""
    import math
    from importlib import import_module
    from importlib.util import find_spec
    from pathlib import Path

    import torch

    torch.set_num_threads(THREADS)
    torch.set_grad_enabled(False)
    if not hasattr(torch.jit, "script"):  # tolto da torch 2.16; a transkun serviva solo per andare più svelto
        torch.jit.script = lambda fn: fn
    import transcribe_fast
    root = Path(find_spec("transkun").submodule_search_locations[0])
    conf = json.loads((root / "pretrained/2.0.conf").read_text())["Model"]["config"]
    from transkun.ModelTransformer import TransKun

    # nel pacchetto lo stesso nome è anche una classe: serve il modulo
    import_module("transkun.CRF.NeuralSemiCRFInterval").viterbiBackward = transcribe_fast.best_path
    spectrum = import_module("transkun.Util").MelSpectrum
    spectrum.forward = transcribe_fast.in_pieces(spectrum.forward)
    config = TransKun.Config()
    for key, value in conf.items():
        setattr(config, key, value)
    model = TransKun(conf=config)
    state = torch.load(root / "pretrained/2.0.pt", map_location="cpu", weights_only=False)
    model.load_state_dict(state.get("best_state_dict") or state["state_dict"], strict=False)
    device = _gpu(device)
    model.to(device).eval()
    x = soxr.resample(audio, SR, model.fs, "HQ").astype(np.float32)
    steps = math.ceil((len(x) / model.fs + 16) / model.segmentHopSizeInSecond)
    done, original = [0], model.transcribeFrames

    def counted(*args, **kwargs):
        done[0] += 1
        progress("piano", done[0] / steps)
        return original(*args, **kwargs)

    model.transcribeFrames = counted
    events = model.transcribe(torch.from_numpy(x).to(device))
    rows = [(e.start, e.end, e.pitch, e.velocity / 127) for e in events if e.pitch > 0]
    return {"notes": np.array(rows, float).reshape(-1, 4)}


def _load_multi(checkpoint: str):
    from mt3_infer import load_model
    from torch.utils.serialization import config

    config.load.mmap = True  # i pesi si leggono dal file, senza una seconda copia in RAM
    with contextlib.redirect_stdout(sys.stderr):
        return load_model("yourmt3", checkpoint_path=checkpoint, device="cpu", auto_download=False)


def multi(audio: np.ndarray, device: str = "", checkpoint: str = "", batch: int = 32, loaded=None, **_) -> dict[str, np.ndarray]:
    """YourMT3+ (YPTF.MoE): regge archi, ottoni e più strumenti insieme. Non dà la forza."""
    import torch
    import transcribe_fast

    torch.set_num_threads(THREADS)
    model = loaded.result() if loaded else _load_multi(checkpoint)
    model.device_str = _gpu(device)
    model.model.to(model.device_str)
    x = soxr.resample(audio.mean(1), SR, 16_000, "HQ").astype(np.float32)
    with contextlib.redirect_stdout(sys.stderr):
        midi = transcribe_fast.transcribe(model, x, batch, lambda v: progress("multi", v))
    rows = [(s, e, p, 0.7) for s, e, p in _midi_rows(midi)]
    return {"notes": np.array(sorted(rows), float).reshape(-1, 4)}


def _midi_rows(midi) -> list[tuple[float, float, int]]:
    """Note di un MidiFile, senza batteria."""
    now, held, rows = 0.0, {}, []
    for message in midi:
        now += message.time
        if message.type not in ("note_on", "note_off") or message.channel == 9:
            continue
        key = (message.channel, message.note)
        if key in held:
            rows.append((held.pop(key), now, message.note))
        if message.type == "note_on" and message.velocity:
            held[key] = now
    return [r for r in rows if r[1] > r[0]]


def mono(audio: np.ndarray, octave_up: bool = False, **_) -> dict[str, np.ndarray]:
    """SwiftF0: altezza, sicurezza e livello ogni 16 ms. `octave_up` legge l'audio a velocità doppia:
    il modello non scende sotto i 47 Hz e il basso sì (mi grave = 41 Hz)."""
    from swift_f0 import SwiftF0

    x = audio.mean(1).astype(np.float32)
    k = 2 if octave_up else 1
    out = SwiftF0(threads=THREADS, spin=False).detect(x, SR * k)
    return {"times": out.timestamps * k, "hz": out.pitch_hz / k, "confidence": out.confidence, "db": out.loudness_db}


def drums(audio: np.ndarray, **_) -> dict[str, np.ndarray]:
    """ADTOF: attivazioni a 100 Hz per cassa, rullante, tom, hi-hat, piatti."""
    import adtof_pytorch as ad
    import torch
    from adtof_pytorch.audio import create_adtof_processor

    torch.set_num_threads(THREADS)
    model = ad.create_frame_rnn_model(ad.calculate_n_bins())
    model = ad.load_pytorch_weights(model, ad.get_default_weights_path(), strict=False).eval()
    processor = create_adtof_processor()
    x = soxr.resample(audio.mean(1), SR, 44_100, "HQ").astype(np.float32)
    features = processor.apply_filterbank(processor.compute_stft(x)).T.astype(np.float32)
    progress("drums", 0.4)
    with torch.no_grad():
        out = model(torch.from_numpy(features)[None, :, :, None]).numpy()[0]
    return {"activation": out, "times": np.arange(len(out)) * processor.hop_length / 44_100}


ENGINES = {"piano": piano, "multi": multi, "poly": poly, "mono": mono, "drums": drums}


def _watch_parent() -> None:
    """Il chiamante tiene aperto stdin: se muore o annulla, si esce subito."""
    while os.read(0, 1024):
        pass
    os._exit(3)


def main() -> None:
    request = json.loads(open(sys.argv[1]).read())
    threading.Thread(target=_watch_parent, daemon=True).start()
    frames, channels = request["shape"]
    audio = np.frombuffer(condivisa(request["audio"], 4 * frames * channels), np.float32).reshape(frames, channels)
    out: dict[str, np.ndarray] = {}

    def work(name: str) -> None:
        progress(name, 0.0)
        for key, value in ENGINES[name](audio, **request["engines"][name]).items():
            out[f"{name}.{key}"] = value
        progress(name, 1.0)

    # basic-pitch usa la CPU e gli altri due la GPU: va accanto a loro, non in fila
    aside = [n for n in request["engines"] if n == "poly" and len(request["engines"]) > 1]
    with ThreadPoolExecutor(2) as pool:
        if "multi" in request["engines"] and "piano" in request["engines"]:
            import torch  # noqa: F401  (prima di dividersi: due importazioni insieme si pestano i piedi)

            options = request["engines"]["multi"]  # si carica dal disco mentre l'altro lavora
            options["loaded"] = pool.submit(_load_multi, options["checkpoint"])
        waiting = [pool.submit(work, n) for n in aside]
        for name in request["engines"]:
            if name not in aside:
                work(name)
                if name in ("piano", "multi"):
                    tidy_gpu()
        for job in waiting:
            job.result()
    np.savez(request["out"], **out)
    print(json.dumps({"done": True}), file=OUT, flush=True)
    os._exit(0)  # smontare torch e Metal costa più del lavoro utile


if __name__ == "__main__":
    main()
