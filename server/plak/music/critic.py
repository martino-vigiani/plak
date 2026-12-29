"""What a musician would point at in a part just written, computed on its notes and on the song around it. Only Claude reads it.

Silence is the normal answer: a part Plak's own generators write, or one that breaks a rule because its style does, gets no remark.
Where a threshold comes from numbers (908 pop melodies, 491 drum takes) the comment says so; the others are tripwires, not rules."""
from __future__ import annotations

from collections import Counter
from typing import Any

from . import listen_harmony, theory
from .timegrid import Grid

MOST = 3
# kits and sounds where the same bar over and over is the style, not a lack of ideas
MACHINES = ("drums.808", "drums.909", "drums.trap", "drums.house", "drums.80s", "drums.lofi", "synth", "pluck", "lead", "pad", "bell", "bass", "fx", "organ.house", "perc", "keys.musicbox")
# a song with one of these is made with machines: slid shapes, wide loops and copied bars belong there
ELECTRONIC = ("drums.808", "drums.909", "drums.trap", "drums.house")
TUNED = ("perc.marimba", "perc.vibraphone", "perc.xylophone", "perc.glockenspiel", "perc.handchimes", "perc.tubular", "perc.steeldrum")     # percussion that sings a tune
# instruments whose chords are read as voices: a guitar shape or a synth stab that slides whole is how they are played
VOICES = ("strings", "choir", "organ", "piano", "keys", "brass", "winds", "accordion", "harpsichord")


def kind(track: dict[str, Any], notes: list[dict[str, Any]]) -> str:
    """drums, bass, pad, line (one note at a time) or chords."""
    ident, role = str(track.get("instrument") or ""), track.get("role") or "other"
    if ident.startswith("drums.") or (role in ("drums", "kick", "snare", "toms", "hihat", "cymbals") and not ident.startswith(TUNED)):
        return "drums"
    if role == "bass" or ident.startswith("bass."):
        return "bass"
    ends, over = 0.0, 0
    for n in notes:         # already in order of start
        over += ends - n["start"] > 0.4 * n["duration"]
        ends = max(ends, n["start"] + n["duration"])
    if over <= 0.15 * len(notes):
        return "line"
    return "pad" if role == "pad" or ident.split(".")[0] in ("strings", "choir", "pad") else "chords"


class _Part:
    def __init__(self, project: dict[str, Any], track: dict[str, Any], notes: list[dict[str, Any]]) -> None:
        self.grid = Grid(project.get("bpm") or 120, project.get("beats") or None, project.get("downbeats") or None, tuple(project.get("timeSignature") or (4, 4)))
        self.meter, self.key, self.track = self.grid.beats_per_bar, project.get("key") or "", track
        self.ident = str(track.get("instrument") or "")
        self.machines = any(str(t.get("instrument")) in ELECTRONIC for t in project.get("tracks") or [])
        self.chords = [{**c, "h": h} for c in project.get("chords") or [] if (h := theory.loose_chord(c["name"]))]
        self.notes = sorted(({**n, "end": n["start"] + n["duration"], "at": self.grid.beat(n["start"]),
                              "beats": self.grid.beat(n["start"] + n["duration"]) - self.grid.beat(n["start"])} for n in notes), key=lambda n: (n["start"], n["pitch"]))
        self.kind, self.flats = kind(track, self.notes), theory.uses_flats(self.key)
        scale = set(theory.scale_pcs(self.key))
        if scale and theory.is_minor(self.key):
            tonic = theory.parse_key(self.key)[0]
            scale |= {(tonic + 9) % 12, (tonic + 11) % 12}
        self.scale = scale

    def bar(self, beat: float) -> tuple[int, float]:
        """Bar from 0 and beat inside it from 0. A note a hair early belongs to the beat it plays."""
        beat += 0.06
        i = self.grid.bar_index(beat)
        first = self.grid.bar_beats(beat, beat + 0.01)[0][0]
        return i, max(0.0, beat - 0.06 - first)

    def where(self, n: dict[str, Any]) -> str:
        bar, beat = self.bar(n["at"])
        spot = round(beat * 4) / 4 + 1
        return f"{theory.note_name(n['pitch'], self.flats)} at bar {bar + 1}" + ("" if spot == 1 else f".{spot:g}")

    def chord(self, n: dict[str, Any]) -> theory.Harmony | None:
        t = n["start"] + min(0.1, n["duration"] / 2)
        return next((c["h"] for c in self.chords if c["start"] <= t < c["end"]), None)

    def strong(self, n: dict[str, Any]) -> bool:
        beat = self.bar(n["at"])[1]
        half = self.meter / 2 if self.meter % 2 == 0 else self.meter
        return min(beat % half, half - beat % half) < 0.13

    def some(self, found: list[dict[str, Any]]) -> str:
        return ", ".join(self.where(n) for n in found[:3]) + (f" and {len(found) - 3} more" if len(found) > 3 else "")


def _range(p: _Part, low: int, high: int) -> str:
    out = [n for n in p.notes if not low <= n["pitch"] <= high]
    return (f"{len(out)} of {len(p.notes)} notes are outside the instrument ({theory.note_name(low, p.flats)}-{theory.note_name(high, p.flats)}) and jump an octave: {p.some(out)}."
            if out else "")


def _off_key(p: _Part) -> str:
    if not p.scale:
        return ""
    out, total, wrong = [], sum(n["beats"] for n in p.notes), 0.0
    for n, after in zip(p.notes, [*p.notes[1:], None]):
        chord = p.chord(n)
        if n["pitch"] % 12 in p.scale or (chord and n["pitch"] % 12 in {*chord.pcs, chord.bass}):
            continue
        if p.kind == "bass" and after and abs(after["pitch"] - n["pitch"]) <= 2 and not p.strong(n):     # a bass walks into the next chord by semitones
            continue
        wrong += n["beats"]
        if n["beats"] >= 0.9 or (n["beats"] >= 0.45 and p.strong(n)):
            out.append(n)
    # many of them are not a slip: another key, or a chord the song's list does not have
    return f"Off the key ({p.key}) and off the chord, held or on a strong beat: {p.some(out)}." if len(out) > 0.005 * len(p.notes) and wrong <= 0.25 * total else ""


def _hanging(p: _Part) -> str:
    """A semitone above a note of the chord, held on a strong beat and not resolved by step: 74% of sung non-chord notes move by step or repeat.
    Only for a tune: in a chord such a note makes another chord (C under Em), and lists of chords heard in a recording miss those."""
    if p.kind != "line":
        return ""
    out = []
    for i, n in enumerate(p.notes):
        chord, pc = p.chord(n), n["pitch"] % 12
        if n["beats"] < 1.4 or not p.strong(n) or not chord or pc in {*chord.pcs, chord.bass} or (pc - 1) % 12 not in chord.pcs or pc not in p.scale:
            continue
        after = next((m for m in p.notes[i + 1:] if m["start"] >= n["end"] - 0.1 and abs(m["pitch"] - n["pitch"]) <= 2 and m["start"] < n["end"] + 0.6), None)
        if not after:
            out.append((n, chord))
    if not out or len(out) > 0.2 * len(p.notes):
        return ""
    return "Rubs against the chord and does not resolve: " + ", ".join(f"{p.where(n)} over {c.name}" for n, c in out[:3]) + "."


def _clashes(p: _Part, others: list[tuple[dict[str, Any], list[dict[str, Any]]]]) -> str:
    mine = {"id": "me", "notes": p.notes}
    rows = [{"id": t["id"], "name": t["name"], "notes": [{**n, "end": n["start"] + n["duration"]} for n in notes]} for t, notes in others]
    found = [c for row in rows for c in listen_harmony.clashes([mine, row], p.key, p.chords)]
    worst = max(found, key=lambda c: c.seconds, default=None)
    if not worst or worst.seconds < (1.0 if p.notes[-1]["end"] - p.notes[0]["start"] < 40 else 1.6):
        return ""
    spots = list(dict.fromkeys(f"{a} against {b} at bar {p.bar(p.grid.beat(t))[0] + 1}" for t, a, b, _ in worst.examples))
    return f"A semitone apart from “{worst.second['name'][:40]}” for {worst.lasting:.1f} s: {', '.join(spots[:3])}."


def _groups(p: _Part) -> list[list[dict[str, Any]]]:
    out: list[list[dict[str, Any]]] = []
    for n in p.notes:
        if out and n["start"] - out[-1][0]["start"] < 0.05:
            out[-1].append(n)
        else:
            out.append([n])
    return [g for g in out if len(g) >= 3]


def _block(p: _Part) -> str:
    if p.kind not in ("chords", "pad") or p.machines or not p.ident.startswith(VOICES) or p.ident == "organ.house":
        return ""
    shapes = [sorted(n["pitch"] for n in g) for g in _groups(p)]
    moves = [[y - x for x, y in zip(a, b)] for a, b in zip(shapes, shapes[1:]) if a != b and len(a) == len(b)]
    block = [m for m in moves if (min(m) > 0 or max(m) < 0) and max(m) - min(m) <= 2]
    return (f"{len(block)} of {len(moves)} chord changes slide the whole hand the same way: keep the notes two chords share and move the others by step."
            if len(block) >= 4 and len(block) >= 0.6 * len(moves) else "")


def _mud(p: _Part) -> str:
    if p.kind not in ("chords", "pad"):
        return ""
    low = [g[0] for g in _groups(p) if g[0]["beats"] >= 0.9 and any(b["pitch"] - a["pitch"] in (1, 2, 3, 4) and a["pitch"] < 45 for a, b in zip(g, g[1:]))]
    return f"Thirds or seconds that low turn to mud ({p.some(low)}): down there only octaves and fifths." if len(low) >= 3 else ""


def _over(p: _Part, others: list[tuple[dict[str, Any], list[dict[str, Any]]]]) -> str:
    """Chords whose top note stays above the tune: the ear takes the highest note for the melody."""
    if p.kind != "chords" or not p.ident.startswith(VOICES):
        return ""
    for t, notes in others:
        if t.get("role") not in ("lead", "vocals"):
            continue
        both = above = 0.0
        for m in notes:
            a, b = p.grid.beat(m["start"]), p.grid.beat(m["start"] + m["duration"])
            here = [n["pitch"] for n in p.notes if n["at"] < b - 0.1 and n["at"] + n["beats"] > a + 0.1]
            if here:
                both += b - a
                above += (b - a) * (max(here) > m["pitch"])
        if both >= 8 and above >= 0.9 * both:
            return f"Its top note is above the melody (“{t['name'][:40]}”) {above / both:.0%} of the time: an octave lower, or a lower inversion, leaves the tune on top."
    return ""


def _leaps(p: _Part) -> str:
    """In sung melodies 68% of the moves are a step or a repeat, 13% a fourth or more."""
    if p.kind != "line" or p.machines:
        return ""
    steps = [abs(b["pitch"] - a["pitch"]) for a, b in zip(p.notes, p.notes[1:]) if b["at"] - a["at"] - a["beats"] < 0.9]
    tones = sum(bool((c := p.chord(n)) and n["pitch"] % 12 in c.pcs) for n in p.notes)
    if len(steps) < 12 or (tones >= 0.85 * len(p.notes) and sorted(n["beats"] for n in p.notes)[len(p.notes) // 2] < 0.6):      # broken chords leap by nature
        return ""
    wide, near = sum(s >= 5 for s in steps), sum(s <= 2 for s in steps)
    return f"{wide} of {len(steps)} moves are leaps of a fourth or more, {near} are steps: a tune that sings mostly walks." if wide > 0.6 * len(steps) and near < 0.15 * len(steps) else ""


def _rhythm(p: _Part) -> list[tuple[Any, ...]]:
    """What each bar plays, pitches and rhythm, from the first to the last."""
    bars: dict[int, list[tuple[Any, ...]]] = {}
    for n in p.notes:
        bar, beat = p.bar(n["at"])
        bars.setdefault(bar, []).append((round(beat * 6), n["pitch"], n["velocity"]))
    return [tuple(sorted(bars.get(i, []))) for i in range(min(bars), max(bars) + 1)]


def _motif(p: _Part, bars: list[tuple[Any, ...]]) -> str:
    """In 908 pop songs the rhythm of 90% of the bars comes back (median)."""
    beats = [tuple(x[0] for x in b) for b in bars if len(b) >= 3]
    if p.kind != "line" or p.machines or len(beats) < 8:
        return ""
    count = Counter(beats)
    again = sum(count[b] > 1 for b in beats)
    return f"Only {again} of {len(beats)} bars have a rhythm that comes back: without a returning idea nothing is remembered." if again <= 0.25 * len(beats) else ""


def _same(a: tuple[Any, ...], b: tuple[Any, ...]) -> bool:
    """Same notes at the same moments, and no force of its own beyond the light touch of `accents`: generators and players vary more than that."""
    return len(a) == len(b) and all(x[:2] == y[:2] and abs(x[2] - y[2]) < 0.05 for x, y in zip(a, b))


def _copies(p: _Part, bars: list[tuple[Any, ...]]) -> str:
    """Chords and basses that go round and round are what they are for: this is about drums and tunes."""
    if p.kind not in ("drums", "line") or p.machines or p.ident.startswith(MACHINES) or (p.kind == "drums" and len({n["pitch"] for n in p.notes}) < 3):
        return ""
    for size in (1, 2, 4):
        run = best = size
        for a, b in zip(bars, bars[size:]):
            run = run + 1 if a and _same(a, b) else size
            best = max(best, run)
        if best >= 4 * size:
            what = "a bar" if size == 1 else f"{size} bars"
            return f"{what.capitalize()} copied {best // size} times in a row: change " + (
                "something in the 4th (a kick, an open hat) and a fill at the end." if p.kind == "drums" else "how the 2nd or the 4th ends.")
    return ""


def _hole(p: _Part) -> str:
    """One gap alone is a slip; the same gap again and again is phrasing, a very long one is the form."""
    if p.kind not in ("chords", "pad", "bass"):
        return ""
    gaps, end = [], p.notes[0]["at"] + p.notes[0]["beats"]
    for n in p.notes[1:]:
        if n["at"] - end >= p.meter * 0.75:
            gaps.append((end, n["at"] - end))
        end = max(end, n["at"] + n["beats"])
    if len(gaps) != 1 or not p.meter * 0.95 <= gaps[0][1] <= 2.1 * p.meter:
        return ""
    return f"It is silent for {gaps[0][1]:.0f} beats from bar {p.bar(gaps[0][0])[0] + 1}: if that is not the gap you want, fill it."


def _ending(p: _Part) -> str:
    """83% of sung phrases end on a note of the chord."""
    last = p.notes[-1]
    chord, parsed = p.chord(last), theory.parse_key(p.key)
    if p.kind != "line" or not chord or not parsed or last["beats"] < 1 or p.notes[-1]["at"] - p.notes[0]["at"] < 4 * p.meter - 1:
        return ""
    home = theory.Harmony(parsed[0], (0, 3, 7) if theory.is_minor(p.key) else (0, 4, 7), parsed[0]).pcs
    return "" if last["pitch"] % 12 in {*chord.pcs, *home} else f"It ends on {p.where(last)}, outside the chord ({chord.name}): it sounds unfinished."


def review(project: dict[str, Any], track: dict[str, Any], notes: list[dict[str, Any]], others: list[tuple[dict[str, Any], list[dict[str, Any]]]] = (),
           low: int = 0, high: int = 127) -> list[str]:
    """At most `MOST` remarks, the worst first. Notes in seconds of the song; `others`: the other tracks with notes, drums excluded."""
    if len(notes) < 4:
        return []
    p = _Part(project, track, notes)
    bars = _rhythm(p)
    if p.kind == "drums":
        return [x for x in (_copies(p, bars),) if x]
    found = (_range(p, low, high), _off_key(p), _clashes(p, others), _hanging(p), _block(p), _mud(p), _over(p, others), _leaps(p), _ending(p), _hole(p), _copies(p, bars), _motif(p, bars))
    return [x for x in found if x][:MOST]
