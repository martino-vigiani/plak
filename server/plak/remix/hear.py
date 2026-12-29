"""Le parole com'è adesso il montaggio: dove si dicono davvero, coi bordi presi dal suono."""
from __future__ import annotations

import hashlib
from collections.abc import Callable
from difflib import SequenceMatcher
from typing import Any

import numpy as np

from plak.core import lang
from plak.core.errors import PlakError
from plak.core.models import Project, Track
from plak.music import lyrics

LONGEST = 40.0
CLEAR = 0.65        # a hearing further than this from the known words is tried again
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
         listen: Callable[..., dict[str, Any]] | None = None, wet: bool = False) -> list[dict[str, Any]]:
    """Riascolta le voci a secco fra `start` e `end`: [{text, start, end, sure}] in secondi del progetto. `wet`: with their effects, as they are heard."""
    from plak.core import mixdown

    start, end = max(0.0, start), min(end, p.duration)
    if end - start > LONGEST:
        raise HearError(lang.t("Too much at once: {seconds} seconds at most", seconds=f"{LONGEST:g}"))
    if end - start < 0.1 or not (tracks := voices(p, track_id)):
        return []
    dry = [t.model_copy(update={"mute": False, "solo": False, **({} if wet else {"effects": [], "automation": {k: v for k, v in t.automation.items() if k == "gainDb"}})}) for t in tracks]
    p, ear, language = p.model_copy(update={"tracks": dry}), listen or recognise, tongue(tracks)

    def hear(more: float, whole: bool) -> list[dict[str, Any]]:
        a, b = max(0.0, start - more), min(p.duration, end + more)
        audio = mixdown.render(p, a, b, track_ids=[t.id for t in dry], apply_master=False)
        words = ear(audio, language, cancelled=cancelled)["words"] if whole else lyrics.exact(audio, language, cancelled, ear)
        return [{**w, "start": round(w["start"] + a, 3), "end": round(w["end"] + a, 3)} for w in words if not more or start <= (w["start"] + w["end"]) / 2 + a <= end]

    words = hear(0, False)
    said = {(round(w["start"], 1), w["text"]): w for t in tracks for v in lyrics.sheet(p, t.id) for w in v["words"] if start <= w["start"] and w["end"] <= end}
    known = [said[k] for k in sorted(said)]         # a doubled voice, or its reverb on a track of its own, says the same words once
    like = _like(words, known)
    # Mostly wrong is more often the model than the voice: a pause inside a word splits it in two, or the window starts badly. The same stretch in one
    # breath with a little more around it, then moved, and the best hearing counts.
    for more, whole in ((1.0, True), (0.5, False)) if len(known) > 2 else ():
        if like >= CLEAR:
            break
        again = hear(more, whole)
        if (better := _like(again, known)) > like + 0.1:
            words, like = again, better
    return words


def _like(words: list[dict[str, Any]], known: list[dict[str, Any]]) -> float:
    one, two = (lyrics.bare(" ".join(w["text"] for w in side)) for side in (words, known))
    return SequenceMatcher(None, one, two, autojunk=False).ratio()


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
