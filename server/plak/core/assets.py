"""Asset audio su disco: `<id>.flac` (FLAC 24 bit), `<id>.json` (Asset), `<id>.peaks`.

Il `.json` si scrive per ultimo: se c'è, l'asset è completo.

The FLAC holds the float audio divided by 2^e, with e in its comment (`plak:e=1`), so that its peak takes all of the 24 bits: nothing
over full scale is clipped, and a quiet track that will be turned up is as precise as a loud one (error 138 dB under its own peak). A
power of two costs no rounding. Assets written before this format are `<id>.f32` (bare interleaved
float32): they read the same, and `compact.py` turns them into FLAC in quiet moments. While it does, both files can be there.
"""
from __future__ import annotations

import math
import os
import re
import struct
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import paths
from . import files
from .files import temp_name, write_atomic
from .lang import t
from .models import SAMPLE_RATE, Asset

AUDIO = (".flac", ".f32")        # the first that is there is read
SUFFIXES = (*AUDIO, ".json", ".peaks")
FULL = 1 << 23                   # full scale at 24 bits
QUIET = 12                       # below this (-72 dB) what is left is noise: no more bits for it
BLOCK = 1 << 16                  # frames encoded, or checked, at a time
LINKS = threading.RLock()        # an asset gains or changes files: nobody links it to another folder meanwhile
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
    # Loaded before splitting the work: its first import from several threads at once can fail, and then scipy stays broken until restart.
    import scipy.fft  # noqa: F401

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
    import scipy.signal  # noqa: F401  # before the threads, as above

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
    path = folder / f"{asset_id}.flac"
    tmp = temp_name(path)
    try:
        with ThreadPoolExecutor(paths.threads(), thread_name_prefix="asset") as pool:
            writing = pool.submit(encode, tmp, a)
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


class _Sink:
    """The file libsndfile writes to. A disk error inside its callbacks would be lost: it is kept, and raised by `encode`."""

    def __init__(self, file) -> None:
        self.file, self.error = file, None
        self.seek, self.tell, self.read, self.readinto = file.seek, file.tell, file.read, file.readinto

    def write(self, data) -> int:
        try:
            return self.file.write(data)
        except OSError as exc:
            self.error = self.error or exc
            return 0


def exponent(peak: float) -> int:
    """The power of two that brings the peak just under full scale. A peak of exactly 1, which is common, is one step above the top: it
    stays there, as in any 24 bit file, rather than costing everything else a bit."""
    if not peak:
        return 0
    e = max(-QUIET, math.frexp(peak)[1])          # peak < 2^e, but it could round up to it
    return 0 if peak == 1 else e + (round(peak * FULL / 2.0 ** e) >= FULL)


def encode(path: Path, a: np.ndarray, *, stop: Callable[[], bool] | None = None, sync: bool = False) -> int:
    """Writes `a` as FLAC, a block at a time. Returns the exponent. `stop`: asked at every block, raises InterruptedError."""
    import soundfile as sf

    peak = 0.0
    for at in range(0, len(a), BLOCK):
        part = a[at:at + BLOCK]
        peak = max(peak, float(part.max()), -float(part.min()))
        if stop and stop():
            raise InterruptedError
    e = exponent(peak)
    scale = np.float32(FULL / 2.0 ** e)
    with open(path, "wb+") as f:
        sink = _Sink(f)
        try:
            # level 5: level 8 saves 0.5 points and takes three times as long
            with sf.SoundFile(sink, "w", SAMPLE_RATE, 2, "PCM_24", format="FLAC", compression_level=0.625) as out:
                out.comment = f"plak:e={e}"
                for at in range(0, len(a), BLOCK):
                    out.write(np.clip(np.rint(a[at:at + BLOCK] * scale), -FULL, FULL - 1).astype(np.int32) << 8)
                    if sink.error or stop and stop():
                        raise sink.error or InterruptedError
        except (sf.SoundFileError, AssertionError):
            raise sink.error or OSError("FLAC encoding failed") from None
        if sink.error:
            raise sink.error
        f.flush()
        if sync:
            os.fsync(f.fileno())
    return e


class Sound:
    """The audio of an asset, open for reading: only the parts asked for are decoded, and nothing is written."""

    def __init__(self, folder: Path, asset_id: str):
        self.gain = np.float32(1)
        for suffix in (*AUDIO, AUDIO[0]):       # again: it may have become FLAC between one look and the next
            self.path = folder / (asset_id + suffix)
            try:
                self._open()
                return
            except FileNotFoundError as exc:
                missing = exc
        raise missing

    @classmethod
    def at(cls, path: Path) -> Sound:
        """A FLAC that does not have its name yet."""
        sound = cls.__new__(cls)
        sound.path = path
        sound._open()
        return sound

    def _open(self) -> None:
        self.flac = self._pcm = None
        size = self.path.stat().st_size
        if self.path.suffix != ".f32" and size:         # with no audio at all libsndfile writes nothing
            import soundfile as sf

            try:
                self.flac = sf.SoundFile(self.path)
            except sf.LibsndfileError:
                self.path.stat()        # gone in this very instant: FileNotFoundError
                raise
            self.frames, self._at = self.flac.frames, 0
            found = re.match(r"plak:e=(-?\d+)$", self.flac.comment)
            self.gain = np.float32(2.0 ** int(found[1]) if found else 1)
        else:
            self.frames = size // 8
            self._pcm = np.memmap(self.path, np.float32, "r", shape=(self.frames, 2)) if size >= 8 else np.zeros((0, 2), np.float32)

    def read(self, start: int = 0, frames: int | None = None) -> np.ndarray:
        """float32 of shape (frames, 2), less at the end of the asset."""
        start = min(max(0, int(start)), self.frames)
        count = self.frames - start if frames is None else min(max(0, int(frames)), self.frames - start)
        if self.flac is None:
            return np.asarray(self._pcm[start:start + count])
        if not count:
            return np.zeros((0, 2), np.float32)
        if start != self._at:
            self.flac.seek(start)
        out = self.flac.read(count, "float32", always_2d=True)
        self._at = start + count
        if len(out) != count:
            raise OSError(f"{self.path.name} is damaged")
        if self.gain != 1:
            out *= self.gain
        return out

    def close(self) -> None:
        if self.flac:
            self.flac.close()
        self._pcm = None

    def __enter__(self) -> Sound:
        return self

    def __exit__(self, *_) -> None:
        self.close()


class Shelf:
    """Many assets read in small steps, as the engine does: a few open files and the blocks just decoded, not whole songs in memory."""

    SIZE, BLOCKS, OPEN = 1 << 15, 128, 24       # frames per block; 32 MB of blocks; files (a process may open 256)

    def __init__(self, find: Callable[[str], Path]):
        self._find = find
        self._where: dict[str, Path] = {}
        self._open: OrderedDict[str, Sound] = OrderedDict()
        self._blocks: OrderedDict[tuple[str, int], np.ndarray] = OrderedDict()

    def _sound(self, asset_id: str) -> Sound:
        sound = self._open.get(asset_id)
        if sound is None:
            if asset_id not in self._where:
                self._where[asset_id] = self._find(asset_id)
            sound = self._open[asset_id] = Sound(self._where[asset_id], asset_id)
            if len(self._open) > self.OPEN:
                self._open.popitem(last=False)[1].close()
        self._open.move_to_end(asset_id)
        return sound

    def _block(self, asset_id: str, n: int) -> np.ndarray:
        key = asset_id, n
        block = self._blocks.get(key)
        if block is None:
            block = self._blocks[key] = self._sound(asset_id).read(n * self.SIZE, self.SIZE)
            if len(self._blocks) > self.BLOCKS:
                self._blocks.popitem(last=False)
        self._blocks.move_to_end(key)
        return block

    def read(self, asset_id: str, first: int, frames: int) -> np.ndarray:
        parts, at, end = [], max(0, first), max(0, first) + frames
        while at < end:
            block = self._block(asset_id, at // self.SIZE)
            part = block[at % self.SIZE:][:end - at]
            if not len(part):
                break
            parts.append(part)
            at += len(part)
        return parts[0] if len(parts) == 1 else np.concatenate(parts) if parts else np.zeros((0, 2), np.float32)

    def close(self) -> None:
        for sound in self._open.values():
            sound.close()
        self._open.clear()
        self._blocks.clear()

    def __enter__(self) -> Shelf:
        return self

    def __exit__(self, *_) -> None:
        self.close()


def audio_path(folder: Path, asset_id: str) -> Path | None:
    return next((p for s in AUDIO if (p := folder / (asset_id + s)).exists()), None)


def load_info(folder: Path, asset_id: str) -> Asset | None:
    try:
        return Asset.model_validate_json((folder / f"{asset_id}.json").read_bytes())
    except (OSError, ValueError):
        return None


def exists(folder: Path, asset_id: str) -> bool:
    # twice: it may have become FLAC between one look and the next
    return (folder / f"{asset_id}.json").exists() and bool(audio_path(folder, asset_id) or audio_path(folder, asset_id))


def read_pcm(folder: Path, asset_id: str, start: int = 0, frames: int | None = None) -> np.ndarray:
    """Un tratto, o tutto, in memoria. Per tanti tratti piccoli c'è `Shelf`."""
    with Sound(folder, asset_id) as sound:
        return sound.read(start, frames)


def raw(sound: Sound, first: int, last: int) -> Iterator[bytes]:
    """The bytes from `first` to `last` (excluded) of the bare float32, whatever is on disk. Closes `sound` at the end."""
    with sound:
        while first < last:
            at = first // 8
            count = min(BLOCK, (last + 7) // 8 - at)
            yield memoryview(np.ascontiguousarray(sound.read(at, count))).cast("B")[first - at * 8:last - at * 8]
            first = (at + count) * 8


def link(src: Path, dst: Path, asset_id: str) -> None:
    """Porta un asset da una cartella all'altra senza copiarlo (hard link; copia se il disco è diverso)."""
    dst.mkdir(parents=True, exist_ok=True)
    with LINKS:
        found = audio_path(src, asset_id)
        if found is None:
            raise FileNotFoundError(2, "asset audio is gone", str(src / asset_id))
        for path in (*([] if audio_path(dst, asset_id) else [found]), src / f"{asset_id}.peaks", src / f"{asset_id}.json"):
            _link(path, dst / path.name)


def _link(path: Path, target: Path) -> None:
    import shutil

    try:
        os.link(path, target)
    except FileExistsError:
        pass
    except FileNotFoundError:
        raise
    except OSError:
        tmp = temp_name(target)
        shutil.copyfile(path, tmp)
        os.replace(tmp, target)


def remove(folder: Path, asset_id: str) -> None:
    for suffix in (".json", ".peaks", *AUDIO):
        files.remove(folder / (asset_id + suffix), paths.home())
