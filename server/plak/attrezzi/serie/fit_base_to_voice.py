"""Makes a backing follow the voice sung over it: the same bars, the same chords."""
import re

import numpy as np
from scipy.signal import correlate

from plak.core import lang

PARAMETERS = {
    "other": ("", "song the voice comes from", "song"),
    "vocals": ("vocals", "voice", "track"),
    "do": ("both", "what to match", ["both", "timing", "chords"]),
    "backing": ("", "tracks whose chords change (none = every instrument except drums)", "tracks"),
    "preview": (False, "only say what would change"),
}
SR, HOP = 48_000, 480           # the voices are compared every 10 ms
NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
FIXED = ("mix", "vocals", "drums", "kick", "snare", "toms", "hihat", "cymbals", "fx")


def _curve(bench, track):
    """How loud a voice is every 10 ms, and how it changes: the same recording gives the same curve, whatever volume or pitch it has."""
    out, length = [], bench.project["duration"]
    for a in np.arange(0.0, length - 0.02, 30.0):
        x = bench.audio(track["id"], a, min(length, a + 30), dry=True).mean(1)
        n = len(x) // HOP
        out.append(np.sqrt((x[: n * HOP].reshape(n, HOP) ** 2).mean(1)))
    return np.log10(np.concatenate(out or [np.zeros(1)]) + 1e-3)


def _pieces(voice, level):
    """The stretches where the voice plays without being cut: [(start, end)], at most 20 s each."""
    out = []
    for c in sorted((c for c in voice["clips"] if not c["muted"]), key=lambda c: c["start"]):
        a, b = c["start"], c["start"] + c["duration"]
        while b - a > 0.05:
            end = b if b - a < 24 else a + 20
            part = level[int(a * 100): int(end * 100)]
            if len(part) >= 150 and part.max() > -2 and part.std() > 0.1:
                out.append((a, end))
            a = end
    return out


def _place(part, whole):
    """Where `part` is in `whole`, and how alike they are there (1 = the same recording)."""
    n = len(part)
    if len(whole) < n:
        return 0, 0.0
    part = part - part.mean()
    sums = np.cumsum(np.r_[0, whole])
    squares = np.cumsum(np.r_[0, whole ** 2])
    mean = (sums[n:] - sums[:-n]) / n
    power = np.sqrt(np.maximum(1e-9, squares[n:] - squares[:-n] - n * mean ** 2))
    alike = correlate(whole, part, "valid") / (power * np.sqrt((part ** 2).sum()) + 1e-9)
    alike[power < 0.05 * np.sqrt(n)] = 0
    at = int(alike.argmax())
    return at, float(alike[at])


def _matches(here, there, pieces, ratios):
    """[(start, end, time there, ratio)]: a second of the other song lasts `ratio` seconds here."""
    best = []
    for ratio in ratios:
        scaled = np.interp(np.arange(int(len(there) * ratio)) / ratio, np.arange(len(there)), there)
        found = [(a, b, *_place(here[int(a * 100): int(b * 100)], scaled)) for a, b in pieces]
        found = [(a, b, (at / 100 + a - int(a * 100) / 100) / ratio, ratio) for a, b, at, alike in found if alike > 0.75]
        if sum(b - a for a, b, *_ in found) > sum(b - a for a, b, *_ in best) + 0.5:
            best = found
    return best


def _chords(bars):
    out = []
    for c in (c for bar in bars for c in bar["chords"] if c["tones"]):
        if out and out[-1]["name"] == c["name"] and c["start"] - out[-1]["end"] < 0.05:
            out[-1]["end"] = c["end"]
        else:
            out.append(dict(c))
    return out


def _at(chords, t):
    return next((c for c in chords if c["start"] - 0.01 <= t < c["end"] - 0.01), None)


def _like(chord, shift, tones):
    mine = {(x + shift) % 12 for x in chord["tones"]}
    return len(mine & set(tones)) / max(len(mine), len(tones))


def _shift(chord, root, tones):
    """How many semitones bring a chord as close as possible to another. Notes in common count, and the same root; a note a semitone away from one of the
    chord counts against more than the root is worth: under a minor chord its relative major is right, the major with the same name is not."""
    def value(s):
        moved = {(x + s) % 12 for x in chord["tones"]}
        clash = sum(any((x - y) % 12 in (1, 11) for y in tones) for x in moved - set(tones))
        return _like(chord, s, tones) + 0.4 * ((chord["root"] + s) % 12 == root) - 0.5 * clash - 0.01 * abs(s)
    return max(range(-6, 6), key=value)


def _renamed(name, shift):
    def note(m):
        step = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[m[1]] + {"#": 1, "b": -1, "": 0}[m[2]]
        return NAMES[(step + shift) % 12]
    head, slash, low = name.partition("/")
    return re.sub(r"^([A-G])([#b]?)", note, head) + (slash + re.sub(r"^([A-G])([#b]?)", note, low) if slash else "")


def _onset(x, start, t):
    """The attack nearest to `t` in this sound, just before it: there a cut is not heard. `t` itself if nothing starts there."""
    a = int((t - start - 0.09) * SR)
    part = np.abs(x[max(0, a): a + int(0.18 * SR)])
    n = len(part) // 48
    if a < 0 or n < 60:
        return t
    level = part[: n * 48].reshape(n, 48).max(1)
    before = np.array([level[max(0, i - 12): i].max() if i else level[0] for i in range(n)])
    jump = level - before
    return t if jump.max() < 0.15 * max(1e-3, level.max()) else t - 0.09 + int(np.argmax(jump > 0.5 * jump.max())) / 1000 - 0.004


def _cut(o, track, plan):
    """The operations that shift a track by the semitones of each stretch of `plan`: [(start, end, semitones)]."""
    if track["kind"] == "midi":
        ops = []
        for c in track["clips"]:
            notes = []
            for n in c["notes"] or []:
                a = c["start"] + n["start"] - c["offset"]
                b, moved = a + n["duration"], False
                for s, e, by in [(-1e9, plan[0][0], 0), *plan, (plan[-1][1], 1e9, 0)]:
                    left, right = max(a, s - 0.04 if not moved else s), min(b, e)
                    if right - left > (0.06 if moved else 0.001) and (moved or a < e - 0.04):
                        left = max(a, left)
                        notes.append({"pitch": min(127, max(0, n["pitch"] + by)), "velocity": n["velocity"], "start": left - c["start"] + c["offset"], "duration": right - left})
                        moved = True
            ops.append({"op": "clip.update", "trackId": track["id"], "clipId": c["id"], "patch": {"notes": notes}})
        return ops
    length = o.project["duration"]
    edges = sorted({t for s, e, _ in plan for t in (s, e) if 0.1 < t < length - 0.1})
    places = {t: _onset(o.audio(track["id"], max(0.0, t - 0.2), min(length, t + 0.2), dry=True).mean(1), max(0.0, t - 0.2), t) for t in edges}
    ops = []
    for c in track["clips"]:
        a, b = c["start"], c["start"] + c["duration"]
        cuts = [a, *sorted({places[t] for t in edges if a + 0.05 < places[t] < b - 0.05}), b]
        for k, (s, e) in enumerate(zip(cuts, cuts[1:])):
            by = next((by for p, q, by in plan if p <= (s + e) / 2 < q), 0)
            patch = {"start": s, "offset": c["offset"] + s - a, "duration": e - s, "transpose": c["transpose"] + by,
                     "fadeIn": c["fadeIn"] if not k else 0.0, "fadeOut": c["fadeOut"] if e == b else 0.0}
            if k:
                ops.append({"op": "clip.add", "trackId": track["id"], "clip": {**{n: c[n] for n in ("name", "gainDb", "assetId", "stretch", "muted")}, **patch}})
            else:
                ops.append({"op": "clip.update", "trackId": track["id"], "clipId": c["id"], "patch": patch})
    return ops


def run(o, other, vocals, do, backing, preview):
    if not other:
        raise ValueError(o.say("Which song does the voice come from? Its project in Plak is needed"))
    voice, song = o.track(vocals), o.other(other)
    singers = song.tracks("vocals", audible=False) or song.tracks("mix", audible=False)
    if voice["kind"] != "audio" or not singers:
        raise ValueError(o.say("There are no separated vocals to compare in “{name}”", name=song.project["name"] if not singers else voice["name"]))
    here = _curve(o, voice)
    pieces = _pieces(voice, here)
    tempo = song.project["bpm"] / o.project["bpm"]
    found = []
    for singer in singers[:3]:
        found = max(found, _matches(here, _curve(song, singer), pieces, sorted({tempo, 1.0, tempo * 2, tempo / 2}, key=lambda r: abs(np.log(r / tempo)))),
                    key=lambda m: sum(b - a for a, b, *_ in m))
    # another singer can look alike for a few seconds, never for a good part of the track
    if sum(b - a for a, b, *_ in found) < 0.25 * sum(b - a for a, b in pieces) or not found:
        raise ValueError(o.say("The voice of “{voice}” isn’t in “{name}”: pick the project it was taken from", voice=voice["name"], name=song.project["name"]))
    # stretches with the same place in the other song are one, silences included
    spans = []
    for a, b, there, ratio in found:
        zero = a - there * ratio            # where the other song would begin here
        if spans and spans[-1][3] == ratio and abs(spans[-1][2] - zero) < 0.03:
            spans[-1][1] = b
        else:
            spans.append([a, b, zero, ratio])
    said, ops = [], []

    # timing: the first beat of the singer's bars against ours
    downbeats = np.array([bar["start"] for bar in o.bars()])
    beat, meter = 60 / o.project["bpm"], o.project["timeSignature"][0]
    sung = np.array([bar["start"] for bar in song.bars()])
    moves = []
    for a, b, zero, ratio in spans:
        ones = np.array([t for t in zero + sung * ratio if a - beat * meter < t < b])
        ones = ones if len(ones) else np.array([zero + sung[np.abs(zero + sung * ratio - a).argmin()] * ratio])
        gaps = np.array([(downbeats - t)[np.abs(downbeats - t).argmin()] for t in ones])
        moves.append(float(np.median(gaps)))
    if do != "chords":
        far = [(m, s) for m, s in zip(moves, spans) if abs(m) > 0.04 * beat]
        for c in voice["clips"]:
            middle = c["start"] + c["duration"] / 2
            k = min(range(len(spans)), key=lambda i: max(spans[i][0] - middle, middle - spans[i][1], 0))
            if abs(moves[k]) > 0.04 * beat:
                start = c["start"] + moves[k]
                cut = max(0.0, -start)          # what would end up before the beginning of the song
                ops.append({"op": "clip.update", "trackId": voice["id"], "clipId": c["id"], "patch": {"start": start + cut, "offset": c["offset"] + cut, "duration": c["duration"] - cut}})
        if far:
            said.append(o.say("The first beats of the voice were {beats} beats off those of the backing: now they coincide.", beats=", ".join(dict.fromkeys(f"{-m / beat:+.2g}" for m, _ in far))))
            spans = [[a + m, b + m, zero + m, ratio] if abs(m) > 0.04 * beat else [a, b, zero, ratio] for m, (a, b, zero, ratio) in zip(moves, spans)]
        else:
            said.append(o.say("The voice and the backing already share the first beat of each bar."))

    # chords: under each word, the chord it was sung on
    if do != "timing":
        mine, theirs = _chords(o.bars()), _chords(song.bars())
        if not mine or not theirs:
            raise ValueError(o.say("The chords of “{name}” are unknown: analyze it first", name=(o if not mine else song).project["name"]))
        beats = o.beats()
        onto = lambda t: float(beats[np.abs(beats - t).argmin()]) if np.abs(beats - t).min() < beat / 2 else t
        up = {c["transpose"] for c in voice["clips"]}
        pitch = round(max(up, key=lambda v: sum(c["duration"] for c in voice["clips"] if c["transpose"] == v)))
        plan, alike = [], np.zeros(3)
        for a, b, zero, ratio in spans:
            wanted = [{**c, "start": onto(zero + c["start"] * ratio), "end": onto(zero + c["end"] * ratio), "root": (c["root"] + pitch) % 12, "tones": [(x + pitch) % 12 for x in c["tones"]]}
                      for c in theirs]
            first, last = onto(a), onto(b)
            edges = sorted({first, last, *(t for c in (*mine, *wanted) for t in (onto(c["start"]), onto(c["end"])) if first < t < last)})
            for s, e in zip(edges, edges[1:]):
                now, want = _at(mine, (s + e) / 2), _at(wanted, (s + e) / 2)
                if e - s < beat / 2 or not now or not want:
                    continue
                by = _shift(now, want["root"], want["tones"])
                alike += (e - s) * np.array([1, _like(now, 0, want["tones"]), _like(now, by, want["tones"])])
                if plan and plan[-1][2] == by and abs(plan[-1][1] - s) < 0.01:
                    plan[-1][1] = e
                else:
                    plan.append([s, e, by])
        if backing:
            tracks = [o.track(name.strip()) for name in backing.split(",") if name.strip()]
        else:
            tracks = [t for t in o.tracks() if t["role"] not in FIXED and t["id"] != voice["id"]]
        if any(by for *_, by in plan) and not tracks:
            raise ValueError(o.say("There are no instruments whose chords can change: separate the backing first"))
        if any(by for *_, by in plan):
            for t in tracks:
                ops += _cut(o, t, plan)
            chords = []
            for c in o.project["chords"]:
                for s, e, by in [(-1e9, plan[0][0], 0), *plan, *((q[1], r[0], 0) for q, r in zip(plan, plan[1:]) if r[0] - q[1] > 0.01), (plan[-1][1], 1e9, 0)]:
                    if min(e, c["end"]) - max(s, c["start"]) > 0.05:
                        chords.append({"start": max(s, c["start"]), "end": min(e, c["end"]), "name": _renamed(c["name"], by)})
            ops.append({"op": "project.update", "patch": {"chords": sorted(chords, key=lambda c: c["start"])}})
            said.append(o.say("Chords in common with the singer’s song: {before:.0%}, now {after:.0%}, moving {tracks} in {n} stretches from bar {first} to {last}.",
                              before=alike[1] / alike[0], after=alike[2] / alike[0], tracks=", ".join(t["name"] for t in tracks), n=sum(by != 0 for *_, by in plan),
                              first=o.bar(plan[0][0]), last=o.bar(plan[-1][1])))
        elif alike[0]:
            said.append(o.say("The chords already go with the voice ({alike:.0%} of the notes in common).", alike=alike[1] / alike[0]))
        else:
            said.append(o.say("No chords are known where the voice sings."))
    if preview and ops:
        return o.say("This is what I would do (nothing changed).") + " " + " ".join(said)
    if not ops:
        return " ".join([*said, o.say("Nothing has changed.")])
    o.apply(ops, lang.t("Backing matched to “{name}”", name=song.project["name"]))
    return " ".join(said)


def test(o):
    # the singer's song: a voice at 120 bpm on Am F C G, one chord per bar. Here the same voice comes in a beat late on a backing that goes C Dm G F.
    song = o.variant("The singer's song")
    rng, clip = np.random.default_rng(3), []
    for bar in range(8):
        for k, long in ((0, 0.4), (1, 0.7), (2.5, 0.3), (3, 0.35)):
            clip.append((bar * 2 + k * 0.5 + 0.01, long * rng.uniform(0.7, 1), [57, 53, 60, 55][bar % 4] + [12, 16, 19, 12][int(k)], rng.uniform(0.3, 1)))
    x = np.zeros(16 * SR)
    for t, long, pitch, loud in clip:
        n, i = int(long * SR), int(t * SR)
        x[i: i + n] += 0.3 * loud * np.sin(2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * np.arange(n) / SR) * np.minimum(1, np.minimum(np.arange(n), n - np.arange(n)) / 480)
    x = np.stack([x, x], 1)
    grid = {"beats": (np.arange(32) * 0.5).tolist(), "downbeats": (np.arange(8) * 2.0).tolist()}
    names = lambda four: [{"start": i * 2.0, "end": i * 2.0 + 2, "name": four[i % 4]} for i in range(8)]
    for t in song.tracks(audible=False):
        song.apply([{"op": "track.remove", "trackId": t["id"]}], "empty")
    song.new_track("Singer", x, role="vocals")
    song.apply([{"op": "project.update", "patch": {**grid, "chords": names(["Am", "F", "C", "G"])}}], "chords")
    for t in o.tracks(audible=False):
        o.apply([{"op": "track.remove", "trackId": t["id"]}], "empty")
    voice = o.new_track("Voice", x[: 12 * SR], start=2.5, role="vocals")
    tones = {"C": (48, 52, 55), "Dm": (50, 53, 57), "G": (43, 47, 50), "F": (41, 45, 48)}
    four = ["C", "Dm", "G", "F"]
    keys = o.new_part("Keys", "piano", [{"pitch": p + 12, "start": i * 2.0, "duration": 1.9} for i in range(8) for p in tones[four[i % 4]]])
    y = np.zeros(16 * SR)
    for i in range(8):
        for p in tones[four[i % 4]]:
            y[i * 2 * SR: i * 2 * SR + 90_000] += 0.1 * np.sin(2 * np.pi * 440 * 2 ** ((p - 69) / 12) * np.arange(90_000) / SR) * np.exp(-np.arange(90_000) / 40_000)
    pad = o.new_track("Pad", np.stack([y, y], 1), role="pad")
    o.apply([{"op": "project.update", "patch": {**grid, "chords": names(four)}}], "chords")
    before = o.project
    text = run(o, song.project["id"], voice, "both", "", True)
    assert o.project == before and "nothing changed" in text, text
    text = run(o, song.project["id"], voice, "both", "", False)
    assert "+1 beats off" in text and "now 100%" in text, text
    assert abs(o.track(voice)["clips"][0]["start"] - 2.0) < 0.011, o.track(voice)["clips"]
    # under the voice, from bar 2 on, the notes are now those of the chords it was sung on: Am F C G
    sung = {"Am": {9, 0, 4}, "F": {5, 9, 0}, "C": {0, 4, 7}, "G": {7, 11, 2}}
    for bar in range(1, 7):
        name = ["Am", "F", "C", "G"][(bar - 1) % 4]
        a, own = bar * 2.0, tones[four[bar % 4]]
        assert {n["pitch"] % 12 for n in o.notes(keys, a - 0.05, a + 1.9)} == sung[name], (bar, o.notes(keys, a - 0.05, a + 1.9))
        clip = next(c for c in o.track(pad)["clips"] if c["start"] <= a + 1 < c["start"] + c["duration"])
        assert {(p + clip["transpose"]) % 12 for p in own} == sung[name] and abs(clip["offset"] - clip["start"]) < 1e-6, (bar, clip)        # moved in pitch, not in time
    assert [c["name"] for c in o.project["chords"]][:7] == ["C", "Am", "F", "C", "G", "Am", "F"], o.project["chords"]
    minor, major = {"root": 9, "tones": [0, 4, 9]}, {"root": 0, "tones": [0, 4, 7]}
    assert _shift(major, 9, minor["tones"]) == 0 and _shift(minor, 0, major["tones"]) == 0 and _shift(major, 7, [2, 7, 11]) == -5
    assert [n["pitch"] for n in o.notes(keys, 0, 1.9)] == [60, 64, 67] and o.track(pad)["clips"][0]["transpose"] == 0        # before the voice nothing changes
    assert "already share" in run(o, song.project["id"], voice, "timing", "", False)
