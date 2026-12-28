"""Sample packs on disk: `packs/<name>.flacs` holds every sample as its own lossless FLAC stream, next to the `<name>.json` index.

Layout: one record per sample, in index order (u32 length, u32 CRC-32, FLAC bytes), then the table of lengths and CRCs, then a 16-byte
tail (magic, number of samples, CRC-32 of the table, CRC-32 of the index file). Packs made before December 2026 are `<name>.i16`, bare
PCM: they still play, and `convert` rewrites them when Plak is idle.
"""
from __future__ import annotations

import errno
import fcntl
import io
import json
import os
import shutil
import struct
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from plak.core.lang import t
from plak.core.paths import home, instruments_dir

MAGIC = b"PLK1"
HEAD, TAIL = struct.Struct("<II"), struct.Struct("<4sIII")
SPARE = 1 << 30         # free space that a conversion leaves alone


class Damaged(RuntimeError):
    pass


def folder() -> Path:
    return instruments_dir() / "packs"


def encode(x: np.ndarray) -> bytes:
    """`(frames, channels)` int16 -> FLAC, read back and compared before anyone relies on it."""
    import soundfile as sf
    b = io.BytesIO()
    sf.write(b, x, 48_000, format="FLAC", subtype="PCM_16", compression_level=1.0)     # the rate is only a label: the real one is in the index
    out = b.getvalue()
    if not np.array_equal(decode(out, np.empty(x.shape, np.int16), len(x)), x):
        raise Damaged("FLAC round trip failed")
    return out


def decode(data: bytes, into: np.ndarray, frames: int) -> np.ndarray:
    """Fills the first `frames` of `into`; the rest stays as it was, so an untouched tail takes no memory."""
    import soundfile as sf
    with sf.SoundFile(io.BytesIO(data)) as f:
        if f.frames != len(into) or f.channels != into.shape[1] or len(f.read(frames, dtype="int16", always_2d=True, out=into[:frames])) != frames:
            raise Damaged("unexpected FLAC length")
    return into


class Writer:
    """Writes beside the final name and takes its place only in `close`. `resume` keeps the whole records an interrupted run left."""

    def __init__(self, path: Path, tmp: Path, resume: bool = False):
        self.path, self.tmp = path, tmp
        self.table: list[tuple[int, int]] = []
        self.f = tmp.open("r+b" if resume and tmp.exists() else "w+b")
        end = 0
        if resume:
            while len(h := self.f.read(HEAD.size)) == HEAD.size:
                length, crc = HEAD.unpack(h)
                data = self.f.read(length)
                if len(data) != length or not length or zlib.crc32(data) != crc:
                    break
                self.table.append((length, crc))
                end += HEAD.size + length
            self.f.seek(end)
            self.f.truncate()

    def add(self, x: np.ndarray) -> None:
        data = encode(x)
        head = len(data), zlib.crc32(data)
        self.f.write(HEAD.pack(*head) + data)
        self.table.append(head)

    def close(self, index: bytes) -> int:
        """`index`: the bytes of the JSON file this pack goes with. What reached the disk is checked before it gets its name."""
        table = np.array(self.table, "<u4").tobytes()
        self.f.write(table + TAIL.pack(MAGIC, len(self.table), zlib.crc32(table), zlib.crc32(index)))
        self.f.flush()
        fcntl.fcntl(self.f, fcntl.F_FULLFSYNC)
        size = self.f.tell()
        self.f.close()
        with Reader(self.tmp, index) as r:
            for i in range(len(r.table)):
                r.data(i)
        os.replace(self.tmp, self.path)
        sync_folder(self.path.parent)
        return size

    def discard(self) -> None:
        self.f.close()
        self.tmp.unlink(missing_ok=True)


def sync_folder(d: Path) -> None:
    fd = os.open(d, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Reader:
    """Safe from any thread: positioned reads, no shared cursor."""

    def __init__(self, path: Path, index: bytes):
        self.path, self.f = path, path.open("rb")
        try:
            size = os.fstat(self.f.fileno()).st_size
            tail = os.pread(self.f.fileno(), TAIL.size, max(0, size - TAIL.size))
            magic, n, crc, of_index = TAIL.unpack(tail) if len(tail) == TAIL.size else (b"", 0, 0, 0)
            start = size - TAIL.size - n * HEAD.size
            raw = os.pread(self.f.fileno(), n * HEAD.size, start) if magic == MAGIC and start >= 0 else b""
            self.table = np.frombuffer(raw, "<u4").reshape(-1, 2).astype(np.int64)
            self.at = np.cumsum(self.table[:, 0] + HEAD.size) - self.table[:, 0]
            if magic != MAGIC or zlib.crc32(raw) != crc or of_index != zlib.crc32(index) or int((self.table[:, 0] + HEAD.size).sum()) != start:
                raise self.damaged()
        except BaseException:
            self.f.close()
            raise

    def damaged(self) -> Damaged:
        return Damaged(t("Some instrument samples are damaged: run scripts/install-instruments.py --solo {name}", name=self.path.name.strip(".").split(".")[0]))

    def data(self, i: int) -> bytes:
        length, crc = self.table[i]
        data = os.pread(self.f.fileno(), int(length), int(self.at[i]))
        if zlib.crc32(data) != crc:
            raise self.damaged()
        return data

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.f.close()


@contextmanager
def only_one(wait: bool = False) -> Iterator[None]:
    """One writer at a time: the installer, which waits for its turn, or the daemon that converts, which gets BlockingIOError."""
    folder().mkdir(parents=True, exist_ok=True)
    fd = os.open(folder(), os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        yield
    finally:
        os.close(fd)


def installed(name: str, sources: str) -> bool:
    """The pack is whole and comes from these sources. Packs made before December 2026 do not say theirs: they stay."""
    d = folder()
    try:
        index = (d / f"{name}.json").read_bytes()
        if json.loads(index).get("fonti", sources) != sources:  # it
            return False
        if (d / f"{name}.i16").exists():
            return True
        with Reader(d / f"{name}.flacs", index):
            return True
    except (OSError, ValueError, Damaged):
        return False


# --- from the old format to the new one ---------------------------------------------------------

def ours() -> bool:
    """Only the real folder inside Plak's own home is ever rewritten. With PLAK_INSTRUMENTS, or behind a link, the packs may belong to
    someone else (a test daemon reads the user's): they are played as they are, the old format too."""
    return not os.environ.get("PLAK_INSTRUMENTS") and folder().resolve() == home().resolve() / "instruments/packs"


def old() -> list[str]:
    """Packs that still have the bare PCM, the smallest first: each one frees the room for the next."""
    if not ours():
        return []
    return [p.stem for p in sorted(folder().glob("*.i16"), key=lambda p: p.stat().st_size) if p.with_suffix(".json").exists() and not p.is_symlink()]


def convert(name: str) -> dict[str, int]:
    if not ours():
        raise PermissionError(f"not Plak's own folder: {folder()}")
    with only_one():
        return _convert(name)


def _convert(name: str) -> dict[str, int]:
    """One pack. The PCM goes away only when the new file is complete, on the disk and read back; stopped at any point, the next call
    goes on from there."""
    d = folder()
    source, target = d / f"{name}.i16", d / f"{name}.flacs"
    index = (d / f"{name}.json").read_bytes()
    samples = json.loads(index)["campioni"]  # it
    before = source.stat().st_size
    if target.exists():     # stopped between the new name and the removal, or an old pack put back by hand
        try:
            with Reader(target, index) as r:
                if len(r.table) == len(samples):
                    for i in range(len(samples)):
                        r.data(i)
                    source.unlink()
                    return {"before": before, "after": target.stat().st_size}
        except Damaged:
            pass
    tmp = d / f".{name}.{zlib.crc32(index):08x}.flacs.tmp"
    done = tmp.stat().st_size if tmp.exists() else 0
    if shutil.disk_usage(d).free < before * .7 - done + SPARE:
        raise OSError(errno.ENOSPC, t("There isn’t enough free space on the disk"))
    pcm = np.memmap(source, "<i2", "r")
    if sum(c["n"] * c["ch"] for c in samples) != len(pcm):
        raise Damaged(f"{name}: the PCM and its index do not match")
    w = Writer(target, tmp, resume=True)
    try:
        for c in samples[len(w.table):]:
            w.add(np.array(pcm[c["pos"]: c["pos"] + c["n"] * c["ch"]]).reshape(-1, c["ch"]))
        after = w.close(index)
    except (OSError, Damaged):      # disk full or failing: give the room back
        w.discard()
        raise
    source.unlink()
    sync_folder(d)
    return {"before": before, "after": after}
