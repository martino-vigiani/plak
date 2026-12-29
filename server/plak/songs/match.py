"""Where two songs meet: the same words, a line that picks up another, the same flow. Only lyrics with times, so hundreds of songs take a second."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

import numpy as np

from plak.music.lyrics import rhyme

from .library import fold

CLOSE, FAR = 12.0, 4            # as in `mcp/t_remix.py`: % of tempo, semitones
SPAN = 32                       # a flow is compared over 32 beats, one by one
FLOW = 0.86                     # below this two flows only resemble each other
WORDS = 0.32                    # one word that many songs have is no meeting
COMMON = frozenset("""
a ad al alla alle anche ancora che chi ci c'e come con cosa cosi da dai dal dalla davvero de dei del della delle devo di dice dico dimmi dire do dopo dove due e ed era essere fa faccio fai fanno fare fatto
fra fuori gia gli ha hai hanno ho i il in io la le lei li lo loro lui ma mai me meno mi mia mie miei mio molto ne nei nel nella nessuno niente no noi non nostra nostro o ogni ok ora per perche piu
poco poi prima pure qua quando quanto quello quella questa questo qui sa sai se sei sempre senza si sia so solo sono sopra sotto sta stai stanno stare sto su sua sul sulla suo te ti tra tu tua tuo
tutta tutte tutti tutto un una uno va vado vai voglio vuoi vuole eh ah oh yeah ye uh ehi hey na la the you i me my we it is in on and to of a that this for with your be do don dont im its all got get
like know no not don so up out just what when je tu il elle on les des est et pas que qui dans sur pour mon ma mes ton ta tes moi toi mais plus suis ai meme sais tout tous fait ca cest jai
im youre dont wont got gon gonna wanna they them she he her his was are not but if el los las un una es y por para con mi tu yo no te se lo como pero
""".split())  # it


Line = dict[str, Any]


def syllables(text: str) -> int:
    return sum(max(1, len(re.findall(r"[aeiouy]+", w))) for w in fold(text).split())


def beat_of(bpm: float) -> float:
    """Seconds of a beat, with 70 and 140 as the same tempo."""
    while bpm > 120:
        bpm /= 2
    while 0 < bpm < 60:
        bpm *= 2
    return 60 / bpm if bpm else 0.0


def _line(t: float, end: float, text: str, before: float | None) -> Line:
    plain = re.sub(r"\([^)]*\)", " ", text)            # (yeah), (ehi): said behind, not the line
    plain = plain if fold(plain) else text
    words = fold(plain).split()
    last = re.sub(r"[^\w']+$", "", plain).split()
    return {"t": t, "end": end, "text": text, "words": words, "n": syllables(plain), "tail": rhyme(last[-1]) if last else "", "enters": before is None or t - before > 0.6}


def verses(rows: list[list[Any]]) -> list[Line]:
    """Lines with where they really end: the times say only where they start, so a long wait is a rest."""
    ends = {t: next((u for u, _ in rows[i + 1:] if u > t), t + 4) for i, (t, _) in enumerate(rows)}
    sung = [(t, text, syllables(text)) for t, text in rows if fold(text)]
    usual = float(np.median([n / max(0.3, ends[t] - t) for t, _, n in sung])) if sung else 4.0
    out: list[Line] = []
    for t, text, n in sung:
        out.append(_line(t, min(ends[t], t + max(0.5, 1.6 * n / usual)), text, out[-1]["end"] if out else None))
    return out


def mine(lines: list[dict[str, Any]]) -> list[Line]:
    """The same, for the voice of a project, which was heard word by word."""
    out: list[Line] = []
    for v in lines:
        if fold(v["text"]) and v.get("sure", 1) >= 0.4:
            out.append(_line(v["start"], v["end"], v["text"], out[-1]["end"] if out else None))
    return out


# --- words ---

def _root(word: str) -> str:
    return word[:-1] if len(word) > 3 and word[-1] in "aeio" else word


def same(a: str, b: str) -> bool:
    """The same word, or its plural: «fratello» and «fratelli», not «testa» and «testo»."""
    return a == b or (_root(a) == _root(b) and len(a) == len(b) and {a[-1], b[-1]} in ({"o", "i"}, {"a", "e"}, {"e", "i"}))


class Rarity:
    """How much a word says: one that is in every song says nothing."""

    def __init__(self, songs: list[list[Line]]):
        self.songs = max(1, len(songs))
        self.seen = Counter(w for rows in songs for w in {_root(w) for v in rows for w in v["words"]})

    def of(self, word: str) -> float:
        if word in COMMON or len(word) < 3:
            return 0.0
        return max(0.0, math.log((self.songs + 1) / (self.seen[_root(word)] + 1)) / math.log(self.songs + 1))


def is_same_song(one: list[Line], two: list[Line]) -> bool:
    """A cover, a remix or the song itself: a quarter of the lines are the same."""
    sets = [set(v["words"]) for v in two]
    long = [set(v["words"]) for v in one if len(v["words"]) > 3]
    return bool(long) and sum(any(len(a & b) >= 0.6 * len(a | b) for b in sets) for a in long) >= max(3, len(long) / 4)


def meetings(one: list[Line], two: list[Line], rare: Rarity) -> list[dict[str, Any]]:
    """Where the words bring from one song to the other: [{kind, score, what, one, two}].

    chain: a line of theirs starts with the word yours ends on. words: the same rare words in two lines. rhyme: they come in on the rhyme you leave."""
    found = []
    first: dict[str, list[tuple[str, Line]]] = {}
    tails: dict[str, list[Line]] = {}
    holds: dict[str, list[tuple[str, Line]]] = {}
    for b in two:
        lead = next((w for w in b["words"][:3] if rare.of(w) > 0), "")
        if lead:
            first.setdefault(_root(lead), []).append((lead, b))
        if b["enters"] and len(b["tail"]) > 2:
            tails.setdefault(b["tail"], []).append(b)
        for w in set(b["words"]):
            if rare.of(w) > 0.3:
                holds.setdefault(_root(w), []).append((w, b))
    for a in one:
        last = a["words"][-1]
        if rare.of(last) > 0.15:
            found += [{"kind": "chain", "score": 0.4 + 0.6 * rare.of(last), "what": last, "one": a, "two": b} for w, b in first.get(_root(last), ()) if same(w, last)]
        found += [{"kind": "rhyme", "score": 0.2 + 0.06 * min(5, len(a["tail"])), "what": a["tail"], "one": a, "two": b} for b in tails.get(a["tail"], ()) if b["words"][-1] != last]
        shared: dict[int, tuple[Line, list[str]]] = {}
        for w in dict.fromkeys(a["words"]):
            for other, b in holds.get(_root(w), ()):
                if same(w, other) and other not in shared.setdefault(id(b), (b, []))[1]:
                    shared[id(b)][1].append(other)
        found += [{"kind": "words", "score": x, "what": " ".join(w), "one": a, "two": b} for b, w in shared.values() if (x := min(1.0, 0.1 + 0.5 * sum(map(rare.of, w)))) > WORDS]
    return found


# --- flow ---

def shape(rows: list[Line], beat: float) -> tuple[list[Line], np.ndarray]:
    """From every line on: the syllables in each of the next 32 beats. Only where somebody sings most of the time."""
    if not rows or not beat:
        return [], np.zeros((0, SPAN))
    knots = np.array([x for v in rows for x in (v["t"], max(v["t"] + 0.2, v["end"]))])
    sung = np.cumsum([x for v in rows for x in (0, v["n"])])
    order = np.argsort(knots, kind="stable")
    at = np.array([v["t"] for v in rows])
    cells = np.diff(np.interp(at[:, None] + np.arange(SPAN + 1) * beat, knots[order], np.maximum.accumulate(sung[order])))
    full = (cells.sum(1) > SPAN) & (at + SPAN * beat <= knots.max() + beat)
    return [v for v, ok in zip(rows, full) if ok], cells[full]


def flows(one: tuple[list[Line], np.ndarray], others: list[tuple[list[Line], np.ndarray]], within: tuple[float, float] = (0, 1e9)) -> dict[int, dict[str, Any]]:
    """{song: its best stretch with the flow of one of yours}: as many syllables in the same places. A flow that half of the songs have
    says nothing, so only the three that come closest to each stretch count, by how much they stand out."""
    out: dict[int, dict[str, Any]] = {}
    if len(one[0]) == 0:
        return out
    like = np.zeros((len(one[0]), len(others)))
    where = np.zeros(like.shape, int)
    for j, (_, theirs) in enumerate(others):
        if len(theirs):
            gap = 1 - 2 * np.abs(one[1][:, None] - theirs).sum(-1) / (one[1].sum(-1)[:, None] + theirs.sum(-1))
            where[:, j], like[:, j] = gap.argmax(1), gap.max(1)
    usual = np.median(like[:, like.any(0)], axis=1) if like.any() else like[:, 0]
    for i, a in enumerate(one[0]):
        if not within[0] - 0.5 <= a["t"] <= within[1]:
            continue
        for j in np.argsort(-like[i])[:3]:
            if like[i, j] >= FLOW:
                score = min(0.85, 0.3 + 3 * float(like[i, j] - usual[i]))
                if score > out.get(int(j), {"score": 0})["score"]:
                    out[int(j)] = {"kind": "flow", "score": score, "what": round(100 * float(like[i, j])), "one": a, "two": others[j][0][where[i, j]]}
    return out


# --- the backing ---

def move(a: str, b: str) -> int | None:
    """The fewest semitones that bring `b` on the notes of `a`, or all but one."""
    from plak.music.theory import parse_key, scale_pcs

    if not parse_key(a) or not parse_key(b):
        return None
    one, two = set(scale_pcs(a)), scale_pcs(b)
    return min((s for s in range(-6, 7) if len(one & {(x + s) % 12 for x in two}) >= 6), key=abs)


def tempo(a: float, b: float) -> float | None:
    """How much `b` has to change, in %, to go at `a`. 70 and 140 are the same."""
    return min((a / b / k * 100 - 100 for k in (0.5, 1, 2)), key=abs) if a and b else None


def suits(change: float | None, shift: int | None) -> float:
    """0..1: how well the two backings can live together."""
    speed = 0.4 if change is None else max(0.0, 1 - abs(change) / (2 * CLOSE))
    notes = 0.4 if shift is None else max(0.0, 1 - abs(shift) / (FAR + 2))
    return 0.65 * speed + 0.35 * notes


# --- the choice ---

def best(found: list[dict[str, Any]], many: int = 3) -> list[dict[str, Any]]:
    """The strongest, never the same line twice and no more than two of a kind."""
    out: list[dict[str, Any]] = []
    for m in sorted(found, key=lambda m: -m["score"]):
        if (sum(x["kind"] == m["kind"] for x in out) < 2 and not any(m[k]["words"] == x[k]["words"] for x in out for k in ("one", "two"))
                and not any(m["kind"] != "flow" and m["what"] == x["what"] for x in out)):
            out.append(m)
            if len(out) == many:
                break
    return out


def worth(found: list[dict[str, Any]]) -> float:
    """The best one counts whole: three weak ones are not worth a good one."""
    return sum(m["score"] * w for m, w in zip(found, (1, 0.35, 0.2)))


def said(rows: list[Line], wanted: list[str]) -> list[dict[str, Any]]:
    """The lines with these words or phrases, those with more of them first, a repeated line once: [{t, end, text, times, hits}]."""
    goals = [fold(x).split() for x in wanted if fold(x)]
    out: dict[str, dict[str, Any]] = {}
    for v in rows:
        words = v["words"]
        hits = [" ".join(g) for g in goals if any(all(map(same, words[i:i + len(g)], g)) for i in range(len(words) - len(g) + 1))]
        if hits:
            row = out.setdefault(" ".join(words), {"t": v["t"], "end": v["end"], "text": v["text"], "times": 0, "hits": hits})
            row["times"] += 1
    return sorted(out.values(), key=lambda v: (-len(v["hits"]), -v["times"], v["t"]))
