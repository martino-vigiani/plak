"""Musical measurements for the checks: is a new part in the right place, on the chords, in time, audible, varied, well led, and does it leave room for the vocals?

    new = parts(r)                                      # what was not in the song before, as notes or as audio
    a, b = r.bar(5), r.bar(13)
    cover(r, new, a, b)                                 # share of the bars in which it plays
    harmony(r, new, a, b)                               # 1 = chord tones and good tensions all the time
    clarity(r, "Voce", a, b) - clarity(r, "Voce", a, b, r.before)     # how much easier or harder the words are to hear

Everything works on both kinds of part: notes are read when there are any, otherwise the sound is measured. Times are seconds on the timeline, levels are dB.
It has its own music theory on purpose: the code being tested does not judge itself."""
from __future__ import annotations

import copy
import re
from collections import Counter
from typing import Any, NamedTuple

import numpy as np

from .kit import SR, Run

STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
KIT = {"kick": {35, 36}, "snare": {37, 38, 39, 40}, "hat": {42, 44, 46, 54, 69, 70, 82}, "cymbal": {49, 51, 52, 53, 55, 57, 59}, "tom": {41, 43, 45, 47, 48, 50}}


class Note(NamedTuple):
    start: float
    end: float
    pitch: int
    vel: float


class Part(NamedTuple):
    """Something new in the project. `notes` is None when it was written as audio. `whole`: the track did not exist before."""
    track: dict[str, Any]
    notes: list[Note] | None
    whole: bool

    @property
    def drums(self) -> bool:
        return self.track["role"] in ("drums", "kick", "snare", "toms", "hihat", "cymbals") or (self.track["instrument"] or "").startswith("drums.")


# --- theory -------------------------------------------------------------------------------------

def pitch_class(name: str) -> int:
    return (STEPS[name[0]] + name[1:2].count("#") - name[1:2].count("b")) % 12


def chord_tones(name: str) -> set[int]:
    """Pitch classes of “F#m7/E”, the bass included. Empty for “N” and for names it cannot read."""
    m = re.match(r"([A-G][#b]?)([^/]*)(?:/([A-G][#b]?))?$", name.strip())
    if not m:
        return set()
    root, q = pitch_class(m[1]), m[2]
    minor = q.startswith(("m", "-")) and not q.startswith("maj")
    third = 2 if "sus2" in q else 5 if "sus" in q else 3 if minor or "dim" in q or "°" in q else 4
    fifth = 6 if "dim" in q or "b5" in q or "°" in q else 8 if "aug" in q or "#5" in q else 7
    out = {0, fifth} if q == "5" else {0, third, fifth}
    if re.search(r"maj(7|9|13)", q):
        out.add(11)
    elif "dim7" in q or re.search(r"(?<!\d)6", q):
        out.add(9)
    elif re.search(r"(7|9|11|13)", q) and "add" not in q:
        out.add(10)
    if "9" in q:
        out.add(2)
    return {(root + i) % 12 for i in out} | ({pitch_class(m[3])} if m[3] else set())


def chord_root(name: str) -> int | None:
    """The note the bass should have: the one after the slash, or the root."""
    m = re.match(r"([A-G][#b]?)[^/]*(?:/([A-G][#b]?))?$", name.strip())
    return pitch_class(m[2] or m[1]) if m else None


def scale(key: str) -> set[int]:
    """Pitch classes of “A minor”, raised sixth and seventh included. Every note when the key is unknown."""
    if not key:
        return set(range(12))
    tonic = pitch_class(re.match(r"[A-G][#b]?", key)[0])
    steps = (0, 2, 3, 5, 7, 8, 9, 10, 11) if "min" in key else (0, 2, 4, 5, 7, 9, 11)
    return {(tonic + i) % 12 for i in steps}


def _worth(pc: int, chord: set[int], keys: set[int], beats: float) -> float:
    """How well a pitch class held for `beats` sits on a chord: 1 = chord tone, less for a tension that is held, little for a note that rubs."""
    if pc in chord:
        return 1.0
    if pc in keys:
        return (1.0 if beats < 0.8 else 0.75) if (pc - 1) % 12 not in chord else 0.85 if beats < 0.6 else 0.3
    return 0.5 if beats < 0.3 else 0.0


# --- what is new --------------------------------------------------------------------------------

def notes_of(track: dict[str, Any], start: float = 0.0, end: float = 1e9) -> list[Note]:
    """What a MIDI track really plays (transposed clips included) from notes that start in [start, end)."""
    out = []
    for c in track["clips"]:
        for n in (c["notes"] or []) if not c["muted"] else []:
            if c["offset"] - 0.01 <= n["start"] < c["offset"] + c["duration"]:
                at = c["start"] + n["start"] - c["offset"]
                out.append(Note(at, min(at + n["duration"], c["start"] + c["duration"]), n["pitch"] + round(c.get("transpose") or 0), n["velocity"]))
    return sorted(n for n in out if start - 0.05 <= n.start < end - 0.05)


def _material(c: dict[str, Any]) -> Any:
    return c["assetId"] or tuple((round(n["start"], 3), n["pitch"]) for n in c["notes"] or [])


def _known(r: Run) -> set[Any]:
    return {_material(c) for t in r.before["tracks"] for c in t["clips"]}


def parts(r: Run, project: dict[str, Any] | None = None) -> list[Part]:
    """New tracks, and old ones that got new material (only the new notes). Muted tracks are left out; cut, moved or treated clips on their own track are not new."""
    out, known = [], _known(r)
    for t in (project or r.result())["tracks"]:
        old = next((x for x in r.before["tracks"] if x["id"] == t["id"]), None) or r.track(r.before, t["name"])
        if t["mute"] or not any((old is None or _material(c) not in known) and not c["muted"] for c in t["clips"]):
            continue
        notes = None
        if t["kind"] == "midi":
            had = {(round(n.start, 2), n.pitch) for n in notes_of(old)} if old else set()
            notes = [n for n in notes_of(t) if not {(round(n.start + d, 2), n.pitch) for d in (-0.01, 0, 0.01)} & had]
            if not notes:
                continue
        out.append(Part(t, notes, old is None))
    return out


def new_notes(ps: list[Part], start: float = 0.0, end: float = 1e9) -> list[Note]:
    """Every pitched note of these parts, drums left out."""
    return sorted(n for p in ps if p.notes and not p.drums for n in p.notes if start - 0.05 <= n.start < end - 0.05)


def split(r: Run, ps: list[Part]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The finished project with only these parts, and the same project without them."""
    key = ("split", tuple(p.track["id"] for p in ps))
    if key not in r._audio:
        new, known = {p.track["id"]: p.whole for p in ps}, _known(r)
        only, rest = copy.deepcopy(r.result()), copy.deepcopy(r.result())
        for p in (only, rest):
            for t in p["tracks"]:
                t["clips"] = [c for c in t["clips"] if (t["id"] in new and (new[t["id"]] or _material(c) not in known)) == (p is only)]
        r._audio[key] = (only, rest)
    return r._audio[key]


def sound(r: Run, ps: list[Part], start: float = 0.0, end: float | None = None) -> np.ndarray:
    """The parts alone, with their effects and volume, before the master."""
    if all(p.whole for p in ps):
        return r.audio(r.result(), [p.track["name"] for p in ps], start, end)
    return r.audio(split(r, ps)[0], None, start, end, master=False)


def others(r: Run, ps: list[Part], start: float = 0.0, end: float | None = None) -> np.ndarray:
    """Everything else in the finished song, before the master."""
    return r.audio(split(r, ps)[1], None, start, end, master=False)


def exported(r: Run, start: float = 0.0) -> np.ndarray:
    """The finished song from `start` as it ends up in a file: with the last notes and reverbs left to ring."""
    from plak.core import mixdown
    from plak.core.models import Project

    p = r.result()
    return mixdown.trim_tail(mixdown.render(Project.model_validate(p), start, p["duration"], tail=mixdown.TAIL), round((p["duration"] - start) * SR))


# --- place, level, room for the vocals ------------------------------------------------------------

def frames(x: np.ndarray, seconds: float = 0.1, band: tuple[float, float] | None = None) -> np.ndarray:
    """Power of each stretch of `seconds`, optionally of one band only."""
    from scipy.signal import butter, sosfiltfilt

    m = x.mean(1) if band else x
    if band and len(m) > 200:
        m = sosfiltfilt(butter(4, band, "band", fs=SR, output="sos"), m)
    w = round(seconds * SR)
    n = len(x) // w
    return (m[:n * w] ** 2).reshape(n, -1).mean(1) if n else np.zeros(1)


def db(p: Any) -> Any:
    return 10 * np.log10(np.asarray(p, float) + 1e-12)


def bars(r: Run, start: float, end: float) -> list[tuple[float, float]]:
    """The bars of the song between two times. In a project that was empty, those of what was made."""
    downs = [r.bar(n) for n in range(1, 400)] if r.before["tracks"] else list(np.arange(400) * 240 / r.result()["bpm"])
    return [(a, b) for a, b in zip(downs, downs[1:]) if a > start - 0.1 and b < end + 0.1]


def cover(r: Run, ps: list[Part], start: float, end: float, below: float = -50.0) -> float:
    """Share of the bars between start and end in which the parts sound for at least a third of the time."""
    rows = bars(r, start, end)
    if not ps or not rows:
        return 0.0
    f = db(frames(sound(r, ps, start, end)))
    return float(np.mean([np.mean(f[round((a - start) * 10):round((b - start) * 10)] > below) > 0.33 for a, b in rows]))


BANDS = [(200, 400), (400, 800), (800, 1600), (1600, 3200), (3200, 6400)]


def clarity(r: Run, vocal: str, start: float, end: float, project: dict[str, Any] | None = None) -> float:
    """How easily the words come through the rest, 0 to 1: a small speech intelligibility index, over the moments in which the voice is on. Without `project`, the finished song."""
    p = project or r.result()
    rest = [t["name"] for t in p["tracks"] if t["name"] != (r.track(p, vocal) or {}).get("name")]
    v, m = r.audio(p, [vocal], start, end), r.audio(p, rest, start, end) if rest else None
    if m is None or len(m) < SR // 2:
        return 1.0
    on = db(frames(v)) > db(frames(v)).max() - 25
    out = []
    for band, weight in zip(BANDS, (0.1, 0.2, 0.25, 0.27, 0.18)):
        gap = db(frames(v, band=band)) - db(frames(m, band=band))
        out.append(weight * np.clip((gap[on] + 15) / 30, 0, 1).mean())
    return float(sum(out))


def under(r: Run, ps: list[Part], vocal: str, start: float, end: float) -> float:
    """dB of the parts compared with the voice, where the voice is on, between 150 and 6000 Hz. About -4 to -14 is an accompaniment you can hear."""
    v, x = r.audio(r.result(), [vocal], start, end), sound(r, ps, start, end)
    a, b = frames(v, band=(150, 6000)), frames(x, band=(150, 6000))
    on = db(a) > db(a).max() - 25
    return float(db(b[on].mean()) - db(a[on].mean())) if on.any() else -99.0


def presence(r: Run, ps: list[Part], start: float, end: float, more: float = 0.0) -> float:
    """Share of the time in which the parts can really be heard: in at least one third of an octave they come within 5 dB of everything else, which is about where a note stops being masked.
    `more`: as if they were that many dB louder, to see how far they are."""
    x, y = sound(r, ps, start, end), others(r, ps, start, end)
    if len(x) < SR // 2:
        return 0.0
    edges = np.geomspace(60, 12000, 24)
    ahead = [db(frames(x, 0.2, (a, b))) + more > np.maximum(db(frames(y, 0.2, (a, b))) - 5, -58) for a, b in zip(edges, edges[1:])]
    return float(np.mean(np.any(ahead, 0)))


def low_doubled(r: Run, ps: list[Part], start: float, end: float) -> float:
    """Share of the time in which the parts put as much below 110 Hz as the bass and drums that were already there: two basses fighting."""
    x, y = (db(frames(z, 0.25, (30, 110))) for z in (sound(r, ps, start, end), others(r, ps, start, end)))
    return float(np.mean((y > -45) & (x > y - 5)))


# --- pitch ----------------------------------------------------------------------------------------

def note_fit(notes: list[Note], chords: list[dict[str, Any]], key: str, beat: float) -> float:
    """Share of the note time that sits well on the chords. Notes that come in a little before a chord belong to it, tails that hang over are forgiven."""
    keys, got, total = scale(key), 0.0, 0.0
    for n in notes:
        length = n.end - n.start
        for c in chords:
            shared = min(n.end, c["end"]) - max(n.start, c["start"])
            tones = chord_tones(c["name"])
            if shared <= 0 or not tones or shared < min(0.55 * beat, 0.5 * length):
                continue
            got += shared * _worth(n.pitch % 12, tones, keys, shared / beat)
            total += shared
    return got / total if total else 0.0


def salience(x: np.ndarray) -> np.ndarray:
    """Pitch classes heard in a stretch of sound (12 values, sum 1): spectral peaks, minus what is explained as an overtone of a lower one."""
    size = 16384
    m = x.mean(1) if x.ndim == 2 else x
    m = np.pad(m, (0, max(0, size - len(m))))
    hop = size // 2
    spec = np.mean([np.abs(np.fft.rfft(m[i:i + size] * np.hanning(size))) ** 2 for i in range(0, len(m) - size + 1, hop)], 0) ** 0.5
    f = np.arange(len(spec)) * SR / size
    k = np.flatnonzero((spec[1:-1] > spec[:-2]) & (spec[1:-1] >= spec[2:]) & (f[1:-1] > 50) & (f[1:-1] < 1600)) + 1
    k = k[spec[k] > spec[k].max() * 0.03] if len(k) else k
    out = np.zeros(12)
    for i in k:
        lower = max((spec[max(0, round(i / h) - 2):round(i / h) + 3].max() for h in (2, 3, 4, 5, 6, 7) if f[i] / h > 45), default=0.0)
        a, b, c = np.log(spec[i - 1:i + 2] + 1e-12)
        at = (i + 0.5 * (a - c) / (a - 2 * b + c + 1e-12)) * SR / size
        out[round(69 + 12 * np.log2(at / 440)) % 12] += max(0.0, spec[i] - 0.9 * lower)
    return out / out.sum() if out.sum() > 0 else out


def tonal(x: np.ndarray) -> float:
    """0 = noise, 1 = clear pitches: how much the spectrum stands out from its own background, 60-3000 Hz."""
    size = 8192
    if len(x) < size:
        return 0.0
    m = x.mean(1)
    spec = np.array([np.abs(np.fft.rfft(m[i:i + size] * np.hanning(size))) ** 2 for i in range(0, len(m) - size + 1, size)])[:, 10:512]
    spec = spec[spec.sum(1) > spec.sum(1).max() * 0.01]
    flat = np.exp(np.log(spec + 1e-15).mean(1)) / (spec.mean(1) + 1e-15)
    return float(np.clip(1 - 2.5 * flat.mean(), 0, 1))


def sound_fit(x: np.ndarray, start: float, chords: list[dict[str, Any]], key: str) -> float:
    """`note_fit` for audio that begins at `start`: share of the pitch energy that sits well on each chord. A correct part gives 0.9 and more, a wrong key about 0.6."""
    keys, got = scale(key), []
    for c in chords:
        a, b = max(c["start"], start), min(c["end"], start + len(x) / SR)
        tones, y = chord_tones(c["name"]), x[round((a - start + 0.08) * SR):max(0, round((b - start) * SR))]
        if b - a < 0.4 or not tones or np.sqrt(np.mean(y ** 2)) < 2e-3:
            continue
        got.append(float(sum(s * _worth(pc, tones, keys, 1) for pc, s in enumerate(salience(y)))))
    return float(np.mean(got)) if got else 0.0


def harmony(r: Run, ps: list[Part], start: float, end: float) -> float | None:
    """How well the pitched parts sit on the chords of the song, 0 to 1. None when nothing has a pitch."""
    p = r.result()
    chords, key = r.before["chords"] or p["chords"], r.before["key"] or p["key"]
    got = []
    for part in ps:
        if part.drums or part.track["role"] == "fx":
            continue
        if part.notes is not None:
            some = [n for n in part.notes if start - 0.05 <= n.start < end]
            if some:
                got.append((note_fit(some, chords, key, 60 / p["bpm"]), len(some)))
        else:
            x = sound(r, [part], start, end)
            if tonal(x) > 0.5:
                got.append((sound_fit(x, start, chords, key), 16))
    return float(np.average([g for g, _ in got], weights=[np.sqrt(w) for _, w in got])) if got else None


def register(notes: list[Note]) -> tuple[float, float, float]:
    """10%, 50% and 90% of the pitches, by time held."""
    if not notes:
        return 0.0, 0.0, 0.0
    rows = sorted((n.pitch, n.end - n.start) for n in notes)
    w = np.cumsum([d for _, d in rows])
    return tuple(float(rows[int(np.searchsorted(w, q * w[-1]))][0]) for q in (0.1, 0.5, 0.9))


def leading(notes: list[Note]) -> dict[str, float]:
    """How a chordal part moves: `changes` counted, `step` = mean semitones a voice moves,
    `blocks` = share of the changes where the same shape slides up or down as one, `leaps` = share of moves over a fifth."""
    at = sorted({round(n.start / 0.06) for n in notes})
    chords: list[list[int]] = []
    for k in at:
        t = k * 0.06 + 0.07
        now = sorted({n.pitch for n in notes if n.start <= t < n.end - 0.02})
        if len(now) >= 3 and (not chords or now != chords[-1]):
            chords.append(now)
    steps, blocks = [], []
    for a, b in zip(chords, chords[1:]):
        n = min(len(a), len(b))
        move = [min((abs(p - q) for q in b)) if len(a) != len(b) else abs(p - q) for p, q in zip(a[-n:], b[-n:])]
        steps += move
        blocks.append(len(a) == len(b) and len({q - p for p, q in zip(a, b)}) == 1)
    mean = lambda x: float(np.mean(x)) if len(x) else 0.0  # noqa: E731
    return {"changes": len(blocks), "step": mean(steps), "blocks": mean(blocks), "leaps": mean([x > 7 for x in steps])}


def line(notes: list[Note]) -> dict[str, float]:
    """How a melody moves: `single` = share of notes with nothing else sounding, `smooth` = share of moves of a third or less,
    `leaps` = over an octave, `range` in semitones, `pitches` = how many different, `turns` = share of moves that change direction."""
    if len(notes) < 3:
        return {"single": 0.0, "smooth": 0.0, "leaps": 1.0, "range": 0.0, "pitches": 0.0, "turns": 0.0}
    single = np.mean([not any(m is not n and min(n.end, m.end) - max(n.start, m.start) > 0.5 * (n.end - n.start) for m in notes) for n in notes])
    top: dict[int, Note] = {}
    for n in notes:
        k = round(n.start / 0.05)
        top[k] = max(n, top.get(k, n), key=lambda x: x.pitch)
    p = np.array([top[k].pitch for k in sorted(top)])
    move = np.diff(p)
    real = np.sign(move[move != 0])
    return {"single": float(single), "smooth": float(np.mean(np.abs(move) <= 4)), "leaps": float(np.mean(np.abs(move) > 12)), "range": float(np.ptp(p)), "pitches": float(len(set(p))),
            "turns": float(np.mean(real[1:] != real[:-1])) if len(real) > 1 else 0.0}


# --- time -----------------------------------------------------------------------------------------

def beat_at(r: Run, times: Any) -> np.ndarray:
    """Seconds to beats, along the real beats of the song when it has them (they may drift)."""
    p = r.before if r.before["tracks"] else r.result()
    if len(p["beats"]) < 2:
        return np.asarray(times, float) * p["bpm"] / 60
    b = np.array(p["beats"])
    b = np.concatenate([b, b[-1] + (b[-1] - b[-2]) * np.arange(1, 200)])
    return np.interp(times, b, np.arange(len(b)))


def timing(beats: np.ndarray, beat: float) -> dict[str, float]:
    """How attacks (in beats) sit on the grid that suits them best: straight, swung or triplets. `share` within 30 ms, `off` = typical distance and `spread`, in ms (a spread of 0 is a machine)."""
    x = np.asarray(beats) % 1
    if not len(x):
        return {"share": 0.0, "off": 999.0, "spread": 0.0}
    grids = [(0, 0.25 + s, 0.5 + e, 0.75 + e / 2 + s) for s in (0, 0.03, 0.06, 0.085) for e in (0, 0.085, 0.167)] + [(0, 1 / 6, 1 / 3, 0.5, 2 / 3, 5 / 6), tuple(np.arange(8) / 8)]
    best = None
    for i, g in enumerate(grids):
        lines = np.array([*g, 1.0])
        d = x[:, None] - lines
        dev = d[np.arange(len(x)), np.abs(d).argmin(1)] * beat * 1000
        cost = np.mean(np.minimum(np.abs(dev), 60)) * (1.5 if i == len(grids) - 1 else 1)      # thirty-seconds are close to everything: only when nothing else will do
        if best is None or cost < best[0]:
            best = cost, dev
    dev = best[1]
    return {"share": float(np.mean(np.abs(dev) < 30)), "off": float(np.median(np.abs(dev))), "spread": float(np.std(dev[np.abs(dev) < 45])) if len(dev) > 2 else 0.0}


def attacks(x: np.ndarray, band: tuple[float, float] = (40, 12000), rise: float = 9.0) -> np.ndarray:
    """Seconds at which something starts in a band of the sound, to about 5 ms."""
    p = db(np.maximum(frames(x, 0.005, band), 1e-7))
    if len(p) < 12:
        return np.zeros(0)
    jump = np.zeros(len(p))
    jump[4:] = p[4:] - np.minimum.reduce([p[1:-3], p[:-4]])
    out: list[int] = []
    for i in np.flatnonzero((jump > rise) & (p > p.max() - 30)):
        if not out or i - out[-1] > 9:
            out.append(int(i))
    return np.array([max(0, i - 1) * 0.005 for i in out])


def hits(r: Run, ps: list[Part], start: float = 0.0, end: float | None = None) -> dict[str, np.ndarray]:
    """Drum hits in seconds, by piece: from the notes, or by ear (kick below 120 Hz, snare in the middle, hi-hat above 7 kHz)."""
    end = end or r.result()["duration"]
    out: dict[str, list[float]] = {k: [] for k in KIT}
    for p in ps:
        if p.notes is not None:
            for name, pitches in KIT.items():
                out[name] += [n.start for n in p.notes if n.pitch in pitches and start - 0.05 <= n.start < end - 0.05]
        else:
            x = sound(r, [p], start, end)
            for name, band in (("kick", (35, 110)), ("snare", (300, 3000)), ("hat", (7000, 16000))):
                out[name] += list(start + attacks(x, band))
    return {k: np.array(sorted(v)) for k, v in out.items()}


def starts(r: Run, ps: list[Part], start: float, end: float) -> np.ndarray:
    """When the parts attack, in seconds: notes that begin, or sounds that rise."""
    out: list[float] = []
    for p in ps:
        out += [n.start for n in p.notes if start - 0.05 <= n.start < end - 0.05] if p.notes is not None else list(start + attacks(sound(r, [p], start, end)))
    return np.array(sorted(out))


# --- form -----------------------------------------------------------------------------------------

def variation(r: Run, ps: list[Part], start: float, end: float) -> dict[str, float]:
    """`distinct` = share of the bars that are not an exact copy of an earlier one, `most` = share taken by the most used bar. Empty bars do not count. Of several parts, the whole."""
    rows = bars(r, start, end)
    prints: list[list[Any]] = [[] for _ in rows]
    for p in ps:
        if p.notes is not None:
            for i, (a, b) in enumerate(rows):
                here = [n for n in p.notes if a - 0.05 <= n.start < b - 0.05]
                prints[i] += sorted((p.track["id"], round(float(beat_at(r, n.start) - beat_at(r, a)) * 4), n.pitch) for n in here)
        else:
            kinds: list[np.ndarray] = []
            for i, (a, b) in enumerate(rows):
                x = sound(r, [p], a, b).mean(1)
                if np.sqrt(np.mean(x ** 2)) < 2e-3:
                    continue
                same = next((k for k, y in enumerate(kinds) if _same(x, y)), None)
                if same is None:
                    kinds.append(x)
                prints[i].append((p.track["id"], len(kinds) - 1 if same is None else same))
    count = Counter(tuple(p) for p in prints if p)
    return {"distinct": len(count) / sum(count.values()), "most": max(count.values()) / sum(count.values())} if count else {"distinct": 0.0, "most": 0.0}


def _same(x: np.ndarray, y: np.ndarray) -> bool:
    """The same recording twice, a few milliseconds apart at most."""
    n = min(len(x), len(y))
    x, y = x[:n], y[:n]
    c = np.fft.irfft(np.fft.rfft(x, 2 * n) * np.conj(np.fft.rfft(y, 2 * n)))
    near = max(c[:500].max(), c[-500:].max())
    return bool(near > 0.97 * np.sqrt((x ** 2).sum() * (y ** 2).sum()))


def swell(r: Run, ps: list[Part], start: float, end: float) -> dict[str, float]:
    """Does a part breathe? `range` = dB between its softer and its louder bars, `grows` = last quarter against the first."""
    x = sound(r, ps, start, end)
    rows = [loud(x[round((a - start) * SR):round((b - start) * SR)]) for a, b in bars(r, start, end)]
    rows = [v for v in rows if v > -60]
    if len(rows) < 3:
        return {"range": 0.0, "grows": 0.0}
    q = max(1, len(rows) // 4)
    return {"range": float(np.percentile(rows, 90) - np.percentile(rows, 10)), "grows": float(np.mean(rows[-q:]) - np.mean(rows[:q]))}


def top(notes: list[Note]) -> list[int]:
    """The line the ear follows: the highest note of each attack."""
    rows: dict[int, int] = {}
    for n in notes:
        k = round(n.start / 0.06)
        rows[k] = max(n.pitch, rows.get(k, 0))
    return [rows[k] for k in sorted(rows)]


def cuts(x: np.ndarray, below: float = -24.0) -> list[float]:
    """Seconds at which the sound stops dead: from near its usual level to silence within 10 ms. A note that is let go takes longer."""
    p = db(np.maximum(frames(x, 0.005), 1e-12))
    loud = p[p > -60]
    if not len(loud):
        return []
    usual = float(np.percentile(loud, 70))
    p = np.append(p, [-120, -120, -120])      # the end of the sound counts
    return [round(i * 0.005, 2) for i in range(1, len(p) - 2) if p[i - 1] > usual + below and p[i + 1] < -72 and p[i + 2] < -72 and p[i] > -72]


def fall(x: np.ndarray) -> dict[str, float]:
    """How a sound ends: `last` = level of the final 50 ms compared with its usual level, `seconds` = time from 6 dB to 35 dB under it, once and for all."""
    p = db(frames(x, 0.05))
    usual = float(np.percentile(p[p > -60], 70)) if (p > -60).any() else 0.0
    smooth = np.convolve(p, np.ones(4) / 4, "same") if len(p) > 4 else p
    high, low = np.flatnonzero(smooth > usual - 6), np.flatnonzero(smooth > usual - 35)
    return {"last": float(p[-1] - usual), "seconds": float((low[-1] - high[-1]) * 0.05) if len(high) and len(low) else 0.0}


def loud(x: np.ndarray) -> float:
    """Plain level in dB, silence included: to compare one stretch with another."""
    return float(db(np.mean(x ** 2))) if len(x) else -120.0


def bright(x: np.ndarray) -> float:
    """Centre of the spectrum in Hz."""
    m = x.mean(1)
    if len(m) < 4096:
        return 0.0
    spec = np.mean([np.abs(np.fft.rfft(m[i:i + 4096] * np.hanning(4096))) ** 2 for i in range(0, len(m) - 4095, 4096)], 0)
    f = np.arange(len(spec)) * SR / 4096
    return float((spec ** 0.5 * f).sum() / ((spec ** 0.5).sum() + 1e-12))


def width(x: np.ndarray) -> float:
    """Stereo: 0 = mono, 1 = as much at the sides as in the middle."""
    m, s = x.mean(1), (x[:, 0] - x[:, 1]) / 2
    return float(np.sqrt((s ** 2).mean() / ((m ** 2).mean() + 1e-12)))


# --- parts with a job -----------------------------------------------------------------------------

def pitch_at(r: Run, ps: list[Part], a: float, b: float) -> int | None:
    """The pitch class the parts give between two moments: the longest note, or the strongest pitch in the sound."""
    held: Counter[int] = Counter()
    for p in ps:
        if p.notes is not None:
            for n in p.notes:
                if (shared := min(n.end, b) - max(n.start, a)) > 0:
                    held[n.pitch % 12] += shared
        elif len(x := sound(r, [p], a, b)) > 2000 and np.abs(x).max() > 3e-3:
            held[int(salience(x).argmax())] += b - a
    return held.most_common(1)[0][0] if held else None


def roots(r: Run, ps: list[Part], start: float, end: float) -> float:
    """Share of the chords on which the parts begin with the bass note of the chord."""
    beat = 60 / r.before["bpm"]
    got = [pitch_at(r, ps, c["start"], c["start"] + 0.45 * beat) == chord_root(c["name"]) for c in r.before["chords"] if start - 0.05 <= c["start"] < end - 0.05]
    return float(np.mean(got)) if got else 0.0


def approach(notes: list[Note], chords: list[dict[str, Any]]) -> float:
    """Share of the chord changes that a bass walks into: its last note before them is a step (1 or 2 semitones) from the first one after."""
    got = []
    for c, d in zip(chords, chords[1:]):
        last, first = [n for n in notes if c["start"] - 0.05 <= n.start < d["start"] - 0.05], [n for n in notes if abs(n.start - d["start"]) < 0.12]
        if last and first and chord_root(c["name"]) != chord_root(d["name"]):
            got.append((last[-1].pitch - first[0].pitch) % 12 in (1, 2, 10, 11))
    return float(np.mean(got)) if got else 0.0


def own_way(lead: list[Note], second: list[Note]) -> float:
    """Share of the moves of a melody in which the second voice does not just go the same way: it stays, or moves against it. Two hands stuck together give 0."""
    got = []
    for a, b in zip(lead, lead[1:]):
        x, y = ([n.pitch for n in second if n.start - 0.05 <= t.start < n.end - 0.02] for t in (a, b))
        if x and y and a.pitch != b.pitch:
            got.append((y[-1] - x[-1]) * (b.pitch - a.pitch) <= 0)
    return float(np.mean(got)) if got else 0.0


def still(r: Run, but: tuple[str, ...] = (), spans: list[tuple[float, float]] | None = None, tolerance: float = 3.0) -> tuple[float, str]:
    """The old tracks still play in these stretches, about as loud as before: turning one down a little to make room is fine, losing it is not. (score of the worst one, what it is)"""
    worst, seen = 1.0, ""
    p, new = r.result(), parts(r)
    rest = split(r, new)[1] if new else p
    for t in r.before["tracks"]:
        if t["name"] in but:
            continue
        now = next((x for x in rest["tracks"] if x["id"] == t["id"]), None) or r.track(rest, t["name"])
        for a, b in spans or [(0.0, r.before["duration"])]:
            was = r.rms(r.audio(r.before, [t["name"]], a, b))
            if was < -60:
                continue
            change = r.rms(r.audio(rest, [now["name"]], a, b)) - was if now else -99.0
            score = float(np.clip(1 - max(0.0, abs(change) - tolerance) / 4, 0, 1))
            if score < worst or not seen:
                worst, seen = min(worst, score), f"{t['name']} {change:+.1f} dB"
    return worst, seen


def is_minor(p: dict[str, Any]) -> float:
    """1 when the chords and the key of a project say minor, 0 when both say major."""
    roots = [c["name"] for c in p["chords"]]
    home = 1.0 if "min" in p["key"].lower() else 0.0 if p["key"] else 0.5
    if not roots:
        return home
    first = 1.0 if re.match(r"[A-G][#b]?(m(?!aj)|-|dim)", roots[0]) else 0.0
    return max(home, first * 0.8)
