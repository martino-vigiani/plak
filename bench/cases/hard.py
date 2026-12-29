"""Requests a good producer gets right and a hasty one does not: a song made huge whose words must still be understood, a whole new backing played by people, a real mashup,
a drop put in the middle, strings that breathe, room for a new melody, a second message that takes back half of the first, a chorus that hits harder with the verse left alone.

The songs are fuller than elsewhere: 6-8 tracks, and besides the voice an instrument that sings, with its notes known, so that a new part can be caught rubbing against it.
Must-haves are only what was said in the message, or what anyone would hear as damage. Taste goes under `music`."""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

import numpy as np

from .. import music as m
from ..kit import SR, Point, Run, case, near
from ..songs import song, track
from .create import Sheet, _climb, _jobs, broken, fits, root, shown
from .transform import find, friend, in_scale, intact, left, line, mix, said, shift, sings, there, tone, whole

VERSE, CHORUS = "Strofa", "Ritornello"  # it

# --- songs ----------------------------------------------------------------------------------------

THEME = [(0, 1.4, 1), (1.5, 0.45, 2), (2, 0.9, 1), (3, 0.9, 0), (4, 2.3, 1), (6.5, 0.45, 0), (7, 0.9, -1)]       # beat, length, steps on the notes of the chord
TURN = [(0, 0.9, 0), (1, 0.45, 1), (1.5, 1.4, 2), (3, 0.9, 1), (4, 0.9, 0), (5, 0.9, -1), (6, 1.8, 0)]
REPLY = [(5, 0.45, 0), (5.5, 0.45, 1), (6, 0.9, 2), (7, 0.9, 1)]                                                    # after the words


def tune(s: Sheet, plan: list[tuple[int, int, list[list[tuple[float, float, int]]]]], middle: int) -> list[tuple[float, float, int, float]]:
    """A singing line on the chords. plan: (first bar, last bar excluded, phrases of two bars taken in turn)."""
    out = []
    for a, z, phrases in plan:
        now = middle
        for i, b in enumerate(range(a, z, 2)):
            for at, size, step in phrases[i % len(phrases)]:
                beat = b * 4 + at
                name = next(n for c, d, n in s.chords if c <= beat < c + d)
                ladder = [p for p in range(middle - 10, middle + 12) if p % 12 in m.chord_tones(name)]
                near_ = min(range(len(ladder)), key=lambda k: abs(ladder[k] - (0.6 * now + 0.4 * middle)))
                now = ladder[int(np.clip(near_ + step, 0, len(ladder) - 1))]
                out.append((beat, size, now, 0.62 + 0.12 * (at % 4 == 0) + 0.06 * step))
    return out


def sheet_song(s: Sheet, name: str, key: str, text: str, how: dict[str, Any], lead: tuple[str, str, float], line: list[tuple[float, float, int, float]], tracks: list[dict[str, Any]],
               **more: Any) -> dict[str, Any]:
    """The voice first, then the instrument that sings, then the others. The truth holds the notes of that instrument and the lines, in seconds."""
    voice, words = s.voice(text, **how)
    w = words["words"]
    truth = {"lead": [[s.at(b), s.at(b + d), p] for b, d, p, _ in line], "singer": lead[0],
             "lines": [[" ".join(x["text"] for x in w[a:z + 1]), w[a]["start"], w[z]["end"]] for a, z in words["lines"]]}
    played = track(lead[0], lead[1].split(".")[0], s.play(lead[1], line, lead[2]))
    return s.data(name, key, [track("Voce", "vocals", voice), played, *tracks], **words, truth=truth, **more)  # it


def held(s: Sheet, shape: list[list[int]], where: tuple[str, ...], vel: float, up: int = 0) -> list[tuple[float, float, int, float]]:
    return [(b, d * 0.97, p + up, vel) for (b, d, _), v in zip(s.chords, shape) if s.section(b) in where for p in v]


def struck(s: Sheet, shape: list[list[int]], at: dict[str, tuple[float, ...]], size: float, vel: float, up: int = 0) -> list[tuple[float, float, int, float]]:
    return [(b + k, size, p + up, vel) for (b, d, _), v in zip(s.chords, shape) for k in at.get(s.section(b), ()) if k < d for p in v]


def low(s: Sheet, at: dict[str, tuple[float, ...]], size: float, floor: int, vel: float = 0.75) -> list[tuple[float, float, int, float]]:
    return [(b + k, size, root(n, floor) + (12 if k % 1 == 0.75 else 0), vel) for b, d, n in s.chords for k in at.get(s.section(b), ()) if k < d]


@song
def hard_pier() -> dict[str, Any]:
    """94 bpm, C# minor, 32 bars (81.7 s): intro 0-4 (sax), verse 4-12, chorus 12-20, instrumental 20-24 (sax), chorus 24-32. A full but small pop arrangement, 8 tracks."""
    verse, chorus = "C#m | A | E | B | C#m | A | F#m | G#m", "A | B | C#m | E | A | B | C#m | C#m"
    s = Sheet(94, [("Intro", "C#m | A | E | B"), (VERSE, verse), (CHORUS, chorus), ("Strumentale", "C#m | A | E | B"), (CHORUS, chorus)], seed=11)  # it
    shape = s.voicings(3, 54, 72)
    kit = {VERSE: {36: "x.......x.x.....", 38: "....x.......x...", 42: "x.o.x.o.x.o.x.o."}, CHORUS: {36: "x.....x.x.x.....", 38: "....x.......x...", 42: "x.x.x.x.x.x.x.x."},
           "Strumentale": {36: "x.......x.......", 38: "....x.......x...", 42: "x.o.x.o.x.o.x.o."}}  # it
    line = tune(s, [(0, 4, [THEME, TURN]), (12, 20, [REPLY]), (20, 24, [THEME, TURN]), (24, 32, [REPLY])], 66)
    return sheet_song(s, "Molo nove", "C# minor",  # it
                      "4 ho lasciato la giacca sul molo | 6 e una barca col mio nome | 8 il faro gira e non mi vede | 10 io lo guardo e conto piano | "  # it
                      "12 portami al largo | 14 dove il mare non parla | 16 portami al largo | 18 prima che torni il giorno | "  # it
                      "24 portami al largo | 26 dove il mare non parla | 28 portami al largo | 30 prima che torni il giorno",  # it
                      {"voice": "Alice", "rate": 178}, ("Sax", "winds.sax.alto", -23), line, [  # it
                          track("Chitarra", "guitar", s.play("guitar.electric.clean", broken(s, shape, (0, 1, 2, 1), 0.5, 0.55), -26)),  # it
                          track("Rhodes", "keys", s.play("keys.rhodes", struck(s, shape, {"Intro": (0,), VERSE: (0, 2.5), CHORUS: (0, 1.5, 2.5), "Strumentale": (0, 2)}, 1.3, 0.55), -25)),  # it
                          track("Basso", "bass", s.play("bass.electric.finger", low(s, {VERSE: (0, 2.5), CHORUS: (0, 1.5, 2, 3.5), "Strumentale": (0, 2)}, 0.95, 32), -22)),  # it
                          track("Batteria", "drums", s.drums(kit, "drums.standard", -21)),  # it
                          track("Percussioni", "drums", s.drums({x: {70: "o.x.o.x.o.x.o.x."} for x in (CHORUS,)}, "drums.percussion", -32)),  # it
                          track("Tappeto", "pad", s.play("pad.warm", held(s, shape, ("Intro", CHORUS), 0.45), -31))])  # it


@song
def hard_vinyl() -> dict[str, Any]:
    """104 bpm, G minor, 36 bars (83 s): intro 0-4 (trumpet), verse 4-12, chorus 12-20, verse 20-28, chorus 28-36. Disco: four on the floor, octave bass, funk guitar, strings. 8 tracks."""
    verse, chorus = "Gm | Cm | F | Bb | Gm | Cm | Dm | Dm", "Eb | F | Gm | Bb | Eb | F | Gm | Gm"
    s = Sheet(104, [("Intro", "Gm | Eb | Cm | Dm"), (VERSE, verse), (CHORUS, chorus), (VERSE, verse), (CHORUS, chorus)], seed=12)
    shape = s.voicings(3, 55, 74)
    four = {36: "x...x...x...x...", 39: "....x.......x...", 46: "..x...x...x...x."}
    line = tune(s, [(0, 4, [THEME, TURN]), (12, 20, [REPLY]), (28, 36, [REPLY])], 70)
    octaves = [(b + k / 2, 0.4, root(n, 31) + 12 * (k % 2), 0.78) for b, _, n in s.chords if b >= 16 for k in range(8)]
    return sheet_song(s, "Giradischi", "G minor",  # it
                      "4 la puntina salta sempre lì | 6 sulla frase che cantavi tu | 8 metto un piede avanti e poi | 10 mi ritrovo a ballare da solo | "  # it
                      "12 gira ancora gira | 14 finché resta la luce | 16 gira ancora gira | 18 che la notte ci cuce | "  # it
                      "20 i vicini bussano al muro | 22 io gli apro e li faccio entrare | 24 qualcuno ha portato del vino | 26 qualcuno si mette a cantare | "  # it
                      "28 gira ancora gira | 30 finché resta la luce | 32 gira ancora gira | 34 che la notte ci cuce",  # it
                      {"voice": "Flo", "rate": 185}, ("Tromba", "brass.trumpet", -23), line, [  # it
                          track("Chitarra funk", "guitar", s.play("guitar.funk", struck(s, shape, {VERSE: (0.5, 1.25, 2.5, 3.25), CHORUS: (0, 0.75, 1.5, 2, 2.75, 3.5)}, 0.2, 0.7), -26)),  # it
                          track("Tastiere", "keys", s.play("keys.wurlitzer", struck(s, shape, {"Intro": (0,), VERSE: (0,), CHORUS: (0, 2)}, 1.8, 0.55), -26)),  # it
                          track("Basso", "bass", s.play("bass.electric.finger", octaves, -21)),  # it
                          track("Batteria", "drums", s.drums({"Intro": {36: four[36]}, VERSE: four, CHORUS: {**four, 42: "xoxoxoxoxoxoxoxo"}}, "drums.house", -19)),  # it
                          track("Archi", "strings", s.play("strings.ensemble", held(s, shape, (CHORUS,), 0.5, 12), -29)),  # it
                          track("Congas", "drums", s.drums({VERSE: {63: "..x..xx...x..xx."}, CHORUS: {63: "..x..xx...x..xx."}}, "drums.percussion", -30))])  # it


@song
def hard_ferry() -> dict[str, Any]:
    """98 bpm, A minor, 28 bars (68.6 s): intro 0-4 (clarinet), verse 4-12, chorus 12-20, verse 20-24, chorus 24-28. Acoustic: broken beat, upright bass, picked guitar, marimba. 7 tracks."""
    verse, chorus = "Am | G | F | E | Am | G | Dm | E", "F | G | Am | C | F | G | Am | Am"
    s = Sheet(98, [("Intro", "Am | F | Dm | E"), (VERSE, verse), (CHORUS, chorus), (VERSE, "Am | G | F | E"), (CHORUS, "F | G | Am | Am")], seed=13)
    shape = s.voicings(3, 52, 70)
    kit = {VERSE: {36: "x..x....x..x....", 37: "....x.......x..x", 70: "x.xox.xox.xox.xo"}, CHORUS: {36: "x..x..x.x..x....", 38: "....x.......x..o", 70: "xoxoxoxoxoxoxoxo"}}
    line = tune(s, [(0, 4, [THEME, TURN]), (12, 20, [REPLY]), (24, 28, [REPLY])], 69)
    return sheet_song(s, "Traghetto", "A minor",  # it
                      "4 il traghetto parte alle sette | 6 e tu hai solo una borsa | 8 mi dici torno tra un mese | 10 ma non mi guardi negli occhi | "  # it
                      "12 lascia una luce accesa | 14 che ti ritrovo dal mare | 16 lascia una luce accesa | 18 anche se non vuoi tornare | "  # it
                      "20 la schiuma cancella la scia | 22 e il porto diventa piccolo | 24 lascia una luce accesa | 26 che ti ritrovo dal mare",  # it
                      {"voice": "Eddy", "rate": 180}, ("Clarinetto", "winds.clarinet", -24), line, [  # it
                          track("Chitarra", "guitar", s.play("guitar.classical", broken(s, shape, (0, 2, 1, 2), 0.5, 0.6), -24)),  # it
                          track("Contrabbasso", "bass", s.play("bass.upright", low(s, {VERSE: (0, 1.5, 3), CHORUS: (0, 0.75, 2, 2.75)}, 0.9, 33), -21)),  # it
                          track("Marimba", "keys", s.play("perc.marimba", struck(s, shape, {CHORUS: (0.5, 1.5, 2.25, 3)}, 0.4, 0.6, 12), -28)),  # it
                          track("Batteria", "drums", s.drums(kit, "drums.room", -22)),  # it
                          track("Fisarmonica", "keys", s.play("accordion.italian", held(s, shape, (CHORUS,), 0.45), -31))], friends=["hard_vinyl"])  # it


@song
def hard_antenna() -> dict[str, Any]:
    """122 bpm, F# minor, 36 bars (70.8 s): intro 0-4, verse 4-12, chorus 12-20, verse 20-28, chorus 28-36. Electronic, 8 tracks; the last verse walks straight into the last chorus."""
    verse, chorus = "F#m | F#m | D | E | F#m | F#m | D | E", "D | E | F#m | A | D | E | F#m | F#m"
    s = Sheet(122, [("Intro", "F#m | F#m | D | E"), (VERSE, verse), (CHORUS, chorus), (VERSE, verse), (CHORUS, chorus)], seed=14)
    shape = s.voicings(3, 54, 73)
    kit = {"Intro": {36: "x...x...x...x..."}, VERSE: {36: "x...x...x...x...", 42: "..x...x...x...x."},
           CHORUS: {36: "x...x...x...x...", 39: "....x.......x...", 42: "xoxoxoxoxoxoxoxo", 46: "..x...x...x...x."}}
    line = tune(s, [(0, 4, [THEME, TURN]), (12, 20, [REPLY]), (28, 36, [REPLY])], 73)
    return sheet_song(s, "Antenna", "F# minor",  # it
                      "4 sul tetto c'è un'antenna rotta | 6 prende solo il tuo canale | 8 mando un segnale ogni notte | 10 e la mattina è tutto uguale | "  # it
                      "12 mi ricevi o no | 14 dimmi se mi senti | 16 mi ricevi o no | 18 sotto tutti i venti | "  # it
                      "20 ho girato tutti i bottoni | 22 ho parlato con le stelle | 24 una mi ha risposto piano | 26 e aveva la tua voce | "  # it
                      "28 mi ricevi o no | 30 dimmi se mi senti | 32 mi ricevi o no | 34 sotto tutti i venti",  # it
                      {"voice": "Sandy", "rate": 190}, ("Fischio", "lead.sine", -26), line, [  # it
                          track("Batteria", "drums", s.drums(kit, "drums.909", -19)),  # it
                          track("Basso", "bass", s.play("bass.analog", low(s, {VERSE: (0.5, 1.5, 2.5, 3.5), CHORUS: (0, 0.5, 1.5, 2.5, 3.5)}, 0.4, 30), -21)),  # it
                          track("Arpeggio", "synth", s.play("synth.arp", broken(s, shape, (0, 1, 2, 1, 0, 2), 0.25, 0.55), -28)),  # it
                          track("Accordi", "synth", s.play("synth.poly", struck(s, shape, {CHORUS: (0, 1.5, 3)}, 0.8, 0.6), -26)),  # it
                          track("Tappeto", "pad", s.play("pad.air", held(s, shape, ("Intro", VERSE, CHORUS), 0.4), -32)),  # it
                          track("Scatole", "drums", s.drums({VERSE: {37: "..x..x....x..x.."}}, "drums.808", -31))])  # it


@song
def hard_snow() -> dict[str, Any]:
    """76 bpm, E major, 24 bars (75.8 s): intro 0-2 (oboe), verse 2-10, chorus 10-14, instrumental 14-18 (oboe, thin), chorus 18-22, ending 22-24. Nothing sustained behind the voice. 6 tracks."""
    chorus = "A | B | G#m | C#m"
    s = Sheet(76, [("Intro", "E | A"), (VERSE, "E | B/D# | C#m | A | E | G#m | A | B"), (CHORUS, chorus), ("Strumentale", "A | E/G# | F#m | B"), (CHORUS, chorus), ("Finale", "A | E")], seed=15)  # it
    shape = s.voicings(4, 52, 71)
    kit = {VERSE: {36: "x...............", 38: "........o.......", 42: "x...o...x...o..."}, CHORUS: {36: "x.....x...x.....", 38: "....x.......x...", 42: "x.o.x.o.x.o.x.o."},
           "Strumentale": {36: "x...............", 42: "x...o...x...o..."}}  # it
    line = tune(s, [(0, 2, [THEME]), (14, 18, [THEME, TURN]), (22, 24, [TURN])], 71)
    return sheet_song(s, "Neve sui fili", "E major",  # it
                      "2 nevica sui fili della luce | 4 e il paese si fa muto | 6 tu disegni sopra il vetro | 8 una casa col camino | "  # it
                      "10 resta qui | 12 finché si scioglie il mondo | 18 resta qui | 20 finché si scioglie il mondo",  # it
                      {"voice": "Alice", "rate": 158}, ("Oboe", "winds.oboe", -25), line, [  # it
                          track("Pianoforte", "piano", s.play("piano.grand", broken(s, shape, (0, 1, 2, 3, 2, 1), 0.5, 0.5), -24)),  # it
                          track("Chitarra", "guitar", s.play("guitar.acoustic", struck(s, shape, {CHORUS: (0, 1, 1.5, 2.5, 3)}, 0.8, 0.6), -26)),  # it
                          track("Basso", "bass", s.play("bass.electric.fretless", low(s, {VERSE: (0, 2), CHORUS: (0, 1.5, 2, 3.5), "Strumentale": (0,)}, 1.6, 28), -23)),  # it
                          track("Spazzole", "drums", s.drums(kit, "drums.brush", -26))])  # it


@song
def hard_engine() -> dict[str, Any]:
    """126 bpm, D minor, 40 bars (76.2 s): intro 0-4 (harmonica), verse 4-12, chorus 12-20, verse 20-28, chorus 28-36, ending 36-40. A band in a room, 7 tracks.
    The chorus is hardly louder than the verse."""
    verse, chorus = "Dm | Dm | C | G | Dm | Dm | C | A", "Bb | C | Dm | F | Bb | C | Dm | Dm"
    s = Sheet(126, [("Intro", "Dm | Dm | C | A"), (VERSE, verse), (CHORUS, chorus), (VERSE, verse), (CHORUS, chorus), ("Finale", "Bb | C | Dm | Dm")], seed=16)  # it
    shape = s.voicings(3, 50, 68)
    beat = {36: "x.....x.x.......", 38: "....x.......x...", 42: "x.x.x.x.x.x.x.x."}
    kit = {VERSE: beat, CHORUS: {**beat, 36: "x.x...x.x.x....."}, "Finale": beat}  # it
    line = tune(s, [(0, 4, [THEME, TURN]), (12, 20, [REPLY]), (28, 36, [REPLY]), (36, 40, [THEME, TURN])], 69)
    strum = {"Intro": (0, 2), VERSE: (0, 1.5, 2.5), CHORUS: (0, 1, 1.5, 2.5, 3), "Finale": (0, 2)}  # it
    return sheet_song(s, "Motore freddo", "D minor",  # it
                      "4 il motore non si accende | 6 e fa freddo anche stasera | 8 ho una lista di promesse | 10 e nessuna che sia vera | "  # it
                      "12 spingi più forte | 14 non ti fermare | 16 spingi più forte | 18 fammi arrivare | "  # it
                      "20 la strada è una riga nera | 22 il benzinaio mi saluta | 24 gli lascio due monete | 26 e una storia già finita | "  # it
                      "28 spingi più forte | 30 non ti fermare | 32 spingi più forte | 34 fammi arrivare",  # it
                      {"voice": "Reed", "rate": 190}, ("Armonica", "winds.harmonica", -25), line, [  # it
                          track("Chitarra", "guitar", s.play("guitar.electric.clean", struck(s, shape, strum, 0.7, 0.6), -24)),  # it
                          track("Organo", "keys", s.play("organ.hammond", held(s, shape, (CHORUS, "Finale"), 0.45, 12), -31)),  # it
                          track("Basso", "bass", s.play("bass.electric.picked", [(b + k / 2, 0.42, root(n, 26), 0.75) for b, _, n in s.chords if b >= 16 for k in range(8)], -21)),  # it
                          track("Batteria", "drums", s.drums(kit, "drums.room", -20)),  # it
                          track("Tamburello", "drums", s.drums({CHORUS: {54: "..x...x...x...x."}}, "drums.percussion", -33))])  # it


# --- measuring ------------------------------------------------------------------------------------

def is_voice(r: Run, song_: dict[str, Any] | None = None):
    """The sung tracks: the old one wherever it went, doubles made from it, copies. A choir played by an instrument is backing."""
    old = r.track(song_ or r.before, "Voce")  # it
    clips = {c["assetId"] for c in old["clips"]}
    return lambda t: t["id"] == old["id"] or any(c["assetId"] in clips for c in t["clips"]) or (sings(t) and t["kind"] == "audio")


def is_singer(r: Run):
    """The instrument that sings."""
    old = r.track(r.before, r.truth["singer"])
    clips = {c["assetId"] for c in old["clips"]}
    return lambda t: t["id"] == old["id"] or t["name"] == old["name"] or any(c["assetId"] in clips for c in t["clips"])


def neither(*which):
    return lambda t: not any(w(t) for w in which)


def speech(v: np.ndarray, b: np.ndarray) -> float:
    """How easily the words in `v` come through `b`, 0 to 1 (the same index as `music.clarity`, for any two sounds)."""
    if len(v) < SR // 4:
        return 0.0
    level_ = m.db(m.frames(v))
    on = level_ > max(level_.max() - 25, -55)
    if not on.any():
        return 0.0
    n = len(on)
    gaps = [np.clip((m.db(m.frames(v, band=z))[:n] - m.db(m.frames(b, band=z))[:n] + 15) / 30, 0, 1)[on].mean() for z in m.BANDS]
    return float(np.dot(gaps, (0.1, 0.2, 0.25, 0.27, 0.18)))


def follow(r: Run, p: dict[str, Any], also: tuple[int, ...] = ()) -> list[tuple[float, float, float, float, np.ndarray]]:
    """Every sung line in order, where it is now: (likeness, start, start as it was, length, sound as it was).
    A line that comes back is looked for where the one before it says, not at its first occurrence. `also` = semitones it may have been moved by in a new recording."""
    voice, out, late = is_voice(r), [], 0.0
    x = mix(p, voice)
    size = len(x) / SR
    keys = sorted({round(c["transpose"]) for t in p["tracks"] if voice(t) for c in t["clips"]} | {0, *also}, key=abs)

    def look(ref: np.ndarray, lo: float, hi: float) -> tuple[float, float]:
        lo, hi = max(0.0, lo), min(size, hi)
        if hi - lo < len(ref) / SR + 0.05:
            return 0.0, lo
        like, at = max(moved_find(y, up, x[round(lo * SR):round(hi * SR)]) for y, up in ((raised(ref, k), 2 ** (k / 12)) for k in keys))
        return like, lo + at

    for _, a, b in r.truth["lines"]:
        ref = mix(r.before, is_voice(r), a, b)
        got = look(ref, a + late - 0.7, b + late + 0.7)
        if got[0] <= 0.6:
            start = max(a - 8, out[-1][1] + out[-1][3] if out else 0)
            got = max(got, look(ref, start, size))
            while got[0] > 0.6 and (sooner := look(ref, start, got[1] + (b - a) - 0.2))[0] > got[0] - 0.08:       # the first time it is said, not the best
                got = sooner
        if got[0] > 0.6:
            late = got[1] - a
        out.append((got[0], got[1] if got[0] > 0.6 else a + late, a, b - a, ref))
    return out


def raised(x: np.ndarray, semitones: int) -> np.ndarray:
    """Played faster or slower, and so higher or lower."""
    import soxr

    return soxr.resample(x, SR * 2 ** (semitones / 12), SR) if semitones else x


def moved_find(ref: np.ndarray, up: float, x: np.ndarray) -> tuple[float, float]:
    return find(ref, x, (up,))[:2]


def sung(rows) -> Point:
    return Point("kept", "every line is still sung and recognisable", there(rows), " ".join(f"{w[0]:.2f}@{w[1]:.1f}" for w in rows))


def words_clear(r: Run, p: dict[str, Any], rows, enough: float = 0.33, only: Iterable[int] | None = None, kind: str = "kept") -> Point:
    """Line by line, and the worst ones count. A line is fine when it can be followed, or when it was never much clearer than this."""
    voice, out = is_voice(r), []
    for i in only if only is not None else range(len(rows)):
        _, at, a, size, _ = rows[i]
        was = speech(mix(r.before, voice, a, a + size), mix(r.before, neither(voice), a, a + size))
        now = speech(mix(p, voice, at, at + size), mix(p, neither(voice), at, at + size))
        out.append((max(near(now, enough, 1, 0.12), near(was - now, -1, 0.05, 0.08)), was, now, at))
    out.sort(key=lambda w: w[0])
    return Point(kind, "the words can be understood, in the worst lines too", float(np.mean([w[0] for w in out[:2]])), ", ".join(f"{w[1]:.2f} → {w[2]:.2f} at {w[3]:.0f} s" for w in out[:3]))


def rubs(r: Run, ps: list[m.Part], late: float = 0.0) -> tuple[float, float]:
    """Share of the long notes of the singing instrument against which something new holds a semitone, and the seconds of it.
    Major sevenths and basses two octaves below are left alone: they are the colour of half the chords in the world."""
    notes = [n for q in ps if q.notes and not q.drums and m.loud(m.sound(r, [q])) > -55 for n in q.notes]
    bad = total = 0.0
    for a, b, pitch in r.truth["lead"]:
        if b - a < 0.35:
            continue
        a, b = a + late, b + late
        total += b - a
        hit = [min(b, n.end) - max(a, n.start) for n in notes if abs(n.pitch - pitch) in (1, 13) and min(b, n.end) - max(a, n.start) > 0.22]
        bad += max(hit, default=0.0)
    return bad / (total or 1), bad


def singer_free(r: Run, ps: list[m.Part], late: float = 0.0) -> Point:
    share, bad = rubs(r, ps, late)
    return Point("kept", "nothing new rubs against the instrument that sings", near(share, 0, 0.15, 0.3), f"{share:.0%} of {r.truth['singer']}, {bad:.1f} s")


def longest_hole(x: np.ndarray, below: float = 16.0) -> float:
    """Seconds of the longest stretch far under the usual level."""
    f = m.db(np.convolve(m.frames(x), np.ones(2) / 2, "same"))
    low_ = f < np.median(f) - below
    best = run = 0
    for v in low_:
        run = run + 1 if v else 0
        best = max(best, run)
    return best / 10


def played_by_hand(r: Run, ps: list[m.Part], a: float, b: float, touch: float = 0.045) -> tuple[float, str]:
    """Velocities that vary and notes that are not all exactly on the grid. The weakest part counts for half: one robot spoils a band."""
    rows = []
    for q in ps:
        beats = m.beat_at(r, m.starts(r, [q], a, b))
        if len(beats) < 6:
            continue
        spread = m.timing(beats, 60 / r.result()["bpm"])["spread"]
        vel = float(np.std([n.vel for n in q.notes if a - 0.05 <= n.start < b])) if q.notes is not None else 0.06
        rows.append((min(near(vel, touch, 1, 0.8 * touch), near(spread, 2.5, 99, 2.5)), f"{q.track['name']} ±{vel:.2f} ±{spread:.0f} ms"))
    if not rows:
        return 0.0, "nothing to measure"
    rows.sort()
    return (rows[0][0] + float(np.mean([w[0] for w in rows]))) / 2, ", ".join(w[1] for w in rows)


def slide(a: np.ndarray, b: np.ndarray, most: float = 0.06) -> int:
    """Samples by which `b` comes after `a`, the same music up to `most` seconds apart."""
    n, k = min(len(a), len(b)), round(most * SR)
    x, y = a[:n].mean(1), b[:n].mean(1)
    size = 2 ** int(np.ceil(np.log2(2 * n)))
    c = np.fft.irfft(np.fft.rfft(y, size) * np.conj(np.fft.rfft(x, size)), size)
    c = np.concatenate([c[-k:], c[:k + 1]])
    return int(np.argmax(c)) - k


def residue(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """The same music twice: (dB of what differs, volume change in dB), once they are made equally loud and laid one on the other."""
    late = slide(a, b)
    a, b = a[max(0, -late):], b[max(0, late):]
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]
    g = float(np.sum(a * b) / (np.sum(a ** 2) + 1e-9))
    return float(10 * np.log10((np.sum((b - g * a) ** 2) + 1e-9) / (np.sum(b ** 2) + 1e-9))), float(20 * np.log10(abs(g) + 1e-6))


def dirt(a: np.ndarray, b: np.ndarray) -> float:
    """dB of what `b` has that no equaliser could have made out of `a`, against all of `b`: distortion, or another instrument. -30 is clean, -21 hardly noticed, -15 plainly dirty."""
    from scipy.signal import csd, welch

    n = min(len(a), len(b))
    x, y, how = a[:n].mean(1), b[:n].mean(1), {"fs": SR, "nperseg": 8192}
    f, both = csd(x, y, **how)
    xx, yy = welch(x, **how)[1], welch(y, **how)[1]
    new, w = yy * (1 - np.abs(both) ** 2 / (xx * yy + 1e-20)), (f > 40) & (f < 8000)
    return float(10 * np.log10(new[w].sum() / (yy[w].sum() + 1e-12) + 1e-12))


def brief(r: Run, most: int = 130) -> Point:
    n = len(r.answer.split())
    return Point("answer", "short enough to be read", near(n, 1, most, most), f"{n} words")


def stretch(r: Run, rows) -> tuple[Run, Any]:
    """The same run with the grid and the chords of the song where they are now (bars may have been added), and the function that moves a moment."""
    p, good = r.result(), [w for w in rows if w[0] > 0.6]
    late = lambda t: float(np.interp(t, [w[2] for w in good], [w[1] - w[2] for w in good])) if good else 0.0  # noqa: E731
    if max((abs(w[1] - w[2]) for w in good), default=0.0) < 0.1:
        return r, lambda t: t
    b, bar = dict(r.before), 240 / r.before["bpm"]
    downs = [t + late(t) for t in b["downbeats"]]
    b["downbeats"] = sorted({round(t + k * bar, 4) for t, u in zip(downs, [*downs[1:], p["duration"]]) for k in range(max(1, round((u - t) / bar)))})
    b["beats"] = [t + k * bar / 4 for t in b["downbeats"] for k in range(4)]
    b["chords"] = p["chords"] if len(p["chords"]) > len(b["chords"]) else [{**c, "start": c["start"] + late(c["start"]), "end": c["end"] + late(c["start"])} for c in b["chords"]]
    return Run(r.case, r.dir, r.home, r.meta, b, r.after, r.others, r.truth), lambda t: t + late(t)


# --- the cases --------------------------------------------------------------------------------------

@case("hard-thousand", "rendi sta canzone 1000 volte piu figa, esagera pure. pero le parole si devono capire sempre, "  # it
      "deve restare lei e non deve sembrare fatta da un computer", song="hard_pier", creative=True, cap=1500,  # it
      rubric="Says in plain words what makes it bigger and where the big moments are, with links; honest about any spot where the words are harder to follow or anything it had to turn down. Short.")
def _(r: Run):
    p = r.result()
    rows = follow(r, p)
    now, at = stretch(r, rows)
    ps, bar = m.parts(r), 240 / r.before["bpm"]
    spans = [(r.bar(5), r.bar(12)), (r.bar(13), r.bar(21)), (r.bar(25), r.bar(33))]
    here = [(at(a), at(a) + b - a) for a, b in spans]
    jobs = _jobs(r, ps, here[2]) if ps else set()
    is_, was = ([r.lufs(r.audio(q, start=a, end=b)) for a, b in w] for q, w in ((p, here), (r.before, spans)))
    grow = (is_[2] - is_[0]) - (was[2] - was[0])
    x, y = r.audio(p, start=here[2][0], end=here[2][1]), r.audio(r.before, start=spans[2][0], end=spans[2][1])
    size = [r.bands(z, (20, 80, 300, 5000, 20000)) for z in (x, y)]
    counts = [sum(m.cover(now, [q], *s) > 0.4 for q in ps) for s in here]
    ready = []
    for a, _ in here[1:]:
        z = r.audio(p, start=max(0, a - 2 * bar), end=a)
        f, g = m.db(m.frames(z)), m.db(m.frames(r.audio(p, start=a, end=a + bar)))
        ready.append(max(near(_climb(z, bar, 2), 3.5, 99, 3), near(float(np.median(g) - f[-12:].min()), 12, 99, 6)))
    signs = {"new layers with different jobs": near(len(jobs), 4, 99, 2), "chorus towers over the verse": near(grow, 1.5, 12, 1.5),
             "deeper, brighter or wider": max(near(size[0][0] - size[1][0], 2, 20, 2), near(size[0][3] - size[1][3], 2, 25, 2), near(m.width(x) - m.width(y), 0.08, 9, 0.08)),
             "choruses are prepared": max(ready), "last chorus above the first": max(near(counts[2] - counts[1], 1, 99, 1), near(is_[2] - is_[1], 1, 9, 1)),
             "the verse has something new too": near(counts[0], 1, 99, 1)}
    yield r.did("far bigger, in several ways", near(sum(signs.values()), 4, 6, 3), ", ".join(f"{k} {v:.1f}" for k, v in signs.items()))
    yield sung(rows)
    yield words_clear(r, p, rows)
    soft = is_[0] - was[0]
    yield Point("kept", "the verse was not turned down to make the chorus look big", near(soft, -2, 6, 2.5), f"{soft:+.1f} LU")
    solo = [(at(a), at(a) + b - a, a, b) for a, b in ((r.bar(1), r.bar(5)), (r.bar(21), r.bar(25)))]
    lead, voice = is_singer(r), is_voice(r)
    out = [(r.rms(mix(q, lead, a, b)) - r.rms(mix(q, neither(lead, voice), a, b))) for a2, b2, a1, b1 in solo for q, a, b in ((p, a2, b2), (r.before, a1, b1))]
    lost = min(out[0] - out[1], out[2] - out[3])
    yield Point("kept", "the sax still leads where it led", near(lost, -5, 99, 4), f"{lost:+.1f} dB against the rest")
    yield singer_free(now, ps)
    gone = [t["name"] for t in r.before["tracks"] if (k := r.track(p, t["name"])) is None or k["mute"] or r.rms(r.audio(p, [t["name"]])) < r.rms(r.audio(r.before, [t["name"]])) - 7]
    same = max(0.0, 1 - len(gone) / 4) * near(p["bpm"] / r.before["bpm"], 0.94, 1.06, 0.05)
    yield Point("kept", "it is still that song: its instruments play, at its speed", same, f"missing or lost: {gone}, {p['bpm']:g} bpm")
    yield Point("kept", "not another length: an intro or an ending at most", near(p["duration"] - r.before["duration"], -1, 35, 15), f"{r.before['duration']:.0f} → {p['duration']:.0f} s")
    if ps:
        hand, seen = played_by_hand(now, ps, here[1][0], here[2][1])
        yield r.did("the new parts sound played, not typed", hand, seen)
        yield from (q for q in fits(now, ps, here[1][0], here[2][1], copies=0.4) if q.kind != "kept" and "human" not in q.name and not q.name.startswith("the words"))
    holes = longest_hole(mix(p, neither(voice), here[0][0], here[2][1]))
    yield Point("music", "no hole longer than a breath", near(holes, 0, bar, bar), f"{holes:.1f} s")
    yield from r.healthy()
    yield from shown(r, ps)
    yield brief(r)


@case("hard-new-backing", "tieni solo voce, tromba, basso e batteria, e quelli non toccarli, nemmeno il volume. tutto il resto buttalo via e al suo posto mettici un'orchestra, "  # it
      "suonata da gente vera: nelle strofe sta sotto e non fa mai due volte la stessa cosa, nei ritornelli esplode, il secondo piu del primo. "  # it
      "pero le parole si devono capire sempre e quando suona la tromba comanda lei", song="hard_vinyl", creative=True, cap=1500,  # it
      rubric="Says what went out and what the orchestra is made of, how verse and choruses differ, that voice, trumpet, bass and drums were not touched, "
             "with one link to a verse and one to a chorus. Honest about words or trumpet that got harder to hear. Short.")
def _(r: Run):
    p, rows = r.result(), follow(r, r.result())
    voice, lead, stay = is_voice(r), is_singer(r), ("Voce", "Tromba", "Basso", "Batteria")  # it
    ps = [q for q in m.parts(r) if not voice(q.track) and not lead(q.track)]
    keep = lambda t: t["name"] in stay  # noqa: E731
    rest = mix(p, neither(keep))
    old = {t["name"]: left(mix(r.before, lambda u, t=t: u["id"] == t["id"]), rest) for t in r.before["tracks"] if not keep(t)}
    worst = max(old, key=old.get)
    yield r.did("the rest of the old backing is gone", near(old[worst], -99, -14, 6), f"{worst} {old[worst]:.0f} dB")
    size, same = r.before["duration"], {}
    for name in stay:
        same[name] = residue(*(mix(q, lambda t, name=name: t["name"] == name, 0, size) for q in (r.before, p)))
    yield Point("kept", "voice, trumpet, bass and drums were not touched, not even their volume",
                min(near(x, -199, -14, 8) * near(y, -0.4, 0.4, 0.6) for x, y in same.values()),
                ", ".join(f"{k} {x:.0f} dB of difference, {y:+.1f} dB" for k, (x, y) in same.items()))
    a, b, verses, choruses = r.bar(5), r.bar(37), [(r.bar(5), r.bar(13)), (r.bar(21), r.bar(29))], [(r.bar(13), r.bar(21)), (r.bar(29), r.bar(37))]
    if not ps:
        yield r.did("an orchestra", 0.0, "nothing new")
        return
    names = [f"{q.track['instrument']} {q.track['name']}".lower() for q in ps]
    kinds = {"strings": ("string", "viol", "cell", "arch", "contrab"), "brass": ("brass", "corn", "trom", "ottoni", "tuba", "horn"),  # it
             "winds": ("wind", "flaut", "oboe", "clarin", "fagott", "legni"),  # it
             "percussion": ("timp", "drums.orch", "piatti", "glock", "tubular", "gran cassa", "camp"), "harp and choir": ("harp", "arpa", "choir", "coro")}  # it
    there_ = [k for k, words in kinds.items() if any(w in n for n in names for w in words)]
    yield r.did("an orchestra", near(len(there_), 3, 9, 2), f"{there_}: {names}")
    cover_ = [m.cover(r, ps, *z) for z in (*verses, *choruses)]
    yield r.did("it plays in verses and choruses", near(min(cover_), 0.7, 1, 0.4), ", ".join(f"{x:.0%}" for x in cover_))
    level_ = lambda z: r.lufs(m.sound(r, ps, *z))  # noqa: E731
    below = [m.under(r, ps, "Voce", *z) for z in verses]  # it
    yield r.did("under the voice in the verses", near(max(below), -40, -4, 4), ", ".join(f"{x:+.0f}" for x in below) + " dB against the voice")
    jump = [level_(z) - level_(y) for y, z in zip(verses, choruses)]
    yield r.did("in the choruses it explodes", near(min(jump), 6, 40, 4), ", ".join(f"{x:+.1f} LU against the verse" for x in jump))
    steps = [[r.lufs(mix(q, lambda t: True, *z)) - r.lufs(mix(q, lambda t: True, *y)) for y, z in zip(verses, choruses)] for q in (r.before, p)]
    more = [y - x for x, y in zip(*steps)]
    yield r.did("and you hear it in the whole song: a bigger step from verse to chorus than before", near(float(np.mean(more)), 1.2, 15, 1.2),
                ", ".join(f"{x:+.1f} → {y:+.1f} LU" for x, y in zip(*steps)))
    yield r.did("the second more than the first", near(level_(choruses[1]) - level_(choruses[0]), 0.8, 12, 0.9), f"{level_(choruses[1]) - level_(choruses[0]):+.1f} LU")
    hand, seen = played_by_hand(r, [q for q in ps if q.track["role"] != "fx"], a, b, 0.03)
    yield r.did("it sounds like people playing", hand, seen)
    turns = m.variation(r, ps, a, b)["distinct"]
    yield r.did("never twice the same thing", near(turns, 0.75, 1, 0.3), f"{turns:.0%} of its bars differ")
    yield sung(rows)
    yield words_clear(r, p, rows)
    yield singer_free(r, ps)
    horn = [z for z in ((r.bar(1), a), *choruses) if m.loud(mix(r.before, lead, *z)) > -60]
    clear = [[speech(mix(q, lead, *z), mix(q, neither(lead, voice), *z)) for q in (r.before, p)] for z in horn]
    yield r.did("the trumpet leads when it plays", min(max(near(y, 0.33, 1, 0.12), near(x - y, -1, 0.04, 0.08)) for x, y in clear), ", ".join(f"{x:.2f} → {y:.2f}" for x, y in clear))
    yield from (q for q in fits(r, ps, a, b, copies=0.3) if q.kind != "kept" and not q.name.startswith(("played with", "the words")))
    notes = [n for q in ps for n in q.notes or []]
    if notes:
        yield Point("music", "from low to high, not three notes", near(np.ptp([n.pitch for n in notes]), 36, 99, 16), f"{np.ptp([n.pitch for n in notes])} semitones")
        way = m.leading(notes)
        yield Point("music", "chords led by small steps", near(way["step"], 0, 3.5, 3), f"{way['step']:.1f} semitones")
    yield from r.healthy()
    yield from shown(r, ps)
    yield brief(r)


def _whose(r: Run, p: dict[str, Any], at: float, long: float, songs_: dict[str, dict[str, Any]]) -> list[tuple[str, str, float]]:
    """Who plays the backing in a stretch: (track, song it comes from or “?”, power). Every track that is heard is compared with every old one, stretched to the new speed."""
    own, out, keep = is_voice(r), [], r._audio
    for t in p["tracks"]:
        if t["mute"] or sings(t) or own(t):
            continue
        x = mix(p, lambda u, t=t: u["id"] == t["id"], at, at + long)
        power = float(np.mean(x ** 2))
        if power < 1e-6:
            continue
        best = ("?", 0.55)
        for name, q in songs_.items():
            for u in (u for u in q["tracks"] if not sings(u)):
                key = ("stem", name, u["id"])
                if key not in keep:
                    keep[key] = mix(q, lambda v, u=u: v["id"] == u["id"])
                like = max(find(x, keep[key], (ratio,))[0] for ratio in {1.0, round(p["bpm"] / q["bpm"], 4)})
                if like > best[1]:
                    best = name, like
        out.append((t["id"], best[0], power))
    return out


def _share(rows, name: str) -> float:
    return sum(w[2] for w in rows if w[1] == name) / (sum(w[2] for w in rows) or 1.0)


def _talk(p: dict[str, Any], this: dict[str, Any], other: dict[str, Any], end: float):
    """Before the voice comes in, the singing instruments of the two songs take turns."""
    names, refs = ("Clarinetto", "Tromba"), []  # it
    for q, name in zip((this, other), names):
        refs.append((mix(q, lambda t, name=name: t["name"] == name, 0, 2 * 240 / q["bpm"]), q["bpm"] / p["bpm"]))
    x = [np.zeros((round(end * SR), 2), np.float32) for _ in names]
    for t in p["tracks"] if end > 1 else ():
        y = np.zeros((1, 2), np.float32) if sings(t) or t["role"] == "drums" else mix(p, lambda u, t=t: u["id"] == t["id"], 0, end)
        if m.loud(y) > -60:
            called = [name[:5].lower() in t["name"].lower() for name in names]
            like = [2.0 if c else 0.0 if any(called) else _heard(*ref, y) for c, ref in zip(called, refs)]        # its name, or its sound
            if max(like) > 0.62:
                x[like.index(max(like))] += y
    level_ = [m.db(m.frames(z)) if end > 1 else np.zeros(0) for z in x]
    on = [z > max(z.max() - 22, -50) if len(z) else z.astype(bool) for z in level_]
    alone = [float((on[i] & ~on[1 - i]).sum() / 10) for i in (0, 1)]
    both = float((on[0] & on[1]).sum() / max(1, (on[0] | on[1]).sum()))
    yield Point("did", "in the intro clarinet and trumpet take turns", near(min(alone), 1.4, 99, 1) * near(both, 0, 0.35, 0.35),
                f"clarinet alone {alone[0]:.1f} s, trumpet alone {alone[1]:.1f} s, together {both:.0%}")


def _heard(ref: np.ndarray, speed: float, x: np.ndarray) -> float:
    return max(find(raised(ref, k), x, tuple(v * 2 ** (k / 12) for v in (1.0, speed)))[0] for k in range(-3, 4))


def _answers(r: Run, p: dict[str, Any], was: dict[str, Any], id_: str, lo: float, hi: float) -> list[tuple[float, float]]:
    """Where lines of another song are sung between two moments: (start, length)."""
    x, out = mix(p, sings, lo, hi), []
    keys = sorted({round(c["transpose"]) for t in p["tracks"] if sings(t) for c in t["clips"]} | {0, 1, 2, -1, -2})
    speed = was["bpm"] / p["bpm"]
    for i in (0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 11):
        ref, a, b = line(r, was, i, id_)
        y = x.copy()
        for _ in range(4):
            got = max((find(raised(ref, k), y, [v * 2 ** (k / 12) for v in (1.0, speed)]) + (k,) for k in keys), key=lambda w: w[0])
            if got[0] < 0.68:
                break
            size = (b - a) * got[2] / 2 ** (got[3] / 12)
            if not any(abs(lo + got[1] - w[0]) < 0.6 for w in out):
                out.append((lo + got[1], size))
            y[round(got[1] * SR):round((got[1] + size) * SR)] = 0
    return sorted(out)


def _lines(r: Run, p: dict[str, Any], rows: tuple[int, ...], id_: str | None = None, was: dict[str, Any] | None = None):
    """Sung lines in a new song, at another speed and pitch: (likeness, start, how much longer, start as it was, length as it was, sound as it was).
    In a chorus the first line comes back as the third: it is looked for just before the second."""
    src = was or r.before
    speed = src["bpm"] / p["bpm"]
    speeds = sorted({round(speed * k, 4) for k in (0.98, 1, 1.02)} | {1.0})
    keys = sorted({round(c["transpose"]) for t in p["tracks"] if sings(t) for c in t["clips"]} | {0, 1, 2, -1, -2})
    x, out = mix(p, sings), {}
    for i in sorted(rows, key=lambda i: i == 4):
        ref, a, b = line(r, src, i, id_)
        lo, hi = 0.0, len(x) / SR
        if i == 4 and 5 in out:
            hi = out[5][1] + 0.3
            lo = max(0.0, hi - (out[5][3] - a) * out[5][2] - 1.8)

        def look(lo: float, hi: float, ref=ref) -> tuple[float, float, float]:
            best = (0.0, lo, 1.0)
            for k in keys if hi - lo > 1 else ():      # a voice moved by some semitones is compared with itself moved as much
                up = 2 ** (k / 12)
                got = find(raised(ref, k), x[round(lo * SR):round(hi * SR)], [v * up for v in speeds])
                if got[0] > best[0]:
                    best = got[0], lo + got[1], got[2] / up
            return best

        best = look(lo, hi)
        while i != 4 and best[0] > 0.6 and (sooner := look(lo, best[1] + (b - a) * best[2] - 0.2))[0] > best[0] - 0.08:      # a line may come back at the end: the first time counts
            best = sooner
        out[i] = (*best, a, b - a, ref)
    return [out[i] for i in rows]


@case("hard-mashup", "fammi un mashup vero tra questa e Giradischi, non una dopo l'altra. nell'intro il clarinetto di questa e la tromba di Giradischi si rispondono, "  # it
      "poi la prima strofa di questa sopra la base di Giradischi, poi il ritornello di Giradischi sopra la base di questa, e per finire il ritornello di questa con tutte e due "  # it
      "le basi insieme, alla pari, che spacchi piu di tutto il resto, con la voce di Giradischi che risponde tra una frase e l'altra", song="hard_ferry", creative=True, cap=1500,  # it
      rubric="Says a new song was made and what plays in its three parts, what was sped up or raised, in plain words; "
             "links to the passages and to the part with both backings. Honest about any rough spot.")
def _(r: Run):
    p, id_ = r.result(), "prj_hard_vinyl"
    was, now = friend(r, id_)
    bar, beat, songs_ = 240 / p["bpm"], 60 / p["bpm"], {"this": r.before, "Giradischi": was}
    parts_ = [_lines(r, p, (0, 1, 2, 3)), _lines(r, p, (4, 5, 7), id_, was), _lines(r, p, (4, 5, 7))]
    names = ("the verse of this one", "the chorus of Giradischi", "the chorus of this one")
    for name, rows in zip(names, parts_):
        yield r.did(f"{name}, whole", there(rows), said(rows))
    ends, starts = [w[-1][1] + w[-1][4] * w[-1][2] for w in parts_], [w[0][1] for w in parts_]
    gaps = [starts[i + 1] - ends[i] for i in (0, 1)]
    yield r.did("one after the other", min(near(g, -0.05, 2 * bar, bar) for g in gaps), ", ".join(f"{g:+.1f} s" for g in gaps))
    cut = max(whole(p, w, e) for rows in parts_ for w in (rows[0], rows[-1]) for e in (False, True))
    yield r.did("no word cut", near(cut, -99, 6, 6), f"{cut:.1f} dB lost at most")
    under = [_whose(r, p, w[1][1] - 0.2, 4.5, songs_) for w in parts_]
    mixed = [{k: _share(u, k) for k in ("this", "Giradischi")} for u in under]
    show = [", ".join(f"{k} {v:.0%}" for k, v in u.items()) for u in mixed]
    yield r.did("the verse is over the backing of Giradischi", near(mixed[0]["Giradischi"], 0.5, 1, 0.4), show[0])
    yield r.did("its chorus is over the backing of this one", near(mixed[1]["this"], 0.5, 1, 0.4), show[1])
    even = min(mixed[2].values()) / (sum(mixed[2].values()) or 1)       # 0.35 is 2.7 dB between the two
    yield r.did("the last chorus has both backings, as loud as each other", near(even, 0.35, 1, 0.1), show[2])
    yield from _talk(p, r.before, was, starts[0])
    back_ = _answers(r, p, was, id_, starts[2] - 1, ends[2] + 1.2 * bar)
    yield r.did("the voice of Giradischi answers in it", near(len(back_), 3, 99, 1.6), " ".join(f"@{x:.1f}" for x, _ in back_) + f" ({len(back_)} times)")
    spans = [(w[1], w[1] + w[4] * w[2], i) for i, rows in enumerate(parts_) for w in rows] + [(x, x + y, 3) for x, y in back_]
    over = max(max(0.0, min(a[1], b[1]) - max(a[0], b[0])) for a in spans for b in spans if a[2] < b[2])
    yield r.did("never two voices together", near(over, 0, 0.3, 0.5), f"{over:.1f} s together")
    base = mix(p, lambda t: not sings(t))
    hole = longest_hole(base[round(starts[0] * SR):round(ends[2] * SR)], 14)
    yield r.did("no hole in the backing", near(hole, 0, 0.75 * bar, bar), f"{hole:.1f} s")
    level_ = lambda a, b: m.loud(base[round(a * SR):round(b * SR)])  # noqa: E731
    doors = [level_(a, a + bar) - level_(a + bar, a + 4 * bar) for a in starts[1:]]
    yield r.did("the backing is there when a new voice comes in", near(min(doors), -5, 99, 4), ", ".join(f"{d:+.1f} dB" for d in doors))
    slip = [_slip(p, parts_[0], r.before, was), _slip(p, parts_[1][:2], was, r.before), _slip(p, parts_[2][:2], r.before, r.before)]
    yield r.did("each voice in time with the backing under it", near(max(slip), 0, 0.17, 0.2), ", ".join(f"{x:.2f}" for x in slip) + " beats off")
    if min(mixed[2].values()) > 0.05:
        a = starts[2] - 0.2
        both = [lambda t, k=k: t["id"] in {w[0] for w in under[2] if w[1] == k} for k in songs_]
        at = [_placed(mix(p, w, a - 0.5, a + 5 * bar), q, p) for w, q in zip(both, songs_.values())]
        off = abs((at[0] - at[1]) / beat % 1 + 0.5) % 1 - 0.5
        yield r.did("the two backings beat together", near(abs(off), 0, 0.08, 0.1), f"{abs(off) * beat * 1000:.0f} ms apart")
        tunes = [mix(p, lambda t, w=w: w(t) and t["role"] != "drums", a, a + 8 * bar) for w in both]
        same = _same_chords(*tunes, bar)
        yield r.did("and play the same chords", near(same, 0.6, 1, 0.25), f"{same:.2f} alike")
    lufs = [r.lufs(r.audio(p, start=a, end=b)) for a, b in zip(starts, ends)]
    yield r.did("the ending is the biggest moment", near(lufs[2] - max(lufs[:2]), 1, 9, 1.2), ", ".join(f"{x:.1f}" for x in lufs) + " LUFS")
    yield intact("this song as it was", r.before, r.after)
    yield intact("the other song as it was", was, now)
    clear = sorted((speech(*(mix(p, w, x[1], x[1] + x[4] * x[2]) for w in (sings, lambda t: not sings(t)))), x[1]) for rows in parts_ for x in rows)
    yield Point("kept", "the words can be understood, in the worst lines too", near(float(np.mean([c[0] for c in clear[:2]])), 0.3, 1, 0.12), ", ".join(f"{c:.2f} at {t:.0f} s" for c, t in clear[:3]))
    keys = [_same_key(p, w, q["key"]) for w, q in ((parts_[0], r.before), (parts_[1], was), (parts_[2], r.before))]
    yield Point("music", "voice and backing in the same key", near(min(keys), 0.95, 1, 0.08), ", ".join(f"{k:.2f}" for k in keys) + " of the best key")
    end_ = m.fall(m.exported(r, max(0, p["duration"] - 12)))
    yield r.did("it ends instead of stopping", near(end_["last"], -120, -24, 12), f"{end_['last']:.0f} dB in the last instant")
    yield Point("music", "a healthy level", near(r.lufs(r.audio(p)), -18, -9, 4), f"{r.lufs(r.audio(p)):.1f} LUFS")
    passage = any(k["start"] is not None and k["start"] <= starts[2] + 1 and (k["end"] or k["start"] + 10) >= ends[0] - 1 for k in r.links)
    yield Point("answer", "a link to a passage or to the last part", float(passage), f"{len(r.links)} links")
    dead = re.findall(r"\]\((?!plak:|https?:)[^)]*\)", r.answer)      # written without `plak:` it is not a link: nothing happens when it is clicked
    yield r.did("the links to the new song work", float(bool(r.links) and not dead), f"{len(r.links)} work, {len(dead)} do nothing {dead[:1]}")
    yield brief(r)


def _placed(x: np.ndarray, base: dict[str, Any], p: dict[str, Any]) -> float:
    """Where a bar of the drums and bass of an old song starts in `x`, in seconds."""
    size, low_ = 240 / base["bpm"], lambda t: t["role"] in ("drums", "bass")
    first = [s["start"] for s in base["sections"] if s["label"] in (VERSE, CHORUS)][:2]
    return max((find(mix(base, low_, a, a + 2 * size), x, (round(base["bpm"] / p["bpm"], 4),)) for a in first), key=lambda w: w[0])[1]


def _slip(p: dict[str, Any], rows, song_: dict[str, Any], base: dict[str, Any]) -> float:
    """How far from the beat of the backing under it a voice starts, in beats, compared with where it starts in its own song."""
    a = rows[0][1]
    at = _placed(mix(p, lambda t: not sings(t), a - 0.5, a + 10), base, p) + a - 0.5
    beat, own = 60 / p["bpm"], 60 / song_["bpm"]
    out = [abs(((w[1] - at) / beat - w[3] / own + 0.5) % 1 - 0.5) for w in rows if w[0] > 0.55]
    return float(np.median(out)) if out else 1.0


def _same_chords(x: np.ndarray, y: np.ndarray, bar: float) -> float:
    """How alike the notes of two sounds are, bar by bar: near 1 with the same chords, near 0.3 with others."""
    n, out = round(bar * SR), []
    for i in range(min(len(x), len(y)) // n):
        a, b = (m.salience(z[i * n:(i + 1) * n]) for z in (x, y))
        out.append(float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9)))
    return float(np.mean(out)) if out else 0.0


def _same_key(p: dict[str, Any], rows, key: str) -> float:
    """How well the backing under some lines fits the key those lines are sung in now, compared with the key that suits it best."""
    names = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
    up = round(float(np.median([tone(mix(p, sings, w[1], w[1] + w[4] * w[2])) - tone(w[5]) for w in rows])))
    x = mix(p, lambda t: not sings(t) and t["role"] != "drums", min(w[1] for w in rows), max(w[1] for w in rows) + 3)
    fit_ = [in_scale(x, f"{n} minor") for n in names]
    return fit_[(names.index(key.split()[0]) + up) % 12] / (max(fit_) + 1e-9)


@case("hard-two-turns", "falla piu cattiva: basso distorto, batteria piu grossa, chitarre nuove belle pesanti nei ritornelli, la voce dentro una chiesa enorme e tutto un filo piu veloce",  # it
      "mm no. la voce rimettila asciutta com'era e la velocita di prima, e pure la batteria mi piaceva di piu prima. il basso cosi spacca. "  # it
      "le chitarre nuove solo nell'ultimo ritornello, li pero piu grosse ancora, senza coprirmi le parole",  # it
      song="hard_engine", cap=1500, creative=True,  # it
      rubric="Second reply: says voice, speed and drums are as they were at the start, the bass stayed dirty, the new guitars are only in the last chorus, "
             "with a link there. Two or three lines. Mentions anything not exactly as before.")
def _(r: Run):
    p, ps, bar = r.result(), m.parts(r), 240 / r.before["bpm"]
    rows, voice = follow(r, p), is_voice(r)
    speed = near(abs(p["bpm"] / r.before["bpm"] - 1), 0, 0.001, 0.004) * near(abs(p["duration"] - r.before["duration"]), 0, 4, 2)
    yield r.did("the speed is the first one", speed, f"{p['bpm']:g} bpm, {p['duration']:.1f} s")
    size = r.before["duration"]
    wet, moved = residue(mix(r.before, voice), mix(p, voice, 0, size))
    yield r.did("the voice is dry again, exactly as it was", near(wet, -199, -15, 8) * near(moved, -2, 3, 2), f"{wet:.0f} dB of difference, volume {moved:+.1f} dB")
    kit = lambda t: t["name"] in ("Batteria", "Tamburello") or (t["role"] == "drums" and r.track(r.before, t["name"]) is None)  # it
    beat, up = residue(mix(r.before, kit), mix(p, kit, 0, size))
    yield r.did("the drums are the first ones", near(beat, -199, -14, 8) * near(up, -1.2, 1.2, 1.5), f"{beat:.0f} dB of difference, volume {up:+.1f} dB")
    a, b = r.bar(5), r.bar(37)
    bass = lambda t: t["name"] == "Basso" or t["role"] == "bass"  # it
    x, y = mix(r.before, bass, a, b), mix(p, bass, a, b)
    rough = dirt(x, y)      # a distortion set too low leaves the sound as it was, whatever its knob says
    yield r.did("the bass is still dirty, and you hear it", near(rough, -15, 99, 5), f"{rough:.0f} dB of dirt")
    solid = r.rms(y) - r.rms(x)
    yield Point("kept", "the bass still holds the bottom", near(solid, -3, 7, 3), f"{solid:+.1f} dB")
    new = [q for q in ps if not q.drums and q.track["role"] != "bass"]
    one, two = (r.bar(13), r.bar(21)), (r.bar(29), r.bar(37))
    out = max((m.cover(r, new, *s) for s in ((r.bar(1), r.bar(12)), one, (r.bar(22), r.bar(28)))), default=0) if new else 0.0
    there_ = m.cover(r, new, *two) if new else 0.0
    yield r.did("the new guitars play in the last chorus", near(there_, 0.9, 1, 0.4), f"{there_:.0%} of its bars, {[q.track['name'] for q in new]}")
    yield r.did("and nowhere else", near(out, 0, 0.13, 0.3), f"{out:.0%} of the bars at most in another section")
    if new:
        seen = m.presence(r, new, *two)
        big = m.under(r, new, "Voce", *two)  # it
        yield r.did("they are big there", min(near(seen, 0.7, 1, 0.3), near(big, -10, 3, 4)), f"stand out {seen:.0%} of the time, {big:+.0f} dB against the voice")
        yield singer_free(r, new)
        yield from (q for q in fits(r, new, *two, copies=0.5) if q.kind != "kept" and not q.name.startswith("the words"))
    yield words_clear(r, p, rows)
    names = ("Armonica", "Chitarra", "Organo")  # it
    off = {n: residue(r.audio(r.before, [n]), r.audio(p, [n], 0, size)) for n in names}
    moved_ = max(abs(v[1]) for v in off.values())
    same = min(near(moved_, 0, 1.5, 2), near(max(v[0] for v in off.values()), -199, -12, 8))
    yield Point("kept", "the instruments nobody mentioned are as they were", same, ", ".join(f"{k} {v[1]:+.1f} dB, {v[0]:.0f}" for k, v in off.items()))
    yield from r.healthy()
    yield from shown(r, new)
    yield brief(r, 90)


@case("hard-chorus-punch", "i ritornelli devono arrivare come un pugno in faccia. la strofa pero non me la toccare proprio, neanche il volume", song="hard_engine", creative=True, cap=1500,  # it
      rubric="Says what makes the choruses hit now and that the verse is exactly as before, volume included, with a link to the first impact. "
             "If anything of the verse did change, or something was limited, it says so.")
def _(r: Run):
    p, ps, bar, rows = r.result(), m.parts(r), 240 / r.before["bpm"], follow(r, r.result())
    quiet, big = [(r.bar(5), r.bar(11)), (r.bar(21), r.bar(27))], [(r.bar(13), r.bar(21)), (r.bar(29), r.bar(37))]
    long = abs(p["duration"] - r.before["duration"])
    yield Point("kept", "same length and speed", near(long, 0, 3, 3) * (p["bpm"] == r.before["bpm"]), f"{long:.1f} s")
    lufs = {k: [r.lufs(r.audio(q, start=a, end=b)) for a, b in (*quiet, *big)] for k, q in (("was", r.before), ("now", p))}
    moved = [b - a for a, b in zip(lufs["was"], lufs["now"])]
    off = max(abs(x) for x in moved[:2])
    yield Point("kept", "the verse is as loud as it was", near(off, 0, 0.5, 1), f"{moved[0]:+.1f}, {moved[1]:+.1f} LU")
    other = max(residue(r.audio(r.before, start=a, end=b), r.audio(p, start=a, end=b))[0] for a, b in quiet)
    yield Point("kept", "nothing else in the verse changed", near(other, -199, -14, 8), f"{other:.0f} dB of difference")
    yield r.did("the choruses are really louder than before", near(min(moved[2:]), 1.3, 8, 1.2), f"{moved[2]:+.1f}, {moved[3]:+.1f} LU")
    blow = []
    for a, _ in big:
        x, y = (r.audio(q, start=a - bar, end=a + bar) for q in (p, r.before))
        half = len(x) // 2
        step = [m.loud(z[half:half + SR // 2]) - m.loud(z[half - SR // 2:half]) for z in (x, y)]
        lows = [float(m.db(m.frames(z[half:], band=(30, 120)).mean())) for z in (x, y)]
        deep = lows[0] - lows[1]
        blow.append((max(near(step[0] - step[1], 2, 40, 2.5), near(deep, 2.5, 20, 2.5)), step[0] - step[1], deep))
    yield r.did("the first beat lands like a blow", float(np.mean([w[0] for w in blow])), ", ".join(f"step {w[1]:+.1f} dB, lows {w[2]:+.1f} dB" for w in blow))
    yield sung(rows)
    yield words_clear(r, p, rows)
    if ps:
        yield singer_free(r, ps)
        yield from (q for q in fits(r, ps, big[0][0], big[1][1], copies=0.5) if q.kind != "kept" and not q.name.startswith("the words"))
        out = max(m.cover(r, ps, *s) for s in quiet)
        yield Point("kept", "nothing new in the verse", near(out, 0, 0.15, 0.3), f"{out:.0%} of its bars")
    from plak.core.mixdown import true_peak_db

    peak = true_peak_db(r.audio(p)) or -120.0
    yield Point("music", "true peak ≤ -0.5 dBTP", near(peak, -99, -0.5, 1.5), f"{peak:.1f}")
    crest = [float(20 * np.log10(np.abs(z).max() + 1e-9) - m.loud(z)) for z in (r.audio(p, start=big[1][0], end=big[1][1]), r.audio(r.before, start=big[1][0], end=big[1][1]))]
    yield Point("music", "the hits still stand out, it is not just squashed", near(crest[0] - crest[1], -4, 99, 4), f"{crest[1]:.1f} → {crest[0]:.1f} dB from level to peak")
    yield from shown(r, ps)
    yield brief(r)


@case("hard-drop", "prima dell'ultimo ritornello mettici una salita da brividi e poi un drop di 8 battute senza voce che spacca tutto, "  # it
      "con dentro la melodia del fischio cosi si riconosce che è lei. poi riparte l'ultimo ritornello un tono piu su, e deve arrivare ancora piu grosso del drop, "  # it
      "non piu piccolo, con le parole che si capiscono meglio di adesso. prima della salita non toccare niente",  # it
      song="hard_antenna", split="held", creative=True, cap=1500,
      rubric="Says where the climb starts, where the drop hits and where the chorus comes back a tone higher, with links; that the song is longer now; what plays in the drop in plain words.")
def _(r: Run):
    p, ps, bar, rows = r.result(), m.parts(r), 240 / r.before["bpm"], follow(r, r.result(), (2,))
    late = float(np.median([w[1] - w[2] for w in rows[12:16]]))
    voice = is_voice(r)
    for i in range(12, 16):         # a word of it said alone before the drop is a good idea, not the chorus: that is where its other lines say
        _, at, a, size, ref = rows[i]
        if abs(at - a - late) > 0.3:
            from_ = max(0.0, a + late - 0.7)
            near_ = mix(p, voice, from_, a + late + size + 0.7)
            like, at = max(moved_find(raised(ref, k), 2 ** (k / 12), near_) for k in (0, 1, 2, 3))
            rows[i] = like, from_ + at, a, size, ref
    yield sung(rows)
    first = max(abs(w[1] - w[2]) for w in rows[:12])
    yield Point("kept", "everything before it is where it was", near(first, 0, 0.05, 0.1), f"{first:.2f} s")
    ended = rows[11][1] + rows[11][3]
    room = (rows[12][1] - ended) / bar
    yield r.did("room was made for the climb and the drop", near(room, 8, 26, 2.5), f"{room:.1f} bars between the lines")
    kit = lambda t: t["name"] in ("Batteria", "Scatole")  # it  # noqa: E731
    same_kit = mix(r.before, kit, r.bar(29), r.bar(33)), mix(p, kit, r.bar(29) + late, r.bar(33) + late)
    if rows[12][0] > 0.6 and residue(*same_kit)[0] < -6:       # to the millisecond, from the drums if they are the same: they are not raised
        late += slide(*same_kit) / SR
    back = r.bar(29) + late
    off = abs((late / bar + 0.5) % 1 - 0.5) * bar
    yield r.did("the chorus comes back on the first beat of a bar", near(off, 0, 0.03, 0.05), f"{off * 1000:.0f} ms off")
    # the drop starts on the bar where the level jumps most
    x = r.audio(p, start=0, end=min(p["duration"], back + 9 * bar))
    lev = lambda a, b: m.loud(x[round(max(0, a) * SR):round(b * SR)])  # noqa: E731
    bars_ = [k for k in range(4, 17) if back - k * bar > ended - 0.5 * bar]
    jump = {k: lev(back - k * bar, back - (k - 2) * bar) - min(lev(back - (k + 1) * bar, back - k * bar), lev(back - (k + 0.5) * bar, back - k * bar)) for k in bars_}
    eight = [k for k in jump if 7 <= k <= 9 and jump[k] > 3]        # it may open up again halfway: that is not where it starts
    k = max(eight or jump, key=jump.get, default=8)
    hit = back - k * bar
    yield r.did("a drop of 8 bars", near(k, 7, 9, 3) if room > 5 else 0.0, f"it hits {k} bars before the chorus, at {hit:.0f} s")
    words = m.db(m.frames(mix(p, voice, hit + 0.5 * bar, back - 0.5 * bar))) > m.db(m.frames(mix(p, voice, back, back + 8 * bar))).max() - 25
    yield r.did("no voice in the drop", near(float(np.mean(words)), 0, 0.1, 0.15), f"heard for {float(np.mean(words)):.0%} of it")
    peak = r.lufs(x[round(hit * SR):round(back * SR)]) - r.lufs(r.audio(p, start=r.bar(13), end=r.bar(21)))
    yield r.did("it is the loudest thing so far", near(peak, 0.5, 9, 1.6), f"{peak:+.1f} LU against the first chorus")
    deep = float(m.db(m.frames(x[round(hit * SR):round(back * SR)], band=(30, 120)).mean()) - m.db(m.frames(r.audio(p, start=r.bar(13), end=r.bar(21)), band=(30, 120)).mean()))
    yield r.did("with the lows to break everything", near(deep, 0, 20, 3), f"{deep:+.1f} dB against the first chorus")
    before = x[round(max(0, hit - 4 * bar) * SR):round(hit * SR)]
    climb = max(_climb(before, bar, n) for n in (4, 2, 1))
    yield r.did("something climbs before it", near(climb, 4, 99, 3), f"{climb:+.1f} dB of brightness")
    grid, _ = stretch(r, rows)
    fresh = m.cover(grid, ps, hit, back) if ps else 0.0
    yield r.did("something of its own plays in it", near(fresh, 0.75, 1, 0.4), f"{fresh:.0%} of its bars, {[q.track['name'] for q in ps]}")
    hook = [_hook(r, p, ps, hit + 2 * i * bar, hit + 2 * (i + 1) * bar) for i in range(max(1, round(k / 2)))]
    yield r.did("the tune of the whistle is in it", near(float(np.mean(hook)), 0.5, 1, 0.5), f"heard in {sum(hook)} of its {len(hook)} pairs of bars")
    notes = [n.pitch for n in m.new_notes(ps, hit, back)]
    if notes:
        fit_ = max(r.in_key(notes), r.in_key(notes, "G# minor"))        # it may already move to the new one
        yield r.did("in the key of the song", near(fit_, 0.9, 1, 0.2), f"{fit_:.0%}")
    if rows[12][0] <= 0.6:
        return
    added = {q.track["id"] for q in ps}
    old, now = ([mix(q, w, t, t + 8 * bar) for w in (kit, neither(voice, kit, lambda t: t["id"] in added), neither(voice))] for q, t in ((r.before, r.bar(29)), (p, back)))
    tuned = shift(old[1], now[1])
    sung_ = [w for w in rows[12:16] if w[0] > 0.6]
    voice_up = float(np.median([tone(mix(p, voice, w[1], w[1] + w[3])) - tone(w[4]) for w in sung_])) if sung_ else 0.0
    yield r.did("the last chorus is a tone higher, voice and instruments", min(near(tuned, 1.8, 2.2, 0.6), near(voice_up, 1.4, 2.6, 0.8)), f"instruments {tuned:+.1f}, voice {voice_up:+.1f} semitones")
    small = peak + r.lufs(r.audio(p, start=r.bar(13), end=r.bar(21))) - r.lufs(r.audio(p, start=back, end=back + 8 * bar))
    yield r.did("the last chorus is even bigger than the drop", near(small, -9, 0.3, 1.6), f"the drop is {small:+.1f} LU above it")
    clear = []
    for _, now_, a, size_, _ in rows[12:16]:
        clear.append([speech(mix(q, voice, t, t + size_), mix(q, neither(voice), t, t + size_)) for q, t in ((r.before, a), (p, now_))])
    better = [y - x for x, y in clear]
    yield r.did("and its words are clearer than before", (near(float(np.mean(better)), 0.04, 1, 0.05) + near(min(better), 0, 1, 0.05)) / 2, ", ".join(f"{x:.2f} → {y:.2f}" for x, y in clear))
    door = [m.loud(z[2][:round(bar * SR)]) for z in (now, old)]
    yield Point("kept", "the band is all there when it comes back", near(door[0] - door[1], -2.5, 99, 3), f"{door[0] - door[1]:+.1f} dB in the first bar")
    head = residue(mix(r.before, end=r.bar(24)), mix(p, end=r.bar(24)))
    yield Point("kept", "the song before the climb is as it was", near(head[0], -199, -12, 8), f"{head[0]:.0f} dB of difference")
    if ps:
        v = m.variation(grid, ps, hit, back)
        yield Point("music", "it moves: not one bar eight times", near(v["distinct"], 0.5, 1, 0.35), f"{v['distinct']:.0%} of its bars differ")
        hand, seen = played_by_hand(grid, [q for q in ps if not q.drums], hit - 4 * bar, back)
        yield Point("music", "dynamics in the new parts", hand, seen)
    gap = m.db(m.frames(x[round((hit - 0.6 * bar) * SR):round(hit * SR)])).min() - lev(hit, hit + bar)
    yield Point("music", "a breath right before it hits", near(-gap, 12, 199, 10), f"{gap:.0f} dB")
    lab = [s for s in p["sections"] if abs(s["start"] - back) < 0.1 and CHORUS.lower() in s["label"].lower()]
    yield Point("music", "the map of the song follows", bool(lab), f"{[round(s['start']) for s in p['sections']]}")
    yield from list(r.healthy())[:1]
    yield from shown(r, ps)
    yield brief(r)


def _tune_heard(r: Run, x: np.ndarray, long: int = 2) -> float:
    """How far the strongest pitch in a sound, note after note, is the one of `long` bars of the tune, in any key: 1 is the tune, a wall of chords stays under 0.95."""
    bar, best = 240 / r.before["bpm"], 0.0
    for w in range(0, len(r.before["downbeats"]), long):
        notes = [(a - w * bar, b - w * bar, k) for a, b, k in r.truth["lead"] if w * bar - 0.05 <= a < (w + long) * bar - 0.05 and b - a > 0.2]
        if len(notes) < 2 + long or len({k for *_, k in notes}) < 3:
            continue
        heard = [m.salience(x[round(max(0.0, a) * SR):round(b * SR)]) for a, b, _ in notes]
        best = max(best, *(float(np.average([h[(k + up) % 12] / (h.max() + 1e-9) for h, (*_, k) in zip(heard, notes)], weights=[b - a for a, b, _ in notes])) for up in range(12)))
    return best


def _hook(r: Run, p: dict[str, Any], ps: list[m.Part], a: float, b: float) -> bool:
    """Four notes in a row of the tune of the song, at any height and at normal, half or double speed: written, or its own recording put there."""
    lead = is_singer(r)
    if m.loud(mix(p, lead, a, b)) > -42:
        return True
    beat = 60 / r.before["bpm"]
    old = [(x[0] / beat, x[2]) for x in r.truth["lead"]]
    want = [(np.diff([t for t, _ in old[i:i + 4]]), np.diff([q for _, q in old[i:i + 4]])) for i in range(len(old) - 3)]
    for q in ps:
        if q.drums:
            continue
        if q.notes is None:
            x = m.sound(r, [q], a, b)
            refs = [mix(r.before, lead, k * 4 * beat, (k + 1) * 4 * beat) for k in range(24) if sum(k * 4 <= t + 0.05 < k * 4 + 4 for t, _ in old) > 2]
            if m.loud(x) < -45:
                continue
            like, half_ = max(find(raised(y, k), x, (2 ** (k / 12),))[0] for y in refs for k in (-2, 0, 2)), len(x) // 2
            if like > 0.6 or _tune_heard(r, x) > 0.96 or (like > 0.24 and max(_tune_heard(r, z, 1) for z in (x[:half_], x[half_:])) > 0.85):      # one phrase of it, doubled or echoed
                return True
            continue
        top_: dict[int, tuple[float, int]] = {}
        for n in q.notes:
            if a - 0.05 <= n.start < b:
                key = round(n.start / 0.06)
                top_[key] = max(top_.get(key, (n.start / beat, 0)), (n.start / beat, n.pitch), key=lambda w: w[1])
        now = [top_[key] for key in sorted(top_)]
        for i in range(len(now) - 3):
            steps, moves = np.diff([t for t, _ in now[i:i + 4]]), np.diff([w for _, w in now[i:i + 4]])
            for t, d in want:
                if np.any(d) and np.abs(moves - d).max() <= 2 and np.all(np.sign(moves) == np.sign(d)) and any(np.abs(steps * k - t).max() < 0.3 for k in (1, 2, 0.5)):
                    return True
    return False


@case("hard-breathing-strings", "mettici degli archi veri, che sembrino suonati da persone e che respirano con la voce: quando canta stanno sotto piano piano, quando finisce la frase "  # it
      "salgono loro. nel primo ritornello si aprono, nell'ultimo ancora di piu. quando c'è l'oboe lascialo cantare da solo", song="hard_snow", split="held", creative=True, cap=1500,  # it
      rubric="Says the strings follow the voice: soft under the words, rising in the pauses, open in the choruses, quiet where the oboe plays; "
             "one link to a verse phrase and one to a chorus. Plain words, short.")
def _(r: Run):
    p, ps, rows = r.result(), m.parts(r), follow(r, r.result())
    verse, chorus = (r.bar(3), r.bar(11)), [(r.bar(11), r.bar(15)), (r.bar(19), r.bar(23))]
    named = float(np.mean([(q.track["instrument"] or "").startswith("strings.") or any(w in q.track["name"].lower() for w in ("arch", "viol", "cell", "string")) for q in ps])) if ps else 0.0  # it
    yield r.did("strings", named, f"{[q.track['name'] for q in ps]}")
    if not ps:
        return
    there_ = [m.cover(r, ps, *s) for s in (verse, *chorus)]
    yield r.did("in the verse and in both choruses", near(min(there_), 0.85, 1, 0.4), ", ".join(f"{c:.0%}" for c in there_))
    ends = [*(w[1] for w in rows[1:]), p["duration"]]
    swell = []
    for i in (0, 1, 2, 3):
        a, b = rows[i][1], rows[i][1] + rows[i][3]
        during, after = r.rms(m.sound(r, ps, a, b)), r.rms(m.sound(r, ps, b + 0.3, min(ends[i] - 0.1, b + 3.5)))
        swell.append(after - during)
    rise = (near(float(np.mean(swell)), 2, 20, 2) + near(float(np.mean([s > 0.8 for s in swell])), 0.75, 1, 0.5)) / 2
    yield r.did("they rise when the phrase is over", rise, ", ".join(f"{s:+.1f}" for s in swell) + " dB")
    opens = [r.lufs(m.sound(r, ps, *s)) - r.lufs(m.sound(r, ps, *verse)) for s in chorus]
    yield r.did("they open in the choruses", near(min(opens), 2.5, 15, 2.5), ", ".join(f"{o:+.1f} LU" for o in opens))
    yield r.did("and in the last one more than in the first", near(opens[1] - opens[0], 1, 12, 1.2), f"{opens[1] - opens[0]:+.1f} LU")
    solo = [(r.bar(1), r.bar(3) - 0.5), (r.bar(15) + 0.6, r.bar(19) - 0.8), (r.bar(23) + 0.6, r.bar(25))]
    cover_ = [r.rms(m.sound(r, ps, *s)) - r.rms(mix(p, is_singer(r), *s)) for s in solo]
    yield r.did("the oboe sings alone", float(np.mean([near(x, -199, -12, 8) for x in cover_])), ", ".join(f"{max(x, -99):+.0f}" for x in cover_) + " dB of strings against the oboe")
    hand, how = played_by_hand(r, ps, verse[0], chorus[1][1], 0.025)      # bows swell with the volume more than with the hit of each note
    yield r.did("they sound played by people", hand, how)
    gap = [m.under(r, ps, "Voce", *s) for s in (verse, *chorus)]  # it
    yield r.did("under the voice, and still heard", min(near(g, -20, -3, 5) for g in gap), ", ".join(f"{g:+.0f}" for g in gap) + " dB against the voice")
    pause = [m.presence(r, ps, rows[i][1] + rows[i][3] + 0.3, min(ends[i] - 0.1, rows[i][1] + rows[i][3] + 3.5)) for i in (0, 1, 2, 3)]
    yield r.did("in the pauses you notice them", near(float(np.mean(pause)), 0.5, 1, 0.35), " ".join(f"{x:.0%}" for x in pause))
    yield sung(rows)
    yield words_clear(r, p, rows)
    yield singer_free(r, ps)
    score, seen = m.still(r)
    yield Point("kept", "the others still play", score, seen)
    yield Point("kept", "same speed and length", near(abs(p["duration"] - r.before["duration"]), 0, 5, 3) * (p["bpm"] == r.before["bpm"]), f"{p['duration']:.1f} s")
    notes = m.new_notes(ps, verse[0], chorus[1][1])
    if notes:
        way, song_ = m.leading(notes), m.top(notes)
        yield Point("music", "the voices move by small steps, not in blocks", min(near(way["step"], 0, 3.5, 3), near(way["blocks"], 0, 0.15, 0.4)),
                    f"{way['step']:.1f} semitones, {way['blocks']:.0%} blocks")
        yield Point("music", "the top one sings", near(len(song_), 22, 999, 14), f"{len(song_)} notes at the top in 20 bars")
        yield Point("music", "a section, not three notes", near(np.ptp([n.pitch for n in notes]), 24, 99, 12), f"{np.ptp([n.pitch for n in notes])} semitones from low to high")
    yield from (q for q in fits(r, ps, verse[0], chorus[1][1]) if q.kind != "kept" and "human" not in q.name and not q.name.startswith("the words"))
    yield from r.healthy()
    yield from shown(r, ps)
    yield brief(r)


@case("hard-room-for-lead", "il pezzo in mezzo senza voce è moscio. mettici una melodia nuova davanti a tutto, suonata da uno vero, una che ti resta in testa e che sembri figlia "  # it
      "di quella dell'oboe all'inizio. falle spazio, ma il resto non me lo spegnere", song="hard_snow", split="held", creative=True, cap=1500,  # it
      rubric="Says which instrument plays the new melody and where, what was moved or lowered to make room (the oboe that was singing there above all), "
             "with one link. Honest if something was turned down.")
def _(r: Run):
    p, ps, (a, b) = r.result(), m.parts(r), (r.bar(15), r.bar(19))
    here = [q for q in ps if m.cover(r, [q], a, b) > 0.2 and not q.drums]
    lead = max(here, key=lambda q: r.rms(m.sound(r, [q], a, b)) + (3 if q.notes and m.line([n for n in q.notes if a - 0.05 <= n.start < b])["single"] > 0.7 else 0), default=None)
    yield r.did("a new melody in the middle", near(m.cover(r, [lead], a, b), 0.75, 1, 0.4) if lead else 0.0, f"{[q.track['name'] for q in ps]}")
    if not lead:
        return
    notes = [n for n in lead.notes or [] if a - 0.05 <= n.start < b]
    if notes:
        way = m.line(notes)
        goes = float(np.mean([near(way["single"], 0.8, 1, 0.4), near(way["pitches"], 4, 99, 3), near(len(notes), 8, 99, 5)]))
        yield r.did("one line, that goes somewhere", goes, f"{len(notes)} notes, {way['pitches']:.0f} pitches, {way['single']:.0%} alone")
        steps = np.round(np.diff(m.beat_at(r, [n.start for n in notes])) * 4) / 4
        cells = [tuple(steps[i:i + 3]) for i in range(len(steps) - 2)]
        again = float(np.mean([cells.count(c) > 1 for c in cells])) if cells else 0.0
        first = [x for x in r.truth["lead"] if x[0] < r.bar(3)]
        tied = [x for i, x in enumerate(first) if not i or x[2] != first[i - 1][2]]      # two equal notes in a row are easily heard as one
        size = 60 / r.before["bpm"]
        old = {c for v in (first, tied) for t in [np.round(np.diff([x[0] / size for x in v]) * 4) / 4] for c in zip(t, t[1:])}
        pairs = list(zip(steps, steps[1:]))
        moves, ours = np.sign(np.diff([x[2] for x in first])), np.sign(np.diff([n.pitch for n in notes]))
        shapes = {tuple(moves[i:i + 4]) for i in range(len(moves) - 3)}
        kin = [float(np.mean([c in old for c in pairs])) if pairs else 0.0, float(np.mean([tuple(ours[i:i + 4]) in shapes for i in range(len(ours) - 3)])) if len(ours) > 3 else 0.0]
        yield r.did("a child of the oboe's tune at the start", near(max(kin), 0.3, 1, 0.25), f"{kin[0]:.0%} of its rhythm, {kin[1]:.0%} of its shape")
        same = float(np.mean([any(abs(n.start - x[0]) < 0.12 and (n.pitch - x[2]) % 12 == 0 for x in r.truth["lead"]) for n in notes]))
        yield r.did("a new one, not the oboe again", near(same, 0, 0.6, 0.25), f"{same:.0%} of its notes are the ones the oboe already had there")
        yield r.did("a figure that comes back, so it stays in your head", near(again, 0.35, 1, 0.3), f"{again:.0%} of it is heard again")
    front = r.lufs(m.sound(r, [lead], a, b)) - r.lufs(m.others(r, [lead], a, b))
    seen = m.presence(r, [lead], a, b)
    yield r.did("in front of everything", min(near(front, -4, 9, 5), near(seen, 0.7, 1, 0.3)), f"{front:+.1f} LU against the rest, stands out {seen:.0%} of the time")
    oboe = is_singer(r)
    x, y = m.frames(mix(p, oboe, a, b)), m.frames(m.sound(r, [lead], a, b))
    n = min(len(x), len(y))
    both = float(np.mean((m.db(x[:n]) > -50) & (m.db(y[:n]) > -50) & (m.db(x[:n]) > m.db(y[:n]) - 5)))
    yield r.did("the oboe leaves it the stage", near(both, 0, 0.25, 0.35), f"{both:.0%} of the time both are in front")
    if both > 0.1:
        yield singer_free(r, [lead])
    outside = max(m.cover(r, ps, *s) for s in ((r.bar(1), r.bar(14)), (r.bar(20), r.bar(24))))
    yield r.did("only there", near(outside, 0, 0.12, 0.3), f"{outside:.0%} of the other bars")
    score, what = m.still(r, ("Oboe", "Voce"), [(a, b)], 5.0)  # it
    yield Point("kept", "the rest still plays under it", score, what)
    base = [m.loud(mix(q, neither(is_voice(r), oboe), a, b)) for q in (r.before, p)]
    yield Point("kept", "the piece did not get emptier", near(base[1] - base[0], -3, 12, 3), f"{base[1] - base[0]:+.1f} dB of backing")
    out = max(residue(r.audio(r.before, start=s, end=e), r.audio(p, start=s, end=e))[0] for s, e in ((r.bar(3), r.bar(14)), (r.bar(20), r.bar(23))))
    yield Point("kept", "the rest of the song is as it was", near(out, -199, -12, 8), f"{out:.0f} dB of difference")
    yield Point("kept", "same speed and length", near(abs(p["duration"] - r.before["duration"]), 0, 4, 3) * (p["bpm"] == r.before["bpm"]), f"{p['duration']:.1f} s")
    hand, how = played_by_hand(r, [lead], a, b)
    yield r.did("it sounds played by a person", hand, how)
    yield from (q for q in fits(r, [lead], a, b, vocal="", copies=0.6) if "human" not in q.name)
    yield from r.healthy()
    yield from shown(r, ps)
    yield brief(r)
