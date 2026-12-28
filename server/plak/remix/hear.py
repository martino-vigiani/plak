"""Le parole com'è adesso il montaggio: dove si dicono davvero, coi bordi presi dal suono."""
from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

import numpy as np

from plak.core import lang
from plak.core.errors import PlakError
from plak.core.models import Project, Track
from plak.music import lyrics

LONGEST = 40.0
SAME = 0.75         # sotto questa somiglianza sono altre parole: «gli do io» somiglia per il 61% a «taglia un dito»


_heard: dict[tuple[str, bytes], dict[str, Any]] = {}     # gli ultimi ascolti: per risentire lo stesso suono non si ricarica un modello da 4 GB


class HearError(PlakError):
    """Non si trova o non si può ascoltare."""


def recognise(audio: np.ndarray, language: str = "", cancelled: Callable[[], bool] | None = None) -> dict[str, Any]:
    key = (language, hashlib.sha256(audio).digest())
    if key not in _heard:
        found = lyrics.recognise(audio, language, cancelled=cancelled)
        while len(_heard) >= 64:
            _heard.pop(next(iter(_heard)), None)
        _heard[key] = found
    return _heard[key]


def voices(p: Project, track_id: str | None = None) -> list[Track]:
    """Le voci che si sentono, o quella chiesta anche se è muta."""
    solo = any(t.solo for t in p.tracks)
    return [t for t in p.tracks if t.kind == "audio" and t.clips and (t.id == track_id if track_id else t.role == "vocals" and not t.mute and (t.solo or not solo))]


def tongue(tracks: list[Track]) -> str:
    found = {(lyrics.known(c.asset_id) or {}).get("language", "") for t in tracks for c in t.clips if c.asset_id} - {""}
    return found.pop() if len(found) == 1 else ""


def sung(p: Project, start: float, end: float, track_id: str | None = None, cancelled: Callable[[], bool] | None = None,
         listen: Callable[..., dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Riascolta le voci a secco fra `start` e `end`: [{text, start, end, sure}] in secondi del progetto."""
    from plak.core import mixdown

    start, end = max(0.0, start), min(end, p.duration)
    if end - start > LONGEST:
        raise HearError(lang.t("Too much at once: {seconds} seconds at most", seconds=f"{LONGEST:g}"))
    if end - start < 0.1 or not (tracks := voices(p, track_id)):
        return []
    dry = [t.model_copy(update={"effects": [], "mute": False, "solo": False, "automation": {k: v for k, v in t.automation.items() if k == "gainDb"}}) for t in tracks]
    audio = mixdown.render(p.model_copy(update={"tracks": dry}), start, end, track_ids=[t.id for t in dry], apply_master=False)
    words = lyrics.exact(audio, tongue(tracks), cancelled, listen or recognise)
    return [{**w, "start": round(w["start"] + start, 3), "end": round(w["end"] + start, 3)} for w in words]


def match(words: list[dict[str, Any]], wanted: str, limit: int = 5) -> list[dict[str, Any]]:
    return lyrics.find([{"words": words}], wanted, limit)


def places(p: Project, wanted: str, track_id: str | None = None, limit: int = 5) -> list[dict[str, Any]]:
    """Dove il testo già letto dice parole simili, nelle voci che si sentono: [{start, end, text, like, trackId}], la più vicina prima."""
    out = []
    for t in voices(p, track_id):
        out += [{**hit, "trackId": t.id} for hit in lyrics.find(lyrics.sheet(p, t.id), wanted, limit)]
    return sorted(out, key=lambda h: (-h["like"], h["start"]))[:limit]


def phrase(p: Project, wanted: str, track_id: str | None = None, cancelled: Callable[[], bool] | None = None,
           listen: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    """Il punto preciso di una frase: prima si cerca nel testo, poi si riascolta lì attorno."""
    found = places(p, wanted, track_id, 1)
    if not found or found[0]["like"] < SAME:
        known = any(lyrics.known(c.asset_id) for t in voices(p, track_id) for c in t.clips if c.asset_id)
        if not known:
            raise HearError(lang.t("The lyrics of this project have not been read yet: `read_lyrics` comes first"))
        raise HearError(lang.t("“{wanted}” is not in the voices that are on. Something similar: “{near}”", wanted=wanted[:80], near=found[0]["text"]) if found else
                        lang.t("“{wanted}” is not in the voices that are on", wanted=wanted[:80]))
    best = found[0]
    near = match(sung(p, best["start"] - 1.5, best["end"] + 1.5, best["trackId"], cancelled, listen), wanted, 1)
    if near and near[0]["like"] >= best["like"] - 0.2:
        return {**near[0], "trackId": best["trackId"], "exact": True}
    return {**best, "exact": False}
