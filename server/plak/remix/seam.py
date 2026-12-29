"""Verifica di un passaggio: rilegge ciò che si sente davvero attorno a un punto e dice cosa non torna.

Parole tagliate, voci accavallate, buchi, colpi fuori tempo; poi fa riascoltare le sole voci e confronta il testo.
Si misura sull'audio reso, non solo sulla posizione delle clip. Tutti i tempi sono secondi del progetto.
"""
from __future__ import annotations

import difflib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from plak.core import lang
from plak.core.models import SAMPLE_RATE, Clip, Project, Track
from plak.music import listen_timing as timing
from plak.music import lyrics, onsets
from plak.music.listen_project import _is_percussion

HOP = SAMPLE_RATE // 100        # 10 ms
DROP = 4.0                      # dB: the backing losing this much under an entrance is heard as a hole
CLEAR = 0.6                     # a hearing further than this from the words is tried again
GONE = 0.35                     # sotto -9 dB rispetto al resto della voce una sillaba non si capisce più
RANK = {"grave": 0, "media": 1, "lieve": 2}
STEPS = ("lieve", "media", "grave")
# quanti difetti di ogni peso, al singolare e al plurale
COUNTS = {"grave": (lang.mark("{n} serious##one"), lang.mark("{n} serious##many")), "media": (lang.mark("{n} moderate##one"), lang.mark("{n} moderate##many")),
          "lieve": (lang.mark("{n} minor##one"), lang.mark("{n} minor##many"))}

Render = Callable[..., np.ndarray]


@dataclass(eq=False)
class Word:
    text: str
    start: float
    end: float
    piece: Piece
    heard: bool = False         # se ne sente abbastanza da contarla nel testo
    fault: dict[str, Any] | None = None

    @property
    def stop(self) -> float:
        return min(self.end, self.piece.end)


@dataclass(eq=False)
class Piece:
    """Un tratto continuo della stessa registrazione: le clip divise ma attaccate sono una cosa sola."""
    track: Track
    clips: list[Clip]
    words: list[Word] = field(default_factory=list)
    first: float = 0.0          # da dove partono `dry` e `whole`
    dry: np.ndarray | None = None       # livello che si sente, senza eco né riverbero
    whole: np.ndarray | None = None     # livello della stessa voce se non fosse mai tagliata

    @property
    def start(self) -> float:
        return self.clips[0].start

    @property
    def end(self) -> float:
        return max(c.start + c.duration for c in self.clips)

    @property
    def who(self) -> str:
        return song(self.track) or self.track.name

    def cut(self, level: np.ndarray, a: float, b: float) -> np.ndarray:
        i, j = round((a - self.first) * 100), round((b - self.first) * 100)
        return level[max(0, i):max(0, j)]


def song(t: Track) -> str:
    """Il brano da cui viene una traccia di un remix («Voce · Old Fashion»), vuoto se non è un remix."""
    return t.name.split(" · ", 1)[1].strip() if " · " in t.name else ""


def audible(p: Project) -> list[Track]:
    solo = any(t.solo for t in p.tracks)
    return [t for t in p.tracks if t.clips and not t.mute and (t.solo or not solo)]


def assets(p: Project, at: float, around: float) -> list[str]:
    """Le registrazioni cantate attorno al punto: servono le loro parole."""
    return list(dict.fromkeys(c.asset_id for t in audible(p) if t.kind == "audio" and t.role == "vocals" for c in t.clips
                              if c.asset_id and not c.muted and c.start < at + around and c.start + c.duration > at - around))


def meeting(p: Project) -> float | None:
    """Dove si incontrano i due brani di un remix: l'ingresso del secondo a ritmo, basso o voce, sull'inizio di sezione se è lì."""
    begins: dict[str, float] = {}
    for t in audible(p):
        if (name := song(t)) and t.role in ("drums", "bass", "vocals"):
            begins[name] = min([begins.get(name, np.inf), *(c.start for c in t.clips if not c.muted)])
    if len(begins) < 2:
        return None
    at = max(begins.values())
    bar = 60 / p.bpm * p.time_signature[0]
    near = min((s.start for s in p.sections if s.start > 0), key=lambda s: abs(s - at), default=at)
    return round(near if abs(near - at) <= bar else at, 3)


def inspect(p: Project, at: float, around: float, render: Render, recognise: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    """`render` è `mixdown.render`, `recognise` è `lyrics.recognise` (senza, il testo non si rilegge)."""
    lo, hi = max(0.0, at - around), min(p.duration, at + around)
    if hi - lo < 0.5:
        raise ValueError(lang.t("The point is outside the song"))
    pieces = [q for t in audible(p) if t.kind == "audio" and t.role == "vocals" for q in _pieces(t)]
    near = [q for q in pieces if q.end > lo and q.start < hi]
    for q in near:
        _measure(p, q, lo, hi, render)
    faults = [*_words(near, lo, hi), *_overlaps(near, lo, hi), *_holes(p, pieces, lo, hi, render), *_bass(p, pieces, lo, hi, render), *_backing(p, pieces, lo, hi, render), *_drums(p, at, lo, hi, render)]
    notes = []
    if swap := _swap(p, pieces, at):
        notes.append(swap["text"])
        if swap["gap"] > max(6.0, 2 * _bar(p)):
            faults.append(_fault("attesa", "lieve", swap["start"], swap["end"], lang.t("{seconds} s go by with nobody singing", seconds=_n(swap["gap"])),
                                 lang.t("bring the second voice in earlier, or remove a few bars")))
    notes += _phrases(near, lo, hi)
    unread = [q.who for q in near if not q.words and lyrics.known(q.clips[0].asset_id or "") is None]
    if unread:
        notes.append(lang.t("lyrics not read yet: {voices}", voices=", ".join(dict.fromkeys(unread))))
    out: dict[str, Any] = {"at": round(at, 3), "start": round(lo, 3), "end": round(hi, 3), "reading": None}
    if recognise and near:
        out["reading"], extra = _read(p, near, lo, hi, render, recognise, faults)
        faults += extra
    for f in faults:
        f.pop("scrap", None)
    faults.sort(key=lambda f: (RANK[f["severity"]], f["start"]))
    return {**out, "verdict": _verdict(faults), "faults": faults, "notes": notes}


def _fault(kind: str, severity: str, start: float, end: float, text: str, remedy: str, **more: Any) -> dict[str, Any]:
    return {"kind": kind, "severity": severity, "start": round(start, 2), "end": round(end, 2), "text": text, "remedy": remedy, **more}


def _verdict(faults: list[dict[str, Any]]) -> str:
    if not faults:
        return lang.t("The transition holds up: no faults")
    count = [(n, s) for s in RANK if (n := sum(f["severity"] == s for f in faults))]
    return lang.t("Faults: {list}", list=", ".join(lang.t(COUNTS[s][n > 1], n=n) for n, s in count))


def _n(value: float) -> str:
    return lang.number(value, 2)


def _bar(p: Project) -> float:
    return 60 / p.bpm * p.time_signature[0]


def _level(audio: np.ndarray, hop: int = HOP) -> np.ndarray:
    n = len(audio) // hop
    return np.sqrt(np.mean(audio[:n * hop].reshape(n, -1).astype(np.float64) ** 2, axis=1)) if n else np.zeros(0)


def _runs(mask: np.ndarray, join: int = 0) -> list[tuple[int, int]]:
    """Tratti accesi [a, b), uniti se fra l'uno e l'altro ci sono al massimo `join` caselle."""
    out: list[list[int]] = []
    for i in np.flatnonzero(mask):
        if out and i - out[-1][1] <= join:
            out[-1][1] = int(i) + 1
        else:
            out.append([int(i), int(i) + 1])
    return [(a, b) for a, b in out]


# --- voci ---

def _pieces(t: Track) -> list[Piece]:
    out: list[Piece] = []
    for c in sorted((c for c in t.clips if not c.muted and c.asset_id), key=lambda c: c.start):
        last = out[-1].clips[-1] if out else None
        if last and (last.asset_id, last.stretch, last.transpose) == (c.asset_id, c.stretch, c.transpose) \
                and c.start - last.start - last.duration < 0.02 and abs((c.start - c.offset) - (last.start - last.offset)) < 0.02:
            out[-1].clips.append(c)
        else:
            out.append(Piece(t, [c]))
    for q in out:
        c = q.clips[0]
        for w in (lyrics.known(c.asset_id) or {}).get("words", []):
            start, end = (c.start + w[k] * c.stretch - c.offset for k in ("start", "end"))
            if end > q.start - 0.15 and start < q.end + 0.15:
                q.words.append(Word(w["text"], start, end, q))
    return out


def _measure(p: Project, q: Piece, lo: float, hi: float, render: Render) -> None:
    """La voce com'è e come sarebbe intera, un secondo oltre i suoi bordi: la differenza è ciò che il montaggio toglie."""
    a, b = max(0.0, lo - 1, q.start - 1), min(hi + 1, q.end + 1)
    c = q.clips[0]
    before = min(1.0, max(0.0, c.offset), c.start)
    entire = c.model_copy(update={"start": c.start - before, "offset": c.offset - before, "duration": q.end - c.start + before + 1, "fade_in": 0.0, "fade_out": 0.0,
                                  "gain_db": max(k.gain_db for k in q.clips)})
    lane = {k: v for k, v in q.track.automation.items() if k == "gainDb"}

    def level(clips: list[Clip], automation: dict[str, Any]) -> np.ndarray:
        t = q.track.model_copy(update={"clips": clips, "effects": [], "automation": automation, "mute": False, "solo": False})
        return _level(render(p.model_copy(update={"tracks": [t], "duration": max(p.duration, b)}), a, b, track_ids=[t.id], apply_master=False))

    q.first, q.dry, q.whole = a, level(q.clips, lane), level([entire], {})


def _words(near: list[Piece], lo: float, hi: float) -> list[dict[str, Any]]:
    out = []
    for q in near:
        ratio = np.where(q.whole > 1e-5, q.dry / np.maximum(q.whole, 1e-5), 0)
        strong = q.whole > 0.1 * np.percentile(q.whole, 95)
        cuts = []
        for w in q.words:
            if w.end <= lo or w.start >= hi:
                continue
            whole, dry = q.cut(q.whole, w.start, w.end), q.cut(q.dry, w.start, w.end)
            if not len(whole) or whole.max() < 1e-4:
                continue
            i = max(0, round((w.start - q.first) * 100))
            around = slice(max(0, i - 75), i + len(whole) + 75)
            usual = np.percentile(ratio[around][strong[around]], 90) if strong[around].any() else 0
            loud = whole > 0.15 * whole.max()
            lost = dry < GONE * usual * whole
            kept_s, lost_s = float((loud & ~lost).sum()) / 100, float((loud & lost).sum()) / 100
            if usual < 1e-3 or kept_s < 0.05 or dry.max() < 10 ** (-50 / 20):
                continue        # non si sente affatto: nessuno si accorge che manca
            part = float((whole[lost] ** 2).sum() / (whole ** 2).sum())
            part = max(part, lost_s / (kept_s + lost_s))
            w.heard = part < 0.5
            if lost_s < 0.06 or part < 0.2:
                continue
            at = np.arange(len(whole))
            side = np.sign(at[loud & lost].mean() - at[loud & ~lost].mean())
            holes = [r for r in _runs(lost) if r[0] > 2 and r[1] < len(lost) - 2]
            where = "in mezzo" if holes and not lost[0] and not lost[-1] else "la fine" if side > 0 else "l'inizio"  # it
            named = {"word": _plain(w.text), "voice": q.who, "total": _n(lost_s + kept_s)}
            if part > 0.7 and where != "in mezzo":  # it
                said = (lang.t("only the start of “{word}” ({voice}) is left: {kept} s out of {total}", kept=_n(kept_s), **named) if side > 0 else
                        lang.t("only the end of “{word}” ({voice}) is left: {kept} s out of {total}", kept=_n(kept_s), **named))
            else:
                text = (lang.mark("“{word}” ({voice}) drops out in the middle: {lost} s of {total} missing") if where == "in mezzo" else  # it
                        lang.mark("“{word}” ({voice}) loses its end: {lost} s of {total} missing") if side > 0 else
                        lang.mark("“{word}” ({voice}) loses its start: {lost} s of {total} missing"))
                said = lang.t(text, lost=_n(lost_s), **named)
            scrap = side < 0 and kept_s <= 0.2 and part > 0.7     # la coda della parola prima: sporca l'attacco, ma alla frase non manca niente
            severity = "lieve" if scrap or part < 0.3 else "grave" if part >= 0.5 else "media"
            edge = w.start + (np.flatnonzero(loud & lost)[0 if side > 0 else -1] + (side < 0)) / 100
            fix = (lang.t("shorten the clip by {seconds} s", seconds=_n(kept_s)) if scrap else lang.t("extend the clip to take in the whole word") if part < 0.5 else
                   lang.t("remove the leftover too, or extend the clip to take in the whole word"))
            w.fault = _fault("parola", severity, edge, edge, said, fix, word=_plain(w.text), voice=q.who, lost=round(lost_s, 2), side=where, scrap=scrap)
            cuts.append(w.fault)
        for edge, sign in ((q.start, 1), (q.end, -1)):
            if lo < edge < hi and not any(abs(f["start"] - edge) < 0.25 for f in cuts) and (f := _tight(q, edge, sign)):
                cuts.append(f)
        out += cuts
    return out


def _tight(q: Piece, edge: float, sign: int) -> dict[str, Any] | None:
    """Il bordo cade senza respiro, a voce accesa: i tempi delle parole sono esatti a un decimo, la vicina può averci rimesso l'attacco."""
    def room(w: Word) -> float:
        return (w.start - edge) if sign > 0 else (edge - w.end)      # quanto spazio c'è fra il bordo e la parola

    w = min((w for w in q.words if -0.12 < room(w) < 0.05), key=lambda w: abs(room(w)), default=None)
    if w is None:
        return None
    a, b = sorted((edge - sign * 0.1, edge + sign * 0.03))
    crossing, own = q.cut(q.whole, a, b), q.cut(q.whole, w.start, w.end)
    if not len(own) or not len(crossing) or crossing.min() < 0.06 * own.max() or q.cut(q.dry, w.start, w.end).max(initial=0) < 10 ** (-50 / 20):
        return None
    named = {"word": _plain(w.text), "voice": q.who}
    said = (lang.t("the cut lands on live voice next to “{word}” ({voice}): its start may be missing", **named) if sign > 0 else
            lang.t("the cut lands on live voice next to “{word}” ({voice}): its end may be missing", **named))
    fix = lang.t("move the edge about a tenth of a second earlier") if sign > 0 else lang.t("move the edge about a tenth of a second later")
    w.fault = _fault("parola", "lieve", edge, edge, said, fix, word=_plain(w.text), voice=q.who, lost=0.0,
                     side="l'inizio" if sign > 0 else "la fine", scrap=False)  # it
    return w.fault


def _phrases(near: list[Piece], lo: float, hi: float) -> list[str]:
    """Le frasi che il montaggio ferma o prende a metà: se il senso regge lo giudica chi legge."""
    out = []
    for q in near:
        source = (lyrics.known(q.clips[0].asset_id or "") or {}).get("words", [])
        c = q.clips[0]
        inside = [i for i, w in enumerate(source) if q.start - 0.05 <= c.start + (w["start"] + w["end"]) / 2 * c.stretch - c.offset <= q.end + 0.05]
        if not inside:
            continue
        a, b = inside[0], inside[-1]
        if lo < q.end < hi:
            rest = [w["text"] for w in source[b + 1:b + 7] if w.get("row") == source[b].get("row")]
            if rest:
                out.append(lang.t("{voice} stops at “{word}” but the line went on: “{rest}”", voice=q.who, word=_plain(source[b]["text"]), rest=_plain(" ".join(rest))))
        if lo < q.start < hi:
            rest = [w["text"] for w in source[max(0, a - 6):a] if w.get("row") == source[a].get("row")]
            if rest:
                out.append(lang.t("{voice} comes back at “{word}” mid-line; before it was: “{rest}”", voice=q.who, word=_plain(source[a]["text"]), rest=_plain(" ".join(rest))))
    return out


def _plain(text: str) -> str:
    return text.strip(" ,.;:!?\"«»")


def _overlaps(near: list[Piece], lo: float, hi: float) -> list[dict[str, Any]]:
    n = round((hi - lo) * 100)

    def spoken(q: Piece) -> np.ndarray:
        """Livello della voce solo mentre dice parole (l'eco non c'è già più, i respiri nemmeno)."""
        out = np.zeros(n)
        level = q.cut(q.dry, lo, hi) if q.first <= lo else np.concatenate([np.zeros(round((q.first - lo) * 100)), q.dry])
        out[:min(n, len(level))] = level[:n]
        if q.words:
            mask = np.zeros(n, bool)
            for w in q.words:
                mask[max(0, round((w.start - lo) * 100)):max(0, round((w.end - lo) * 100))] = True
            out[~mask] = 0
        out[out < max(10 ** (-50 / 20), 0.1 * np.percentile(q.dry, 95))] = 0
        return out

    levels = [spoken(q) for q in near]
    out = []
    for i, a in enumerate(near):
        for j in range(i + 1, len(near)):
            b = near[j]
            if a.track.id == b.track.id and a.clips[0].asset_id == b.clips[0].asset_id:
                continue
            x, y = levels[i], levels[j]
            both = (x > 0) & (y > 0) & (x < 5 * y) & (y < 5 * x)      # entro 14 dB: più sotto è uno sfondo
            for s, e in _runs(both, 25):
                time = both[s:e].sum() / 100
                if time < 0.2:
                    continue
                start, end = lo + s / 100, lo + e / 100
                one, two = (" ".join(_plain(w.text) for w in q.words if w.end > start + 0.05 and w.start < end - 0.05) for q in (a, b))
                if one and difflib.SequenceMatcher(None, lyrics.bare(one), lyrics.bare(two)).ratio() > 0.8:
                    continue    # la stessa frase in due voci è un raddoppio
                said = (lang.t("“{one}” ({first}) and “{two}” ({second})", one=_cut(one), first=a.who, two=_cut(two), second=b.who) if one and two else
                        lang.t("{first} and {second}", first=a.who, second=b.who))
                out.append(_fault("accavallate", "lieve" if time < 0.5 else "media" if time < 1.5 else "grave", start, end,
                                  lang.t("two voices at once for {seconds} s: {voices}", seconds=_n(time), voices=said),
                                  lang.t("end the first voice earlier, move the second, or turn one down by at least 10 dB (if it is meant as a choir, leave it)")))
    return out


def _cut(text: str, limit: int = 60) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _swap(p: Project, pieces: list[Piece], at: float) -> dict[str, Any] | None:
    """Il cambio di voce più vicino al punto: ultima parola dell'una, prima dell'altra."""
    said = sorted((w for q in pieces for w in q.words if q.start - 0.05 <= (w.start + w.end) / 2 <= q.end + 0.05), key=lambda w: w.start)
    turns = [(a, b) for a, b in zip(said, said[1:]) if a.piece.clips[0].asset_id != b.piece.clips[0].asset_id]
    if not turns:
        return None
    a, b = min(turns, key=lambda t: min(abs(t[0].end - at), abs(t[1].start - at)))
    end = min(a.end, a.piece.end)
    start = max(b.start, b.piece.start)
    if min(abs(end - at), abs(start - at)) > 20:
        return None
    gap = max(0.0, start - end)
    return {"gap": gap, "start": end, "end": start, "text": lang.t("{gap} s between “{one}” ({first}) and “{two}” ({second}) ({beats} beats)", gap=_n(gap), one=_plain(a.text), first=a.piece.who,
                                                                 two=_plain(b.text), second=b.piece.who, beats=_n(round(gap / (60 / p.bpm), 1)))}


# --- buchi ---

def _said(pieces: list[Piece]) -> list[tuple[float, float, Piece]]:
    """(start, end, piece) of each sung word, or of the whole piece if its lyrics are not known."""
    return sorted(((max(w.start, q.start), min(w.end, q.end), q) for q in pieces for w in (q.words or [Word("", q.start, q.end, q)]) if q.start <= (w.start + w.end) / 2 <= q.end), key=lambda s: s[0])


def _entrances(p: Project, pieces: list[Piece], lo: float, hi: float) -> list[tuple[float, str]]:
    """(when, who) each time a voice starts singing after at least a bar without it."""
    said, out = _said(pieces), []
    for i, (start, _, q) in enumerate(said):
        if lo <= start <= hi and start - max((s[1] for s in said[:i] if s[2].clips[0].asset_id == q.clips[0].asset_id), default=-np.inf) > _bar(p):
            out.append((start, q.who))
    return out


def _backing(p: Project, pieces: list[Piece], lo: float, hi: float, render: Render) -> list[dict[str, Any]]:
    """The whole backing that drops when a voice comes in: the first 4 bars against the bar before. Only where the backing was cut or its volume drawn: a verse
    quieter than the chorus before it, in the same recording, is how the song goes."""
    band = [t for t in audible(p) if not any(t is q.track for q in pieces)]
    marks = [x for t in band for x in (*(x for c in t.clips if not c.muted for x in (c.start, c.start + c.duration)), *(k.time for k in t.automation.get("gainDb", [])))]
    bar, out = _bar(p), []
    # past the last backing the song is ending, unless they sing on for long
    ending = bool(marks) and max((e for _, e, _ in _said(pieces)), default=0) - max(marks) <= 4 * bar
    for at, who in _entrances(p, pieces, lo, hi):
        end = at + 4 * bar
        if at < bar or not marks or ending and max(marks) < end or out and at < out[-1]["end"]:
            continue
        level = _level(render(p, at - bar, end, track_ids=[t.id for t in band], apply_master=False), HOP * 10) ** 2
        size = max(1, round(bar * 10))
        bars = [10 * np.log10(np.mean(x) + 1e-10) for x in (level[i:i + size] for i in range(0, len(level), size)) if len(x) >= size / 2]
        if len(bars) < 2 or bars[0] < -45:
            continue
        low = [i for i, x in enumerate(bars[1:]) if bars[0] - x > DROP]
        if low and any(abs(x - at - low[0] * bar) < bar for x in marks):
            deep, last = bars[0] - min(bars[1:]), low[-1] + 1
            out.append(_fault("base", "grave" if deep > (6 if len(low) > 2 else 9) else "media", at + low[0] * bar, at + last * bar,
                              lang.t("when “{voice}” comes in the whole backing drops by {db} dB compared with the bar before", voice=who, db=round(deep)),
                              lang.t("start the drums and bass of the new part together with the voice, or let the old ones play on until they do")))
    return out


def _holes(p: Project, pieces: list[Piece], lo: float, hi: float, render: Render) -> list[dict[str, Any]]:
    a, b = max(0.0, lo - 5), min(p.duration, hi + 5)
    level = _level(render(p, a, b, apply_master=True), HOP * 5)      # 50 ms
    out = []

    def meant(start: float, end: float) -> bool:
        """The one void before a drop: a beat, and a section begins where the sound is back. A longer one may be a mistake, and is told."""
        return end - start <= 1.25 * 60 / p.bpm and any(start + 0.1 < s.start < end + 30 / p.bpm for s in p.sections)
    quiet = [(s, e) for s, e in _runs(level < 10 ** (-50 / 20)) if e - s >= 6 and s > 0 and e < len(level)]
    sizes = [e - s for s, e in quiet]
    for s, e in quiet:
        start, end = a + s / 20, a + e / 20
        if sum(k > 0.6 * (e - s) for k in sizes) > 3:
            continue        # un tratto rado (sola batteria, colpi staccati) tace di continuo: è il suo modo di suonare
        if end > lo and start < hi:
            out.append(_fault("buco", "lieve" if meant(start, end) else "grave" if e - s >= 20 else "media", start, end, lang.t("complete silence for {seconds} s", seconds=_n((e - s) / 20)),
                              lang.t("move the clips closer or cover the gap with a tail, unless the pause is on purpose") if end - start <= _bar(p) and not _entrances(p, pieces, start + 0.05, end - 0.05) else
                              lang.t("move the clips closer or cover the gap with a tail")))
    # il calo si giudica su un movimento intero, sennò lo spazio fra due colpi sembrerebbe un buco
    beat = max(4, round(60 / p.bpm * 20))
    if len(level) < 4 * beat:
        return out
    db = 10 * np.log10(np.convolve(level ** 2, np.ones(beat) / beat, "same") + 1e-9)
    side = max(2 * beat, 60)
    low = np.zeros(len(db), bool)
    for i in range(beat, len(db) - beat):
        before, after = db[max(0, i - side - beat):i - beat // 2], db[i + beat // 2:i + side + beat]
        low[i] = db[i] < min(np.median(before), np.median(after)) - 9
    for s, e in _runs(low, 2):
        start, end = a + s / 20, a + e / 20
        if (e - s) / 20 > 6 or end <= lo or start >= hi or any(f["start"] < end + 0.5 and f["end"] > start - 0.5 for f in out):
            continue
        drop = min(np.median(db[max(0, s - side):s]), np.median(db[e:e + side])) - db[s:e].min()
        out.append(_fault("buco", "media" if drop > 14 and not meant(start, end) else "lieve", start, end, lang.t("the level drops {db} dB and then comes back", db=round(drop)),
                          lang.t("bring in what comes next sooner, or extend what is ending")))
    return out


def _bass(p: Project, pieces: list[Piece], lo: float, hi: float, render: Render) -> list[dict[str, Any]]:
    """Il basso che sparisce per più di una battuta proprio dove cambiano le clip. Una pausa dentro la stessa registrazione è del brano."""
    basses = [t for t in audible(p) if t.role == "bass"]
    a, b, bar = max(0.0, lo - 8), min(p.duration, hi + 8), _bar(p)
    if not basses:
        return []
    x = _level(render(p, a, b, track_ids=[t.id for t in basses], apply_master=False), HOP * 10)
    if not len(x) or x.max() < 10 ** (-45 / 20):
        return []
    on = _runs(x > max(10 ** (-50 / 20), 0.06 * np.percentile(x, 95)), 2)
    edges = [t for k in basses for c in k.clips if not c.muted for t in (c.start, c.start + c.duration)]
    out = []
    for (_, s), (e, _) in zip(on, on[1:]):
        start, end = a + s / 10, a + e / 10
        if end - start > bar * 1.1 and end > lo and start < hi and any(start - 0.3 <= t <= end + 0.3 for t in edges):
            said = lang.t("the bass is missing for {seconds} s ({bars} bars)", seconds=_n(round(end - start, 1)), bars=_n(round((end - start) / bar, 1)))
            enters = next((who for _, who in _entrances(p, pieces, start - 0.3, end - 0.5)), None)
            out.append(_fault("buco", "grave" if enters else "media", start, end, lang.t("{fault}, right where “{voice}” starts singing", fault=said, voice=enters) if enters else said,
                              lang.t("extend the bass that is ending, or start the other one where it is already playing")))
    return out


# --- colpi ---

def _drummers(p: Project) -> dict[str, list[Track]]:
    """Chi suona la batteria: i pezzi separati (cassa, rullante…) dello stesso brano sono un batterista solo."""
    out: dict[str, list[Track]] = {}
    for t in audible(p):
        if t.role != "fx" and _is_percussion(t):
            out.setdefault(song(t) or (t.name if t.role == "drums" or t.kind == "midi" else lang.t("drums##drummer")), []).append(t)
    return out


def _hits(p: Project, tracks: list[Track], a: float, b: float, render: Render) -> tuple[np.ndarray, float]:
    """(istanti dei colpi forti, livello del più forte)."""
    if b - a < 1 or not any(c.start < b and c.start + c.duration > a for t in tracks for c in t.clips if not c.muted):
        return np.zeros(0), 0.0
    audio = render(p, a, b, track_ids=[t.id for t in tracks], apply_master=False)
    times = timing.attack_times(onsets.mono(audio))
    peak = np.abs(audio).max(1)
    force = np.array([peak[int(t * SAMPLE_RATE):int((t + 0.04) * SAMPLE_RATE)].max(initial=0) for t in times])
    if not len(times):
        return np.zeros(0), 0.0
    top = float(np.percentile(force, 90))
    return times[force > 0.25 * top] + a, top


def _drums(p: Project, at: float, lo: float, hi: float, render: Render) -> list[dict[str, Any]]:
    """Solo i colpi vicini ai movimenti: swing e terzine spostano quelli in mezzo, che qui non si giudicano."""
    lines = np.asarray([b for b in p.beats if lo - 25 < b < hi + 25]) if len(p.beats) > 3 else np.arange(int(p.duration * p.bpm / 60) + 2) * 60 / p.bpm
    if len(lines) < 4:
        return []
    reach = min(0.09, 60 / p.bpm / 8)
    bands = []
    for name, tracks in _drummers(p).items():
        times, force = _hits(p, tracks, lo, hi, render)
        if force > 10 ** (-40 / 20):
            bands.append((name, tracks, _near(times, lines, reach), force))
    out = []
    for i, (one, _, x, fx) in enumerate(bands):
        for two, _, y, fy in bands[i + 1:]:
            same = sorted(x.keys() & y.keys())
            double = [(k, y[k] - x[k]) for k in same if 0.025 <= abs(y[k] - x[k]) <= 0.09]
            if not double or max(fx, fy) > 4 * min(fx, fy) or (len(double) < 2 and abs(lines[double[0][0]] - at) > 60 / p.bpm) or len(double) < 0.3 * len(same):
                continue
            late = float(np.median([d for _, d in double]))
            count = lang.t("{count} doubled hits out of {total}", count=len(double), total=len(same)) if len(double) > 1 else lang.t("one doubled hit")
            first, second = (one, two) if late > 0 else (two, one)
            out.append(_fault("colpi", "lieve" if len(double) < 2 else "grave" if len(double) > 0.6 * len(same) and len(double) > 3 else "media",
                              lines[double[0][0]], lines[double[-1][0]], lang.t("{hits}: the drums in {second} land {ms} ms after those in {first}", hits=count, second=second, ms=round(abs(late) * 1000), first=first),
                              lang.t("move the drums in {name} back {ms} ms, or keep only one set", name=second, ms=round(abs(late) * 1000)), ms=round(abs(late) * 1000)))
    steady = {}
    for name, tracks, x, _ in bands:
        if (here := _offset(x, lines)) is None:
            continue
        steady[name] = here
        far = {}
        for a, b in ((max(0.0, lo - 20), lo - 4), (hi + 4, min(p.duration, hi + 20))):
            far |= _near(_hits(p, tracks, a, b, render)[0], lines, reach)
        usual = _offset(far, lines)
        if usual is not None and abs(here - usual) > 0.025:
            by = round((here - usual) * 1000)
            said = (lang.t("here the drums in {name} are {ms} ms late compared with the rest of the song", name=name, ms=abs(by)) if by > 0 else
                    lang.t("here the drums in {name} are {ms} ms early compared with the rest of the song", name=name, ms=abs(by)))
            fix = lang.t("move them back {ms} ms in this stretch", ms=abs(by)) if by > 0 else lang.t("move them forward {ms} ms in this stretch", ms=abs(by))
            out.append(_fault("colpi", "media", lo, hi, said, fix, ms=abs(by)))
    if len(steady) == 2 and not any(f["kind"] == "colpi" for f in out):
        (one, x), (two, y) = steady.items()
        if abs(y - x) > 0.025:
            ms = round(abs(y - x) * 1000)
            said = (lang.t("the timing jumps: on the grid, the drums in {two} sit {ms} ms after those in {one}", two=two, ms=ms, one=one) if y > x else
                    lang.t("the timing jumps: on the grid, the drums in {two} sit {ms} ms before those in {one}", two=two, ms=ms, one=one))
            out.append(_fault("colpi", "media", at, at, said, lang.t("move the tracks of {name} by {ms} ms", name=two, ms=ms), ms=ms))
    return out


def _near(times: np.ndarray, lines: np.ndarray, reach: float) -> dict[int, float]:
    """Per ogni movimento il colpo più vicino, se è abbastanza vicino da essere il suo."""
    out: dict[int, float] = {}
    for t in times:
        k = int(np.argmin(np.abs(lines - t)))
        if abs(lines[k] - t) <= reach and (k not in out or abs(out[k] - lines[k]) > abs(t - lines[k])):
            out[k] = float(t)
    return out


def _offset(found: dict[int, float], lines: np.ndarray) -> float | None:
    """Di quanto i colpi stanno dopo la griglia, se sono abbastanza e d'accordo fra loro."""
    off = np.array([t - lines[k] for k, t in found.items()])
    if len(off) < 4 or np.median(np.abs(off - np.median(off))) > 0.015:
        return None
    return float(np.median(off))


# --- rilettura ---

def _read(p: Project, near: list[Piece], lo: float, hi: float, render: Render, recognise: Callable[..., dict[str, Any]],
          faults: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Le sole voci come si sentono, riascoltate da capo; il testo atteso è quello delle registrazioni di partenza.

    Corregge il peso dei `faults` sulle parole e restituisce (rilettura, difetti nuovi)."""
    said = sorted((w for q in near for w in q.words if w.heard or (w.fault and not w.fault["scrap"])), key=lambda w: w.start)
    # si parte e si finisce a inizio e fine parola, o la prima risulterebbe tagliata dalla verifica stessa
    said = [w for w in said if w.start >= lo and w.end <= hi]
    a, b = (max(0.0, said[0].start - 0.1), min(p.duration, said[-1].end + 0.15)) if said else (lo, hi)
    spoken = {q.track.id: (lyrics.known(q.clips[0].asset_id or "") or {}).get("language", "") for q in near}
    turns = [(v, w) for v, w in zip(said, said[1:]) if v.piece.track.id != w.piece.track.id]
    # fra due voci che non si toccano si mette una pausa: tenute insieme dall'eco, il modello si ferma alla prima
    pauses = [(end, w.start) for v, w in turns if w.start - (end := max(x.stop for x in said if x.start <= v.start)) > 0.3]

    def listen(tracks: list[Track], more: float = 0.0) -> list[dict[str, Any]]:
        # each voice in its own language: read as one, the second would come back translated into the first
        by = {tongue: [t for t in tracks if spoken[t.id] == tongue] for tongue in dict.fromkeys(spoken[t.id] for t in tracks)}
        got = [w for tongue, own in by.items() for w in hear(own, tongue, more)]
        return sorted(got, key=lambda w: w["start"]) if len(by) > 1 else got

    def hear(tracks: list[Track], tongue: str, more: float) -> list[dict[str, Any]]:
        q, first = p.model_copy(update={"tracks": tracks}), max(0.0, a - more)
        audio = _spaced(render(q, first, min(p.duration, b + more), track_ids=[t.id for t in tracks], apply_master=False), [min(end + 0.6, (end + start) / 2) - first for end, start in pauses],
                        [start - first - 0.1 for _, start in pauses])
        return recognise(audio, tongue)["words"]

    voices = list({q.track.id: q.track for q in near}.values())
    got = listen(voices)
    order = _order(said)
    like, bad = _compare(order, got)
    if len(order) > 2 and like < CLEAR:      # mostly wrong is often the window: moved a little, the same voice is understood
        again = listen(voices, 0.7)
        better, less = _compare(order, again)
        if better > like + 0.1:
            got, like, bad = again, better, less
    text = []
    for i, w in enumerate(order):
        if i and w.piece.track.id != order[i - 1].piece.track.id:
            text.append("/")
        text.append(w.text.strip())
    left = _weigh(faults, near, bad)
    borders = [t for v, w in turns for t in (v.stop, w.start)] + [t for q in near for t in (q.start, q.end) if lo < t < hi]
    left = [x for x in left if len(x["words"]) > 3 or any(x["start"] - 0.5 < t < x["end"] + 0.5 for t in borders)]
    extra = []
    if left and any(t.effects or t.automation for t in voices):
        # la prova del nove: se la stessa voce a secco si capisce, la colpa è del passaggio; se no, è un limite di chi ascolta
        _, still = _compare(order, listen([t.model_copy(update={"effects": [], "automation": {}}) for t in voices]))
        lost = {id(w) for x in still for w in x["words"]}
        for x in left:
            if sum(id(w) in lost for w in x["words"]) * 2 < len(x["words"]):
                named = {"text": _cut(x["text"]), "voice": x["words"][0].piece.who}
                said = (lang.t("played back, “{text}” ({voice}) comes across as “{heard}”; the same voice without effects is clear", heard=_cut(x["heard"]), **named) if x["heard"] else
                        lang.t("played back, “{text}” ({voice}) cannot be made out; the same voice without effects is clear", **named))
                extra.append(_fault("testo", "media" if len(x["words"]) > 3 else "lieve", x["start"], x["end"], said,
                                    lang.t("less echo and reverb on these words, or start them later")))
    rows = [{k: v for k, v in x.items() if k != "words"} for x in bad]
    return {"expected": " ".join(text), "heard": " ".join(w["text"].strip() for w in got), "like": like,
            "missing": [{k: v for k, v in x.items() if k != "heard"} for x in rows if not x["heard"]], "garbled": [x for x in rows if x["heard"]]}, extra


def _compare(said: list[Word], got: list[dict[str, Any]]) -> tuple[float, list[dict[str, Any]]]:
    """(somiglianza 0..1, tratti che non tornano: [{start, end, text, heard, words}], `heard` vuoto se mancano)."""
    want = [(token, w) for w in said for token in lyrics.bare(w.text).split()]
    have = [token for w in got for token in lyrics.bare(w["text"]).split()]
    bad = []
    for op, i, j, k, m in difflib.SequenceMatcher(None, [t for t, _ in want], have, autojunk=False).get_opcodes():
        if op in ("equal", "insert"):
            continue
        group = list(dict.fromkeys(w for _, w in want[i:j]))
        one, two = "".join(t for t, _ in want[i:j]), "".join(have[k:m])
        if len(one) <= 3 and not group[0].fault:
            continue        # «del» per «nel»: chi ascolta non se ne accorge, e il modello sbaglia spesso
        if op == "replace" and difflib.SequenceMatcher(None, one, two, autojunk=False).ratio() >= 0.75:
            continue        # scritta un po' diversa, si capisce lo stesso
        bad.append({"start": round(group[0].start, 2), "end": round(group[-1].end, 2), "text": " ".join(_plain(w.text) for w in group),
                    "heard": " ".join(have[k:m]), "words": group})
    like = difflib.SequenceMatcher(None, " ".join(t for t, _ in want), " ".join(have), autojunk=False).ratio() if want else 0.0
    return round(like, 2), bad


def _spaced(audio: np.ndarray, ends: list[float], starts: list[float]) -> np.ndarray:
    ramp = np.linspace(0, 1, HOP, dtype=np.float32)[:, None]
    parts = []
    for a, b in zip([0.0, *starts], [*ends, len(audio) / SAMPLE_RATE]):
        part = np.array(audio[max(0, round(a * SAMPLE_RATE)):round(b * SAMPLE_RATE)], np.float32)
        if len(part) > 2 * HOP:
            part[:HOP] *= ramp
            part[-HOP:] *= ramp[::-1]
        parts += [part, np.zeros((2 * SAMPLE_RATE, 2), np.float32)]
    return np.concatenate(parts[:-1])


def _order(said: list[Word]) -> list[Word]:
    """In ordine di tempo; dove due voci si coprono, prima tutto il pezzo dell'una e poi dell'altra, non una parola a testa."""
    out: list[Word] = []
    group: list[Word] = []

    def flush() -> None:
        first = {w.piece: w.start for w in reversed(group)}
        out.extend(sorted(group, key=lambda w: (first[w.piece], w.start)))

    for w in said:
        if group and not any(v.piece is not w.piece and v.stop > w.start + 0.02 for v in group):
            flush()
            group = []
        group.append(w)
    flush()
    return out


def _weigh(faults: list[dict[str, Any]], near: list[Piece], bad: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """La rilettura decide quanto pesa un taglio: se la parola si capisce conta meno, se no di più. Restituisce ciò che resta senza spiegazione."""
    told = [x for x in bad for f in faults if f["kind"] == "accavallate" and x["start"] < f["end"] + 0.5 and x["end"] > f["start"] - 0.5]
    for w in (w for q in near for w in q.words if w.fault and not w.fault["scrap"]):
        f, step = w.fault, STEPS.index(w.fault["severity"])
        hit = next((x for x in bad if w in x["words"]), None)
        if hit is None:
            f["severity"], f["text"] = STEPS[max(0, step - 1)], lang.t("{fault}; played back, it is still clear", fault=f["text"])
        elif len(hit["words"]) <= 3:        # se manca tutta la frase il taglio non basta a spiegarlo
            told.append(hit)
            f["severity"] = STEPS[min(2, step + 1)]
            f["text"] = (lang.t("{fault}; played back, it comes across as “{heard}”", fault=f["text"], heard=hit["heard"]) if hit["heard"] else
                         lang.t("{fault}; played back, it cannot be made out", fault=f["text"]))
    return [x for x in bad if not any(x is t for t in told)]
