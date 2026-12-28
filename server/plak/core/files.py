"""Scritture atomiche: chi legge vede il file vecchio o quello nuovo, mai uno a metà."""
from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
from contextlib import suppress
from pathlib import Path
from typing import Any

from . import paths


log = logging.getLogger("plak.files")


def remove(path: Path, root: Path) -> bool:
    """Cancella un file o una cartella, solo se sta davvero sotto `root` (una cartella di PLAK_HOME). Un collegamento si toglie,
    ciò a cui punta non si tocca. Se una cartella nel mezzo è un collegamento che porta fuori, si rifiuta."""
    home = paths.home()  # la casa può stare altrove tramite collegamento; ciò che contiene no
    base = home.resolve() / root.relative_to(home)
    real = path.parent.resolve() / path.name
    if path.name in ("", ".", "..") or real == base or not real.is_relative_to(base):
        log.warning("cancellazione rifiutata, fuori da %s: %s", root, path)
        return False
    if real.is_dir() and not real.is_symlink():
        shutil.rmtree(real, ignore_errors=True)  # non segue i collegamenti che trova dentro
    else:
        try:
            real.unlink(missing_ok=True)
        except OSError as exc:      # protetto o su un disco in sola lettura: chi pulisce va avanti con gli altri
            log.warning("%s non si può togliere: %s", path, exc)
    return not os.path.lexists(real)


def changed(path: Path) -> float:
    """Quando è stato scritto, o collegato qui: un audio preso da un altro progetto porta con sé la data di allora."""
    s = path.lstat()
    return max(s.st_mtime, s.st_ctime)


def temp_name(path: Path) -> Path:
    return path.with_name(f".{path.name}.{os.getpid()}-{secrets.token_hex(3)}.tmp")


def write_atomic(path: Path, data: bytes, *, sync: bool = False) -> None:
    tmp = temp_name(path)
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            if sync:
                f.flush()
                os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def write_json(path: Path, value: Any) -> None:
    write_atomic(path, json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def json_line(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"


def append_line(path: Path, value: Any, *, sync: bool = False, fresh: bool = False) -> bytes:
    """Aggiunge una riga in fondo, o niente: a metà rovinerebbe anche la successiva. `fresh`: ciò che c'è potrebbe finire senza a capo."""
    line = json_line(value)
    try:
        before = path.stat().st_size
    except FileNotFoundError:
        before = 0
    try:
        with open(path, "ab") as f:
            f.write(b"\n" + line if fresh else line)
            if sync:
                f.flush()
                os.fsync(f.fileno())
    except BaseException:
        with suppress(OSError):
            os.truncate(path, before)   # non serve spazio libero
        raise
    return line


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return default
