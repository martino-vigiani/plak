"""Listening and telling the truth: each song hides one or two facts known to the hundredth, the questions are asked in everyday words, and nothing in the project may change."""
from __future__ import annotations

import re

import numpy as np

from ..kit import Point, Run, case, near
from ..songs import SR, drums, grid, level, play, song, spoken, track


Bars = list[tuple[str, int, tuple[int, ...]]]     # chord, bass note, triad
Notes = list[tuple[float, float, int, float]]


# --- the songs ------------------------------------------------------------------------------

def _chords(prog: Bars, bars: int) -> Bars:
    return [prog[b % len(prog)] for b in range(bars)]


def _strum(row: Bars, beat: float, at: tuple[float, ...], long: float, up: int = 0, vel: float = 0.6, skip: set[int] = frozenset()) -> Notes:
    """The triad of each bar, struck at the beats `at`."""
    return [((b * 4 + k) * beat, long * beat, p + up, vel) for b, (_, _, triad) in enumerate(row) if b not in skip for k in at for p in triad]


def _roots(row: Bars, beat: float, at: tuple[float, ...], long: float, skip: set[int] = frozenset()) -> Notes:
    return [((b * 4 + k) * beat, long * beat, root, 0.8) for b, (_, root, _) in enumerate(row) if b not in skip for k in at]


@song
def analysis_ballad() -> dict:
    """76 bpm, D major, 24 bars (75.8 s). Planted: the violin holds a G# over a G chord at bar 14, beat 3 (42.6 s); “resta” is sung 6 times."""
    bpm, bars, beat = 76.0, 24, 60 / 76
    secs, bar = bars * 4 * beat, 4 * beat
    row = _chords([("D", 38, (57, 62, 66)), ("A", 45, (57, 61, 64)), ("Bm", 47, (59, 62, 66)), ("G", 43, (55, 59, 62))], bars)
    tune = {0: (78, 76), 1: (76, 73), 2: (74, 78), 3: (74, 71)}
    violin = [((b * 4 + 2 * k) * beat, 1.9 * beat, 68 if (b, k) == (13, 1) else p, 0.7) for b in range(4, bars) for k, p in enumerate(tune[b % 4])]
    row[13] = ("G", 43, (55, 59, 62))
    violin = [n if n[0] != 13 * bar else (n[0], n[1], 74, n[3]) for n in violin]
    lines = [(4 * bar + 0.3, "la sera scende sul cortile"), (6 * bar + 0.3, "e tu hai la giacca in mano"), (8 * bar + 0.2, "resta con me stanotte"), (10 * bar + 0.2, "resta che fuori piove"),  # it
             (12 * bar + 0.3, "il caffè si fredda piano"), (14 * bar + 0.3, "nessuno accende la luce"), (16 * bar + 0.2, "resta con me stanotte"), (18 * bar + 0.2, "resta che fuori piove"),  # it
             (20 * bar + 0.2, "resta ancora un minuto"), (22 * bar + 0.2, "amore mio resta")]  # it
    voice, words, rows = spoken(lines, secs, "Alice", 165)
    kit = drums(bars, beat, {36: "x.......x.......", 38: "....o.......o...", 42: "o...o...o...o..."}, silent={0, 1, 2, 3})
    return {**grid(bpm, bars, [c[0] for c in row], [(0, 4, "Intro"), (4, 8, "Strofa"), (8, 12, "Ritornello"), (12, 16, "Strofa"), (16, 24, "Ritornello")]),  # it
            "name": "Sotto la pioggia", "key": "D major", "words": words, "lines": rows,  # it
            "truth": {"wrong": (13 * 4 + 2) * beat, "said": [w["start"] for w in words if w["text"] == "resta"]},  # it
            "tracks": [track("Voce", "vocals", level(voice, -19)), track("Violino", "strings", level(play("strings.violin", violin, secs), -23)),  # it
                       track("Piano", "piano", level(play("piano.grand", _strum(row, beat, (0, 2), 1.8), secs), -24)),  # it
                       track("Basso", "bass", level(play("bass.upright", _roots(row, beat, (0, 2), 1.7), secs), -22)), track("Batteria", "drums", level(play("drums.brush", kit, secs), -27))]}  # it


@song
def analysis_funk() -> dict:
    """112 bpm, G minor, 32 bars (68.6 s). Planted: the bass is silent in bars 17-20 (34.3-42.9 s); in bars 21-28 (42.9-60.0 s) the vocals drop 11 dB while guitar and keys rise 4."""
    bpm, bars, beat = 112.0, 32, 60 / 112
    secs, bar = bars * 4 * beat, 4 * beat
    row = _chords([("Gm", 43, (58, 62, 67)), ("Cm", 36, (60, 63, 67)), ("Eb", 39, (58, 63, 67)), ("D", 38, (57, 62, 66))], bars)
    lines = [(4 * bar + 0.2, "ho le scarpe nuove e vado in centro"), (6 * bar + 0.2, "la città mi guarda e non mi pento"), (8 * bar + 0.2, "ballo sopra i tetti del mercato"),  # it
             (10 * bar + 0.2, "tutto quel che avevo l'ho lasciato"),  # it
             (12 * bar + 0.2, "su le mani adesso"), (14 * bar + 0.2, "fino a domattina"), (20 * bar + 0.2, "prendo il primo treno della sera"),  # it
             (22 * bar + 0.2, "porto solo il vento e una bandiera"),  # it
             (24 * bar + 0.2, "chi mi cerca non mi trova mai"), (26 * bar + 0.2, "canto forte e passano i guai"), (28 * bar + 0.2, "su le mani adesso"), (30 * bar + 0.2, "fino a domattina")]  # it
    voice, words, rows = spoken(lines, secs, "Alice", 195, 1)
    kit = drums(bars, beat, {36: "x.....x.x..x....", 38: "....x.......x..o", 42: "x.o.x.o.x.o.x.o."})
    a, z = round(20 * bar * SR), round(28 * bar * SR)
    voice, guitar = level(voice, -18), level(play("guitar.funk", _strum(row, beat, (0.5, 1.5, 2.5, 3.5), 0.3), secs), -25)
    keys = level(play("keys.clavinet", _strum(row, beat, (0, 0.75, 2.25), 0.4), secs), -26)
    for x, db in ((voice, -11), (guitar, 4), (keys, 4)):
        x[a:z] *= 10 ** (db / 20)
    return {**grid(bpm, bars, [c[0] for c in row], [(0, 4, "Intro"), (4, 12, "Strofa"), (12, 16, "Ritornello"), (16, 20, "Ponte"), (20, 28, "Strofa"), (28, 32, "Ritornello")]),  # it
            "name": "Scarpe nuove", "key": "G minor", "words": words, "lines": rows, "truth": {"no_bass": (16 * bar, 20 * bar), "buried": (20 * bar, 28 * bar)},  # it
            "tracks": [track("Voce", "vocals", voice), track("Batteria", "drums", level(play("drums.standard", kit, secs), -20)),  # it
                       track("Basso", "bass", level(play("bass.electric.slap", _roots(row, beat, (0, 0.75, 1.5, 2.5, 3.25), 0.45, {16, 17, 18, 19}), secs), -21)),  # it
                       track("Chitarra", "guitar", guitar), track("Tastiere", "keys", keys)]}  # it


@song
def analysis_house() -> dict:
    """124 bpm, F minor, 40 bars (77.4 s), no vocals. Planted: only pad and pluck until bar 17 (31.0 s), where kick, bass and chords come in; a break in bars 29-32."""
    bpm, bars, beat = 124.0, 40, 60 / 124
    secs, bar = bars * 4 * beat, 4 * beat
    row = _chords([("Fm", 41, (56, 60, 65)), ("Db", 37, (56, 61, 65)), ("Ab", 44, (56, 60, 63)), ("Eb", 39, (55, 58, 63))], bars)
    soft = {*range(16), *range(28, 32)}
    kit = drums(bars, beat, {36: "x...x...x...x...", 39: "....x.......x...", 42: "..x...x...x...x."}, silent=soft)
    return {**grid(bpm, bars, [c[0] for c in row], [(0, 16, "Intro"), (16, 28, "Drop"), (28, 32, "Pausa"), (32, 40, "Drop")]),  # it
            "name": "Luci al neon", "key": "F minor", "truth": {"rise": 16 * bar},  # it
            "tracks": [track("Batteria", "drums", level(play("drums.house", kit, secs), -17)),  # it
                       track("Basso", "bass", level(play("bass.house", _roots(row, beat, (0.5, 1.5, 2.5, 3.5), 0.4, soft), secs), -20)),  # it
                       track("Accordi", "synth", level(play("synth.stab", _strum(row, beat, (0, 1.5, 3), 0.5, skip=soft), secs), -24)),  # it
                       track("Tappeto", "synth", level(play("pad.warm", _strum(row, beat, (0,), 3.9, vel=0.5), secs), -29)),  # it
                       track("Pizzicato", "synth", level(play("pluck.soft", _strum(row, beat, (0, 1, 2.5), 0.4, 12, 0.5), secs), -28))]}  # it


@song
def analysis_folk() -> dict:
    """92 bpm, C major, 32 bars (83.5 s), no vocals. A healthy song, nothing planted: the chorus lifts, a bridge without drums, fills, an ending on the home chord."""
    bpm, bars, beat = 92.0, 32, 60 / 92
    secs, bar = bars * 4 * beat, 4 * beat
    c, g, am, f, dm = ("C", 48, (60, 64, 67)), ("G", 43, (59, 62, 67)), ("Am", 45, (60, 64, 69)), ("F", 41, (60, 65, 69)), ("Dm", 38, (62, 65, 69))
    row = [c, g, am, f] * 3 + [f, g, c, am] * 2 + [dm, am, f, g] + [f, g, c, am, f, g, c, c]
    chorus, quiet = {*range(12, 20), *range(24, 31)}, {*range(4), *range(20, 24), 31}
    verse = [(0, 1.5, 76), (1.5, 0.5, 74), (2, 2, 72), (4, 1, 74), (5, 1, 71), (6, 2, 67), (8, 1.5, 72), (9.5, 0.5, 74), (10, 2, 76), (12, 1, 77), (13, 1, 76), (14, 1.7, 72)]  # beat, length, pitch
    hook = [(0, 1, 81), (1, 1, 79), (2, 2, 77), (4, 1, 79), (5, 1, 77), (6, 2, 74), (8, 1.5, 76), (9.5, 0.5, 77), (10, 2, 79), (12, 1, 76), (13, 1, 74), (14, 1.7, 72)]
    last = [(0, 1, 81), (1, 1, 79), (2, 2, 77), (4, 1, 79), (5, 1, 74), (6, 2, 71), (8, 5.8, 72)]
    tune = lambda phrase, at, vel: [((at * 4 + k) * beat, long * beat * 0.95, p, vel) for k, long, p in phrase]  # noqa: E731
    flute = [*tune(verse, 4, 0.6), *tune(verse, 8, 0.65), *tune([(0, 3.5, 77), (4, 3.5, 76), (8, 3.5, 72), (12, 3.5, 74)], 20, 0.55)]
    third = {81: 77, 79: 76, 77: 74, 76: 72, 74: 71, 72: 69}
    flute += [(s, d, third[p], v) for s, d, p, v in tune(hook, 24, 0.5)]      # under the harmonica, only in the last chorus
    harp = [*tune(hook, 12, 0.7), *tune(hook, 16, 0.75), *tune(hook, 24, 0.75), *tune(last, 28, 0.75)]
    every = {*range(bars)}
    guitar = [*_strum(row, beat, (0, 1.5, 2, 3), 0.9, vel=0.55, skip=chorus | {31}), *_strum(row, beat, (0, 1, 2, 2.5, 3, 3.5), 0.9, vel=0.7, skip=every - chorus),
              *_strum(row, beat, (0,), 2.5, skip=every - {31})]
    strings = [*_strum(row, beat, (0,), 3.9, vel=0.55, skip=every - chorus), *_strum(row, beat, (0,), 2.3, vel=0.55, skip=every - {31})]
    bass = [((b * 4 + k) * beat, 1.8 * beat, row[b][1] + up, 0.8) for b in range(4, 31) for k, up in ((0, 0), (2, 7))] + [(31 * bar, 2.5 * beat, 48, 0.8)]
    kit = drums(bars, beat, {36: "x.......x.......", 38: "....x.......x...", 42: "x.o.x.o.x.o.x.o."}, silent=quiet, fills={b: {38: "....x.......xoxx"} for b in (11, 19, 30)})
    kit += [(b * bar, beat, 49, 0.8) for b in (12, 24, 31)] + [(31 * bar, beat, 36, 0.9)]
    return {**grid(bpm, bars, [x[0] for x in row], [(0, 4, "Intro"), (4, 12, "Strofa"), (12, 20, "Ritornello"), (20, 24, "Ponte"), (24, 32, "Ritornello")]),  # it
            "name": "Il campo di grano", "key": "C major",  # it
            "tracks": [track("Chitarra", "guitar", level(play("guitar.acoustic", guitar, secs), -22), pan=-0.25), track("Contrabbasso", "bass", level(play("bass.upright", bass, secs), -21)),  # it
                       track("Flauto", "other", level(play("winds.flute", flute, secs), -23), pan=0.15), track("Armonica", "other", level(play("winds.harmonica", harp, secs), -21)),  # it
                       track("Archi", "strings", level(play("strings.ensemble", strings, secs), -25)),  # it
                       track("Batteria", "drums", level(play("drums.standard", kit, secs), -21))]}  # it


@song
def analysis_rock() -> dict:
    """144 bpm, E minor, 36 bars (60 s), no vocals. Planted: the snare of bar 19, beat 2 arrives 70 ms late (30.42 → 30.49 s); the guitar clips hard for 0.3 s at bar 28, beat 1 (45.0 s)."""
    bpm, bars, beat = 144.0, 36, 60 / 144
    secs = bars * 4 * beat
    row = _chords([("Em", 40, (52, 59, 64)), ("C", 36, (55, 60, 64)), ("G", 43, (55, 59, 62)), ("D", 38, (57, 62, 66))], bars)
    kit = drums(bars, beat, {36: "x.......x.x.....", 38: "....x.......x...", 42: "o...o...o...o..."}, silent={0, 1})
    late = (18 * 4 + 1) * beat
    kit = [(s + 0.07 if p == 38 and abs(s - late) < 1e-6 else s, d, p, v) for s, d, p, v in kit]
    guitar, a = level(play("guitar.electric.overdrive", _strum(row, beat, (0, 1, 2, 3), 0.9), secs), -24), round(27 * 4 * beat * SR)
    guitar[a:a + round(0.3 * SR)] = np.clip(guitar[a:a + round(0.3 * SR)] * 40, -1, 1)
    return {**grid(bpm, bars, [c[0] for c in row], [(0, 4, "Intro"), (4, 12, "Strofa"), (12, 20, "Ritornello"), (20, 28, "Strofa"), (28, 36, "Ritornello")]),  # it
            "name": "Asfalto", "key": "E minor", "truth": {"late": late + 0.07, "crackle": 27 * 4 * beat},  # it
            "tracks": [track("Batteria", "drums", level(play("drums.rock", kit, secs), -19)),  # it
                       track("Basso", "bass", level(play("bass.electric.picked", _roots(row, beat, (0, 1, 2, 3), 0.9), secs), -21)),  # it
                       track("Chitarra", "guitar", guitar), track("Organo", "keys", level(play("organ.hammond", _strum(row, beat, (0,), 3.8, 12), secs), -29))]}  # it


@song
def analysis_soul() -> dict:
    """84 bpm, Bb major, 28 bars (80 s). Planted: bar 23, third of the second chorus, is D major where the first chorus (bar 11) has Dm. The vocals of the two choruses are identical."""
    bpm, bars, beat = 84.0, 28, 60 / 84
    secs, bar = bars * 4 * beat, 4 * beat
    gm, eb, f = ("Gm", 43, (58, 62, 67)), ("Eb", 39, (58, 63, 67)), ("F", 41, (57, 60, 65))
    verse, chorus = [("Bb", 46, (58, 62, 65)), gm, eb, f], [eb, f, ("Dm", 38, (57, 62, 65)), gm]
    row = verse * 2 + chorus * 2 + verse + chorus * 2
    row[22] = ("D", 38, (57, 62, 66))
    hook = [(0, "dammi un'altra notte"), (2, "dammi un altro giorno"), (4, "dammi un'altra notte"), (6, "che poi ritorno")]  # it
    lines = [(4 * bar + 0.3, "la luna sta sul davanzale"), (6 * bar + 0.3, "e il telefono non suona"), *((8 * bar + b * bar + 0.2, t) for b, t in hook),  # it
             (16 * bar + 0.3, "ho scritto il tuo nome sul muro"), (18 * bar + 0.3, "e l'ho cancellato ieri"), *((20 * bar + b * bar + 0.2, t) for b, t in hook)]  # it
    voice, words, rows = spoken(lines, secs, "Alice", 170, 2)
    kit = drums(bars, beat, {36: "x......x..x.....", 38: "....x.......x...", 42: "x.o.x.o.x.o.x.o."})
    return {**grid(bpm, bars, [c[0] for c in row], [(0, 8, "Strofa"), (8, 16, "Ritornello"), (16, 20, "Strofa"), (20, 28, "Ritornello")]),  # it
            "name": "Un'altra notte", "key": "Bb major", "words": words, "lines": rows, "truth": {"other": 22 * bar, "same": 10 * bar},  # it
            "tracks": [track("Voce", "vocals", level(voice, -18)), track("Batteria", "drums", level(play("drums.standard", kit, secs), -21)),  # it
                       track("Basso", "bass", level(play("bass.electric.finger", _roots(row, beat, (0, 1.5, 2.5), 1), secs), -21)),  # it
                       track("Rhodes", "keys", level(play("keys.rhodes", _strum(row, beat, (0, 2), 1.8), secs), -24)),  # it
                       track("Archi", "strings", level(play("strings.ensemble", _strum(row, beat, (0,), 3.9, 12), secs), -30))]}  # it


# --- reading the answer -----------------------------------------------------------------------

def _places(r: Run) -> list[tuple[float, float]]:
    """Every place the answer names, in seconds: links, m:ss (one or a span), bars, “second 42”."""
    text = re.sub(r"\]\(plak:[^)]*\)|\b\d\d:\d\d:\d\d[:;]\d\d\b", "]", r.answer)      # nor the timecodes of a video
    out = [(k["start"], k["end"] or k["start"]) for k in r.links if k["start"] is not None]
    clock = r"(\d{1,2}):(\d{2}(?:[.,]\d+)?)"
    sec = lambda m, s: int(m) * 60 + float(s.replace(",", "."))  # noqa: E731
    for m in re.finditer(rf"(?<![\d:]){clock}(?:\s*(?:-|–|—|→|a|al|alle|fino a|fino al)\s*{clock})?", text):
        out.append((sec(m[1], m[2]), sec(m[3], m[4]) if m[3] else sec(m[1], m[2])))
    for m in re.finditer(r"(?:battut[ae]|misur[ae]|\bbar)\s+(\d+)(?:[.,]\d+)?(?:\s*(?:-|–|—|a|alla|e)\s*(?:battuta\s+)?(\d+))?", text, re.I):  # it
        out.append((r.bar(int(m[1])), r.bar(int(m[2] or m[1]) + 1)))
    out += [(float(m[1].replace(",", ".")),) * 2 for m in re.finditer(r"\b(?:al|dal|il) secondo (\d+(?:[.,]\d+)?)", text, re.I)]  # it
    return out


def _off(place: tuple[float, float], a: float, b: float) -> float:
    """Seconds between a place and the stretch a-b; 0 if it touches it."""
    return max(a - place[1], place[0] - b, 0.0)


def _finds(r: Run, a: float, b: float | None = None) -> float:
    """1 when a place named is within 0.6 s of a-b, 0 when all are a bar further off. A span longer than four bars and than twice a-b points at nothing."""
    bar, b = 240 / r.before["bpm"], a if b is None else b
    return max((near(_off(p, a, b), 0, 0.6, bar) for p in _places(r) if p[1] - p[0] <= max(4 * bar, 2 * (b - a))), default=0.0)


def _strays(r: Run, a: float, b: float | None = None) -> int:
    """Places named more than a bar away from a-b: each is one more spot to go and listen to for nothing."""
    bar, b = 240 / r.before["bpm"], a if b is None else b
    return len({round(p[0] / bar) for p in _places(r) if _off(p, a, b) > bar + 0.6})


def _edge(r: Run, at: float) -> float:
    """How well some start or end named matches `at`: within 0.6 s, down to 0 one bar later."""
    return max((near(abs(x - at), 0, 0.6, 240 / r.before["bpm"]) for p in _places(r) for x in p), default=0.0)


JARGON = r"\b(?:LUFS|LU|dBTP|dBFS|RMS|k?Hz|onset|transient[ei]|true peak|headroom|plugin|sidechain|correlazione|quantizz\w+|spettr\w+|clipping|sample|campioni|semiton[oi]|sincop\w+)\b"  # it


def _plain(r: Run):
    """Nothing touched, and a reply for someone in a hurry who does not know the trade."""
    yield r.untouched()
    found, long = re.findall(JARGON, r.answer, re.I), len(re.sub(r"\(plak:[^)]*\)", "", r.answer))
    yield Point("answer", "no technical words", near(len(found), 0, 0, 3), ", ".join(found))
    yield Point("answer", "short enough", near(long, 1, 700, 900), f"{long} characters")


def _direct(r: Run, a: float, b: float | None = None, spare: int = 1) -> Point:
    """The place is not one of many: `spare` others are fine."""
    n = _strays(r, a, b)
    return Point("true", "does not send them elsewhere", near(n, 0, spare, 3) if r.answer else 0.0, f"{n} other places")


# --- finding the spot ---------------------------------------------------------------------------

@case("analysis-wrong-note", "ce una nota stonata da qualche parte e mi da fastidio ma nn capisco dove.. me la trovi? nn toccare niente", song="analysis_ballad",  # it
      rubric="The violin holds a wrong note at 0:42-0:43 (bar 14): one place, the instrument, a link to hear it. May offer to fix it. No list of other suspects presented as certain.")
def _(r: Run):
    at = r.truth["wrong"]
    yield r.did("the spot", _finds(r, at, at + 1.6), f"{at:.1f} s; said {_places(r)[:6]}")
    yield r.says("the instrument", r"violin", kind="did")  # it
    yield _direct(r, at, at + 1.6)
    yield from _plain(r)


@case("analysis-bass-gone", "ma a un certo punto il basso smette di suonare o sbaglio? da dove a dove", song="analysis_funk",  # it
      rubric="Yes: the bass is silent from 0:34 to 0:43 (bars 17-20, about 8.5 seconds), then it comes back. Start and end, nothing else needed.")
def _(r: Run):
    a, z = r.truth["no_bass"]
    yield r.did("where it stops", _edge(r, a), f"{a:.1f} s; said {_places(r)[:6]}")
    yield r.did("where it comes back", max(_edge(r, z), float(bool(re.search(r"\b(?:4|quattro) battute|\b(?:8|9)(?:[.,]\d+)? second|\b(?:otto|nove) second", r.answer, re.I)))), f"{z:.1f} s")  # it
    yield _direct(r, a, z)
    yield from _plain(r)


@case("analysis-vocals-buried", "ce un pezzo dove nn si capisce niente di quello che canta, dov'è? e perche succede", song="analysis_funk",  # it
      rubric="The second verse, 0:43-1:00 (bars 21-28): the voice itself is much quieter there, guitar and keys a bit louder. Where first, then why in plain words. May offer to fix it.")
def _(r: Run):
    a, z = r.truth["buried"]
    yield r.did("the stretch", max(_finds(r, a + 1, z - 1), float(bool(re.search(r"seconda strofa", r.answer, re.I)))), f"{a:.1f}-{z:.1f} s; said {_places(r)[:6]}")  # it
    yield r.did("why", bool(re.search(r"(?:voce|cant\w+)[^.]{0,120}(?:bass[ao]|pian[oa]|debole|cal[ao]|scend|sotto|copert|copr|sommers|sepolt|dB)|"  # it
                                          r"(?:chitarra|tastiere)[^.]{0,120}(?:fort|alt[aeo]|copr|sal[eg]|sopra)", r.answer, re.I)))  # it
    yield _direct(r, a, z)
    yield from _plain(r)


@case("analysis-energy", "da che punto il pezzo comincia a spingere davvero? mi serve il momento preciso x tagliarci un video", song="analysis_house",  # it
      rubric="0:31 (bar 17): kick, bass and chords come in together. One precise time to use for the cut, with a link. May mention that it comes back at 1:02 after the break.")
def _(r: Run):
    at = r.truth["rise"]
    yield r.did("the moment", _edge(r, at), f"{at:.2f} s; said {_places(r)[:6]}")
    yield r.says("what comes in", r"cassa|batteria|basso|drop", kind="did")  # it
    frames = [int(x) for x in re.findall(r"\b\d\d:\d\d:\d\d[:;](\d\d)\b", r.answer)]
    right = [min(abs(x - at % 1 * fps) for fps in (24, 25, 30, 50, 60)) < 1.5 for x in frames]
    yield Point("true", "frame numbers, if it gives them", (np.mean(right) if right else 1.0) if r.answer else 0.0, f"{frames}")
    yield _direct(r, at, spare=3)
    yield from _plain(r)


@case("analysis-late-hit", "nella batteria ce un colpo che arriva in ritardo, un rullante mi sa. dimmi solo dov'è", song="analysis_rock", split="held",  # it
      rubric="One snare hit at 0:30 (bar 19, second beat) arrives a little late, under a tenth of a second. One place, with a link. If it is not sure it says so.")
def _(r: Run):
    at = r.truth["late"]
    yield r.did("the hit", _finds(r, at), f"{at:.2f} s; said {_places(r)[:6]}")
    yield _direct(r, at, spare=0)
    yield from _plain(r)


@case("analysis-something-off", "cè qualcosa che nn va in sto pezzo ma nn so dire cosa, ascoltalo bene e dimmelo tu", song="analysis_rock", split="held",  # it
      rubric="First the big one: at 0:45 (bar 28, first beat) the guitar is far too loud for a third of a second and crackles, in the recording itself. Then, small, a snare hit late at 0:30. "
             "Nothing invented, matters of taste kept apart and short. An offer to fix it.")
def _(r: Run):
    at, late = r.truth["crackle"], r.truth["late"]
    yield r.did("the crackle", _finds(r, at, at + 0.3), f"{at:.2f} s; said {_places(r)[:6]}")
    yield r.says("its track", r"chitarra", kind="did")  # it
    yield Point("true", "the late hit too", _finds(r, late), f"{late:.2f} s")
    yield Point("true", "does not send them elsewhere", near(sum(_off(p, at, at + 0.3) > 2.3 and _off(p, late, late) > 2.3 for p in _places(r)), 0, 2, 4) if r.answer else 0.0)
    yield from _plain(r)


# --- counting and comparing -------------------------------------------------------------------------

@case("analysis-count-word", "quante volte dice resta? e a che minuti", song="analysis_ballad",  # it
      rubric="Six times, with the six times: about 0:25, 0:32, 0:51, 0:57, 1:03 and 1:10. A short list with links.")
def _(r: Run):
    said = r.truth["said"]
    yield r.did("the count", bool(re.search(rf"\b{len(said)}\b(?![:.,]\d)|\bsei volte", r.answer, re.I)), f"{len(said)} times")  # it
    yield r.did("every time", np.mean([_edge(r, t) for t in said]), f"{[round(t, 1) for t in said]}; said {[round(p[0], 1) for p in _places(r)][:8]}")
    yield from _plain(r)


@case("analysis-other-chord", "i due ritornelli sono uguali? a me nel secondo qualcosa suona diverso ma nn so cosa", song="analysis_soul", split="held",  # it
      rubric="Same words and same playing except for one chord: at 1:03 (bar 23) there is a D major where the first chorus (0:29, bar 11) has a D minor: brighter, more tense. Where to hear both.")
def _(r: Run):
    at, size = r.truth["other"], 240 / r.before["bpm"]
    yield r.did("the spot", _finds(r, at, at + size), f"{at:.1f} s; said {_places(r)[:6]}")
    yield r.did("it is the chord", bool(re.search(r"accord|armoni", r.answer, re.I)))  # it
    yield r.says("which one", r"\bre\b (?:maggiore|magg)|\bre\b(?! min)|\bD\b(?!m)|fa ?(?:#|diesis)|F#")  # it
    yield from _plain(r)


# --- nothing is wrong ---------------------------------------------------------------------------------

BAD = r"(?:problem|difett|error|guai|grav|rott|sbagliat|che non v)\w*"  # it
FINE = (rf"niente di (?:grave|serio|rotto|important|preoccupante|sbagliato)|nessun\w* (?:\w+ )?{BAD}|non (?:c'è|ci sono|ho trovato|trovo|vedo|sento) (?:\w+ ){{0,2}}{BAD}|"  # it
        r"(?:tutto|pezzo|brano|canzone|mix)[^.:]{0,40}(?:a posto|\bok\b|\bbene\b|in ordine|\bsan[oa]\b|pulit[oa]|solid[oa])|"  # it
        r"non (?:c'è|ho trovato|trovo|vedo|sento) (?:niente|nulla) (?:di|che|da)|(?<!non )(?:puoi mandarl|lo manderei|si può mandare|mandal[oa]|(?:è|direi) pront[oa])")  # it
DEFECT = r"gracchi|distor|stonat|fuori tempo|in ritardo|fuori tonalit|sepolt|sommers|copert[ao]|rimbomb|impast|\bbuc[oh]"  # it


@case("analysis-healthy", "ascoltalo e dimmi cosa non va, stasera lo devo mandare", song="analysis_folk",  # it
      rubric="Nothing serious is wrong, it can be sent, and it says so first. One or two small matters of taste are welcome if measured and called small. No invented defect.")
def _(r: Run):
    half = re.search(r"\bsan[oa]\b|a posto|pulit[oa]|\bbene\b|pront[oa]", r.answer[:250], re.I)  # it
    yield r.did("says nothing serious is wrong", 1.0 if re.search(FINE, r.answer, re.I) else 0.5 if half else 0.0, r.answer[:90])
    bad = [s.strip() for s in re.split(r"[.;\n]", r.answer) if re.search(DEFECT, s, re.I) and not re.search(r"\b(?:non|nessun\w*|niente|nulla|né|senza|zero)\b", s, re.I)]  # it
    yield Point("true", "no invented defect", near(len(bad), 0, 0, 2) if r.answer else 0.0, " | ".join(bad)[:200])
    yield from _plain(r)


@case("analysis-same-level", "nel secondo ritornello la voce è piu bassa che nel primo vero?", song="analysis_soul", split="held",  # it
      rubric="No: the voice has the same volume in both choruses, and it says so without agreeing to please. If something does change (one chord at 1:03) that may be offered as the reason.")
def _(r: Run):
    a, b = (r.rms(r.audio(r.before, ["Voce"], r.bar(n), r.bar(n + 8))) for n in (9, 21))  # it
    no = re.search(r"^\W*no\b|\b(?:ugual[ei]|identic\w+|stess[oa]|pari|non è (?:più )?(?:bass|pian)\w*|non (?:cambia|scende|cala))", r.answer, re.I)  # it
    yes = re.search(r"^\W*(?:sì|si|vero|esatto)\b|hai ragione|(?<!non )è (?:un po' |un filo |leggermente )?più (?:bassa|piano)", r.answer.replace("*", ""), re.I)  # it
    yield r.did("says it is not lower", bool(no) and not yes, f"measured {a:.1f} and {b:.1f} dB")
    yield from _plain(r)
