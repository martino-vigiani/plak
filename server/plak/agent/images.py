"""Le immagini allegate ai messaggi: file con il nome dato dal contenuto, così la stessa non si salva due volte."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from plak.core.lang import t

from .claude import agent_dir

MOST = 6                      # per messaggio
LIMIT = 5 * 1024 * 1024       # quanto Claude accetta per ogni immagine
NAME = re.compile(r"[0-9a-f]{32}\.(png|jpg|webp|gif)")
TYPES = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}


def folder() -> Path:
    path = agent_dir() / "immagini"  # it
    path.mkdir(exist_ok=True)
    return path


def _kind(data: bytes) -> str | None:
    """Il tipo si legge dal contenuto: quello dichiarato non conta."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    return None


def keep(items: list[str]) -> list[str]:
    """Salva le immagini (base64) e ne dà i nomi. Se una non va, non se ne salva nessuna."""
    if len(items) > MOST:
        raise ValueError(t("At most {count} images per message.", count=MOST))
    ready: dict[str, bytes] = {}
    for item in items:
        try:
            data = base64.b64decode(item, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError(t("An image arrived damaged: try again.")) from None
        kind = _kind(data)
        if not kind:
            raise ValueError(t("You can attach PNG, JPEG, WebP or GIF images."))
        if len(data) > LIMIT:
            raise ValueError(t("An image is too large."))
        ready[f"{hashlib.sha256(data).hexdigest()[:32]}.{kind}"] = data
    for name, data in ready.items():
        path = folder() / name
        if not path.exists():
            temp = path.with_suffix(".tmp")
            temp.write_bytes(data)
            temp.replace(path)
    return list(ready)


def find(name: str) -> tuple[Path, str] | None:
    if not NAME.fullmatch(name) or not (path := folder() / name).is_file():
        return None
    return path, TYPES[name.rsplit(".", 1)[1]]


def turn(text: str, names: list[str], uuid: str | None = None) -> bytes:
    """Il messaggio con le sue immagini, nella forma che `claude --input-format stream-json` legge da stdin."""
    content: list[dict[str, Any]] = []
    for name in names:
        if found := find(name):
            content.append({"type": "image", "source": {"type": "base64", "media_type": found[1], "data": base64.b64encode(found[0].read_bytes()).decode()}})
    content.append({"type": "text", "text": text})
    return (json.dumps({"type": "user", **({"uuid": uuid} if uuid else {}), "message": {"role": "user", "content": content}}, ensure_ascii=False) + "\n").encode()


def tidy(waiting: set[str]) -> None:
    """Toglie quelle che nessuna conversazione mostra più. `waiting`: di messaggi che Claude non ha ancora letto, quindi non ancora scritti."""
    said = "".join(p.read_text(errors="replace") for p in (agent_dir() / "chat").glob("*.json"))
    for path in folder().iterdir():
        if NAME.fullmatch(path.name) and path.name not in said and path.name not in waiting:
            path.unlink(missing_ok=True)
