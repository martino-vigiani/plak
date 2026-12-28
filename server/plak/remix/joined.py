"""Una voce che finisce una parola e un'altra che attacca subito la sua: «…taglia un dito» / «esco».

I bordi delle due parole si prendono dal suono, la seconda voce resta a tempo (si sposta di movimenti interi, mezzi o quarti) e ciò che
si accavalla si toglie. Il risultato si riascolta su una copia: se non si capisce, sul progetto vero non arriva niente."""
from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from plak.core import lang
from plak.core.errors import PlakError
from plak.core.models import Clip, Project, Track
from plak.music import lyrics

from . import hear
from .seam import song

GAP = 0.03          # il meno che serve perché due parole non si tocchino
STEPS = ((1.0, 0.0, lang.mark("whole beats")), (0.5, 0.35, lang.mark("half beats")), (0.25, 0.7, lang.mark("quarter beats")))     # quanto pesa, in movimenti, stare fuori dal battere


class JoinError(PlakError):
    """L'aggancio non si può fare: il messaggio dice perché."""


def _text(rows: list[dict[str, Any]]) -> str:
    return " ".join(w["text"].strip() for w in rows)


def sources(p: Project, wanted: str, track_id: str | None = None) -> list[dict[str, Any]]:
    """Dove una registrazione cantata dice queste parole, anche se il montaggio non le usa: tempi nel progetto, come se la sua clip fosse intera."""
    out = []
    for t in hear.voices(p, track_id):
        for asset in dict.fromkeys(c.asset_id for c in t.clips if c.asset_id):
            words = (lyrics.known(asset) or {}).get("words", [])
            clips = [c for c in t.clips if c.asset_id == asset]
            for hit in lyrics.find([{"words": words}], wanted, 3) if words else []:
                def away(c: Clip) -> float:
                    x = c.start + hit["start"] * c.stretch - c.offset
                    whole = c.start - 0.1 <= x and x + (hit["end"] - hit["start"]) * c.stretch <= c.start + c.duration + 0.2
                    return 0.0 if whole and not c.muted else 1 + abs(c.start - x)

                # la stessa registrazione può stare in più punti del montaggio: ognuno conta
                for c in [c for c in clips if away(c) == 0] or [min(clips, key=away)]:
                    shift = c.start - c.offset
                    out.append({**hit, "start": round(shift + hit["start"] * c.stretch, 3), "end": round(shift + hit["end"] * c.stretch, 3), "track": t, "clip": c,
                                "used": away(c) == 0, "words": [{**w, "start": shift + w["start"] * c.stretch, "end": shift + w["end"] * c.stretch} for w in words]})
    return sorted(out, key=lambda h: (-h["like"], not h["used"], h["start"]))


def _whole(p: Project, t: Track, c: Clip, start: float, end: float) -> tuple[Project, float, float]:
    """La registrazione di `c` com'è fra `start` e `end` nel tempo del progetto, senza tagli né effetti: (progetto di una clip, zero, durata)."""
    start = max(start, c.start - c.offset)
    clip = c.model_copy(update={"start": 0.0, "offset": c.offset + start - c.start, "duration": end - start, "fade_in": 0.0, "fade_out": 0.0, "gain_db": 0.0, "muted": False})
    track = t.model_copy(update={"clips": [clip], "effects": [], "automation": {}, "gain_db": 0.0, "mute": False, "solo": False})
    return p.model_copy(update={"tracks": [track], "duration": end - start}), start, end - start


def precise(p: Project, hit: dict[str, Any], wanted: str, cancelled: Callable[[], bool] | None, listen: Callable[..., dict[str, Any]] | None) -> dict[str, Any]:
    """Inizio e fine veri di una frase nella registrazione."""
    alone, zero, length = _whole(p, hit["track"], hit["clip"], hit["start"] - 1.5, hit["end"] + 1.5)
    heard = hear.sung(alone, 0, length, None if hit["track"].role == "vocals" else hit["track"].id, cancelled, listen)
    near = hear.match(heard, wanted, 1)
    if near and near[0]["like"] >= hit["like"] - 0.2:
        end = near[0]["end"]
        return {**hit, "start": near[0]["start"] + zero, "end": end + zero, "text": near[0]["text"], "exact": True,
                "next": next((w["start"] + zero for w in heard if w["start"] >= end - 0.02), end + zero + 1)}
    return {**hit, "exact": False, "next": _after(hit["words"], hit["end"])}


def _after(words: list[dict[str, Any]], end: float) -> float:
    """Quando comincia la parola dopo `end`."""
    return next((w["start"] for w in words if w["start"] >= end - 0.02), end + 1)


def _carve(t: Track, spans: list[tuple[float, float]], fade: float) -> list[dict[str, Any]]:
    """Toglie i tratti `spans` (in ordine, staccati fra loro) dalle clip della traccia."""
    ops: list[dict[str, Any]] = []
    for c in t.clips:
        end, at, left = c.start + c.duration, c.start, []
        cuts = [(a, b) for a, b in spans if end > a + 0.005 and c.start < b - 0.005]
        if not cuts:
            continue
        for a, b in [*cuts, (end, end)]:
            if a - at > (0.03 if at == c.start else 0.05):
                left.append((at, min(a, end)))
            at = max(at, b)
        rest = {k: v for k, v in c.json_dict().items() if k not in ("id", "renderAssetId", "renderStatus")}
        if left and left[0][0] == c.start:
            size = left.pop(0)[1] - c.start
            ops.append({"op": "clip.update", "trackId": t.id, "clipId": c.id, "patch": {"duration": round(size, 4), "fadeOut": round(min(fade, size / 2), 4)}})
        else:
            ops.append({"op": "clip.remove", "trackId": t.id, "clipId": c.id})
        for a, b in left:
            more = {} if b == end else {"fadeOut": round(min(fade, (b - a) / 2), 4)}
            ops.append({"op": "clip.add", "trackId": t.id, "clip": {**rest, "start": round(a, 4), "offset": round(c.offset + a - c.start, 4), "duration": round(b - a, 4), "fadeIn": 0.01, **more}})
    return ops


def _band(p: Project, two: dict[str, Any], start: float, stop: float, moved: float, gone: tuple[float, float]) -> tuple[list[dict[str, Any]], list[str], str]:
    """La base della seconda voce la segue, se era allineata a lei: (operazioni, tracce spostate, perché no). `gone`: dove si toglie ciò che si accavalla."""
    c, name = two["clip"], song(two["track"])
    same = lambda k: not k.muted and k.asset_id and abs(k.start - k.offset - c.start + c.offset) < 0.03 and abs(k.stretch - c.stretch) < 1e-6  # noqa: E731
    mine = [t for t in p.tracks if name and song(t) == name and t.kind == "audio"]
    ours = [(t, [k for k in t.clips if same(k) and k.start + k.duration > start + 0.05]) for t in mine if t.role != "vocals"]
    ours = [(t, clips) for t, clips in ours if clips]
    if not ours or abs(moved) < 0.02:
        return [], [], ""
    left = 0.0      # quanto resta, al suo posto di prima, della voce di quel brano
    for t in (t for t in mine if t.role == "vocals"):
        for k in filter(same, t.clips):
            a, b = k.start, k.start + k.duration
            cuts = _joined([gone, *([(start, stop)] if t.id == two["track"].id else [])])
            left += b - a - sum(max(0.0, min(b, y) - max(a, x)) for x, y in cuts)
    if left > 0.5:
        return [], [], lang.t("the same backing also carries other sung parts, which stay where they were")
    ops: list[dict[str, Any]] = []
    for t, clips in ours:
        ids = {k.id for k in clips}
        spots = []
        for k in clips:
            a, b, offset = k.start + moved, k.start + k.duration + moved, k.offset
            more = max(-a, -min(max(0.0, moved), k.offset))     # prima dello zero non si va; se si sposta avanti, dove stava non resta un buco
            a, offset = a + more, offset + more
            if b - a > 0.05:
                spots.append((a, b))
                ops.append({"op": "clip.update", "trackId": t.id, "clipId": k.id, "patch": {"start": round(a, 4), "offset": round(offset, 4), "duration": round(b - a, 4)}})
        ops += _carve(t.model_copy(update={"clips": [k for k in t.clips if k.id not in ids]}), _joined(spots), 0.02)
    return ops, [t.name for t, _ in ours], ""


def plan(p: Project, first: str, then: str, *, until: str = "", breath: float | None = None, voice_first: str | None = None, voice_then: str | None = None, skip: float = 0.0, band: bool = True,
         cancelled: Callable[[], bool] | None = None, listen: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    """{ops, end, start, gap, step, moved, removed, …}: `end` è la fine vera della prima frase, `start` l'attacco nuovo della seconda. `skip`: quanto togliere all'inizio della seconda.
    `band`: la base della seconda voce si sposta con lei."""
    found = sources(p, first, voice_first)
    ones = [h for h in found if h["like"] >= max(hear.SAME, found[0]["like"] - 0.15)]
    if not ones:
        raise JoinError(lang.t("“{words}” is not in the voices that are on: the closest is “{near}”. Read the actual words with `read_lyrics`", words=first[:80], near=found[0]["text"]) if found else
                        lang.t("“{words}” is not in the voices that are on. Read the actual words with `read_lyrics`", words=first[:80]))
    longer: list[dict[str, Any]] = []
    back: float | None = None       # da dove riprende la frase rimessa: lì le altre voci tacciono
    if not (used := [h for h in ones if h["used"]]):
        # tagliata via subito dopo la sua clip: si riprende da lì
        one = min(ones, key=lambda h: abs(h["start"] - h["clip"].start - h["clip"].duration))
        c, t = one["clip"], one["track"]
        stop, end = c.start + c.duration, one["end"] + 0.3
        if not (one["start"] - stop < 3 and one["start"] > c.start and one["end"] > stop) or any(k.id != c.id and k.start < one["end"] and k.start + k.duration > stop + 0.02 for k in t.clips) or c.muted:
            raise JoinError(lang.t("“{words}” is in the recording of {track} but it is cut out right now: put it back in the edit first", words=one["text"], track=t.name))
        back = stop
        patch = {"duration": round(end - c.start, 4), "fadeOut": 0.0}
        longer = [{"op": "clip.update", "trackId": t.id, "clipId": c.id, "patch": patch}]
        c = c.model_copy(update={"duration": patch["duration"], "fade_out": 0.0})
        t = t.model_copy(update={"clips": [c if k.id == c.id else k for k in t.clips]})
        p = p.model_copy(update={"tracks": [t if k.id == t.id else k for k in p.tracks]})
        used = [{**one, "clip": c, "track": t, "used": True}]
    others = sources(p, then, voice_then)
    twos = [h for h in others if h["like"] >= hear.SAME and not (h["track"].id == used[0]["track"].id and abs(h["start"] - used[0]["start"]) < 0.05)]
    if not twos:
        raise JoinError(lang.t("No “{words}” to come in next in the voices that are on: the closest is “{near}”. If it is from another song, bring its vocals into this project first (`remix_songs` or `import_song`)", words=then[:80], near=others[0]["text"]) if others else
                        lang.t("No “{words}” to come in next in the voices that are on. If it is from another song, bring its vocals into this project first (`remix_songs` or `import_song`)", words=then[:80]))
    # la frase è una sola parola? vale quella dell'altra voce, più vicina al passaggio
    best = [h for h in twos if h["like"] >= twos[0]["like"] - 0.05]
    two = min(best, key=lambda h: (h["track"].id == used[0]["track"].id, not h["used"], abs(h["start"] - used[0]["end"])))
    same = [h for h in used if h["like"] >= used[0]["like"] - 0.05]
    one = min(same, key=lambda h: abs(h["end"] - two["start"]))
    one, two = precise(p, one, first, cancelled, listen), precise(p, two, then, cancelled, listen)
    two = {**two, "start": two["start"] + skip}
    beat = 60 / p.bpm
    least = one["end"] + max(GAP, breath or 0.0)

    def place(step: float) -> float:
        size = step * beat
        return two["start"] + math.ceil((least - two["start"]) / size - 1e-6) * size

    if breath is None:
        size, _, how = min(STEPS, key=lambda s: (place(s[0]) - least) / beat + s[1])
    else:
        size, _, how = min(STEPS, key=lambda s: (place(s[0]) - least, -s[0]))
    start = place(size)
    # fin dove canta la seconda: la frase chiesta, o tutto ciò che la sua clip ha già dopo, o fino al primo respiro
    c, moved = two["clip"], start - two["start"]
    if until:
        ends = [h for h in lyrics.find([{"words": [w for w in two["words"] if w["start"] >= two["start"] - 0.05]}], until, 3) if h["like"] >= 0.6]
        if not ends:
            raise JoinError(lang.t("Can’t find “{until}” after “{words}”", until=until[:80], words=two["text"]))
        stop = min(ends, key=lambda h: h["start"])["end"]
        stop += min(0.12, max(0.02, _after(two["words"], stop) - stop - 0.01))
    elif two["used"]:
        stop = c.start + c.duration
        while more := next((k for k in two["track"].clips if k.asset_id == c.asset_id and not k.muted and abs(k.start - stop) < 0.02 and abs(k.start - k.offset - c.start + c.offset) < 0.02), None):
            stop = more.start + more.duration
    else:
        rest = [w for w in two["words"] if w["start"] >= two["start"] - 0.05]
        k = next((i for i, (v, w) in enumerate(zip(rest, rest[1:])) if w["start"] - v["end"] > 0.6), len(rest) - 1)
        stop = rest[k]["end"] + 0.15
    lead = min(0.012, max(0.0, c.offset + two["start"] - c.start))
    new = {**{k: v for k, v in c.json_dict().items() if k not in ("id", "renderAssetId", "renderStatus")}, "name": _text([w for w in two["words"] if two["start"] - 0.05 <= w["start"] < stop][:6]),
           "start": round(start - lead, 4), "offset": round(c.offset + two["start"] - lead - c.start, 4), "duration": round(stop - two["start"] + lead, 4), "fadeIn": round(lead, 4), "muted": False}
    if until:
        new["fadeOut"] = 0.08
    finish = start + stop - two["start"]
    tail = min(0.25, max(0.02, min(start - lead, one["next"]) - one["end"] - 0.01))      # la coda della prima parola, senza toccare ciò che viene dopo
    # la prima voce riprende all'inizio di una parola, mai a metà
    resume = max([finish] + [w["end"] + 0.02 for w in one["words"] if w["start"] + 0.02 < finish < w["end"]])
    ops, removed = [], []
    for t in hear.voices(p):
        cuts: list[tuple[float, float]] = []
        if t.id == one["track"].id:
            cuts.append((one["end"] + tail, resume))
        elif t.id != two["track"].id and any(k.start < finish and k.start + k.duration > start for k in t.clips if not k.muted):
            cuts.append((start - lead, finish))
        if t.id == two["track"].id:
            cuts.append((start - lead, finish))
            if two["used"]:
                cuts.append((two["start"] - lead, stop))        # si sposta, non si ripete
        over = [(back, start - lead)] if back is not None and t.id != one["track"].id else []
        gone = over if t.id == two["track"].id else over + cuts
        if more := _carve(t, _joined(over + cuts), min(tail, 0.12)):
            said = [w for v in lyrics.sheet(p, t.id) for w in v["words"] if any(a <= (w["start"] + w["end"]) / 2 < b for a, b in gone)]
            if said:
                removed.append({"track": t.name, "text": _text(said)[:200]})
        ops += more
    ops.append({"op": "clip.add", "trackId": two["track"].id, "clip": new})
    follow, along, stays = _band(p, two, two["start"] - lead, stop, moved, (start - lead, finish)) if band and two["used"] and not until else ([], [], "")
    ops += follow
    bars = moved / beat / p.time_signature[0]
    return {"ops": longer + ops, "restored": bool(longer), "first": one["text"], "then": two["text"], "end": round(one["end"], 3), "start": round(start, 3), "gap": round(start - one["end"], 3), "moved": round(moved, 3),
            "beats": round(moved / beat, 2), "step": lang.t(how), "stop": round(finish, 3), "removed": removed, "band": along, "stays": stays, "square": abs(bars - round(bars)) < 0.02, "exact": one["exact"] and two["exact"], "tracks": [one["track"].id, two["track"].id]}


def _joined(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for a, b in sorted(s for s in spans if s[1] > s[0]):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def check(p: Project, made: dict[str, Any], cancelled: Callable[[], bool] | None = None, listen: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    """Riascolta il passaggio finito: {ok, heard, gap, why}."""
    words = hear.sung(p, made["end"] - 3.0, made["start"] + 3.0, None, cancelled, listen)
    return follows(words, made["first"], made["then"], made["gap"] + 0.12)


def stuck(made: dict[str, Any], seen: dict[str, Any]) -> float:
    """La coda della parola di prima rimasta attaccata all'inizio della seconda frase («vi-sto la tua tipa»): quanti secondi togliere, 0 se non è quello."""
    if seen["ok"] or len(seen.get("between", "").split()) != 1 or seen["first_between"] < made["start"] - 0.04:
        return 0.0
    more = seen["start"] - made["start"]
    return round(more, 3) if 0.02 < more < 0.35 else 0.0


def follows(words: list[dict[str, Any]], first: str, then: str, within: float) -> dict[str, Any]:
    """Dopo `first` c'è subito `then`? Conta ciò che si sente: [{text, start, end}] in ordine."""
    text = _text(words)
    last, begin = first.split()[-3:], then.split()[:3]
    ones, twos = hear.match(words, " ".join(last), 4), hear.match(words, " ".join(begin), 4)
    best: dict[str, Any] | None = None
    for a in ones:
        for b in twos:
            if min(a["like"], b["like"]) < hear.SAME or b["start"] < a["end"] - 0.15:
                continue
            between = [w for w in words if w["start"] >= a["end"] - 0.02 and w["end"] <= b["start"] + 0.02]
            if len(between) == 1 and between[0]["end"] - between[0]["start"] < 0.07 and b["start"] - between[0]["end"] < 0.02:
                between = []        # un attacco secco, sentito come una paroletta: in così poco non sta nessuna parola
            gap = b["start"] - a["end"]
            row = {"ok": not between and gap <= within, "gap": round(gap, 3), "between": _text(between), "first_between": between[0]["start"] if between else 0.0, "end": a["end"], "start": b["start"]}
            if best is None or (row["ok"], -len(between), -gap) > (best["ok"], -len(best["between"].split()), -best["gap"]):
                best = row
    if best is None:
        lost = first if not any(a["like"] >= hear.SAME for a in ones) else then
        return {"ok": False, "heard": text, "gap": None, "why": lang.t("played back, “{words}” cannot be made out", words=lost)}
    why = "" if best["ok"] else lang.t("there is “{between}” between the two words", between=best["between"]) if best["between"] else lang.t("{gap} s go by between the two words", gap=f"{best['gap']:.2f}")
    return {**best, "heard": text, "why": why}


def pairs(p: Project, limit: int = 10) -> list[dict[str, Any]]:
    """Versi delle due voci che finiscono in rima, o la seconda ripete la parola con cui l'altra chiude."""
    voices = hear.voices(p)
    out = []
    for a in voices:
        for b in voices:
            if a.id != b.id:
                out += [{**r, "a": a.name, "b": b.name} for r in lyrics.rhymes(lyrics.sheet(p, a.id), lyrics.sheet(p, b.id))]
    seen: set[tuple[str, float]] = set()
    fresh = []
    for r in out:       # ogni verso una volta sola: dieci coppie diverse, non dieci volte la stessa
        keys = {(r["a"], r["first"]["start"]), (r["b"], r["second"]["start"])}
        if not keys & seen:
            fresh.append(r)
            seen |= keys
    return fresh[:limit]
