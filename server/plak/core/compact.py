"""Audio kept as bare float32 (`.f32`, how Plak wrote it until December 2026) becomes 24 bit FLAC, about a third of the size.

It happens in quiet moments, one audio at a time, and stops at once if Plak has work to do or is playing. An audio shared by projects,
forks, saved items and the render cache is one file with many names (hard links): it is encoded once and linked again everywhere.

Nothing is lost, wherever it stops: the FLAC is written next to the original under a temporary name, put on the disk, read back and
compared; then it gets its name in every folder; only then do the old names go. Meanwhile both files are valid.

It runs only where it is meant to (`allowed`): tests, trial servers and scripts never touch the songs of whoever uses this Mac.
"""
from __future__ import annotations

import ctypes
import logging
import os
import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import suppress
from pathlib import Path

import numpy as np

from . import assets, files, paths

log = logging.getLogger("plak.compact")
QOS_BACKGROUND = 0x09           # efficiency cores, and disk access that gives way to everyone else
ROOM = 64 << 20                 # disk space that is left alone
PORT = 4888
serving: int | None = None      # the port, in the process of the real daemon (`cli.serve`, which holds the lock of this home)
_kept: set[tuple[int, int]] = set()     # (inode, size) of what could not be converted: not tried again until Plak restarts


def allowed() -> bool:
    """Whether this process may rework the audio of this home by itself. A temporary home: always, it is a test or a copy. Any other:
    only the daemon started by `plak`, and for the usual home only on the usual port, so a trial server on real data does nothing."""
    home = paths.home().resolve()
    if any(home.is_relative_to(Path(t).resolve()) for t in (tempfile.gettempdir(), "/tmp")):
        return True
    usual = (Path.home() / "Library/Application Support/Plak").resolve()
    return serving is not None and (serving == PORT or not (home == usual or usual.exists() and home.samefile(usual)))


def _elsewhere() -> bool:
    """Projects, saved items or renders are a link: what is behind it is not ours to rewrite."""
    home = paths.home()
    return any((home / name).resolve() != home.resolve() / name for name in ("projects", "salvati", "cache", "cache/renders"))


def folders() -> Iterator[Path]:
    """Every folder with assets, renders first: it is where a half-written file is noticed soonest. None if one of them is a link."""
    home = paths.home()
    if _elsewhere():
        return
    yield home / "cache/renders"
    for where in ("projects", "projects/.trash", "salvati", "salvati/.cestino"):
        base = home / where
        if base.is_symlink() or not base.is_dir():
            continue
        for folder in sorted(base.iterdir()):
            if not folder.is_symlink() and not folder.name.startswith("prova_"):     # it
                yield folder / "assets"


def pending() -> list[list[Path]]:
    """What is still bare, each audio with all its names, the largest first. Skips what has names we cannot see, since converting it
    would free nothing, and what is only in the projects' trash, which goes away in a few days by itself."""
    trash = paths.home() / "projects/.trash"
    found: dict[tuple[int, int], tuple[os.stat_result, list[Path]]] = {}
    for folder in folders():
        if folder.is_symlink() or not folder.is_dir():
            continue
        for entry in os.scandir(folder):
            if entry.name.startswith("ast_") and entry.name.endswith(".f32") and entry.is_file(follow_symlinks=False):
                with suppress(OSError):
                    s = entry.stat(follow_symlinks=False)
                    if (s.st_ino, s.st_size) not in _kept:
                        found.setdefault((s.st_ino, s.st_size), (s, []))[1].append(Path(entry.path))
    return [names for s, names in sorted(found.values(), key=lambda f: -f[0].st_size) 
            if s.st_nlink == len(names) and not all(n.is_relative_to(trash) for n in names)]


def convert(names: list[Path], stop: Callable[[], bool] = lambda: False) -> int:
    """One audio, under all its names. Returns the bytes freed; raises InterruptedError if it had to stop."""
    if not allowed() or _elsewhere():
        raise PermissionError("not on this home")
    first = names[0]
    old = first.stat()
    bare = np.memmap(first, np.float32, "r", shape=(old.st_size // 8, 2)) if old.st_size >= 8 else np.zeros((0, 2), np.float32)
    # stopped between one name and the next: the FLAC that is already there is the one to use
    made = next((f for n in names if (f := n.with_suffix(".flac")).exists() and _same(f, bare, stop)), None)
    tmp = None
    try:
        if made is None:
            if shutil.disk_usage(first.parent).free < old.st_size + ROOM:
                raise OSError(28, "not enough room to convert", str(first))
            made = tmp = files.temp_name(first.with_suffix(".flac"))
            assets.encode(tmp, bare, stop=stop, sync=True)
            if not _same(tmp, bare, stop):
                raise ValueError(f"{first.stem}: the FLAC does not match")
            os.utime(tmp, ns=(old.st_atime_ns, old.st_mtime_ns))       # the render cache goes by age
        new = made.stat()
        with assets.LINKS:
            if first.stat().st_nlink != len(names):
                raise InterruptedError      # a project was forked, or deleted, in the meantime: next time
            for name in names:
                flac = name.with_suffix(".flac")
                if flac.exists() and flac.stat().st_ino != new.st_ino:
                    flac.unlink()           # the old one is still there: nobody is left without
                if not flac.exists():
                    os.link(made, flac)
            for name in names:
                name.unlink()
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
    return (old.st_blocks - new.st_blocks) * 512


def _same(flac: Path, bare: np.ndarray, stop: Callable[[], bool]) -> bool:
    """Same length, and no sample further than one step of 24 bits from the original (it is normally half a step)."""
    try:
        with assets.Sound.at(flac) as sound:
            if sound.frames != len(bare):
                return False
            for at in range(0, len(bare), assets.BLOCK):
                if stop():
                    raise InterruptedError
                if np.abs(sound.read(at, assets.BLOCK) - bare[at:at + assets.BLOCK]).max() > sound.gain / assets.FULL:
                    return False
        return True
    except InterruptedError:
        raise
    except Exception as exc:        # libsndfile has errors of its own
        log.warning("%s cannot be read back: %s", flac.name, exc)
        return False


def run(stop: Callable[[], bool] = lambda: False) -> tuple[int, bool]:
    """Converts what is left until `stop()`. Returns the bytes freed and whether to come back soon (no room is for another day)."""
    todo = pending() if allowed() else []
    if not todo:
        return 0, False
    _quietly()
    freed, done, again = 0, 0, False
    for names in todo:
        try:
            if stop():
                again = True
                break
            freed += convert(names, stop)
            done += 1
        except InterruptedError:
            again = True
            if stop():
                break
        except FileNotFoundError:
            continue            # deleted meanwhile
        except Exception as exc:
            if getattr(exc, "errno", None) == 28:
                log.warning("no room to convert %s: %s", names[0].name, exc)
                continue        # a smaller one may fit
            log.warning("%s stays as it is: %s", names[0].name, exc)
            with suppress(OSError):
                s = names[0].stat()
                _kept.add((s.st_ino, s.st_size))
    if done:
        log.info("%d audio files converted, %.1f MB freed", done, freed / (1 << 20))
    return freed, again


def _quietly() -> None:
    with suppress(OSError, AttributeError):
        ctypes.CDLL(None).pthread_set_qos_class_self_np(QOS_BACKGROUND, 0)
