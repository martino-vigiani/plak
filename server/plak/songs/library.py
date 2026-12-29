"""What Plak knows of songs it does not have: title, tempo, key and lyrics with times. One file per artist in the cache, made once.

Titles come from Deezer's public catalog, lyrics from LRCLIB, both free and without a key. Tempo and key are measured on this Mac from the
30-second preview, which is not kept. Only artist names and titles leave the Mac."""
from __future__ import annotations

import json
import random
import re
import subprocess
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from plak.core import lang, paths
from plak.core.errors import PlakError
from plak.core.files import read_json, write_json

AGENT = {"User-Agent": "song-finder/1.0"}
CATALOG, LYRICS = "https://api.deezer.com", "https://lrclib.net/api"
MANY = 40                       # songs per artist, the most played first
OLD = 30 * 86400.0              # after a month the list is asked again: new songs come out
FEW = 0.72                      # seconds between two requests for lyrics: they allow about 90 a minute
OTHER = re.compile(r"\b(live|remix|rmx|instrumental|strumentale|sped up|slowed|acoustic|acustic[ao]|karaoke|a ?cappella|nightcore|intro|skit)\b", re.I)  # it
_lock = threading.RLock()
_seen: dict[str, tuple[int, dict[str, Any]]] = {}
_next = 0.0


class SongsError(PlakError):
    """The catalog does not answer, or does not know the name."""


def fold(text: str) -> str:
    plain = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", plain))


def tight(text: str) -> str:
    return fold(text).replace(" ", "")


def base(title: str) -> str:
    """The title without what comes with it: «Balcony (feat. Nora)» → «balcony»."""
    return fold(re.split(r"\s*[(\[]|\s+(?:feat|ft|prod)\b\.?", title, maxsplit=1, flags=re.I)[0]) or fold(title)


# --- from the network ---

def _get(url: str, **params: Any) -> Any:
    address = url + ("?" + urllib.parse.urlencode(params) if params else "")
    for turn in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(address, headers=AGENT), timeout=20) as r:
                found = json.loads(r.read(8 << 20))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code not in (429, 500, 502, 503, 504) or turn == 3:
                raise SongsError(lang.t("The song catalog is not answering. Try again in a few minutes.")) from e
            try:
                wait = float(e.headers.get("Retry-After") or 2 ** turn)
            except ValueError:
                wait = 2.0 ** turn
            if wait > 45:
                raise SongsError(lang.t("The song catalog is not answering. Try again in a few minutes.")) from e
            time.sleep(wait * random.uniform(1, 1.3))
            continue
        except (OSError, ValueError) as e:
            if turn == 3:
                raise SongsError(lang.t("The internet is not responding: check the connection.")) from e
            time.sleep(1.5 ** turn)
            continue
        if isinstance(found, dict) and (found.get("error") or {}).get("code") == 4:       # Deezer: too many at once
            time.sleep(1.5 + turn)
            continue
        return found
    raise SongsError(lang.t("The song catalog is not answering. Try again in a few minutes."))


def _artist(name: str) -> dict[str, Any]:
    found = (_get(f"{CATALOG}/search/artist", q=name, limit=5) or {}).get("data") or []
    if not found:
        raise SongsError(lang.t("No artist called “{name}”", name=name[:60]))
    # The exact name wins, unless it is a namesake nobody listens to.
    return next((a for a in found if tight(a["name"]) == tight(name) and a.get("nb_fan", 0) >= found[0].get("nb_fan", 0) / 20), found[0])


def _polite() -> None:
    global _next
    with _lock:
        now = time.monotonic()
        wait, _next = max(0.0, _next - now), max(_next, now) + FEW
    time.sleep(wait)


def parse(synced: str) -> list[list[Any]]:
    """[[seconds, line], …] of an LRC. An empty line stays: it is where the voice rests."""
    out = []
    for row in synced.splitlines():
        stamps = re.match(r"\s*((?:\[\d+:\d+(?:[.:]\d+)?\]\s*)+)(.*)", row)
        if stamps:
            text = re.sub(r"<\d+:\d+(?:\.\d+)?>", "", stamps[2]).strip()[:200]
            out += [[round(int(m) * 60 + float(s.replace(":", ".")), 2), text] for m, s in re.findall(r"\[(\d+):(\d+(?:[.:]\d+)?)\]", stamps[1])]
    return sorted(out, key=lambda x: x[0])


def _lyrics(artist: str, title: str, duration: float) -> list[list[Any]]:
    _polite()
    found = _get(f"{LYRICS}/get", artist_name=artist, track_name=title, duration=round(duration))
    if not found or not found.get("syncedLyrics"):
        _polite()
        rows = _get(f"{LYRICS}/search", artist_name=artist, track_name=title) or []
        near = [r for r in rows if r.get("syncedLyrics") and abs((r.get("duration") or 0) - duration) <= 3]
        found = min(near, key=lambda r: abs(r["duration"] - duration), default=None)
    return parse(found["syncedLyrics"]) if found else []


def _row(t: dict[str, Any]) -> dict[str, Any]:
    names = [c["name"] for c in t.get("contributors") or []] or [t["artist"]["name"]]
    return {"id": t["id"], "title": t.get("title_short") or t["title"], "artists": names, "duration": t["duration"], "rank": t.get("rank", 0)}


# --- on the disk ---

def folder() -> Path:
    path = paths.cache_dir() / "songs"
    path.mkdir(exist_ok=True)
    return path


def _files() -> list[Path]:
    return [f for f in folder().glob("*.json") if f.stem.isdigit() or f.stem == "single"]


def shelves() -> list[dict[str, Any]]:
    """The artists known, with their songs."""
    out = []
    for f in _files():
        try:
            stamp = f.stat().st_mtime_ns
        except OSError:
            continue
        if f.name not in _seen or _seen[f.name][0] != stamp:
            data = read_json(f)
            if not isinstance(data, dict) or not isinstance(data.get("tracks"), list):
                continue
            _seen[f.name] = stamp, data
        out.append(_seen[f.name][1])
    return out


def _save(shelf: dict[str, Any]) -> None:
    write_json(folder() / f"{shelf['id']}.json", shelf)


def shelf_of(name: str) -> dict[str, Any] | None:
    want = tight(name)
    return next((s for s in shelves() if want in (tight(s["name"]), *s.get("called", []))), None) if want else None


def songs(names: list[str] | None = None) -> list[dict[str, Any]]:
    """Every song once, or only those with one of these artists in them."""
    wanted = {tight(s["name"]) for n in names for s in [shelf_of(n)] if s} | {tight(n) for n in names} if names else None
    out: dict[int, dict[str, Any]] = {}
    for s in shelves():
        for t in s["tracks"]:
            if wanted is None or any(tight(a) in wanted for a in t["artists"]):
                have = out.get(t["id"])
                if have is None or (t.get("bpm") and not have.get("bpm")):
                    out[t["id"]] = t
    return list(out.values())


def missing(names: list[str]) -> list[str]:
    """The artists still to learn, or known since too long, or left halfway."""
    return [n for n in names if tight(n) and (not (s := shelf_of(n)) or not s.get("whole") or time.time() - s["asked"] > OLD)]


# --- learning ---

def learn(name: str, tell: Callable[[float], None] = lambda x: None, exact: bool = False) -> dict[str, Any]:
    """An artist's most played songs, with their lyrics: about half a minute. What was known stays, only the rest is asked.
    `exact`: nobody chose the name, so one that only resembles it is somebody else."""
    a = _artist(name)
    if exact and tight(a["name"]) != tight(name):
        raise SongsError(lang.t("No artist called “{name}”", name=name[:60]))
    was = next((s for s in shelves() if s["id"] == a["id"]), None) or {}
    have = {t["id"]: t for s in shelves() for t in s["tracks"]}
    tracks, titles = [], set()
    for t in (_get(f"{CATALOG}/artist/{a['id']}/top", limit=100) or {}).get("data") or []:
        if base(t["title"]) in titles or OTHER.search(t["title"]) or not 60 <= t["duration"] <= 480:
            continue
        titles.add(base(t["title"]))
        tracks.append({**{k: v for k, v in have.get(t["id"], {}).items() if k in ("lines", "bpm", "key", "measured")}, **_row(t)})
        if len(tracks) == MANY:
            break
    near = [x["name"] for x in (_get(f"{CATALOG}/artist/{a['id']}/related", limit=8) or {}).get("data") or []]
    shelf = {"id": a["id"], "name": a["name"], "called": sorted({tight(name), *was.get("called", [])}), "asked": time.time(), "whole": False, "near": near, "tracks": tracks}
    left = [t for t in tracks if not t.get("lines")]
    try:
        for i, t in enumerate(left):
            tell(i / len(left))
            t["lines"] = _lyrics(a["name"] if tight(a["name"]) in map(tight, t["artists"]) else t["artists"][0], t["title"], t["duration"])
        shelf["whole"] = True
    finally:
        _save(shelf)        # a stop halfway keeps what there is
    return shelf


def find_title(text: str) -> dict[str, Any] | None:
    """A song already known by its title, with or without the artist."""
    want, best = fold(text), None
    for t in songs():
        title, names = base(t["title"]), " ".join(map(fold, t["artists"]))
        rest = want.replace(title, " ", 1) if re.search(rf"\b{re.escape(title)}\b", want) else None
        if rest is not None and all(w in names or w in fold(t["title"]) for w in rest.split()):
            score = (len(title), t["rank"])
            if best is None or score > best[0]:
                best = score, t
    return best[1] if best else None


def learn_title(text: str) -> dict[str, Any]:
    """One song, whoever sings it."""
    found = (_get(f"{CATALOG}/search", q=text, limit=5) or {}).get("data") or []
    if not found:
        raise SongsError(lang.t("No song called “{name}”", name=text[:60]))
    row = _row(_get(f"{CATALOG}/track/{found[0]['id']}") or found[0])
    row["lines"] = _lyrics(row["artists"][0], row["title"], row["duration"])
    with _lock:
        single = next((s for s in shelves() if s["id"] == "single"), None) or {"id": "single", "name": "", "called": [], "asked": time.time(), "whole": True, "near": [], "tracks": []}
        _save({**single, "tracks": [*(t for t in single["tracks"] if t["id"] != row["id"]), row][-200:]})
    return row


def measure(track_id: int) -> tuple[float, str]:
    """(bpm, key) from the preview. (0, "") if there is none."""
    from plak.media import analysis, importer

    where = (_get(f"{CATALOG}/track/{int(track_id)}") or {}).get("preview") or ""
    if not re.match(r"https://[a-z0-9-]+\.dzcdn\.net/", where):
        return 0.0, ""
    try:
        with urllib.request.urlopen(urllib.request.Request(where, headers=AGENT), timeout=20) as r:
            data = r.read(4 << 20)
    except OSError:
        return 0.0, ""
    import numpy as np

    raw = subprocess.run([importer.programma("ffmpeg"), "-v", "error", "-i", "-", "-f", "f32le", "-ac", "2", "-ar", "48000", "-"], input=data, capture_output=True, timeout=60).stdout
    audio = np.frombuffer(raw[:len(raw) // 8 * 8], np.float32).reshape(-1, 2)
    if len(audio) < 5 * 48_000:
        return 0.0, ""
    got = analysis.analyze(audio)
    return float(got["bpm"]), str(got["key"])


def remember(track_id: int, bpm: float, key: str) -> None:
    with _lock:
        for s in shelves():
            if any(t["id"] == track_id for t in s["tracks"]):
                _save({**s, "tracks": [{**t, "bpm": bpm, "key": key, "measured": True} if t["id"] == track_id else t for t in s["tracks"]]})
