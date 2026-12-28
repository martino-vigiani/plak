"""Processo che usa yt-dlp come libreria. Si avvia da importer.py, che può chiuderlo per annullare."""
from __future__ import annotations

import re
from pathlib import Path

from plak.core import lang

from .servizio import Contesto, Fermato, servi

# (frammento del messaggio di yt-dlp, testo per l'utente). Vince il primo che compare.
_ERRORI = (
    ("private video", lang.mark("The video is private: a public video is needed.")),
    ("members-only", lang.mark("The video is only for members of the channel.")),
    ("join this channel", lang.mark("The video is only for members of the channel.")),
    ("confirm your age", lang.mark("The video is age restricted and cannot be downloaded without signing in.")),
    ("not a bot", lang.mark("YouTube is asking this connection to verify itself. Try again in a few minutes.")),
    ("in your country", lang.mark("The video is not available in this country.")),
    ("geo restrict", lang.mark("The video is not available in this country.")),
    ("copyright", lang.mark("The video was removed for copyright reasons.")),
    ("drm", lang.mark("The content is protected (DRM) and cannot be downloaded.")),
    ("premieres in", lang.mark("The video is not out yet.")),
    ("live event will begin", lang.mark("The live stream has not started yet.")),
    ("unavailable", lang.mark("The video no longer exists or is not available.")),
    ("has been removed", lang.mark("The video has been removed.")),
    ("incomplete youtube id", lang.mark("The link is incomplete: copy it again.")),
    ("unsupported url", lang.mark("There is no video to import on this page.")),
    ("not a valid url", lang.mark("The link is not valid.")),
    ("no video formats", lang.mark("There is no audio to download on this page.")),
    ("requested format is not available", lang.mark("There is no audio to download in this video.")),
    ("resolve", lang.mark("The internet is not responding: check the connection.")),
    ("timed out", lang.mark("The internet is not responding: check the connection.")),
    ("connection", lang.mark("The internet is not responding: check the connection.")),
    ("http error 404", lang.mark("The page at this link does not exist.")),
    ("http error 429", lang.mark("Too many requests in a short time. Try again in a few minutes.")),
    ("http error 403", lang.mark("The site refused the download. Try again; if it keeps happening, update yt-dlp.")),
)


def spiega(messaggio: str) -> str:
    basso = messaggio.lower()
    for pezzo, testo in _ERRORI:
        if pezzo in basso:
            return lang.t(testo)
    pulito = re.sub(r"\x1b\[[0-9;]*m|^ERROR:\s*(\[[^\]]+\]\s*([\w-]{6,}:\s*)?)?", "", messaggio).split("; please report")[0].strip()
    return lang.t("The download failed: {error}", error=pulito[:160])


class _Zitto:
    def debug(self, m): ...
    info = warning = debug

    def error(self, m):
        print(m, flush=True)


def _artista(info: dict) -> str:
    nomi = info.get("artists") or [info.get("artist") or info.get("creator") or info.get("channel") or info.get("uploader") or ""]
    return re.sub(r"\s+-\s+Topic$", "", ", ".join(n for n in nomi if n)).strip()


def scarica(ctx: Contesto, url: str, cartella: str, deno: str, ffmpeg: str, durata_massima: int) -> dict:
    import yt_dlp
    from yt_dlp.utils import DownloadCancelled, DownloadError, UnsupportedError

    ctx.avanza(0.0, lang.t("Finding the song"))

    def segui(d: dict) -> None:
        if ctx.stop.is_set():
            raise DownloadCancelled
        if d["status"] == "downloading":
            totale = d.get("total_bytes") or d.get("total_bytes_estimate")
            if totale:
                ctx.avanza(0.05 + 0.95 * min(1.0, d["downloaded_bytes"] / totale), lang.t("Downloading the audio"))

    opzioni = {
        "format": "bestaudio/best", "outtmpl": {"default": "originale.%(ext)s"}, "paths": {"home": cartella},
        "noplaylist": True, "playlist_items": "1:2", "extract_flat": "in_playlist", "progress_hooks": [segui],
        "logger": _Zitto(), "noprogress": True, "color": "no_color", "socket_timeout": 20, "retries": 5, "fragment_retries": 5,
        "concurrent_fragment_downloads": 4, "js_runtimes": {"deno": {"path": deno}}, "ffmpeg_location": ffmpeg,
        "overwrites": True, "cachedir": False, "enable_file_urls": False, "allowed_extractors": ["default", "-generic"],
        # Niente ffmpeg sul materiale appena scaricato: lo legge solo importer.decode, che ammette solo contenitori veri.
        "fixup": "never", "external_downloader": {"default": "native"},
    }
    try:
        with yt_dlp.YoutubeDL(opzioni) as ydl:
            info = ydl.extract_info(url, download=False)
            if info.get("_type") in ("playlist", "multi_video"):
                voci = list(info.get("entries") or [])
                if len(voci) != 1:
                    return {"problema": lang.t("The link goes to a collection of songs: open the one you need and paste its link.")}
                info = ydl.extract_info(voci[0]["url"], download=False) if voci[0].get("_type") in ("url", "url_transparent") else voci[0]
            if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
                return {"problema": lang.t("It is a live stream: it can only be imported once it is over.")}
            if (info.get("duration") or 0) > durata_massima:
                return {"problema": lang.t("The song is {minutes} minutes long: the maximum is {max}.", minutes=f"{info['duration'] / 60:.0f}", max=durata_massima // 60)}
            ctx.avanza(0.05, lang.t("Downloading the audio"))
            info = ydl.process_ie_result(info, download=True)
            percorso = info["requested_downloads"][0]["filepath"]
    except DownloadCancelled:
        raise Fermato from None
    except (DownloadError, UnsupportedError) as e:
        ctx.controlla()
        return {"problema": spiega(str(e))}
    return {
        "path": str(Path(percorso)), "url": info.get("webpage_url") or url,
        "title": (info.get("track") or info.get("title") or lang.t("Untitled")).strip(), "artist": _artista(info),
        "duration": info.get("duration"), "thumbnail": info.get("thumbnail"),
        "format": f"{info.get('acodec')} {info.get('asr')} Hz {round(info.get('abr') or 0)} kbps",
    }


def cerca(ctx: Contesto, testo: str, quanti: int, deno: str) -> dict:
    """I video che YouTube trova per `testo`, senza scaricare niente."""
    import yt_dlp
    from yt_dlp.utils import DownloadError

    opzioni = {"extract_flat": True, "skip_download": True, "logger": _Zitto(), "color": "no_color", "socket_timeout": 20, "retries": 2, "cachedir": False,
               "js_runtimes": {"deno": {"path": deno}}, "allowed_extractors": ["youtube.*"], "enable_file_urls": False}
    try:
        with yt_dlp.YoutubeDL(opzioni) as ydl:
            voci = list(ydl.extract_info(f"ytsearch{quanti}:{testo}", download=False).get("entries") or [])
    except DownloadError as e:
        ctx.controlla()
        return {"problema": spiega(str(e))}
    return {"video": [{"id": v["id"], "title": v.get("title") or "", "channel": v.get("channel") or v.get("uploader") or "", "duration": v.get("duration") or 0,
                       "views": v.get("view_count") or 0, "live": v.get("live_status") in ("is_live", "is_upcoming")} for v in voci if re.fullmatch(r"[\w-]{11}", v.get("id") or "", re.A)]}


if __name__ == "__main__":
    servi({"scarica": scarica, "cerca": cerca}, quiete=60)
