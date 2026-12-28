"""The models being downloaded right now, whoever asked for them: an import, or the user from “Disk space”."""
from __future__ import annotations

import ctypes
import filecmp
import os
import shutil
import stat
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from . import paths, pulizia

_now: dict[str, tuple[int, int]] = {}


@contextmanager
def fetching(model: str) -> Iterator[Callable[[int, int], None]]:
    """Gives the function that says how many bytes have arrived, out of how many. Until it is called the total is not known (0)."""
    def tell(got: int, total: int) -> None:
        _now[model] = (got, total)

    tell(0, 0)
    try:
        yield tell
    finally:
        _now.pop(model, None)
        pulizia.cambiati()


def now(model: str) -> tuple[int, int] | None:
    return _now.get(model)


def _whole(path: Path) -> Path:
    return path.with_name(f".{path.name}.whole")


def _files(path: Path) -> list[Path]:
    if not path.is_dir():
        return [path]
    return [f for f in path.rglob("*") if f.is_file() and not f.is_symlink()]


def _blocks(files: list[Path]) -> int:
    return sum(f.stat().st_blocks * 512 for f in files)


def settled(path: Path) -> bool:
    """Already compact, or tried once and not worth it: trying again would only wear the disk. A folder counts as its largest file."""
    largest = max(_files(path), key=lambda f: f.stat().st_size, default=None)
    return largest is None or bool(largest.stat().st_flags & stat.UF_COMPRESSED) or _whole(path).exists()


def compact(path: Path) -> int:
    """Has macOS keep a file, or a whole folder, compressed on the disk: whoever reads it finds the same bytes. Says how much space it freed.

    The new copy is written beside the old one, compared byte by byte, and only then the two change places in one step. If anything goes wrong
    everything stays as it was. Python environments halve; 16-bit weights look random and do not shrink: those are left alone.
    It needs as much free space as `path` takes. Nobody else must be writing in there meanwhile; whoever is reading is not disturbed.
    Outside Plak's own home it does nothing (`paths.ours`)."""
    return compact_anywhere(path) if paths.ours(path) else 0


def compact_anywhere(path: Path) -> int:
    """For install.sh, whose environment is beside the code. Everybody else goes through `compact`."""
    if settled(path):
        return 0
    new = path.with_name(f".{path.name}.compact")
    _drop(new)          # what an interruption left
    try:
        # Without --noclone, ditto only links the blocks of the old files and compresses nothing.
        done = subprocess.run(["/usr/bin/ditto", "--hfsCompression", "--noclone", str(path), str(new)], capture_output=True).returncode == 0
        old = _files(path)
        before = _blocks(old)
        saved = before - _blocks(_files(new)) if done else 0
        if saved < before // 20 or not all(filecmp.cmp(f, new / f.relative_to(path), shallow=False) for f in old):
            _whole(path).touch()
            return 0
        os.sync()
        _swap(new, path)
        return saved
    except OSError:
        return 0
    finally:
        _drop(new)


def _drop(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _swap(a: Path, b: Path) -> None:
    """The two change names in one step: there is no moment when `b` is missing."""
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.renamex_np(os.fsencode(a), os.fsencode(b), 2):      # RENAME_SWAP
        raise OSError(ctypes.get_errno(), "swap", str(b))
