"""Processo che usa yt-dlp come libreria. Si avvia da importer.py, che può chiuderlo per annullare."""
from __future__ import annotations

import re
from pathlib import Path

from .servizio import Contesto, Fermato, servi

# (frammento del messaggio di yt-dlp, testo per l'utente). Vince il primo che compare.
_ERRORI = (
    ("private video", "Il video è privato: serve un video pubblico."),
    ("members-only", "Il video è riservato agli abbonati del canale."),
    ("join this channel", "Il video è riservato agli abbonati del canale."),
    ("confirm your age", "Il video ha un limite di età e non si può scaricare senza accesso."),
    ("not a bot", "YouTube chiede una verifica a questa connessione. Riprovare tra qualche minuto."),
    ("in your country", "Il video non è disponibile in questo Paese."),
    ("geo restrict", "Il video non è disponibile in questo Paese."),
    ("copyright", "Il video è stato rimosso per diritti d'autore."),
    ("drm", "Il contenuto è protetto (DRM) e non si può scaricare."),
    ("premieres in", "Il video non è ancora uscito."),
    ("live event will begin", "La diretta non è ancora cominciata."),
    ("unavailable", "Il video non esiste più o non è disponibile."),
    ("has been removed", "Il video è stato rimosso."),
    ("incomplete youtube id", "Il link è incompleto: copiarlo di nuovo."),
    ("unsupported url", "In questa pagina non c'è un video che si possa importare."),
    ("not a valid url", "Il link non è valido."),
    ("no video formats", "In questa pagina non c'è audio da scaricare."),
    ("requested format is not available", "In questo video non c'è audio da scaricare."),
    ("resolve", "Internet non risponde: controllare la connessione."),
    ("timed out", "Internet non risponde: controllare la connessione."),
    ("connection", "Internet non risponde: controllare la connessione."),
    ("http error 404", "La pagina del link non esiste."),
    ("http error 429", "Troppe richieste in poco tempo. Riprovare tra qualche minuto."),
    ("http error 403", "Il sito ha rifiutato lo scaricamento. Riprovare; se continua, aggiornare yt-dlp."),
)


def spiega(messaggio: str) -> str:
    basso = messaggio.lower()
    for pezzo, testo in _ERRORI:
        if pezzo in basso:
            return testo
    pulito = re.sub(r"\x1b\[[0-9;]*m|^ERROR:\s*(\[[^\]]+\]\s*([\w-]{6,}:\s*)?)?", "", messaggio).split("; please report")[0].strip()
    return f"Lo scaricamento non è riuscito: {pulito[:160]}"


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

    ctx.avanza(0.0, "Ricerca del brano")

    def segui(d: dict) -> None:
        if ctx.stop.is_set():
            raise DownloadCancelled
        if d["status"] == "downloading":
            totale = d.get("total_bytes") or d.get("total_bytes_estimate")
            if totale:
                ctx.avanza(0.05 + 0.95 * min(1.0, d["downloaded_bytes"] / totale), "Download dell'audio")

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
                    return {"problema": "Il link porta a una raccolta di brani: aprire quello che serve e incollare il suo link."}
                info = ydl.extract_info(voci[0]["url"], download=False) if voci[0].get("_type") in ("url", "url_transparent") else voci[0]
            if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
                return {"problema": "È una diretta: si può importare solo quando è finita."}
            if (info.get("duration") or 0) > durata_massima:
                return {"problema": f"Il brano dura {info['duration'] / 60:.0f} minuti: il massimo è {durata_massima // 60}."}
            ctx.avanza(0.05, "Download dell'audio")
            info = ydl.process_ie_result(info, download=True)
            percorso = info["requested_downloads"][0]["filepath"]
    except DownloadCancelled:
        raise Fermato from None
    except (DownloadError, UnsupportedError) as e:
        ctx.controlla()
        return {"problema": spiega(str(e))}
    return {
        "path": str(Path(percorso)), "url": info.get("webpage_url") or url,
        "title": (info.get("track") or info.get("title") or "Senza titolo").strip(), "artist": _artista(info),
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
