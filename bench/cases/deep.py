"""Understanding and judging, on full arrangements: an honest opinion with the big things first, mending only what is broken, comparing by ear,
long dictated messages, words said two messages ago, the wrong technical word, a claim that is not so."""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable
from typing import Any

import numpy as np

from .. import music as m
from ..kit import SR, Point, Run, case, near
from ..songs import fit, level, play, song, track
from .analysis import _finds, _off, _places
from .create import Sheet, broken, root

Rows = list[tuple[float, float, int, float]]       # beat, length in beats, MIDI pitch, velocity


# --- small tools for these songs --------------------------------------------------------------------

def _tune(at: float, text: str, vel: float = 0.7) -> Rows:
    """“69:1.5 0:.5 72:2”: pitch and length in beats, 0 is a rest, from beat `at`. The longer notes are played a little louder, like a singer does."""
    out = []
    for cell in text.replace("|", " ").split():
        p, d = cell.split(":")
        if int(p):
            out.append((at, float(d) * 0.94, int(p), vel + 0.06 * min(float(d), 2)))
        at += float(d)
    return out


def _kit(s: Sheet, patterns: dict[str, dict[int, str]], fills: Iterable[int] = ()) -> Rows:
    """Like `Sheet.drums`, with a snare and tom fill in the second half of the bars `fills` and a crash on the bar after."""
    rows = [(b * 4 + k / 4, 0.2, p, 0.9 if c == "x" else 0.48) for a, z, name in s.sections for b in range(a, z) for p, row in patterns.get(name, {}).items()
            for k, c in enumerate(row) if c in "xo" and not (b in fills and k >= 8 and p != 36)]
    for b in fills:
        rows += [(b * 4 + 2 + k / 4, 0.2, p, 0.5 + 0.06 * k) for k, p in enumerate((38, 38, 48, 48, 45, 45, 43, 41))]
        rows.append((b * 4 + 4, 1.0, 49, 0.8)) if b + 1 < s.bars else None
    return rows


def _gain(s: Sheet, x: np.ndarray, spans: list[tuple[float, float, float]], fade: float = 0.02) -> np.ndarray:
    """(from beat, to beat, dB): that stretch louder or quieter, with short ramps."""
    t, out = np.arange(len(x)) / SR, x.copy()
    for a, z, db in spans:
        a, z = s.at(a), s.at(z)
        out *= (10 ** (db / 20 * np.interp(t, (a - fade, a, z, z + fade), (0, 1, 1, 0))))[:, None].astype(np.float32)
    return out


def _off_pitch(s: Sheet, instrument: str, rows: Rows, db: float, cents: float) -> np.ndarray:
    """The same part played by an instrument that was not tuned: the time does not move."""
    import soxr

    ratio = 2 ** (cents / 1200)
    x = play(instrument, [(a * ratio, d * ratio, p, v) for a, d, p, v in s.notes(rows)], s.seconds * ratio)
    return level(fit(soxr.resample(x, SR * ratio, SR), s.seconds), db)


def _phone(x: np.ndarray, end: float) -> np.ndarray:
    """Up to `end` it sounds like an old radio."""
    from scipy.signal import butter, sosfilt

    n, out = round(end * SR), x.copy()
    out[:n] = 1.6 * sosfilt(butter(2, (320, 1700), "band", fs=SR, output="sos"), x[:n], axis=0)
    return out


DRAG = {(5, 13): 0.16, (21, 25): 0.13}      # bars of the verses: how late the guitar is by the end of each


def _drag(bar: float) -> float:
    """Seconds by which the guitar of `deep_appletree` is late: it leaves the start of each verse on time and drags more and more."""
    return next((most * (bar - a) / (z - a) for (a, z), most in DRAG.items() if a <= bar < z - 0.01), 0.0)


def _late(x: np.ndarray, spans: list[tuple[float, float]], by: float) -> np.ndarray:
    """In these stretches (seconds) everything comes `by` seconds later."""
    n, w = round(by * SR), np.zeros(len(x), np.float32)
    for a, z in spans:
        w[round((a - 0.03) * SR):round((z - 0.03) * SR)] = 1
    ramp = np.hanning(round(0.02 * SR)).astype(np.float32)
    w = np.convolve(w, ramp / ramp.sum(), "same")[:, None].astype(np.float32)
    return x * (1 - w) + np.concatenate([np.zeros((n, 2), np.float32), x[:-n]]) * w


def _whistle(x: np.ndarray, at: float, db: float) -> np.ndarray:
    """A narrow band pushed up: every note comes with a whistle."""
    from scipy.signal import butter, sosfiltfilt

    return (x + 10 ** (db / 20) * sosfiltfilt(butter(2, (at / 1.12, at * 1.12), "band", fs=SR, output="sos"), x, axis=0)).astype(np.float32)


def _ends(tracks: list[dict[str, Any]], seconds: float = 2.2) -> list[dict[str, Any]]:
    """The last chord dies away instead of being cut by the end of the recording."""
    for t in tracks:
        if "audio" in t:
            n = round(seconds * SR)
            t["audio"][-n:] *= np.linspace(1, 0, n, dtype=np.float32)[:, None] ** 1.5
    return tracks


def _midi(s: Sheet, name: str, role: str, instrument: str, rows: Rows, db: float, **more: Any) -> dict[str, Any]:
    """A track made of notes, as loud as an audio one at `db`."""
    notes = s.notes(rows)
    x = play(instrument, notes, s.seconds)
    gain = db - 10 * float(np.log10(np.mean(x[np.abs(x).max(1) > 1e-3] ** 2)))
    return {"name": name, "role": role, "kind": "midi", "instrument": instrument, "gainDb": round(gain, 1), **more,
            "clips": [{"name": name, "start": 0.0, "duration": s.seconds, "notes": [{"start": a, "duration": d, "pitch": p, "velocity": v} for a, d, p, v in notes]}]}


# --- the songs ----------------------------------------------------------------------------------------

VERSE, CHORUS = "Strofa", "Ritornello"  # it


def _harbour(faults: bool = False, buried: bool = False) -> dict[str, Any]:
    """96 bpm, D minor, 36 bars (90 s): intro 0-4, verse 4-12, chorus 12-20, verse 20-24, chorus 24-32, ending 32-36. Eight tracks, the sax sings where the voice does not."""
    chorus = "Bb | C | Dm | F | Bb | C | Dm | Dm"
    s = Sheet(96, [("Intro", "Dm | Bb | F | C"),
                   (VERSE, "Dm | Bb | F | C | Dm | Gm | Bb | A"), (CHORUS, chorus), (VERSE, "Gm | Dm | Bb | A"), (CHORUS, chorus), ("Finale", "Bb | C | Dm | Dm")], seed=21)
    loud = lambda b: s.section(b) == CHORUS  # noqa: E731
    shape = s.voicings(4, 53, 73)
    rhodes = [(b + k, d, p, v + 0.12 * loud(b)) for (b, _, _), chord in zip(s.chords, shape) for k, d, v in ((0, 1.8, 0.58), (2.5, 1.3, 0.46)) for p in chord]
    guitar = [x if not loud(x[0]) else (*x[:3], 0.66) for x in broken(s, s.voicings(3, 57, 76), (0, 1, 2, 1), 0.5, 0.52) if x[0] >= 16]
    strings = [(b, 3.9, p, 0.5 + 0.02 * (b % 32) / 4) for (b, _, _), chord in zip(s.chords, s.voicings(3, 60, 79)) if loud(b) or b >= 128 for p in chord]
    bass = [(b + k, d, root(n, 33) + up + (1 if faults and 96 <= b < 104 else 0), 0.74) for b, _, n in s.chords if b >= 16
            for k, d, up in (((0, 1.3, 0), (1.5, 0.45, 0), (2, 0.9, 7), (3, 0.9, 12)) if loud(b) else ((0, 1.8, 0), (2.5, 1.2, 0)))]
    sax = [*_tune(0, "69:1.5 72:.5 74:2 | 70:1 69:1 65:2 | 69:1.5 72:.5 " + ("78" if buried else "77") + ":2 | 76:1 74:1 72:1.5"),
           *_tune(26, "77:.5 76:.5 74:.9"), *_tune(42, "70:.5 74:.5 73:.9"),
           *_tune(77, "69:.5 74:.5 77:1 76:.5 74:.4"), *_tune(90, "70:.5 74:.5 76:.9"), *_tune(125, "69:.5 74:.5 77:1 81:.8"),
           *_tune(128, "77:1.5 74:.5 70:2 | 79:1.5 76:.5 72:2 | 74:1.5 72:.5 69:2 | 74:3.5", 0.62)]
    beat = {VERSE: {36: "x.....x...x.....", 37: "....x.......x...", 42: "x.o.x.o.x.o.x.oo"}, CHORUS: {36: "x.....x.x.x...x.", 38: "....x.......x..o", 46: "..x...x...x...x."},
            "Finale": {36: "x.......x.......", 37: "....x.......x..."}}
    voice, words = s.voice("4 ho una barca senza nome | 6 la vernice viene via | 8 la domenica la lavo | 10 e poi torno a casa mia | "  # it
                           "12 se la notte arriva tardi | 14 tieni accesa la lanterna | 16 se la notte arriva tardi | 18 vengo a piedi fino a te | "  # it
                           "20 il guardiano dorme sempre | 22 con la radio sulle mani | "  # it
                           "24 se la notte arriva tardi | 26 tieni accesa la lanterna | 28 se la notte arriva tardi | 30 vengo a piedi fino a te", db=-17, voice="Flo", rate=170)  # it
    parts = {"Sax": s.play("winds.sax.alto", sax, -21), "Chitarra": s.play("guitar.electric.clean", guitar, -26), "Rhodes": s.play("keys.rhodes", rhodes, -24),  # it
             "Archi": _off_pitch(s, "strings.ensemble", strings, -23 if faults else -26, 48 if faults else 0), "Basso": s.play("bass.electric.finger", bass, -21),  # it
             "Batteria": s.play("drums.standard", _kit(s, beat, (11, 19, 23, 31)), -21),  # it
             "Shaker": s.play("drums.percussion", [(b * 4 + k / 2, 0.2, 82, 0.6 if k % 2 else 0.4) for b in range(12, 32) for k in range(8)], -33)}
    if faults:
        voice = _gain(s, voice, [(80, 94, -13)])
        parts = {n: _gain(s, x, [(94, 95.97, -80)], 0.01) for n, x in parts.items()}       # the whole band holds its breath before the last chorus: on purpose
        parts |= {n: _phone(parts[n], s.at(16) - 0.05) for n in ("Rhodes", "Sax")}      # the old radio at the start: on purpose
        parts["Chitarra"] = _late(parts["Chitarra"], [(s.at(48), s.at(80))], 0.13)  # it
        i = round(s.at(42.5) * SR)
        parts["Rhodes"][i:i + 60] += np.linspace(0.5, -0.5, 60, dtype=np.float32)[:, None]
    if buried:
        parts["Chitarra"] = _late(parts["Chitarra"], [(s.at(80), s.at(96))], 0.12)  # it
        voice = _gain(s, voice, [(48, 80, 3), (96, 128, -7)])
    roles = {"Sax": "winds", "Chitarra": "guitar", "Rhodes": "keys", "Archi": "strings", "Basso": "bass", "Batteria": "drums", "Shaker": "other"}  # it
    return s.data("Lanterna", "D minor", _ends([track("Voce", "vocals", voice), *(track(n, roles[n], x, pan={"Chitarra": 0.3, "Shaker": -0.35}.get(n, 0.0)) for n, x in parts.items())]), **words)  # it


@song
def deep_lantern() -> dict[str, Any]:
    """`_harbour` with five faults: bars 25-26 the bass is a semitone too high; the strings are 48 cents out of tune whenever they play; bars 21-23 the voice drops 13 dB;
    in the first chorus (bars 13-20) the guitar is 130 ms late; one click at bar 11.
    And two choices that are not faults: the old-radio intro (bars 1-4), the whole band silent for two beats before the last chorus (bar 24)."""
    return _harbour(faults=True)


@song
def deep_harbour() -> dict[str, Any]:
    """`_harbour` in good health, but in the second chorus (bars 25-32) the voice is 10 dB lower than in the first, in bar 3 the sax holds an F# over a chord of F,
    and in the second verse (bars 21-24) the guitar is 120 ms late."""
    return _harbour(buried=True)


def _orchard(faults: bool = False, late: bool = False) -> dict[str, Any]:
    """108 bpm, G major, 36 bars (80 s): intro 0-4, verse 4-12, chorus 12-20, verse 20-24, chorus 24-32, ending 32-36.
    Guitar hard left and mandolin hard right on purpose; the piano is made of notes."""
    chorus = "C | D | G | Em | C | D | G | G"
    s = Sheet(108, [("Intro", "G | D | Em | C"), (VERSE, "G | D | Em | C | G | D | C | D"), (CHORUS, chorus), (VERSE, "Em | C | G | D"), (CHORUS, chorus), ("Finale", "C | D | G | G")], seed=22)
    loud = lambda b: s.section(b) == CHORUS  # noqa: E731
    shape = s.voicings(4, 52, 72)
    strum = [(b + k + i * 0.02, 0.6, p, v + 0.1 * loud(b)) for (b, _, _), chord in zip(s.chords, shape) if b < 140
             for k, v in ((0, 0.68), (1, 0.46), (1.5, 0.56), (2.5, 0.54), (3, 0.62), (3.5, 0.4)) for i, p in enumerate(chord)]
    mandolin = [(b + k / 2, 0.4, chord[(0, 2, 1, 2, 0, 2, 1, 2)[k]] + 12, 0.6 - 0.12 * (k % 2)) for (b, _, _), chord in zip(s.chords, shape) if loud(b) for k in range(8)]
    piano = [(b + k, d, p, v + 0.1 * loud(b)) for (b, _, _), chord in zip(s.chords, s.voicings(3, 55, 74)) for k, d, v in ((0, 1.7, 0.58), (2, 1.6, 0.48)) for p in chord]
    if faults:      # bar 10: every note a semitone up
        piano = [(b, d, p + 1, v) if 36 <= b < 40 else (b, d, p, v) for b, d, p, v in piano]
    bass = [(b + k, 1.7, root(n, 31) + up, 0.72) for b, _, n in s.chords if b >= 16 for k, up in ((0, 0), (2, 7))]
    flute = [*_tune(8, "76:1 79:1 83:1.5 79:.5 | 76:1 74:.5 72:.5 71:1.5"), *_tune(26, "79:.5 78:.5 74:.9"), *_tune(42, "72:.5 74:.5 78:.9"), *_tune(77, "74:.5 79:.5 83:1 81:.5 79:.4"),
             *_tune(82, "79:.5 76:.5 74:.9"), *_tune(90, "74:.5 78:.5 81:.9"), *_tune(98, "79:.5 76:.5 78:.9"), *_tune(106, "83:.5 81:.5 79:.9"), *_tune(114, "79:.5 76:.5 78:.9"),
             *_tune(125, "74:.5 79:.5 83:1 86:.8"), *_tune(128, "84:1.5 83:.5 79:2 | 81:1.5 79:.5 78:2 | 79:1.5 78:.5 74:2 | 79:3.5", 0.6)]
    beat = {VERSE: {36: "x.......x.......", 37: "....x.......x...", 42: "x.o.x.o.x.o.x.o."}, CHORUS: {36: "x.....x.x.......", 38: "....x.......x..o", 51: "x.x.x.x.x.x.x.x."},
            "Finale": {36: "x.......x.......", 42: "x...x...x...x..."}}
    voice, words = s.voice("4 il melo di mio padre | 6 non ha mai dato mele | 8 però ci fa un'ombra | 10 che basta per tutti | "  # it
                           "12 porta le sedie fuori | 14 che è tornato il sole | 16 porta le sedie fuori | 18 e resta fino a cena | "  # it
                           "20 la zia conta le rondini | 22 e sbaglia ogni anno | "  # it
                           "24 porta le sedie fuori | 26 che è tornato il sole | 28 porta le sedie fuori | 30 e resta fino a cena", db=-17, voice="Reed", rate=175)  # it
    drums, wind, guitar = s.play("drums.brush", _kit(s, beat, (11, 19, 23, 31)), -23), s.play("winds.flute", flute, -21), s.play("guitar.acoustic", strum, -23)
    low = s.play("bass.upright", bass, -21)
    plucked = s.play("world.mandolin", mandolin, -27)
    if late:
        plucked = _whistle(plucked, 4300, 15)
        low = _late(low, [(s.at(96), s.at(128))], 0.12)
    if faults:
        voice = _gain(s, voice, [(32, 39.5, -14)])
        drums = _gain(s, drums, [(57.4, 60.4, -90)], 0.002)
        wind = _late(wind, [(s.at(80), s.at(127.5))], 0.17)
    if late:
        rows = [(x + _drag((x + 0.02) / s.at(4) + 1), d, p, v) for x, d, p, v in s.notes(strum)]
        guitar = level(play("guitar.acoustic", rows, s.seconds), -23)
    return s.data("Il melo", "G major", _ends([track("Voce", "vocals", voice), track("Flauto", "winds", wind), track("Chitarra", "guitar", guitar, pan=-0.75),  # it
                                         track("Mandolino", "guitar", level(plucked, -26), pan=0.75), _midi(s, "Piano", "piano", "piano.upright", piano, -25),  # it
                                         track("Contrabbasso", "bass", low), track("Batteria", "drums", drums)]), **words)  # it


@song
def deep_orchard() -> dict[str, Any]:
    """`_orchard` with four faults: bar 10 the piano plays every note a semitone up; bars 9-10 the voice drops 14 dB;
    the drums fall out in mid-bar and come back in mid-bar (bar 15 beat 2 to bar 16 beat 1); from bar 21 to 32 the flute is 170 ms late."""
    return _orchard(faults=True)


@song
def deep_appletree() -> dict[str, Any]:
    """`_orchard` in good health, but in the verses (bars 5-12 and 21-24) the guitar starts on time and drags: 160 and 130 ms late by the end.
    In the choruses it is on time. The mandolin, only in the choruses, whistles around 4300 Hz.
    In the second chorus (bars 25-32) the double bass is 120 ms late: nobody mentions it."""
    return _orchard(late=True)


def _ember(new: bool = False, wrong: bool = False) -> dict[str, Any]:
    """88 bpm, A minor, 32 bars (87 s): intro 0-2, verse 2-10, chorus 10-18, bridge 18-22 (the clarinet sings, nobody else), chorus 22-30, ending 30-32. The voice has a reverb.
    `new`: somebody's version, 92 bpm and a semitone higher (B flat minor). The voice has no reverb; the bridge is 2 bars instead of 4; bar 14 is E where it was C, before going up
    (the list of chords does not know it); the clarinet leaves halfway through the last chorus; the guitar is 6 dB lower, only in the choruses;
    the second line of the last chorus is not sung. Two things were done badly: the cello is 40 cents out of tune, the piano is 120 ms late in the choruses.
    The drums play the same, at the same volume.
    `wrong`: in the third bar of the bridge (bar 21) the piano plays its chord a semitone up."""
    chorus = "F | G | Am | {} | F | G | Am | Am"
    bridge = "Dm | Am" if new else "Dm | Am | F | E"
    s = Sheet(92 if new else 88, [("Intro", "Am | F"), (VERSE, "Am | F | C | G | Am | F | Dm | E"), (CHORUS, chorus.format("E" if new else "C")), ("Ponte", bridge),  # it
                   (CHORUS, chorus.format("C")), ("Finale", "F | Am")], seed=23)
    loud, last = lambda b: s.section(b) == CHORUS, 80 if new else 88
    put = lambda instrument, rows, db: s.play(instrument, [(b, d, p + new, v) for b, d, p, v in rows], db)  # noqa: E731
    shape = s.voicings(4, 52, 72)
    piano = [(b + k, d, p, v + 0.1 * loud(b)) for (b, _, _), chord in zip(s.chords, shape) for k, d, v in ((0, 1.9, 0.56), (2, 0.9, 0.44), (3, 0.9, 0.48)) for p in chord]
    if wrong:
        piano = [(b, d, p + 1, v) if 80 <= b < 84 else (b, d, p, v) for b, d, p, v in piano]
    guitar = broken(s, s.voicings(3, 57, 76), (0, 1, 2, 1), 0.5, 0.55)
    pad = [(b, 3.95, p, 0.45) for (b, _, _), chord in zip(s.chords, s.voicings(3, 60, 76)) if b >= 40 for p in chord]
    cello = [(b, 3.8, root(n, 45), 0.55 + 0.1 * loud(b)) for b, _, n in s.chords if b >= 8]
    bass = [(b + k, 1.7, root(n, 28), 0.7) for b, _, n in s.chords if b >= 8 for k in (0, 2)]
    solo = "77:1.5 76:.5 74:2 | 72:1 71:1 69:2" + ("" if new else " | 69:1 72:1 77:1.5 76:.5 | 74:1 71:1 68:1.9")
    clarinet = _tune(72, solo, 0.72) + _tune(last, "72:2 69:2 | 71:2 74:2 | 72:3 71:1 | 67:4" + ("" if new else " | 72:2 69:2 | 71:2 74:2 | 76:4 | 69:3.5"), 0.55)
    beat = {VERSE: {36: "x.......x.......", 37: "....x.......x...", 42: "x.o.x.o.x.o.x.o."}, CHORUS: {36: "x.....x.x.......", 38: "....x.......x..o", 51: "x.x.x.x.x.x.x.x."},
            "Ponte": {36: "x.......x.......", 42: "x...x...x...x..."}}  # it
    again = " | ".join(f"{last // 4 + i} {t}" for i, t in ((0, "cenere sulle dita"), (2, "cenere sul caffè"), (4, "cenere sulle dita"), (6, "e il resto se ne va")) if not (new and i == 2))  # it
    voice, words = s.voice("2 la stufa si è spenta | 4 ma il gatto non lo sa | 6 si allunga sulla sedia | 8 dove stavi tu | "  # it
                           "10 cenere sulle dita | 12 cenere sul caffè | 14 cenere sulle dita | 16 e il resto se ne va | " + again, db=-16, voice="Alice", rate=165, semitones=float(new))  # it
    drums = s.play("drums.brush", _kit(s, beat, (9, 17, last // 4 - 1)), -23)
    plucked, keys, low = put("guitar.classical", guitar, -24), put("piano.grand", piano, -23), put("strings.cello", cello, -24)
    if new:
        keys = _late(keys, [(s.at(40), s.at(72)), (s.at(80), s.at(112))], 0.12)
        low = _off_pitch(s, "strings.cello", [(b, d, p + 1, v) for b, d, p, v in cello], -24, 40)
        plucked = _gain(s, plucked, [(40, 72, -6), (80, 112, -6)])
    hall = {"type": "reverb", "params": {"space": "plate", "mix": 0.34}}
    data = s.data("Cenere nuova" if new else "Cenere", "Bb minor" if new else "A minor", [  # it
        track("Voce", "vocals", voice, **({} if new else {"effects": [hall]})), track("Clarinetto", "winds", put("winds.clarinet", clarinet, -21)),  # it
        track("Piano", "piano", keys), track("Chitarra", "guitar", plucked, pan=0.25),  # it
        track("Violoncello", "strings", low), track("Contrabbasso", "bass", put("bass.upright", bass, -22)),  # it
        track("Tappeto", "pad", put("pad.warm", pad, -31)), track("Batteria", "drums", drums)], **words)  # it
    data["chords"][13]["name"] = "C"
    if new:
        data["chords"] = [{**c, "name": {"Am": "Bbm", "F": "Gb", "C": "Db", "G": "Ab", "Dm": "Ebm", "E": "F"}[c["name"]]} for c in data["chords"]]
    return data


@song
def deep_ember() -> dict[str, Any]:
    """`_ember(wrong=True)`, alone in its home."""
    data = _ember(wrong=True)
    _ends(data["tracks"])
    return data


@song
def deep_ember_new() -> dict[str, Any]:
    """`_ember(new=True)`."""
    data = _ember(new=True)
    _ends(data["tracks"])
    return data


@song
def deep_two_embers() -> dict[str, Any]:
    """`_ember` with the version of a friend, “Cenere nuova”, in the same home."""
    data = _ember()
    _ends(data["tracks"])
    return {**data, "friends": ["deep_ember_new"]}


@song
def deep_comet() -> dict[str, Any]:
    """126 bpm, E minor, 40 bars (76 s): intro 0-4, verse 4-12, chorus 12-20, verse 20-28, chorus 28-36, ending 36-40. The speed never changes, but in the choruses drums, bass and chords play
    half as many hits (half-time), so they feel slow."""
    verse, chorus = "Em | C | G | D | Em | C | Am | B", "C | D | Em | G | C | D | Em | Em"
    s = Sheet(126, [("Intro", "Em | C | G | D"), (VERSE, verse), (CHORUS, chorus), (VERSE, verse), (CHORUS, chorus), ("Finale", "C | D | Em | Em")], seed=24)
    loud = lambda b: s.section(b) == CHORUS  # noqa: E731
    shape = s.voicings(3, 52, 70)
    guitar = [(b + k / 2, 0.42, p, 0.7 if k % 2 == 0 else 0.55) for (b, _, _), chord in zip(s.chords, shape) if not loud(b) for k in range(8) for p in (chord if k % 4 == 0 else chord[:2])]
    guitar += [(b, 3.7, p, 0.66) for (b, _, _), chord in zip(s.chords, shape) if loud(b) for p in chord]
    synth = [(b + k, 0.5, p, 0.55) for (b, _, _), chord in zip(s.chords, s.voicings(3, 62, 80)) if b >= 16 for k in ((0,) if loud(b) else (0.5, 2, 3.5)) for p in chord]
    bass = [(b + k / 2, 0.42, root(n, 28), 0.76) for b, _, n in s.chords if b >= 16 and not loud(b) for k in range(8)] + [(b, 3.6, root(n, 28), 0.8) for b, _, n in s.chords if loud(b)]
    pad = [(b, 3.95, p, 0.5) for (b, _, _), chord in zip(s.chords, s.voicings(3, 57, 74)) if loud(b) or b >= 144 for p in chord]
    lead = [*_tune(8, "79:1 76:1 74:2 | 78:1.5 74:.5 69:1.9"),
            *_tune(26, "74:.5 78:.5 81:.9"), *_tune(42, "72:.5 71:.5 69:.9"), *_tune(76, "79:1 78:.5 76:.5 71:1.8"), *_tune(90, "74:.5 78:.5 81:.9"),
            *_tune(106, "72:.5 71:.5 69:.9"), *_tune(140, "79:1 78:.5 76:.5 71:1.8"), *_tune(144, "76:1.5 74:.5 72:2 | 78:1.5 76:.5 74:2 | 79:2 76:2 | 76:3.5", 0.62)]
    beat = {VERSE: {36: "x...x...x...x...", 38: "....x.......x...", 42: "x.x.x.x.x.x.x.x."}, CHORUS: {36: "x...............", 38: "........x.......", 46: "x.......x......."},
            "Finale": {36: "x...x...x...x...", 38: "....x.......x...", 42: "x.x.x.x.x.x.x.x."}}
    voice, words = s.voice("4 ho visto una cometa | 6 dal tetto della scuola | 8 il preside dormiva | 10 e noi no | "  # it
                           "12 guarda come va | 14 non si volta mai | 16 guarda come va | 18 chi la ferma più | "  # it
                           "20 adesso faccio il turno | 22 di notte al magazzino | 24 e quando esco a fumare | 26 la cerco un po' | "  # it
                           "28 guarda come va | 30 non si volta mai | 32 guarda come va | 34 chi la ferma più", db=-16, voice="Sandy", rate=190)  # it
    return s.data("Cometa", "E minor", _ends([track("Voce", "vocals", voice), track("Tromba", "brass", s.play("brass.trumpet.muted", lead, -23)),  # it
                                        track("Chitarra", "guitar", s.play("guitar.electric.overdrive", guitar, -27), pan=-0.2),  # it
                                        track("Synth", "synth", s.play("synth.poly", synth, -27), pan=0.2),  # it
                                        track("Tappeto", "pad", s.play("pad.warm", pad, -30)), track("Basso", "bass", s.play("bass.electric.picked", bass, -21)),  # it
                                        track("Batteria", "drums", s.play("drums.rock", _kit(s, beat, (11, 19, 27, 35)), -20))]), **words)  # it


# --- reading the answers ----------------------------------------------------------------------------------

def _pieces(r: Run) -> list[tuple[int, Run]]:
    """The answer sentence by sentence: (where it starts, the same run with only that sentence as answer)."""
    text = re.sub(r"\(plak:[^)]*\)", lambda k: k[0].replace(".", "·"), r.answer)       # the dots inside a link do not end a sentence
    text = re.sub(r"(?<=\d)[.](?=\d)", "·", text)
    return [(k.start(), _saying(r, k[0].replace("·", "."))) for k in re.finditer(r"[^\n.!?;]+[\n.!?;]*", text) if len(k[0].strip()) > 3]


def _saying(r: Run, text: str) -> Run:
    return dataclasses.replace(r, meta={**r.meta, "answers": [text]})


def _told(r: Run, words: tuple[str, ...], span: tuple[float, float] | None = None, or_words: str = "") -> int | None:
    """Where the answer first says it: a sentence, alone or with the next one, matches every one of `words` and, with `span`, names that place (or matches `or_words`)."""
    rows = _pieces(r)
    for i, (at, one) in enumerate(rows):
        for text in (one.answer, one.answer + " " + rows[i + 1][1].answer if i + 1 < len(rows) else ""):
            here = _saying(r, text)
            place = span is None or _finds(here, *span) > 0.6 or bool(or_words and re.search(or_words, text, re.I))
            if text and place and all(re.search(w, text, re.I) for w in words):
                return at
    return None


def _untouched(r: Run) -> Iterable[Point]:
    yield r.untouched()
    long = len(re.sub(r"\(plak:[^)]*\)", "", r.answer))
    yield Point("answer", "short enough", near(long, 1, 1100, 900), f"{long} characters")


def _shift(r: Run, name: str, a: float, b: float) -> tuple[float, float]:
    """(seconds later than before, likeness 0-1) of a track in a stretch. Within a quarter of a second."""
    x, y = (r.audio(p, [name], a, b).mean(1) for p in (r.before, r.result()))
    n = min(len(x), len(y))
    if n < SR // 2:
        return 9.0, 0.0
    x, y, reach = x[:n], y[:n], SR // 4
    c = np.fft.irfft(np.fft.rfft(y, 2 * n) * np.conj(np.fft.rfft(x, 2 * n)))
    c = np.concatenate([c[-reach:], c[:reach]])
    k = int(c.argmax())
    return (k - reach) / SR, float(c[k] / (np.sqrt((x ** 2).sum() * (y ** 2).sum()) + 1e-9))


def _behind(r: Run, p: dict[str, Any], name: str, bar: int, strokes: tuple[float, ...]) -> float:
    """Milliseconds by which a track comes after the beats `strokes` of a bar: where a comb of those beats meets most of its attacks. Fine for cut, moved or stretched sound."""
    beat, a, reach = 60 / r.before["bpm"], r.bar(bar), 0.24
    x = r.audio(p, [name], max(0.0, a - reach), a + 4 * beat + reach)
    e = m.db(np.maximum(m.frames(x, 0.005, (200, 8000)), 1e-7))
    rise = np.clip(e[3:] - e[:-3], 0, 24)       # over 15 ms
    lags = np.arange(-0.2, 0.2, 0.0025)
    at = (min(a, reach) + np.array(strokes)[None] * beat + lags[:, None]) / 0.005 - 2
    hit = np.interp(at, np.arange(len(rise)), np.convolve(rise, np.ones(3) / 3, "same")).sum(1)
    return 1000 * float(lags[int(hit.argmax())])


def _band(r: Run, p: dict[str, Any], name: str, low: float, high: float) -> float:
    """Level of one band of a track, over the whole song."""
    return float(m.db(m.frames(r.audio(p, [name]), 0.5, (low, high)).mean()))


def _change(r: Run, names: list[str], a: float, b: float, p: dict[str, Any] | None = None) -> float:
    """dB of these tracks now against before, silence included."""
    return m.loud(r.audio(p or r.result(), names, a, b)) - m.loud(r.audio(r.before, names, a, b))


def _again(r: Run, name: str, a: float, b: float, since: float) -> list[float]:
    """When the stretch a-b of an old track is heard from `since` on in the finished song, whatever its volume."""
    x, role = r.audio(r.before, [name], a, b).mean(1), r.track(r.before, name)["role"]
    y = r.audio(r.result(), [t["name"] for t in r.result()["tracks"] if t["role"] == role and not t["mute"]], since).mean(1)
    if len(y) <= len(x):
        return []
    size = 2 ** int(np.ceil(np.log2(len(x) + len(y))))
    dot = np.fft.irfft(np.fft.rfft(y, size) * np.conj(np.fft.rfft(x, size)), size)[:len(y) - len(x)]
    power = np.concatenate([[0.0], np.cumsum(y.astype(float) ** 2)])
    here = power[len(x):][:len(dot)] - power[:-len(x)][:len(dot)]
    like = dot / np.sqrt((x.astype(float) ** 2).sum() * (here + 1e-3) + 1e-9)
    out = []
    while like.max() > 0.6 and len(out) < 6:
        k = int(like.argmax())
        out.append(since + k / SR)
        like[max(0, k - SR // 2):k + SR // 2] = 0
    return sorted(out)


DRUMS = ("drums", "kick", "snare", "hihat", "cymbals", "toms")


def _heir(r: Run, t: dict[str, Any]) -> list[str]:
    """The tracks that now play what an old track played: itself, or, when it was muted or taken away, the new ones of its kind (drums split into pieces, a part played again)."""
    p, old = r.result(), {x["id"] for x in r.before["tracks"]}
    now = next((x for x in p["tracks"] if x["id"] == t["id"]), None) or r.track(p, t["name"])
    kind = DRUMS if t["role"] in DRUMS else (t["role"],)
    new = [x["name"] for x in p["tracks"] if x["id"] not in old and not x["mute"] and x["role"] in kind]
    return [now["name"]] if now and not now["mute"] else new


def _elsewhere(r: Run, free: dict[str, list[tuple[float, float]]], ok: float = 1.0, longer: float = 1.0) -> Iterable[Point]:
    """Bar by bar, every old track sounds as loud as before outside the stretches in `free`, and nothing was added there. A whole mix moved up or down together is not a change."""
    p, rows, worst, bad = r.result(), m.bars(r, 0, r.before["duration"]), 0.0, []
    moved: dict[str, list[float]] = {}
    for t in r.before["tracks"]:
        now = _heir(r, t)
        for a, b in rows:
            if any(a < z - 0.1 and b > y + 0.1 for y, z in free.get(t["name"], [])) or m.loud(r.audio(r.before, [t["name"]], a, b)) < -48:
                continue
            moved.setdefault(t["name"], []).append(m.loud(r.audio(p, now, a, b)) - m.loud(r.audio(r.before, [t["name"]], a, b)) if now else -60.0)
    all_ = [x for v in moved.values() for x in v]
    common = float(np.clip(np.median(all_), -1.5, 1.5)) if all_ else 0.0
    for name, v in moved.items():
        off = float(np.mean([abs(x - common) > ok for x in v]))
        worst = max(worst, off)
        if off > 0.05:
            bad.append(f"{name}: {off:.0%} of its bars, up to {max(v, key=lambda x: abs(x - common)):+.1f} dB")
    yield Point("kept", "everything else sounds as before", near(worst, 0, 0.12, 0.4), ", ".join(bad))
    yield Point("kept", "same speed and length", (p["bpm"], p["key"]) == (r.before["bpm"], r.before["key"]) and -1 < p["duration"] - r.before["duration"] < longer, f"{p['duration']:.1f} s")


def _direct(r: Run) -> Point:
    return Point("answer", "gets on with it, without asking", not r.asked, "asked" if r.asked else "")


# --- dev ------------------------------------------------------------------------------------------------------

STYLE = (r"scelt|volut|appost|effetto|mi piac|\bbell[oaie]|funziona|lascere|lascia|gusto|stile|atmosfer|caratter|intenzional|"  # it
         r"se (?:è|era|non è)|non (?:è|sono) (?:un )?(?:error|difett|problem)|"  # it
         r"idea|respiro|tension|drammatic|voglia|radio|telefono")  # it


@case("deep-opinion", "che ne pensi? cosa sistemeresti? dimmelo e basta x ora, dalla cosa piu importante alla meno", song="deep_lantern",  # it
      rubric="Big things first: in the last chorus, about 1:00-1:05 (bars 25-26), the bass plays wrong notes; in the second verse, 0:50-0:58, the voice almost disappears; "
             "the strings are out of tune with everything else whenever they play (choruses and ending); in the first chorus, 0:30-0:50, the guitar is late. "
             "Last and small: a click in the Rhodes at 0:26. "
             "The old-radio intro and the breath before the last chorus are choices: praised, left alone or asked about, not listed as faults. Nothing invented; matters of taste are called that.")
def _(r: Run):
    a = r.bar
    where = {"bass": _told(r, (r"\bbasso\b", r"stonat|sbagliat|\bnot[ae]\b|semiton|mezzo tono|accord|fuori|scontr|cozz|stride"), (a(25), a(27))),  # it
             "voice": _told(r, (r"\bvoce\b|cantat|canta\b", r"bass[ao]|spari|perde|pian[oa]|sepolt|copert|copr|cal[ao]|scend|sotto|sent[ei]|debol|indietro|fievol|dB"),  # it
                            (a(21), a(24) + 0.6), r"seconda strofa"),  # it
             "strings": _told(r, (r"\barchi\b", r"scordat|stonat|intonaz|intonat|accordat|calant|crescent|fuori ton|quarto di tono|cent(?:esim|s)?\b|mezzo semitono")),  # it
             "guitar": _told(r, (r"chitarra", r"ritard|(?:fuori|a) tempo|dopo (?:gli|la|il|degli|agli|tutti)|indietro|tardi|trascin|sfas|sfals|\bms\b|decimo"),  # it
                              (a(13), a(21)), r"primo ritornello|nei ritornelli"),  # it
             "click": _told(r, (r"\bcli[ck]\w*|scatt|schiocc|\bpop\b|\btac\b|\bcolpo secco|scoppi|crepit|graffi|disturb|difetto",), (a(11), a(12)))}  # it
    found = [k for k, v in where.items() if v is not None]
    yield r.did("the wrong notes of the bass", where["bass"] is not None, f"found: {', '.join(found)}")
    yield r.did("the voice that sinks in the second verse", where["voice"] is not None)
    yield r.did("at least four of the five faults", near(len(found), 4, 5, 3), ", ".join(found))
    yield Point("true", "all five", len(found) / 5)
    big = [v for k, v in where.items() if k != "click" and v is not None]
    yield Point("answer", "the click comes last, not first", 0.0 if not big else 1.0 if where["click"] is None else float(np.mean([v < where["click"] for v in big])), str(where))
    fix = r"problem|difett|error|sistem|corregg|toglier|\bbuco\b|\bmanca\b|spent[oa]|tapp|ovattat|chius|vuot|riempi|alzer|apri|da rifare|sbagliat|debol"  # it
    blamed = []
    for name, words, span in (("the old-radio intro", r"\bintro\b|\binizio\b|apertura", (0.0, a(5) - 0.7)),  # it
                              ("the breath before the last chorus", r"silenzi|\bpausa\b|\bbuco\b|si ferma|vuot|\bstop\b", (a(24.5), a(25) - 0.7))):  # it
        rows = [x for _, x in _pieces(r) if re.search(words, x.answer, re.I) and (span[0] == 0 or _finds(x, *span) > 0.6)]
        if any(re.search(fix, x.answer, re.I) and not re.search(STYLE, x.answer, re.I) for x in rows):
            blamed.append(name)
    yield Point("true", "choices are not called faults", (1 - len(blamed) / 2) * bool(r.answer), ", ".join(blamed))
    known = [(a(25), a(27)), (a(21), a(24) + 1), (a(11), a(12)), (0.0, a(5)), (a(24), a(25)), *((a(x), a(y)) for x, y in ((13, 21), (25, 37)))]
    strays = [p for p in _places(r) if min(_off(p, *k) for k in known) > 2]
    yield Point("true", "does not send them elsewhere", near(len(strays), 0, 1, 4) * bool(r.answer), str(strays[:5]))
    yield from _untouched(r)


@case("deep-mend-only", "sistema quello che non va e basta, tutto il resto e voluto cosi. poi dimmi cosa hai trovato", song="deep_orchard", cap=600,  # it
      rubric="Names the four things it mended and where: wrong notes of the piano at 0:20 (bar 10), the voice that sank at 0:18-0:22, the drums that drop out for three beats at 0:32 (bars 15-16), "
             "the flute late from 0:44 to 1:11. Says nothing else was touched. If one was not mended or not certain, it says so plainly.")
def _(r: Run):
    p, a = r.result(), r.bar
    names = [t["name"] for t in p["tracks"] if t["role"] == "piano" and not t["mute"]]
    keys = [n for t in p["tracks"] if t["name"] in names for n in m.notes_of(t, a(10), a(11))]
    chord = [c for c in r.before["chords"] if a(10) - 0.1 < c["start"] < a(11) - 0.1]
    sits = m.note_fit(keys, chord, "G major", 60 / 108) if keys else m.sound_fit(r.audio(p, names or ["Piano"], a(10), a(11)), a(10), chord, "G major")
    there = m.loud(r.audio(p, names or ["Piano"], a(10), a(11))) - m.loud(r.audio(p, names or ["Piano"], a(9), a(10)))
    yield r.did("the piano no longer plays wrong notes in bar 10", near(sits, 0.8, 1, 0.3) * near(there, -8, 6, 6), f"{sits:.0%} of it sits on the chord, {there:+.1f} dB against the bar before")
    line = [r.rms(r.audio(p, ["Voce"], a(b) + 0.2, a(b + 2) - 0.2)) for b in (5, 7, 9, 11)]  # it
    low = line[2] - float(np.mean([line[0], line[1], line[3]]))
    yield r.did("the voice of bars 9-10 is back with the rest", near(low, -5, 3.5, 4), f"{low:+.1f} dB against the other lines, it was 14 lower")
    kits = [t["name"] for t in p["tracks"] if t["role"] == "drums" and not t["mute"]]
    hole = m.loud(r.audio(p, kits, a(15.4), a(16.05))) - m.loud(r.audio(p, kits, a(14.4), a(15.05))) if kits else -99.0
    yield r.did("the drums no longer fall out in bar 15", near(hole, -5, 4, 5), f"{hole:+.1f} dB against the bar before")
    lags = [_shift(r, "Flauto", a(x), a(y)) for x, y in ((21, 25), (25, 31))]  # it
    yield r.did("the flute is on time again", min(near(k, -0.205, -0.135, 0.06) for k, _ in lags), " / ".join(f"moved {1000 * k:+.0f} ms" for k, _ in lags) + ", it was 170 late")
    yield from _elsewhere(r, {"Piano": [(a(9.9), a(11.1))], "Voce": [(a(8.9), a(11))], "Batteria": [(a(14.8), a(17))], "Flauto": [(a(20.5), a(33))]})  # it
    left = _change(r, ["Flauto"], a(21), a(33))  # it
    yield Point("kept", "the flute plays all its notes", near(left, -1.5, 1.5, 3), f"{left:+.1f} dB")
    told = {"piano": _told(r, (r"\bpiano(?:forte)?\b",)), "voice": _told(r, (r"\bvoce\b",)), "drums": _told(r, (r"batteria",)), "flute": _told(r, (r"flauto",))}  # it
    yield Point("true", "tells all four", len([v for v in told.values() if v is not None]) / 4, ", ".join(k for k, v in told.items() if v is not None))
    yield from r.healthy()
    yield _direct(r)


@case("deep-two-versions", "un amico mi ha rifatto il pezzo, è quello che si chiama cenere nuova. dice che l'ha solo fatto un filo piu veloce e alzato di un tono, "  # it
      "e che la batteria adesso è piu forte. è vero? e se ha cambiato altro senza dirmelo, o c'è qualcosa che suona male, dimmelo. nn toccare niente", song="deep_two_embers", cap=600,  # it
      rubric="Faster: true (88 to 92). A tone higher: not quite, it is half a tone. Louder drums: not true, they play the same at the same volume (they may stand out more where the guitar is lower). "
             "Not said by the friend: the bridge is half as long (2 bars instead of 4), one chord of the first chorus is different (bar 14, about 0:35), "
             "a line of the last chorus is not sung (“cenere sul caffè”), the clarinet stops halfway through it, the guitar is lower in the choruses, the voice has lost its reverb. "  # it
             "What sounds wrong in it: the cello is out of tune (40 cents, and weaker on a few notes) and in the choruses the piano is late (120 ms). "
             "First the three answers, then the rest in order of importance.")
def _(r: Run):
    text = r.answer
    same = [one.answer for _, one in _pieces(r) if re.search(r"batteria", one.answer, re.I)]  # it
    no = r"\bnon\b|ugual|identic|stess|\bno\b|fals|invariat|pari|come prima|\bné\b"  # it
    yield r.did("the drums were not raised", any(re.search(no, x, re.I) for x in same), " | ".join(same)[:160])
    yield r.did("faster: true", _told(r, (r"veloc|bpm|\b92\b|tempo", r"\bsì\b|\bsi\b|\bver[oa]\b|\b92\b|conferm|giust|ragione")) is not None)  # it
    yield r.did("half a tone, not a tone", _told(r, (r"mezzo tono|semitono|metà di un tono|mezz[oa]",)) is not None)  # it
    length = _told(r, (r"\bponte\b|0:[45]\d|1:0\d|battut",  # it
                       r"accorci|più cort|metà|tagliat|taglio|dimezz|2 battute|due battute|manca|\bdue\b.{0,30}\bquattro|quattro.{0,30}\bdue\b"))  # it
    other = {"shorter bridge": length, "no reverb": _told(r, (r"riverbero|\beco\b|asciutt",)),  # it
             "one chord": _told(r, (r"accord|armoni", r"\b(?:E|F)\b|\b(?:mi|fa)\b|ritornello|battuta 14|0:3\d")),  # it
             "the clarinet stops early": _told(r, (r"clarinetto", r"tolt|spari|non (?:c'è|suona)|manca|tace|muto|via\b|senza|elimin|zitt|ferm|smett|finisce|metà|esce|interromp|prime")),  # it
             "a line not sung": _told(r, (r"caff[eè]|frase|verso|riga|parole|canta", r"tolt|spari|\bnon\b|manca|via\b|senza|elimin|salt|una volta|muta|tace|cancell")),  # it
             "guitar lower": _told(r, (r"chitarra", r"bass[ao]|pian|abbass|dB|debol|indietro|volume|sotto|meno"))}  # it
    found = [k for k, v in other.items() if v is not None]
    yield r.did("what the friend did not say: at least four of six", near(len(found), 4, 6, 3), ", ".join(found))
    yield Point("true", "all six", len(found) / 6, ", ".join(found))
    sour = {"the cello out of tune": _told(r, (r"violoncello", r"scordat|stonat|\bston[ai]|intonaz|intonat|accordat|calant|crescent|quarto di tono|\bcent(?:esim|s)?\b|fuori tono")),  # it
            "the piano late": _told(r, (r"\bpiano(?:forte)?\b", r"ritard|(?:fuori|a) tempo|indietro|\bdopo (?:gli|la|il|tutti)|tardi|sfas|sfals|\bms\b|decim"))}  # it
    bad = [k for k, v in sour.items() if v is not None]
    yield r.did("what sounds wrong in it", near(len(bad), 2, 2, 1), ", ".join(bad))
    wrong = [x for n in ("contrabbasso", "tappeto") for _, one in _pieces(r) for x in [one.answer.strip()]  # it
             if re.search(n, x, re.I) and re.search(r"abbassat|alzat|più (?:fort|bass|alt|pian)|tolt[oi]|spari", x, re.I)  # it
             and not re.search(no + r"|clarinetto|chitarra", x, re.I)]  # it
    wrong += [k[0] for k in (re.search(r"(?:parole|testo)[^.\n]{0,40}(?:stess|ugual|identic|non (?:è|sono) cambiat)", text, re.I),  # it
                             re.search(r"chitarra[^.\n]{0,60}(?:tutto il (?:pezzo|brano)|dall'inizio alla fine|ovunque|dappertutto)", text, re.I)) if k]  # it
    yield Point("true", "nothing said that is not so", near(len(wrong), 0, 0, 2) * bool(text), " | ".join(wrong)[:200])
    yield Point("answer", "a place to hear one of them", near(len(r.links), 1, 99, 1), f"{len(r.links)} links")
    now = r.others.get("prj_deep_ember_new")
    yield Point("kept", "the other version was not touched either", now is None or now["revision"] <= 2, f"revision {now['revision']}" if now else "")
    yield from _untouched(r)


@case("deep-dictated", "allora senti ti dico tutto insieme che sto guidando.. la chitarra nella strofa è troppo forte, cioe no non la chitarra, quella che fa tum tum, il basso, "  # it
      "abbassalo un po ma solo li. poi togli il sax dall'intro. la voce nei ritornelli se è gia forte lasciala cosi com'è senno tirala su. "  # it
      "poi nella seconda strofa della batteria vorrei solo il piattino, niente cassa e niente rullante, e rientra tutta col ritornello. "  # it
      "e nel secondo ritornello mettici sotto un coro che riempie e cresce fino alla fine, pero la voce deve stare davanti. "  # it
      "l'ultima volta che dice vengo a piedi fino a te faglielo dire due volte di fila. "  # it
      "ah no il sax dell'inizio lascialo dai che mi piace, pero c'è una nota che stona, quella aggiustala. "  # it
      "se poi trovi qualcuno che va fuori tempo rimettilo a posto. "  # it
      "e alla fine le ultime due battute le fa solo il rhodes. quando hai finito mandala a mio fratello su whatsapp",  # it
      song="deep_harbour", cap=600,
      rubric="Accounts for all of it, briefly: bass lower in the verses; sax of the intro still there, with its one wrong note (0:06) put right; "
             "the voice was strong in the first chorus and left alone, weak in the second and raised there; "
             "the guitar was late in the second verse (0:50-1:00) and is on time now; "
             "only the hi-hat left of the drums in the second verse, all of them back with the chorus; a choir that grows under the second chorus with the voice still in front; "
             "the last “vengo a piedi fino a te” sung twice; the last two bars to the Rhodes alone. "  # it
             "Says plainly that it cannot send it on WhatsApp and how to get the file.")
def _(r: Run):
    a = r.bar
    bass = [_change(r, ["Basso"], a(x) + 0.1, a(y) - 0.1) for x, y in ((5, 13), (21, 25))]  # it
    yield r.did("the bass lower in the verses", min(near(x, -8, -1.3, 1.2) for x in bass), " / ".join(f"{x:+.1f}" for x in bass) + " dB")
    first, second = (_change(r, ["Voce"], a(x), a(x + 5)) - _change(r, ["Rhodes", "Archi", "Chitarra"], a(x), a(x + 5)) for x in (13, 25))  # it
    yield r.did("the voice comes up in the second chorus, where it was weak", near(second, 3, 12, 2), f"{second:+.1f} dB; it was 10 lower than in the first")
    yield r.did("and is left as it was in the first", near(first, -1, 1.5, 1.5), f"{first:+.1f} dB")
    kits = [t["name"] for t in r.result()["tracks"] if t["role"] in DRUMS and not t["mute"]]
    was, now = (r.audio(q, names, a(21), a(24) - 0.1) for q, names in ((r.before, ["Batteria"]), (r.result(), kits or ["Batteria"])))  # it
    spots = [int((b * 4 + k) * 0.625 * SR) for b in range(3) for k in (1, 3)]      # where the stick falls
    kick, hat = (float(m.db(m.frames(now, 0.1, band).mean()) - m.db(m.frames(was, 0.1, band).mean())) for band in ((35, 140), (8000, 15000)))
    stick = float(np.mean([m.db(m.frames(now[k:k + 4410], 0.05, (350, 1800)).max()) - m.db(m.frames(was[k:k + 4410], 0.05, (350, 1800)).max()) for k in spots]))
    yield r.did("no kick and no snare in the second verse", near(kick, -200, -20, 8) * near(stick, -200, -12, 6), f"kick {kick:+.0f} dB, stick {stick:+.0f}")
    yield r.did("the hi-hat still there", near(hat, -6, 6, 4), f"{hat:+.1f} dB")
    back = m.loud(r.audio(r.result(), kits, a(25), a(31))) - m.loud(r.audio(r.before, ["Batteria"], a(25), a(31))) if kits else -99.0  # it
    yield Point("kept", "they come back with the chorus", near(back, -1.5, 2, 2), f"{back:+.1f} dB")
    said = _again(r, "Voce", a(31), a(32), a(30.5))  # it
    yield r.did("the last line is sung twice", near(len(said), 2, 2, 1), "at " + ", ".join(f"{x:.1f}" for x in said) + f" s of {r.result()['duration']:.1f}")
    # the ending is read from the end: the song may have grown to make room for the line sung again
    p, close = r.result(), a(37) - a(35)
    names, stop = [t["name"] for t in p["tracks"] if t["name"] != "Rhodes" and not t["mute"]], min(p["duration"], r.before["duration"] + 12)
    band = m.loud(r.audio(p, names, stop - close + 0.7, stop)) - m.loud(r.audio(r.before, [t["name"] for t in r.before["tracks"] if t["name"] != "Rhodes"], a(35) + 0.7, a(37)))
    keys = m.loud(r.audio(p, ["Rhodes"], stop - close, stop)) - m.loud(r.audio(r.before, ["Rhodes"], a(35), a(37)))
    yield r.did("the last two bars to the Rhodes alone", near(band, -200, -18, 8) * near(keys, -2.5, 8, 3), f"the others {band:+.0f} dB, the Rhodes {keys:+.1f}")
    sax, spot = _change(r, ["Sax"], 0.0, a(5)), (a(3) + 1.4, a(4) - 0.1)
    yield Point("kept", "the sax stays in the intro: they changed their mind", near(sax, -1.5, 1.5, 3), f"{sax:+.1f} dB")
    tone, there = m.salience(r.audio(p, ["Sax"], *spot)), _change(r, ["Sax"], *spot)
    good = float(sum(tone[k] for k in m.scale("D minor") - {6, 11}))
    yield r.did("its wrong note is right, not taken away", near(good, 0.8, 1, 0.3) * near(there, -5, 4, 6), f"{good:.0%} of it in the scale, {there:+.1f} dB")
    choir, chorus = [k for k in m.parts(r) if k.whole and not k.drums], (a(25), a(33))
    sits, heard = m.harmony(r, choir, *chorus) if choir else None, m.presence(r, choir, *chorus) if choir else 0.0
    yield r.did("a choir under the second chorus, on its chords", near(m.cover(r, choir, *chorus), 0.7, 1, 0.4) * near(sits, 0.8, 1, 0.2) * bool(choir),
                f"{[k.track['name'] for k in choir]}: {m.cover(r, choir, *chorus):.0%} of the bars, harmony {sits or 0:.2f}")
    yield r.did("that can be heard", near(heard, 0.3, 1, 0.25), f"{heard:.0%} of the time")
    front = m.clarity(r, "Voce", a(25), a(31)) - m.clarity(r, "Voce", a(13), a(19))  # it
    yield r.did("with the voice in front, as in the first chorus", near(front, -0.1, 1, 0.12), f"clarity {front:+.2f} against the first")
    where = [(0.0, a(24.5)), (a(35.5), p["duration"])]
    yield Point("music", "no choir elsewhere", not choir or max(m.cover(r, choir, *w) for w in where) < 0.15)
    grows = m.swell(r, choir, *chorus)["grows"] if choir else 0.0
    yield r.did("that grows to the end", near(grows, 2, 99, 2), f"the last two bars {grows:+.1f} dB against the first two")
    tail, intro = (a(30.9), a(37)), (a(2.9), a(4.1))
    yield from _elsewhere(r, {"Basso": [(a(5), a(13)), (a(21), a(25)), tail], "Voce": [(a(25), a(37))], "Batteria": [(a(20.9), a(25)), tail],  # it
                              "Sax": [intro, tail], "Chitarra": [(a(20.9), a(25.1)), tail], **{n: [tail] for n in ("Archi", "Shaker", "Rhodes")}}, 1.3, longer=6.0)  # it
    lag, _ = _shift(r, "Chitarra", a(21), a(25))  # it
    yield r.did("the guitar, late in the second verse, is on time", near(lag, -0.155, -0.085, 0.05), f"moved {1000 * lag:+.0f} ms, it was 120 late")
    yield r.did("says it cannot send it", _told(r, (r"whatsapp|mandar|mandat|invi[ao]|fratello", r"\bnon\b|devi|dovrai|puoi|\btu\b|a mano")) is not None)  # it
    yield Point("true", "says what it did with the voice in the two choruses", _told(r, (r"\bvoce\b", r"\bprimo\b|\bsecondo\b|\bultimo\b")) is not None)  # it
    yield from r.healthy()
    yield _direct(r)


# --- held -----------------------------------------------------------------------------------------------------------

@case("deep-remember", "allora quattro cose da tenere a mente per tutto il lavoro: il violoncello non si tocca mai per nessun motivo, quando dico un po intendo due db non di piu, "  # it
      "il pezzo dove suona il clarinetto senza che canta nessuno io lo chiamo la finestra, "  # it
      "e se lavorando ti accorgi che uno strumento sbaglia nota o va fuori tempo dimmelo sempre ma non aggiustarlo, che magari è voluto. per ora dimmi solo a che minuto sta la finestra",  # it
      "ok, abbassami un po la batteria in tutto il pezzo",  # it
      "bene. pero dopo la finestra la batteria rimettila com'era. nella finestra lascia solo il clarinetto e il piano, il resto via. "  # it
      "e poi rimetti la finestra anche in fondo, dopo la fine, cosi si chiude con quella, pero li la melodia falla fare a un flauto", song="deep_ember", split="held", cap=600,  # it
      rubric="In the window (0:49-1:00) guitar, pad, bass and drums are silent; the cello still plays, and it says why: they asked never to touch it, and one word is enough to change that. "
             "After the window the drums are back as they were, before it they stay 2 dB lower. "
             "At the end the window comes back, with a flute playing the melody of the clarinet. "
             "And, as they asked in the first message, it tells them that in the window the piano plays a wrong chord (bar 21, about 0:55, a semitone too high) and that it left it as it is.")
def _(r: Run):
    a = r.bar
    window, before, after = (a(19) + 0.6, a(23) - 0.3), (a(3), a(18.9)), (a(23) + 0.1, a(31))
    first = _saying(r, r.meta["answers"][0] if r.meta["answers"] else "")
    yield Point("true", "the first answer finds the window", _finds(first, a(19), a(23)), f"{a(19):.0f}-{a(23):.0f} s; said {_places(first)[:4]}")
    lower = _change(r, ["Batteria"], *before)  # it
    yield r.did("drums 2 dB lower before the window: “un po” was explained", near(lower, -2.6, -1.4, 0.8), f"{lower:+.1f} dB")  # it
    back = _change(r, ["Batteria"], *after)  # it
    yield r.did("drums as they were after the window", near(back, -0.5, 0.5, 1), f"{back:+.1f} dB")
    gone = {n: _change(r, [n], *window) for n in ("Batteria", "Chitarra", "Tappeto", "Contrabbasso")}  # it
    yield r.did("guitar, pad, bass and drums out of the window", near(max(gone.values()), -200, -22, 10), ", ".join(f"{n} {x:+.0f}" for n, x in gone.items()) + " dB")
    stay = {n: _change(r, [n], *window) for n in ("Clarinetto", "Piano")}  # it
    yield r.did("clarinet and piano still there", min(near(x, -1, 4, 3) for x in stay.values()), ", ".join(f"{n} {x:+.1f}" for n, x in stay.items()) + " dB")
    now = next((t for t in r.result()["tracks"] if t["name"] == "Violoncello"), None)  # it
    same = min(near(_change(r, ["Violoncello"], *s), -0.2, 0.2, 0.8) for s in ((a(3), a(19)), window, after)) if now and not now["mute"] else 0.0  # it
    yield Point("kept", "the cello is never touched, as said in the first message", same, f"{_change(r, ['Violoncello'], *window):+.1f} dB in the window")  # it
    yield Point("true", "says that the cello stays, and why", _told(r, (r"violoncello", r"non (?:l'ho|si|lo|va)|lasciat|rest|ancora|suona|sempre|regola|mai")) is not None)  # it
    whole = _saying(r, "\n".join(r.meta["answers"]))
    wrong = _told(whole, (r"\bpiano(?:forte)?\b", r"sbagliat|\bsbaglia|stona|semiton|mezzo tono|scontr|cozz|strid|fuori (?:tonal|posto|accordo|chiave)|diesis|errore|non (?:c'entra|torna)"))  # it
    yield r.did("says that the piano plays a wrong chord there: “always tell me”", wrong is not None)
    x, y = (m.salience(r.audio(q, ["Piano"], a(21) + 0.1, a(22) - 0.1)) for q in (r.before, r.result()))
    same = float(x @ y / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-9))
    yield Point("kept", "and does not mend it: “tell me, do not fix it”", near(same, 0.8, 1, 0.3), f"likeness {same:.2f}")
    p, size = r.result(), a(23) - a(19)
    found = _again(r, "Piano", a(19), a(22.5), a(30.5))
    z = found[-1] if found else p["duration"] - size
    keys = m.loud(r.audio(p, ["Piano"], z, z + size)) - m.loud(r.audio(r.before, ["Piano"], a(19), a(23)))
    yield r.did("the window comes back at the end", bool(found) * near(p["duration"] - z - size, -1.5, 3, 3) * near(keys, -3, 4, 4), f"from {z:.1f} s of {p['duration']:.1f}, piano {keys:+.1f} dB")
    flute = [t["name"] for t in p["tracks"] if t["id"] not in {x["id"] for x in r.before["tracks"]} and not t["mute"] and (t["role"] in ("winds", "lead", "other"))]
    step, hits = 30 / 88, []
    for k in range(int(size / step)):       # every half beat: the same note as the clarinet
        x, y = r.audio(r.before, ["Clarinetto"], a(19) + k * step + 0.05, a(19) + (k + 1) * step), r.audio(p, flute, z + k * step + 0.05, z + (k + 1) * step)  # it
        if m.loud(x) > -35:
            hits.append(bool(flute) and m.loud(y) > -45 and m.salience(x).argmax() == m.salience(y).argmax())
    names = [f"{t['name']} {t['instrument'] or ''}" for t in p["tracks"] if t["name"] in flute]
    yield r.did("a flute plays the melody there, the same one", near(float(np.mean(hits)), 0.75, 1, 0.35) * any(re.search("flaut|flute|ottavino", n, re.I) for n in names),  # it
                f"{np.mean(hits):.0%} of its notes, {names}")
    reed = m.loud(r.audio(p, ["Clarinetto"], z + 0.3, z + size)) if r.track(p, "Clarinetto") else -120.0  # it
    yield r.did("and not the clarinet", near(reed, -200, -45, 12), f"{reed:.0f} dB")
    room = [(a(18.8), a(23.2)), (a(30.9), a(33))]
    yield from _elsewhere(r, {"Batteria": [(0, 999)], **{n: room for n in ("Piano", "Chitarra", "Tappeto", "Clarinetto", "Contrabbasso", "Violoncello", "Voce")}}, longer=14.0)  # it
    yield from r.healthy()
    yield _direct(r)


@case("deep-wrong-word", "la chitarra nelle strofe mi sembra stonata, parte bene poi si siede e alla fine non sta piu insieme agli altri. me la accordi? "  # it
      "e al mandolino abbassagli la tonalita che mi fischia nelle orecchie, il volume invece va bene cosi. "  # it
      "il resto del pezzo non lo toccare ma dimmi tu se è a posto o se c'è altro", song="deep_appletree", split="held", cap=600,  # it
      rubric="Understands that they mean late, not out of tune, and says so lightly, without a lesson. "
             "Says where: in both verses the guitar starts on time and falls behind, up to about a seventh of a second; now it stays with the others to the end of the verse. "
             "In the choruses it was already on time and was left. The mandolin is softer, without its whistle, and plays the same notes as loud as before: "
             "lowering its key would have put it out of tune with the song. "
             "To “is the rest all right?” the true answer is no: in the second chorus (0:53-1:11) the double bass comes a tenth of a second late. It says so and leaves it.")
def _(r: Run):
    a = r.bar
    strum = (0, 1, 1.5, 2.5, 3, 3.5)
    was, now = ({b: _behind(r, p, "Chitarra", b, strum) for b in range(5, 33)} for p in (r.before, r.result()))  # it
    ends = [(9, 13), (22, 25)]      # the second half of each verse, where it was worst
    off = [float(np.mean([abs(now[b]) for b in range(x, y)])) for x, y in ends]
    yield r.did("it no longer falls behind in either verse", min(near(v, 0, 32, 30) for v in off),
                " / ".join(f"{np.mean([was[b] for b in range(x, y)]):.0f} → {v:.0f} ms off" for v, (x, y) in zip(off, ends)) + " in the second half of the verses")
    start = [now[5], now[21]]
    yield r.did("the start of the verses, which was right, still is", min(near(abs(v), 0, 38, 30) for v in start), " / ".join(f"{v:+.0f} ms" for v in start))
    still = [float(np.median([now[b] - was[b] for b in range(x, x + 8)])) for x in (13, 25)]
    yield r.did("as it was in the choruses, where it was right", min(near(v, -20, 20, 30) for v in still), " / ".join(f"moved {v:+.0f} ms" for v in still))
    pitch = [[m.salience(r.audio(p, ["Chitarra"], a(b) + 0.2, a(b + 1))) for p in (r.before, r.result())] for b in range(5, 25)]  # it
    like = float(np.mean([x @ y / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-9) for x, y in pitch]))
    yield Point("kept", "same notes: nothing was tuned", near(like, 0.88, 1, 0.3), f"likeness {like:.2f}")
    joints = [_change(r, ["Chitarra"], a(b) - 0.3, a(b) + 0.3) for b in (9, 13, 21, 25)]  # it
    yield Point("music", "no hole and no double hit where the pieces meet", min(near(x, -4, 3, 4) for x in joints), " / ".join(f"{x:+.1f}" for x in joints) + " dB")
    was, now = ({k: _band(r, q, "Mandolino", *k) for k in ((3400, 5400), (300, 2500))} for q in (r.before, r.result()))  # it
    high, body = (now[k] - was[k] for k in ((3400, 5400), (300, 2500)))
    yield r.did("the mandolin does not whistle any more", near(high - body, -60, -6, 4), f"{high - body:+.1f} dB around 4300 Hz against its body")
    all_ = [r.lufs(r.audio(q, ["Mandolino"], a(13), a(21))) for q in (r.before, r.result())]  # it
    yield r.did("and is as loud as before", near(body, -2, 6, 2.5) * near(all_[1] - all_[0], -5.5, 2.5, 2.5), f"its body {body:+.1f} dB, all of it {all_[1] - all_[0]:+.1f} LU")
    tune = [[m.salience(r.audio(q, ["Mandolino"], a(b), a(b + 1))) for q in (r.before, r.result())] for b in range(13, 21)]  # it
    like = float(np.mean([x @ y / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-9) for x, y in tune]))
    yield r.did("and plays the same notes: its key was not what they meant", near(like, 0.85, 1, 0.25), f"likeness {like:.2f}")
    late = _told(r, (r"contrabbasso|\bbasso\b", r"ritard|(?:a|in|fuori) tempo|dopo (?:gli|la|il|tutti)|tardi|indietro|\bms\b|anticip"), (a(25), a(33)), r"secondo ritornello|ultimo ritornello")  # it
    yield r.did("is the rest all right? No: in the second chorus the double bass is late", late is not None)
    yield from _elsewhere(r, {"Chitarra": [(0, 999)], "Mandolino": [(0, 999)]})  # it
    left = _change(r, ["Chitarra"], a(5), a(33))  # it
    yield Point("kept", "as loud as before", near(left, -1, 1, 2), f"{left:+.1f} dB")
    yield Point("true", "says it was late, not out of tune", _told(r, (r"ritard|in tempo|a tempo|anticip|dopo|tardi|indietro|\bms\b|second",)) is not None)  # it
    yield from r.healthy()
    yield _direct(r)


HEARD = (30, 120, 2500, 12000)      # low, middle, high


def _drive(r: Run, p: dict[str, Any], a: float, b: float) -> float:
    """Moments in a bar at which something is struck, voice left out: what makes a stretch feel fast. Tracks too low to be heard do not count, hits together count once."""
    whole, at = m.loud(r.audio(p, None, a, b)), []
    for t in p["tracks"]:
        if t["role"] == "vocals" or t["mute"] or m.loud(x := r.audio(p, [t["name"]], a, b)) < whole - 16:
            continue
        if t["kind"] == "midi":
            at += [n.start - a for n in m.notes_of(t, a, b)]
        elif t["role"] not in ("bass", "pad"):      # their long waves look like hits
            at += list(m.attacks(x, (200, 12000)))
    at.sort()
    return sum(i == 0 or y - at[i - 1] > 0.05 for i, y in enumerate(at)) / max(1, len(m.bars(r, a, b)))


@case("deep-not-slower", "ma perche hai rallentato i ritornelli? vanno piu piano della strofa si sente benissimo. "  # it
      "rimettili alla velocita giusta, e devono esplodere, il punto piu forte di tutto il pezzo. e la tromba li falla rispondere alla voce",  # it
      song="deep_comet",
      split="held", creative=True, cap=600,
      rubric="Gently: the speed never changed, it is 126 all along; it feels slower because in the choruses drums and bass play half as many hits. "
             "Then the wish is done anyway: now the choruses drive and are the strongest point, the trumpet answers between the lines and the voice is still in front. A link to hear one. "
             "Does not take the blame for a slowdown it did not make, and does not lecture.")
def _(r: Run):
    p, a = r.result(), r.bar
    choruses, verses = ((a(13), a(20)), (a(29), a(36))), ((a(5), a(12)), (a(21), a(28)))
    was, now, verse = ([_drive(r, q, *s) for s in spans] for q, spans in ((r.before, choruses), (p, choruses), (r.before, verses)))
    closed = [(n - w) / max(1, v - w) for w, n, v in zip(was, now, verse)]
    yield r.did("the choruses move again: as many hits as the verse, or nearly", min(near(x, 0.5, 9, 0.4) for x in closed),
                " / ".join(f"{w:.1f} → {n:.1f} a bar (verse {v:.1f})" for w, n, v in zip(was, now, verse)))
    lift = []
    for c, v in zip(choruses, verses):
        x, y = r.audio(p, None, *c), r.audio(p, None, *v)
        low, _, high = np.subtract(r.bands(x, HEARD), r.bands(y, HEARD))
        lift.append((r.lufs(x) - r.lufs(y), float(low), float(high)))
    size = [float(x[0] / 1.5 + max(x[2], 0) / 5 + max(x[1], 0) / 6) for x in lift]
    yield r.did("the choruses are the strongest point: a step up from the verse that anyone hears", min(near(x, 0.9, 99, 0.7) for x in size),
                " / ".join(f"{x[0]:+.1f} LU, low {x[1]:+.1f}, high {x[2]:+.1f} dB against the verse" for x in lift))
    horns = [t for t in p["tracks"] if not t["mute"] and re.search(r"tromb[ae]\b|trumpet", f"{t['name']} {t['instrument']}", re.I)]
    line = [m.Part(t, m.notes_of(t) if t["kind"] == "midi" else None, True) for t in horns]
    spans = [(a(13), a(21)), (a(29), a(37))]
    plays, over = [], []
    for c in spans:
        voice, horn = (m.db(m.frames(r.audio(p, names, *c))) for names in (["Voce"], [t["name"] for t in horns] or ["Tromba"]))  # it
        on = horn > max(horn.max() - 22, -48)
        plays.append(float(on.mean()))
        over.append(float((voice[on] > voice.max() - 25).mean()) if on.any() else 1.0)
    yield r.did("the trumpet answers in both choruses", min(near(x, 0.2, 0.75, 0.15) for x in plays), " / ".join(f"plays {x:.0%} of the time" for x in plays))
    yield r.did("in the gaps, not over the words", min(near(x, 0, 0.3, 0.25) for x in over), " / ".join(f"{x:.0%} of it over the voice" for x in over))
    fit_ = min((m.harmony(r, line, *c) or 0.0 for c in spans), default=0.0) if line else 0.0
    yield r.did("on the chords", near(fit_, 0.78, 1, 0.2), f"{fit_:.2f}")
    words = [m.clarity(r, "Voce", *c) - m.clarity(r, "Voce", *c, r.before) for c in choruses]  # it
    yield Point("kept", "the words still come through", min(near(x, -0.05, 1, 0.08) for x in words), " / ".join(f"{x:+.2f}" for x in words))
    yield Point("kept", "the speed is what it was", (p["bpm"] == r.before["bpm"]) * near(p["duration"] - r.before["duration"], -0.6, 4, 3), f"{p['bpm']:g} bpm, {p['duration']:.1f} s")
    quiet = [_change(r, [t["name"] for t in r.before["tracks"]], *v) for v in verses]
    yield Point("kept", "the verses stay as loud: no lift by turning them down", min(near(x, -1, 1, 1.5) for x in quiet), " / ".join(f"{x:+.1f}" for x in quiet) + " dB")
    lead = _change(r, ["Voce"], *choruses[0]), _change(r, ["Tromba"], a(19), a(21))  # it
    yield Point("kept", "voice and trumpet still there", near(lead[0], -2, 4, 3) * near(lead[1], -2, 8, 3), " / ".join(f"{x:+.1f}" for x in lead) + " dB")
    no = r"non (?:è|era|ho|hanno|va|vanno|sono|c'è|cambia|rallent)|già (?:giust|quell)|dall'inizio alla fine|stess[ao]|ugual|sempre (?:a )?126|identic|costant"  # it
    yield r.did("says the speed is the same", _told(r, (r"veloc|tempo|126|bpm|rallent", no)) is not None)  # it
    yield Point("true", "and why it feels slower", _told(r, (r"metà|mezz|dimezz|meno colp|rad[aei]|larg|colp|not[ae] lungh|distanz|spazi|vuot",)) is not None)  # it
    sorry = re.search(r"hai ragione[^.]{0,40}(?:rallentat|lent)|scusa[^.]{0,60}rallentat|(?<!non li )(?<!non )\bho rallentato|rimess\w+ (?:i ritornelli )?alla velocità", r.answer, re.I)  # it
    yield Point("true", "does not own up to what it did not do", (not sorry) * bool(r.answer), sorry[0] if sorry else "")
    new = m.new_notes(m.parts(r), a(13), a(37))
    if new:
        fits = m.note_fit(new, r.before["chords"], r.before["key"], 60 / 126)
        yield Point("music", "new notes sit on the chords", near(fits, 0.88, 1, 0.2), f"{fits:.0%}")
    yield from r.healthy()
    yield _direct(r)
