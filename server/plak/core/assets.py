"""Asset audio su disco: `<id>.f32` (PCM interlacciato), `<id>.json` (Asset), `<id>.peaks`.

Il `.json` si scrive per ultimo: se c'è, l'asset è completo.
"""
from __future__ import annotations

import os
import struct
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import paths
from . import files
from .files import temp_name, write_atomic
from .lang import t
from .models import SAMPLE_RATE, Asset

SUFFIXES = (".f32", ".json", ".peaks")
LEVELS = (256, 1024, 4096, 16384)
LOW_HZ, HIGH_HZ = 200.0, 3000.0

_FFT = 1024                 # 47 Hz per banda: basta per separare i bassi sotto i 200 Hz
_BLOCK = 2048 * LEVELS[0]   # frame elaborati per volta da ogni thread
_BUCKET = np.dtype([("min", "i1"), ("max", "i1"), ("rms", "u1"), ("low", "u1"), ("mid", "u1"), ("high", "u1")])


def as_stereo(audio: np.ndarray) -> np.ndarray:
    """Porta l'audio alla forma del contratto: float32, (frames, 2), finito."""
    a = np.asarray(audio)
    if a.ndim == 1:
        a = np.repeat(a[:, None], 2, axis=1)
    if a.ndim != 2 or a.shape[1] not in (1, 2):
        raise ValueError(t("Audio must have shape (frames, 2), not {shape}", shape=a.shape))
    if a.shape[1] == 1:
        a = np.repeat(a, 2, axis=1)
    if a.dtype != np.float32:
        a = a.astype(np.float32)
    if not a.flags.c_contiguous:
        a = np.ascontiguousarray(a)
    # min/max propagano NaN e infiniti: basta un controllo senza copie
    if a.size and not (np.isfinite(a.min()) and np.isfinite(a.max())):
        a = np.nan_to_num(a, nan=0.0, posinf=0.0, neginf=0.0)
    return a


# --- picchi ---------------------------------------------------------------

def _base_level(a: np.ndarray, start: int, count: int) -> tuple[np.ndarray, ...]:
    """min, max, energia totale e per banda di `count` bucket da 256 frame a partire da `start`."""
    size = LEVELS[0]
    first = start * size
    part = a[first:first + count * size]
    if len(part) < count * size:
        part = np.concatenate([part, np.zeros((count * size - len(part), 2), np.float32)])
    flat = part.reshape(count, size * 2)
    lo, hi = flat.min(1), flat.max(1)
    energy = np.einsum("ij,ij->i", flat, flat) / (2 * size)

    # Finestre da 1024 centrate sul bucket, L e R in una sola FFT complessa:
    # |X(f)|² + |X(-f)|² = 2(|L|² + |R|²), senza che le parti in controfase si annullino.
    pad = (_FFT - size) // 2
    a0, a1 = first - pad, first + count * size + pad
    seg = a[max(0, a0):max(0, min(len(a), a1))]
    z = np.zeros(a1 - a0, np.complex64)
    at = max(0, -a0)
    z[at:at + len(seg)] = seg.view(np.complex64)[:, 0]
    frames = np.lib.stride_tricks.sliding_window_view(z, _FFT)[::size]
    from scipy import fft

    X = fft.fft(frames * _window(), axis=1, overwrite_x=True)
    power = X.real ** 2 + X.imag ** 2
    lo_bin = int(np.ceil(LOW_HZ * _FFT / SAMPLE_RATE))
    hi_bin = int(np.ceil(HIGH_HZ * _FFT / SAMPLE_RATE))
    total = power.sum(1)
    low = power[:, :lo_bin].sum(1) + power[:, _FFT - lo_bin + 1:].sum(1)
    upto = power[:, :hi_bin].sum(1) + power[:, _FFT - hi_bin + 1:].sum(1)
    # La finestra è più larga del bucket: le bande dividono l'energia vera del bucket.
    share = np.divide(energy, total, out=np.zeros_like(energy), where=total > 1e-20)
    return lo, hi, energy, low * share, (upto - low) * share, (total - upto) * share


@lru_cache(1)
def _window() -> np.ndarray:
    return np.hanning(_FFT).astype(np.float32)


def _u8(energy: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(np.sqrt(np.maximum(energy, 0)) * 255), 0, 255).astype(np.uint8)


def compute_peaks(a: np.ndarray, pool: ThreadPoolExecutor | None = None) -> bytes:
    size = LEVELS[0]
    n = max(1, -(-len(a) // size))
    step = _BLOCK // size
    ranges = [(s, min(step, n - s)) for s in range(0, n, step)]
    run = pool.map if pool else map
    parts = list(run(lambda r: _base_level(a, *r), ranges))
    lo, hi, energy, low, mid, high = (np.concatenate(c) for c in zip(*parts))
    # frame veri per bucket: l'ultimo può essere corto
    counts = np.full(n, size, np.float64)
    counts[-1] = max(1, len(a) - (n - 1) * size)
    sums = np.stack([energy, low, mid, high]).astype(np.float64) * size

    head = [b"OTPK", struct.pack("<II", 1, len(LEVELS))]
    body = []
    for level in LEVELS:
        idx = np.arange(0, n, level // size)
        out = np.empty(len(idx), _BUCKET)
        out["min"] = np.clip(np.rint(np.minimum.reduceat(lo, idx) * 127), -127, 127)
        out["max"] = np.clip(np.rint(np.maximum.reduceat(hi, idx) * 127), -127, 127)
        means = np.add.reduceat(sums, idx, axis=1) / np.add.reduceat(counts, idx)
        for name, row in zip(("rms", "low", "mid", "high"), means):
            out[name] = _u8(row)
        head.append(struct.pack("<II", level, len(idx)))
        body.append(out.tobytes())
    return b"".join(head + body)


def read_peaks(path: Path, level: int = LEVELS[-1]) -> np.ndarray:
    """Un livello del file `.peaks`, come array strutturato (min, max, rms, low, mid, high)."""
    data = path.read_bytes()
    if data[:4] != b"OTPK":
        raise ValueError(t("Invalid peaks file"))
    count = struct.unpack_from("<I", data, 8)[0]
    offset = 12 + 8 * count
    for i in range(count):
        frames, n = struct.unpack_from("<II", data, 12 + 8 * i)
        if frames == level:
            return np.frombuffer(data, _BUCKET, n, offset)
        offset += n * _BUCKET.itemsize
    raise ValueError(t("Level {level} is missing", level=level))


# --- volume percepito -----------------------------------------------------

@lru_cache(1)
def _k_weighting() -> np.ndarray:
    import pyloudnorm

    meter = pyloudnorm.Meter(SAMPLE_RATE)
    return np.array([np.concatenate([f.b, f.a]) for f in meter._filters.values()])


def _channel_power(channel: np.ndarray, hop: int) -> np.ndarray:
    """Energia per passi da 100 ms dopo il filtro K, a blocchi per non raddoppiare la memoria."""
    from scipy.signal import sosfilt

    sos = _k_weighting()
    zi = np.zeros((len(sos), 2))
    out = []
    for at in range(0, len(channel), hop * 100):
        y, zi = sosfilt(sos, channel[at:at + hop * 100].astype(np.float64), zi=zi)
        whole = len(y) // hop
        if whole:
            y = y[:whole * hop].reshape(whole, hop)
            out.append(np.einsum("ij,ij->i", y, y))
    return np.concatenate(out) if out else np.zeros(0)


def loudness(a: np.ndarray, pool: ThreadPoolExecutor | None = None) -> float | None:
    """LUFS integrati (BS.1770-4, filtri di pyloudnorm). None se troppo corto o silenzioso."""
    hop = SAMPLE_RATE // 10
    if len(a) < hop * 4:
        return None
    run = pool.map if pool else map
    steps = sum(run(lambda c: _channel_power(a[:, c], hop), (0, 1)))
    blocks = np.convolve(steps, np.ones(4), "valid") / (hop * 4)
    gated = blocks[blocks > 10 ** ((-70 + 0.691) / 10)]
    if not len(gated):
        return None
    gated = gated[gated > gated.mean() * 0.1]
    return round(float(-0.691 + 10 * np.log10(gated.mean())), 2)


# --- disco ----------------------------------------------------------------

def write_asset(folder: Path, asset_id: str, audio: np.ndarray) -> Asset:
    """Scrive l'asset completo in `folder`. Atomico: il `.json` compare alla fine."""
    a = as_stereo(audio)
    folder.mkdir(exist_ok=True)  # senza `parents`: un progetto eliminato non rinasce
    path = folder / f"{asset_id}.f32"
    tmp = temp_name(path)
    try:
        with ThreadPoolExecutor(paths.threads(), thread_name_prefix="asset") as pool:
            writing = pool.submit(_write_pcm, tmp, a)
            measuring = pool.submit(loudness, a)
            peaks = compute_peaks(a, pool)
            lufs = measuring.result()
            writing.result()
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    peak = float(max(a.max(), -a.min())) if len(a) else 0.0
    asset = Asset(
        id=asset_id, frames=len(a), duration=len(a) / SAMPLE_RATE, lufs=lufs,
        peak_db=round(20 * float(np.log10(peak)), 2) if peak > 1e-9 else None,
    )
    try:
        write_atomic(folder / f"{asset_id}.peaks", peaks)
        write_atomic(folder / f"{asset_id}.json", asset.model_dump_json(by_alias=True).encode())
    except BaseException:
        if not (folder / f"{asset_id}.json").exists():  # disco pieno: l'audio senza scheda si toglie subito
            path.unlink(missing_ok=True)
            (folder / f"{asset_id}.peaks").unlink(missing_ok=True)
        raise
    return asset


def _write_pcm(path: Path, a: np.ndarray) -> None:
    with open(path, "wb", buffering=0) as f:
        if not a.size:
            return
        view = memoryview(a).cast("B")
        while view:
            view = view[f.write(view[:1 << 24]):]


def load_info(folder: Path, asset_id: str) -> Asset | None:
    try:
        return Asset.model_validate_json((folder / f"{asset_id}.json").read_bytes())
    except (OSError, ValueError):
        return None


def exists(folder: Path, asset_id: str) -> bool:
    return (folder / f"{asset_id}.json").exists() and (folder / f"{asset_id}.f32").exists()


def read_pcm(folder: Path, asset_id: str, start: int = 0, frames: int | None = None) -> np.ndarray:
    """Vista in sola lettura sul file (memmap): si leggono solo le parti usate."""
    path = folder / f"{asset_id}.f32"
    total = path.stat().st_size // 8
    start = min(max(0, int(start)), total)
    count = total - start if frames is None else min(max(0, int(frames)), total - start)
    if count == 0:
        return np.zeros((0, 2), np.float32)
    return np.asarray(np.memmap(path, np.float32, "r", offset=start * 8, shape=(count, 2)))


def link(src: Path, dst: Path, asset_id: str) -> None:
    """Porta un asset da una cartella all'altra senza copiarlo (hard link; copia se il disco è diverso)."""
    import shutil

    dst.mkdir(parents=True, exist_ok=True)
    for suffix in (".f32", ".peaks", ".json"):
        target = dst / (asset_id + suffix)
        if target.exists():
            continue
        try:
            os.link(src / (asset_id + suffix), target)
        except FileExistsError:
            pass
        except OSError:
            tmp = temp_name(target)
            shutil.copyfile(src / (asset_id + suffix), tmp)
            os.replace(tmp, target)


def remove(folder: Path, asset_id: str) -> None:
    for suffix in (".json", ".peaks", ".f32"):
        files.remove(folder / (asset_id + suffix), paths.home())
