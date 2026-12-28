"""Dal link (o dal file) all'audio: yt-dlp in un processo a parte, ffmpeg per la decodifica, soxr per i 48 kHz."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np

from plak.core import lang
from plak.core.models import SAMPLE_RATE

from .processo import Processo
from .weights import Annullato, ErroreModello

DURATA_MASSIMA = 20 * 60
# Contenitori che hanno dentro il loro audio. Fuori restano playlist e descrizioni (hls, concat, dash, sdp, …):
# farebbero aprire a ffmpeg altri file del Mac o indirizzi di rete, qualunque sia l'estensione del file.
CONTENITORI = ("aac,ac3,eac3,aiff,amr,ape,asf,au,avi,caf,dsf,dts,flac,flv,iff,matroska,webm,mov,mp4,m4a,mp3,mpc,mpc8,"
               "mpeg,mpegts,ogg,rm,tak,tta,voc,w64,wav,wv")
Progress = Callable[[float, str], None]
Cancelled = Callable[[], bool]


class ErroreImport(ErroreModello):
    """Link o file che non si può importare, con testo per l'utente."""


def programma(nome: str) -> str:
    """Il demone avviato dal Finder non ha Homebrew nel PATH: si cerca anche lì, e in ~/.local/bin (uv)."""
    trovato = shutil.which(nome) or shutil.which(nome, path=f"/opt/homebrew/bin:/usr/local/bin:{Path.home()}/.local/bin")
    if not trovato:
        raise ErroreImport(lang.t("“{name}” is missing on this Mac. Install it with: brew install {name}", name=nome))
    return trovato


_processo = Processo("scaricamento", lambda: [sys.executable, "-m", "plak.media.yt_worker"])


def controlla_url(url: str) -> str:
    url = (url or "").strip()
    try:
        u = urlsplit(url if "://" in url else f"https://{url}")
        host, _ = u.hostname or "", u.port
    except ValueError:
        host, u = "", None
    if not u or u.scheme not in ("http", "https") or "." not in host or any(c.isspace() or ord(c) < 32 for c in url):
        raise ErroreImport(lang.t("The link is not valid. A full video address is needed, for example https://www.youtube.com/watch?v=…"))
    if u.username or u.password:
        raise ErroreImport(lang.t("The link contains credentials: use the public one."))
    return u.geturl()


def fetch(url: str, dest_dir: Path | str, progress: Progress | None = None, cancelled: Cancelled | None = None) -> dict:
    """Scarica il miglior audio. Restituisce path, title, artist, duration, thumbnail (e url)."""
    url = controlla_url(url)
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    args = {"url": url, "cartella": str(dest), "deno": programma("deno"), "ffmpeg": programma("ffmpeg"),
            "durata_massima": DURATA_MASSIMA}
    r = _processo.chiama("scarica", args, progress, cancelled)
    if "problema" in r:
        raise ErroreImport(r["problema"])
    return {**r, "path": Path(r["path"])}


def cerca(testo: str, quanti: int = 8, cancelled: Cancelled | None = None) -> list[dict]:
    """Cerca su YouTube: [{id, title, channel, duration, views}], solo video che si possono importare."""
    testo = " ".join((testo or "").split())[:200]
    if not testo:
        raise ErroreImport(lang.t("Nothing to search for: give a title and artist."))
    r = _processo.chiama("cerca", {"testo": testo, "quanti": max(1, min(quanti, 20)), "deno": programma("deno")}, None, cancelled)
    if "problema" in r:
        raise ErroreImport(r["problema"])
    return [{k: x for k, x in v.items() if k != "live"} for v in r["video"] if not v["live"] and 0 < v["duration"] <= DURATA_MASSIMA]


def _ingresso(path: Path) -> list[str]:
    """Opzioni d'ingresso comuni a ffmpeg e ffprobe: solo quel file, solo contenitori veri."""
    return ["-protocol_whitelist", "file,pipe", "-format_whitelist", CONTENITORI, "-i", "file:" + os.path.abspath(path)]


def sonda(path: Path | str) -> dict:
    """Frequenza, canali, durata e titolo/artista della prima traccia audio."""
    path = Path(path)
    if not path.is_file():
        raise ErroreImport(lang.t("The file does not exist: {path}", path=path))
    r = subprocess.run(
        [programma("ffprobe"), "-v", "error", "-select_streams", "a:0", "-show_entries",
         "stream=sample_rate,channels,duration:stream_tags=title,artist:format=format_name,duration:format_tags=title,artist",
         "-of", "json", *_ingresso(path)],
        capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    dati = json.loads(r.stdout or b"{}")
    if b"whitelist" in r.stderr:
        raise ErroreImport(lang.t("“{name}” is not an audio file: it is a format that is not allowed, or a list pointing to other files.", name=path.name))
    formato = dati.get("format", {}).get("format_name", "")
    if not dati.get("streams") or not set(formato.split(",")) & set(CONTENITORI.split(",")):
        raise ErroreImport(lang.t("“{name}” has no readable audio.", name=path.name))
    s, f = dati["streams"][0], dati.get("format", {})
    tag = {k.lower(): v for k, v in {**s.get("tags", {}), **f.get("tags", {})}.items()}
    durata = float(s.get("duration") or f.get("duration") or 0)
    rate, canali = int(s.get("sample_rate") or 0), int(s.get("channels") or 0)
    if rate <= 0 or canali <= 0:  # ffprobe «riconosce» un formato anche in byte a caso
        raise ErroreImport(lang.t("“{name}” has no readable audio.", name=path.name))
    return {"rate": rate, "channels": canali, "duration": durata,
            "title": tag.get("title", "").strip(), "artist": tag.get("artist", "").strip()}


def decode(path: Path | str, progress: Progress | None = None, cancelled: Cancelled | None = None) -> np.ndarray:
    """Qualunque file letto da ffmpeg -> float32, 48 kHz, (frames, 2)."""
    info = sonda(path)
    if info["duration"] > DURATA_MASSIMA:
        raise ErroreImport(lang.t("The song is {minutes} minutes long: the maximum is {max}.", minutes=f"{info['duration'] / 60:.0f}", max=DURATA_MASSIMA // 60))
    canali = min(info["channels"], 2)
    cmd = [programma("ffmpeg"), "-v", "error", "-nostdin", "-threads", "2", *_ingresso(Path(path)),
           "-map", "0:a:0", "-vn", "-sn", "-dn", "-ac", str(canali), "-ar", str(info["rate"]), "-c:a", "pcm_f32le", "-f", "f32le", "pipe:1"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    errori: list[bytes] = []
    lettore = threading.Thread(target=lambda: errori.append(p.stderr.read()), daemon=True)
    lettore.start()
    attesi = max(1, int(info["duration"] * info["rate"]) * canali * 4)
    massimo = int((DURATA_MASSIMA + 1) * info["rate"]) * canali * 4
    dati = bytearray()
    try:
        while pezzo := p.stdout.read(1 << 20):
            dati += pezzo
            if cancelled and cancelled():
                raise Annullato
            if len(dati) > massimo:
                raise ErroreImport(lang.t("The song is too long: the maximum is {max} minutes.", max=DURATA_MASSIMA // 60))
            if progress:
                progress(min(0.99, len(dati) / attesi), lang.t("Reading the audio"))
        p.wait()
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        lettore.join(1)
        p.stdout.close()
        p.stderr.close()
    a = np.frombuffer(dati, dtype=np.float32, count=len(dati) // (4 * canali) * canali).reshape(-1, canali)
    if not len(a):
        testo = (errori[0] if errori else b"").decode(errors="replace").strip().splitlines()
        raise ErroreImport(lang.t("“{name}” cannot be read ({detail}).", name=Path(path).name, detail=testo[-1][:120]) if testo else
                           lang.t("“{name}” cannot be read.", name=Path(path).name))
    if info["rate"] != SAMPLE_RATE:
        import soxr

        a = soxr.resample(a, info["rate"], SAMPLE_RATE, "VHQ")
    if canali == 1:
        a = np.repeat(a, 2, axis=1)
    if progress:
        progress(1.0, lang.t("Reading the audio"))
    return np.nan_to_num(np.ascontiguousarray(a, dtype=np.float32), copy=False)
