"""La copertina di un brano: da dove può venire e cosa si accetta.

`source.thumbnail` si può scrivere dall'API, quindi qui non ci si fida di nulla: gli indirizzi sono solo
quelli delle miniature di YouTube, i file solo quelli del progetto, e contano i byte, non il nome.
"""
from __future__ import annotations

import http.client
import logging
import re
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

log = logging.getLogger("plak.cover")
DOMAINS = ("ytimg.com", "ggpht.com")
MAX_BYTES = 10 << 20


def web_address(where: str) -> str | None:
    """L'indirizzo riscritto dai suoi pezzi controllati, o None se non è ammesso."""
    if re.search(r"[\x00-\x20\x7f\\]", where):
        return None
    try:
        parts = urlsplit(where)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or port not in (None, 443) or "@" in parts.netloc:
        return None
    if not re.fullmatch(r"[a-z0-9.-]+", host) or not any(host == d or host.endswith("." + d) for d in DOMAINS):
        return None
    return f"https://{host}{parts.path or '/'}" + (f"?{parts.query}" if parts.query else "")


def relative_file(where: str) -> PurePosixPath | None:
    """Un percorso relativo che resta sotto la cartella del progetto, almeno a leggerlo."""
    path = PurePosixPath(where)
    if not path.parts or path.is_absolute() or ".." in path.parts or re.search(r"[\x00-\x1f\\:]", where):
        return None
    return path


def allowed(where: str) -> bool:
    return web_address(where) is not None or relative_file(where) is not None


def is_web_page(url: str) -> bool:
    """Per `source.url`: un indirizzo http o https qualsiasi, che Plak mostra ma non scarica da qui."""
    if re.search(r"[\x00-\x20\x7f\\]", url):
        return False
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def image_kind(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # il 3xx diventa un errore: un host buono non può mandare altrove


def _download(url: str) -> bytes | None:
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.ProxyHandler({}))
    with opener.open(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=8) as r:
        return r.read(MAX_BYTES + 1)


def _read(folder: Path, path: PurePosixPath) -> bytes | None:
    root = folder.resolve()
    real = (root / path).resolve()
    if not real.is_relative_to(root) or not real.is_file():
        return None
    with open(real, "rb") as f:
        return f.read(MAX_BYTES + 1)


def fetch_cover(where: str | None, project_folder: Path, work: Path) -> tuple[Path, str] | None:
    """La copertina copiata in `work` e il suo tipo (jpeg, png, webp). None se non c'è o non va bene."""
    if not where:
        return None
    try:
        if url := web_address(where):
            data = _download(url)
        elif path := relative_file(where):
            data = _read(project_folder, path)
        else:
            log.warning("copertina rifiutata: indirizzo non ammesso")
            return None
    except (OSError, ValueError, http.client.HTTPException) as exc:
        log.warning("copertina non disponibile: %s", exc)
        return None
    kind = image_kind(data) if data and len(data) <= MAX_BYTES else None
    if kind is None:
        log.warning("copertina scartata: non è un'immagine JPEG, PNG o WebP sotto i 10 MB")
        return None
    target = work / f"copertina.{kind}"
    target.write_bytes(data)
    return target, kind
