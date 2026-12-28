"""Plays the drum hits with an instrument that has notes, following the chords of the song."""
import numpy as np
from scipy.signal import butter, find_peaks, sosfiltfilt

from plak.core import lang

PARAMETERS = {
    "track": ("drums", "drums to follow", "track"),
    "instrument": ("piano", "instrument"),
    "style": ("full", "character (full = bass, chords and high notes; light = single notes)", ["full", "light", "arpeggio"]),
    "where": ("", "stretch", "stretch"),
    "mute": (False, "silence the drums there"),
}
SR = 48_000
KICKS, SNARES, TOMS = {35, 36}, {37, 38, 39, 40}, {41, 43, 45, 47, 48, 50}


def _family(pitch):
    return "kick" if pitch in KICKS else "snare" if pitch in SNARES else "tom" if pitch in TOMS else "cymbal"


def heard(x, start):
    """[(time, family, velocity)] of the hits in a drum sound, by where in the spectrum each one rises."""
    out, step, ms = [], SR // 200, SR // 1000
    fine = np.r_[np.zeros(60), np.abs(x[: len(x) // ms * ms]).reshape(-1, ms).max(1), np.zeros(20)]
    jump = np.maximum(0, fine - np.maximum.reduce([np.roll(fine, k) for k in range(1, 6)]))         # where the whole sound leaps, to the millisecond
    for family, low, high, least in (("kick", 30, 110, 0.25), ("snare", 300, 3000, 0.4), ("cymbal", 7000, 16000, 0.15)):
        band = np.abs(sosfiltfilt(butter(4, [low, high], "bandpass", fs=SR, output="sos"), x))
        n = len(band) // step
        level = np.sqrt((band[: n * step].reshape(n, step) ** 2).mean(1))
        rise = np.maximum(0, level - np.maximum(np.roll(level, 3), np.roll(level, 6)))
        rise[:2] = level[:2]
        top = np.percentile(rise[rise > 0], 99) if (rise > 0).any() else 0
        if top < 1e-4:
            continue
        peaks, _ = find_peaks(np.r_[0, rise, 0], height=least * top, distance=16)
        for p in peaks - 1:
            near = jump[5 * p: 5 * p + 70]                  # a low sound takes time to rise: the hit is up to 60 ms before
            out.append((start + max(0, 5 * p - 60 + int(np.argmax(near > 0.3 * near.max()))) / 1000, family, float(min(1, 0.4 + 0.6 * rise[p] / top))))
    kicks = [t for t, family, _ in out if family == "kick"]
    # the click of a kick also rises where the snare is: with a kick, only a snare as loud as the others counts
    return sorted(h for h in out if h[1] != "snare" or h[2] > 0.88 or all(abs(h[0] - k) > 0.025 for k in kicks))


def _hits(o, track, a, b):
    if track["kind"] == "midi":
        return [(n["start"], _family(n["pitch"]), n["velocity"]) for n in o.notes(track["id"], a, b)]
    try:
        return [(n["start"], _family(n["pitch"]), n["velocity"]) for n in o.transcribe(track["id"], a, b)]
    except Exception:       # the model that writes drums down is not here: by ear, more roughly
        return heard(np.asarray(o.audio(track["id"], a, b, dry=True).mean(1), np.float64), a)


def _near(tone, centre, low, high):
    """The note with this name closest to `centre`, inside the instrument's range."""
    found = [p for p in range(max(0, int(low)), min(127, int(high)) + 1) if p % 12 == tone]
    return min(found, key=lambda p: abs(p - centre)) if found else None


def _voicing(tones, before, low, high):
    """The chord in the middle of the keyboard, moving as little as it can from the one before."""
    centre = np.mean(before) if before else 60
    shapes = []
    for i in range(len(tones)):
        first = _near(tones[i], centre - 4, low, high)
        if first is None:
            continue
        shape = [first]
        for tone in tones[i + 1:] + tones[:i]:
            shape.append(next((p for p in range(shape[-1] + 1, shape[-1] + 13) if p % 12 == tone), shape[-1]))
        if shape[-1] <= high:
            shapes.append(shape)
    return min(shapes, key=lambda s: abs(np.mean(s) - centre) + 0.2 * sum(min(abs(p - q) for q in before) for p in s) if before else abs(np.mean(s) - centre)) if shapes else []


def play(hits, chords, beat, style, low, high):
    """The notes of the instrument, hit by hit."""
    out, before, turn = [], [], 0
    starts = [c["start"] for c in chords]
    kicks = [t for t, family, _ in hits if family == "kick"]
    for t, family, velocity in hits:
        i = int(np.searchsorted(starts, t + 0.06)) - 1
        if i < 0 or t > chords[i]["end"] + 0.06:
            continue
        chord = chords[i]
        root, tones = chord["bass"], chord["tones"]
        tones = tones[tones.index(chord["root"]):] + tones[:tones.index(chord["root"])] if chord["root"] in tones else tones
        left = max(0.1, chord["end"] - t)
        if style == "arpeggio":
            ladder = [p for p in range(max(int(low), 48), min(int(high), 84) + 1) if p % 12 in tones]
            turn = 0 if family == "kick" and t - chord["start"] < 0.1 else turn         # each chord starts again from the bottom
            notes, long, loud = [ladder[turn % len(ladder)]] if ladder else [], beat, 0.75
            turn += 1
        elif family == "kick":
            bass = _near(root, 36 if low <= 36 else low + 6, low, high)
            fifth = (chord["root"] + 7) % 12
            notes = [bass] + ([bass + (fifth - root) % 12] if style == "full" and fifth in tones and fifth != root and bass is not None else [])
            following = next((k for k in kicks if k > t + 0.05), t + 2 * beat)
            long, loud = min(following - t, 2 * beat), 0.95
        elif family == "snare":
            before = _voicing(tones[:4], before, low, high)
            notes, long, loud = (before if style == "full" else before[-1:]), beat * 0.75, 0.8
        elif family == "tom":
            notes, long, loud = [_near(tones[turn % len(tones)], 52, low, high)], beat * 0.5, 0.8
            turn += 1
        else:
            top = [p for p in range(max(int(low), 72), min(int(high), 88) + 1) if p % 12 in tones] or [_near(tones[0], high, low, high)]
            notes, long, loud = [top[turn % len(top)]], beat * 0.4, 0.5
            turn += 1
        out += [{"pitch": int(p), "start": float(t), "duration": float(max(0.06, min(long, left))), "velocity": float(min(1, loud * (0.35 + 0.65 * velocity)))}
                for p in dict.fromkeys(p for p in notes if p is not None)]
    return out


def run(o, track, instrument, style, where, mute):
    drums = o.track(track)
    a, b = o.span(where)
    chords = [c for bar in o.bars() for c in bar["chords"] if c["tones"] and c["end"] > a and c["start"] < b]
    if not chords:
        raise ValueError(o.say("The chords there are unknown: analyze the song first"))
    found = o.instruments(instrument)
    if not found:
        raise ValueError(o.say("There is no instrument like “{name}”", name=instrument))
    if found[0]["role"] == "drums":
        raise ValueError(o.say("“{name}” has no notes: pick an instrument that can play a melody", name=found[0]["name"]))
    o.progress(0.2)
    hits = _hits(o, drums, a, b)
    notes = play(hits, chords, 60 / o.project["bpm"], style, found[0]["low"], found[0]["high"])
    if not notes:
        raise ValueError(o.say("No hits recognized on “{name}” in that stretch", name=drums["name"]))
    name = lang.t("{instrument} on the drums", instrument=found[0]["name"])
    o.new_part(name, found[0]["id"], notes)
    if mute and not where:
        o.apply([{"op": "track.update", "trackId": drums["id"], "patch": {"mute": True}}], lang.t("Muted “{name}”", name=drums["name"]))
    elif mute:
        o.apply([o.curve(drums["id"], [(a, -100.0), (b, -100.0)])], lang.t("“{name}” silent from bar {first} to {last}", name=drums["name"], first=o.bar(a), last=o.bar(b)))
    count = {k: sum(f == k for _, f, _ in hits) for k in ("kick", "snare", "tom", "cymbal")}
    return o.say("“{name}”: {notes} notes over {hits} hits from bar {first} to {last} ({kick} kicks, {snare} snares, {tom} toms, {cymbal} cymbals). Chords: {chords}.",
                 name=name, notes=len(notes), hits=len(hits), first=o.bar(a), last=o.bar(b), chords=", ".join(list(dict.fromkeys(c["name"] for c in chords))[:12]), **count)


def test(o):
    beat, bars = 0.5, o.bars()
    drums = o.new_part("Groove", "drums", [
        *({"pitch": 36, "start": i * 1.0 + 0.004, "duration": 0.1, "velocity": 0.9} for i in range(16)),            # on 1 and 3
        *({"pitch": 38, "start": i * 1.0 + 0.5, "duration": 0.1, "velocity": 0.8} for i in range(16)),              # on 2 and 4
        *({"pitch": 42, "start": i * 0.25, "duration": 0.05, "velocity": 0.5} for i in range(64))], role="drums")
    text = run(o, drums, "piano", "full", "bars 1-4", True)
    part = o.tracks("piano")[0]
    notes = o.notes(part["id"])
    assert "48 hits" in text and "8 kicks, 8 snares" in text and notes[-1]["start"] < 8, text

    def chord_at(t):
        return next(c for b in bars for c in b["chords"] if c["start"] <= t + 0.06 < c["end"] + 0.06)

    for i in range(8):
        low = [n for n in notes if abs(n["start"] - (i + 0.004)) < 0.001 and n["pitch"] < 55]
        assert low and min(n["pitch"] for n in low) % 12 == chord_at(i)["bass"], (i, low)                           # each kick: the bass of its chord
        middle = [n for n in notes if abs(n["start"] - (i + 0.5)) < 0.001 and n["pitch"] < 72]
        assert {n["pitch"] % 12 for n in middle} == set(chord_at(i + 0.5)["tones"]), (i, middle)                    # each snare: its whole chord
    assert all(n["pitch"] % 12 in chord_at(n["start"])["tones"] for n in notes)
    high = [n for n in notes if n["pitch"] >= 72]
    assert len({round(n["start"], 2) for n in high}) == 32 and len({n["pitch"] for n in high}) >= 4                 # the cymbals: single notes, not always the same
    assert o.level(drums, 0.0, 7.9) < -90 and min(q["value"] for q in o.track(drums)["automation"]["gainDb"]) == -100
    # and it is what is heard: under each kick the bass note of the chord sounds, not another one
    sound = o.play("piano", [n for n in notes if n["pitch"] < 55])
    for i in (0, 2, 4, 6):
        x = sound[int((i + 0.05) * SR): int((i + 0.45) * SR)].mean(1)
        s = np.abs(np.fft.rfft(x * np.hanning(len(x)), 1 << 17))
        energy = [sum(s[int(440 * 2 ** ((p - 69) / 12) * (1 << 17) / SR)] for p in range(28, 64) if p % 12 == k) for k in range(12)]
        assert int(np.argmax(energy)) in chord_at(i)["tones"] and energy[chord_at(i)["bass"]] > 3 * np.median(energy), (i, energy)
    # by ear, on drums whose hits are known: kick on 1 and 3, snare on 2 and 4
    real = heard(np.asarray(o.audio(next(t["id"] for t in o.tracks("drums") if t["kind"] == "audio"), 0, 16, dry=True).mean(1), np.float64), 0)
    for family, first in (("kick", 0.0), ("snare", 0.5)):
        got = [t for t, f, _ in real if f == family]
        assert len(got) == 16 and all(abs(t - first - k) < 0.02 for k, t in enumerate(got)), (family, got)
    try:
        run(o, drums, "drums", "full", "", False)
    except ValueError:
        return
    raise AssertionError("a drum kit has no notes")
