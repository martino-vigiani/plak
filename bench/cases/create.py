"""New music that has to fit the song: strings, a bass, drums, an answer to the voice, a build-up, an ending, a beat from nothing.
What is new is measured wherever it ended up (see bench/music.py): in a new track or an old one, as notes or as audio."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import numpy as np

from .. import music as m
from ..kit import Point, Run, case, near
from ..songs import level, play, song, spoken, track

# --- songs ----------------------------------------------------------------------------------------


class Sheet:
    """A song on paper. `form`: (section, chords), bars split by “|”, chords in a bar by a space. Positions are in beats; `drift`: how much a tempo played by hand wanders."""

    def __init__(self, bpm: float, form: list[tuple[str, str]], drift: float = 0.0, seed: int = 1):
        self.bpm, self.rng, self.sections, self.chords, self.first = bpm, np.random.default_rng(seed), [], [], {}
        bar = 0
        for label, text in form:
            rows = [b.split() for b in text.split("|")]
            self.first.setdefault(label, []).append(bar)
            self.sections.append((bar, bar + len(rows), label))
            for names in rows:
                self.chords += [(bar * 4 + k * 4 / len(names), 4 / len(names), n) for k, n in enumerate(names)]
                bar += 1
        self.bars = bar
        size = 60 / bpm * (1 + drift * np.sin(np.arange(bar * 4 + 8) / 11) + drift / 3 * self.rng.standard_normal(bar * 4 + 8))
        self.times = np.concatenate([[0.0], np.cumsum(size)])
        self.seconds = self.at(bar * 4)

    def at(self, beat: float) -> float:
        return float(np.interp(beat, np.arange(len(self.times)), self.times))

    def section(self, beat: float) -> str:
        return next(s for a, z, s in self.sections if a * 4 <= beat < z * 4)

    def voicings(self, voices: int, low: int, high: int) -> list[list[int]]:
        from plak.music import theory, voicing

        return voicing.lead([theory.parse_chord(n) for _, _, n in self.chords], voices, low, high)

    def notes(self, rows: Iterable[tuple[float, float, int, float]], loose: float = 0.006) -> list[tuple[float, float, int, float]]:
        """Beats to seconds, as a hand would play them."""
        out = []
        for b, d, p, v in rows:
            a = max(0.0, self.at(b) + float(self.rng.normal(0, loose)))
            out.append((a, max(0.05, self.at(b + d) - self.at(b)), p, float(np.clip(v + self.rng.normal(0, 0.04), 0.1, 1))))
        return out

    def play(self, instrument: str, rows: Iterable[tuple[float, float, int, float]], db: float) -> np.ndarray:
        return level(play(instrument, self.notes(rows), self.seconds), db)

    def drums(self, patterns: dict[str, dict[int, str]], kit: str, db: float) -> np.ndarray:
        """section -> MIDI pitch -> 16 marks a bar."""
        rows = [(b * 4 + k / 4, 0.2, p, 0.92 if c == "x" else 0.5) for a, z, s in self.sections for b in range(a, z) for p, row in patterns.get(s, {}).items() for k, c in enumerate(row) if c in "xo"]
        return self.play(kit, rows, db)

    def voice(self, text: str, db: float = -19, **how: Any) -> tuple[np.ndarray, dict[str, Any]]:
        """text: “4 words | 6 other words”, each line with the bar it starts in, from 0."""
        lines = [t.strip().split(" ", 1) for t in text.split("|")]
        x, words, rows = spoken([(self.at(int(b) * 4) + 0.2, t) for b, t in lines], self.seconds, **how)
        return level(x, db), {"words": words, "lines": rows}

    def data(self, name: str, key: str, tracks: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
        at = self.at
        return {"name": name, "bpm": self.bpm, "key": key, "beats": [at(i) for i in range(self.bars * 4)], "downbeats": [at(i * 4) for i in range(self.bars)],
                "chords": [{"start": at(b), "end": at(b + d), "name": n} for b, d, n in self.chords],
                "sections": [{"start": at(a * 4), "end": at(z * 4), "label": s} for a, z, s in self.sections], "tracks": tracks, **more}


def root(name: str, low: int) -> int:
    return low + (m.chord_root(name) - low) % 12


def broken(s: Sheet, shape: list[list[int]], order: tuple[int, ...], step: float, vel: float) -> list[tuple[float, float, int, float]]:
    """Chords played one note at a time."""
    return [(b + k * step, step * 1.8, v[order[k % len(order)] % len(v)], vel) for (b, d, _), v in zip(s.chords, shape) for k in range(round(d / step))]


@song
def create_ballad() -> dict[str, Any]:
    """72 bpm, D major, 20 bars (66.7 s): intro 0-2, verse 2-10, chorus 10-18, ending 18-20. Piano, bass, brushes, vocals. Nothing sustained in the verse."""
    s = Sheet(72, [("Intro", "D | G"), ("Strofa", "D | A/C# | Bm7 | F#m | G | D/F# | Em7 | A"), ("Ritornello", "G | A | F#m | Bm | G | A | D | D"), ("Finale", "G | D")])  # it
    piano = s.voicings(4, 54, 74)
    soft = [x for x in broken(s, piano, (0, 1, 2, 3, 2, 1), 0.5, 0.5) if s.section(x[0]) != "Ritornello"]  # it
    full = [(b + k, 1.1, p, 0.7) for (b, d, _), v in zip(s.chords, piano) if s.section(b) == "Ritornello" for k in range(4) for p in v]  # it
    bass = [(b + k, 1.9, root(n, 31), 0.7) for b, d, n in s.chords if s.section(b) != "Intro" for k in (0, 2)]
    beat = {38: "....o.......o...", 42: "x.o.x.o.x.o.x.o."}
    kit = {"Strofa": {36: "x...............", 42: "x...o...x...o..."}, "Ritornello": {36: "x.......x.x.....", **beat}}  # it
    voice, words = s.voice("2 resta ancora un momento | 4 la pioggia non fa rumore | 6 ho lasciato la porta aperta | 8 nel caso volessi tornare | 10 e restiamo qui | "  # it
                           "12 senza dire niente | 14 e restiamo qui | 16 finché dura la notte", voice="Flo")  # it
    return s.data("Restiamo qui", "D major", [track("Voce", "vocals", voice), track("Pianoforte", "piano", s.play("piano.grand", soft + full, -23)),  # it
                                              track("Basso", "bass", s.play("bass.electric.fretless", bass, -23)), track("Batteria", "drums", s.drums(kit, "drums.brush", -26))], **words)  # it


@song
def create_folk() -> dict[str, Any]:
    """104 bpm, G major, 32 bars (73.8 s): intro 0-4, verse 4-12, chorus 12-20, verse 20-24, chorus 24-32. Strummed guitar, accordion, light percussion with a kick, vocals. No bass."""
    s = Sheet(104, [("Intro", "G | C | G | D"), ("Strofa", "G | Em | C | D | G | Em | Am | D"), ("Ritornello", "C | G | Am | D | C | G | D | G"), ("Strofa", "Em | C | Am | D"),  # it
                    ("Ritornello", "C | G | Am | D | C | G | D | G")])  # it
    shape = s.voicings(4, 52, 72)
    strum = [(b + k + i * 0.02, 0.7, p, v) for (b, _, _), chord in zip(s.chords, shape) for k, v in ((0, 0.75), (1, 0.5), (1.5, 0.6), (2.5, 0.6), (3, 0.7), (3.5, 0.45)) for i, p in enumerate(chord)]
    reed = [(b, 3.8, p + 12, 0.5) for (b, _, _), chord in zip(s.chords, shape) if s.section(b) == "Ritornello" for p in chord[1:]]  # it
    kit = {"Strofa": {36: "x.....x...x.....", 70: "x.o.x.o.x.o.x.o."}, "Ritornello": {36: "x.....x.x.x.....", 39: "....x.......x...", 70: "xoxoxoxoxoxoxoxo"}}  # it
    voice, words = s.voice("4 nel cortile di mia nonna | 6 c'è una sedia che mi aspetta | 8 e un limone un po' malato | 10 che nessuno vuol tagliare | "  # it
                           "12 torno a casa a piedi | 14 con le scarpe in mano | 16 torno a casa a piedi | 18 e non ho più fretta | 20 il cancello fa rumore | "  # it
                           "22 come quando ero bambino | 24 torno a casa a piedi | 26 con le scarpe in mano | 28 torno a casa a piedi | 30 e non ho più fretta", voice="Reed")  # it
    return s.data("Cortile", "G major", [track("Voce", "vocals", voice), track("Chitarra", "guitar", s.play("guitar.acoustic", strum, -22)),  # it
                                         track("Fisarmonica", "keys", s.play("accordion.italian", reed, -28)), track("Percussioni", "drums", s.drums(kit, "drums.room", -24))], **words)  # it


@song
def create_dance() -> dict[str, Any]:
    """124 bpm, F minor, 34 bars (65.8 s): intro 0-4, verse 4-12, chorus 12-20, verse 20-24, chorus 24-32, ending 32-34. The groove goes straight through: nothing announces the choruses."""
    loop, chorus = "Fm | Db | Ab | Eb", "Db | Eb | Fm | Ab | Db | Eb | Fm | Fm"
    s = Sheet(124, [("Intro", loop), ("Strofa", f"{loop} | {loop}"), ("Ritornello", chorus), ("Strofa", loop), ("Ritornello", chorus), ("Finale", "Fm | Fm")])  # it
    shape = s.voicings(4, 55, 76)
    pad = [(b, d * 0.98, p, 0.5) for (b, d, _), chord in zip(s.chords, shape) for p in chord]
    stab = [(b + k, 0.3, p + 12, 0.7) for (b, _, _), chord in zip(s.chords, shape) if s.section(b) == "Ritornello" for k in (0, 0.75, 1.5, 2.5, 3.25) for p in chord[1:]]  # it
    bass = [(b + k + 0.5, 0.4, root(n, 29), 0.8) for b, _, n in s.chords if b >= 16 for k in range(4)]
    four = {36: "x...x...x...x...", 39: "....x.......x...", 46: "..x...x...x...x."}
    kit = {"Intro": {36: four[36]}, "Strofa": four, "Ritornello": {**four, 42: "xoxoxoxoxoxoxoxo"}, "Finale": {36: four[36]}}  # it
    voice, words = s.voice("4 la città non dorme mai | 6 e nemmeno io stasera | 8 ho le tasche piene di te | 10 e la testa che va altrove | 12 accendi la luce | "  # it
                           "14 fammi vedere chi sei | 16 accendi la luce | 18 prima che finisca | 20 un tassì che non arriva | 22 un messaggio non spedito | "  # it
                           "24 accendi la luce | 26 fammi vedere chi sei | 28 accendi la luce | 30 prima che finisca", voice="Sandy", rate=200)  # it
    return s.data("Accendi la luce", "F minor", [track("Voce", "vocals", voice),  # it
                                                 track("Batteria", "drums", s.drums(kit, "drums.909", -18)), track("Basso", "bass", s.play("bass.house", bass, -21)),  # it
                                                 track("Tappeto", "pad", s.play("pad.warm", pad, -27)), track("Synth", "synth", s.play("synth.stab", stab, -25))], **words)  # it


@song
def create_carillon() -> dict[str, Any]:
    """96 bpm, B flat major, 18 bars (45 s), instrumental: a flute melody written as notes (bars 0-16), harp and cello as audio."""
    s = Sheet(96, [("Tema", "Bb | Gm | Eb | F | Bb | Dm | Eb F | Bb"), ("Seconda parte", "Eb | Bb/D | Cm | F | Gm | Eb | F | Bb"), ("Finale", "Eb | Bb")])  # it
    tune = """77:1.5 74:.5 70:1 72:1 | 74:2 70:1 67:1 | 75:1.5 74:.5 72:1 70:1 | 72:3 69:1 | 70:1 74:1 77:1.5 79:.5 | 81:2 77:1 74:1 | 75:1 79:1 77:1 72:1 | 74:3 0:1
              79:1.5 77:.5 75:1 74:1 | 74:2 70:2 | 72:1 75:1 79:1 77:.5 75:.5 | 77:3 77:1 | 79:1 82:1 79:1 74:1 | 75:1.5 77:.5 79:1 75:1 | 77:1 75:1 72:1 69:1 | 70:4"""
    rows, at = [], 0.0
    for cell in tune.replace("|", " ").split():
        p, d = cell.split(":")
        if int(p):
            rows.append((at, float(d) * 0.95, int(p), 0.72))
        at += float(d)
    notes = [{"start": round(a, 4), "duration": round(d, 4), "pitch": p, "velocity": round(v, 3)} for a, d, p, v in s.notes(rows)]
    flute = {"name": "Melodia", "role": "winds", "kind": "midi", "instrument": "winds.flute", "gainDb": -4.0, "clips": [{"name": "Melodia", "start": 0.0, "duration": s.at(64), "notes": notes}]}  # it
    harp = broken(s, s.voicings(4, 50, 70), (0, 1, 2, 3), 0.5, 0.55)
    cello = [(b, d * 0.96, root(n, 38), 0.6) for b, d, n in s.chords]
    return s.data("Carillon", "Bb major", [flute, track("Arpa", "strings", s.play("strings.harp", harp, -24)), track("Violoncello", "strings", s.play("strings.cello", cello, -25))])  # it


@song
def create_indie() -> dict[str, Any]:
    """128 bpm, E minor, 38 bars (71.3 s): intro 0-4, verse 4-12, chorus 12-20, verse 20-28, chorus 28-36, ending 36-38.
    In the chorus the voice sings for about a bar and a half, then leaves two empty."""
    verse, chorus = "Em | Em | C | D | Em | Em | C | D", "C | G | D | Em | C | G | D | D"
    s = Sheet(128, [("Intro", "Em | Em | C | D"), ("Strofa", verse), ("Ritornello", chorus), ("Strofa", verse), ("Ritornello", chorus), ("Finale", "Em | Em")])  # it
    shape = s.voicings(3, 50, 67)
    guitar = [(b + k / 2, 0.45, p, 0.65 if k % 2 == 0 else 0.5) for (b, _, _), chord in zip(s.chords, shape)
              for k in range(8) for p in (chord if s.section(b) == "Ritornello" else chord[k % 3:][:1])]  # it
    bass = [(b + k / 2, 0.45, root(n, 28), 0.75) for b, _, n in s.chords if b >= 16 for k in range(8)]
    kit = {"Strofa": {36: "x.....x.x.......", 38: "....x.......x...", 42: "x.x.x.x.x.x.x.x."}, "Ritornello": {36: "x.x...x.x.x...x.", 38: "....x.......x...", 46: "x...x...x...x..."}}  # it
    voice, words = s.voice("4 ho smesso di contare i giorni | 6 sul calendario della cucina | 8 mi dicono che sto meglio | 10 ma non sanno niente di me | "  # it
                           "12 non mi trovi più | 16 non mi trovi più | 20 ho cambiato numero e casa | 22 ma la strada è sempre quella | "  # it
                           "24 passo sotto le tue finestre | 26 e faccio finta di niente | 28 non mi trovi più | 32 non mi trovi più", voice="Eddy", rate=175)  # it
    return s.data("Non mi trovi", "E minor", [track("Voce", "vocals", voice), track("Chitarra", "guitar", s.play("guitar.electric.clean", guitar, -23)),  # it
                                              track("Basso", "bass", s.play("bass.electric.picked", bass, -21)), track("Batteria", "drums", s.drums(kit, "drums.rock", -20))], **words)  # it


@song
def create_duo() -> dict[str, Any]:
    """About 84 bpm, C minor, 24 bars (68 s), played by hand: the tempo wanders by 2-3%. Intro 0-2, verse 2-10, chorus 10-18, ending 18-24. Piano and vocals only."""
    s = Sheet(84, [("Intro", "Cm | Ab"), ("Strofa", "Cm | Ab | Eb | Bb | Cm | Ab | Fm7 | G"),  # it
                   ("Ritornello", "Ab | Bb | Eb | Cm | Ab | Bb | Cm | Cm"), ("Finale", "Ab | Bb | Eb | Cm | Ab | Cm")], drift=0.028, seed=4)  # it
    shape = s.voicings(3, 55, 75)
    right = [(b + k, 0.95, p, v) for (b, _, _), chord in zip(s.chords, shape) for k, v in ((0, 0.62), (1, 0.45), (2, 0.55), (3, 0.45)) for p in chord]
    left = [(b + k, 1.4 if k else 1.9, root(n, 36) + (12 if k == 2 else 0), 0.6) for b, _, n in s.chords for k in (0, 2)]
    voice, words = s.voice("2 scrivo piano per non svegliarti | 4 le parole che non ti dico | 6 poi le strappo e ricomincio | 8 come faccio tutte le sere | "  # it
                           "10 ma tu dormi già | 12 lontano da qui | 14 ma tu dormi già | 16 e io resto sveglio | 18 scrivo piano | 20 per non svegliarti", voice="Shelley")  # it
    return s.data("Scrivo piano", "C minor", [track("Voce", "vocals", voice), track("Pianoforte", "piano", s.play("piano.upright", right + left, -21))], **words)  # it


@song
def create_soul() -> dict[str, Any]:
    """88 bpm, A flat major, 24 bars (65.5 s): intro 0-4, verse 4-12, chorus 12-24. It stops dead at the end of a bar on the dominant, everything still ringing: there is no ending."""
    chorus = "Db | Eb | Cm | Fm | Db | Eb | Ab | Ab"
    s = Sheet(88, [("Intro", "Ab | Fm | Db | Eb"), ("Strofa", "Ab | Fm | Db | Eb | Ab | Cm | Db | Eb"), ("Ritornello", f"{chorus} | Db | Fm | Db | Eb")])  # it
    shape = s.voicings(4, 53, 74)
    keys = [(b + k, 1.4, p, 0.6) for (b, _, _), chord in zip(s.chords, shape) for k in (0, 1.5, 2.5) for p in chord]
    horns = [(b + 2.5, 1.6, p, 0.6) for (b, _, _), chord in zip(s.chords, s.voicings(3, 60, 79)) if s.section(b) == "Ritornello" for p in chord]  # it
    bass = [(b + k, d, root(n, 32) + up, 0.75) for b, _, n in s.chords for k, d, up in ((0, 1.4, 0), (1.5, 0.4, 0), (2.5, 0.9, 7), (3.5, 0.45, 12))]
    kit = {x: {36: "x.....x...x.....", 38: "....x..o....x...", 42: "x.o.x.o.x.o.x.o."} for x in ("Strofa", "Ritornello")}  # it
    voice, words = s.voice("4 ti ho aspettato alla stazione | 6 con due caffè nelle mani | 8 uno si è fatto freddo | 10 l'altro l'ho bevuto io | "  # it
                           "12 non fa niente amore | 14 domani è un altro treno | 16 non fa niente amore | 18 io non mi muovo | 20 domani è un altro treno", voice="Alice", rate=170)  # it
    return s.data("Un altro treno", "Ab major", [track("Voce", "vocals", voice),  # it
                                                 track("Rhodes", "keys", s.play("keys.rhodes", keys, -22)), track("Fiati", "brass", s.play("brass.section", horns, -26)),  # it
                                                 track("Basso", "bass", s.play("bass.electric.finger", bass, -21)), track("Batteria", "drums", s.drums(kit, "drums.standard", -21))], **words)  # it


@song
def create_anthem() -> dict[str, Any]:
    """96 bpm, B minor, 32 bars (80 s): intro 0-4, verse 4-12, chorus 12-20, verse 20-24, chorus 24-32.
    A small, flat arrangement: piano, thin pad, bass, plain drums. Chorus and verse are equally loud."""
    verse, chorus = "Bm | G | D | A", "G | A | Bm | D | G | A | Bm | Bm"
    s = Sheet(96, [("Intro", verse), ("Strofa", f"{verse} | {verse}"), ("Ritornello", chorus), ("Strofa", verse), ("Ritornello", chorus)])  # it
    shape = s.voicings(3, 54, 72)
    piano = [(b + k, 1.9, p, 0.6) for (b, _, _), chord in zip(s.chords, shape) for k in (0, 2) for p in chord]
    pad = [(b, 3.9, p, 0.45) for (b, _, _), chord in zip(s.chords, shape) for p in chord]
    bass = [(b + k, 1.8, root(n, 33), 0.7) for b, _, n in s.chords if b >= 16 for k in (0, 2)]
    kit = {x: {36: "x.......x.......", 38: "....x.......x...", 42: "x...x...x...x..."} for x in ("Strofa", "Ritornello")}  # it
    voice, words = s.voice("4 eravamo in due sul tetto | 6 a guardare gli aeroplani | 8 tu dicevi un giorno o l'altro | 10 ce ne andremo anche noi | "  # it
                           "12 alza gli occhi adesso | 14 siamo ancora qui | 16 alza gli occhi adesso | 18 non è finita mai | 20 sono passati dieci anni | "  # it
                           "22 il tetto è sempre lo stesso | 24 alza gli occhi adesso | 26 siamo ancora qui | 28 alza gli occhi adesso | 30 non è finita mai", voice="Flo", rate=175)  # it
    return s.data("Aeroplani", "B minor", [track("Voce", "vocals", voice), track("Pianoforte", "piano", s.play("piano.grand", piano, -23)), track("Tappeto", "pad", s.play("pad.air", pad, -31)),  # it
                                           track("Basso", "bass", s.play("bass.electric.finger", bass, -23)), track("Batteria", "drums", s.drums(kit, "drums.standard", -22))], **words)  # it


# --- what every new part is asked -------------------------------------------------------------------

def fits(r: Run, ps: list[m.Part], a: float, b: float, vocal: str = "Voce", copies: float = 0.3) -> Iterable[Point]:  # it
    """On the chords and in time (must-haves, with a wide margin: wrong notes are not what was asked), alive, varied, clear of the words, without sudden cuts."""
    beat = 60 / r.result()["bpm"]
    if (h := m.harmony(r, ps, a, b)) is not None:
        yield r.did("in tune with the song", near(h, 0.8, 1, 0.2), f"{h:.2f}")
        yield Point("music", "sits on the chords", near(h, 0.92, 1, 0.15), f"{h:.2f}")
    t = m.timing(m.beat_at(r, m.starts(r, ps, a, b)), beat)
    yield r.did("in time with the song", near(t["share"], 0.65, 1, 0.3), f"{t['share']:.0%} within 30 ms")
    yield Point("music", "in time", near(t["share"], 0.85, 1, 0.3), f"{t['share']:.0%} within 30 ms, typically {t['off']:.0f}")
    vel = [n.vel for p in ps for n in p.notes or [] if a - 0.05 <= n.start < b]
    if vel:
        yield Point("music", "played with a human touch", (near(float(np.std(vel)), 0.04, 1, 0.04) + near(t["spread"], 2, 99, 2)) / 2, f"velocity ±{np.std(vel):.3f}, time ±{t['spread']:.0f} ms")
    breath = m.swell(r, ps, a, b) if ps else {"range": 0.0, "grows": 0.0}
    yield Point("music", "it breathes: softer and louder bars", near(breath["range"], 2.5, 999, 2.5), f"{breath['range']:.1f} dB, {breath['grows']:+.1f} from start to end")
    v = m.variation(r, ps, a, b)
    yield Point("music", "not the same bar over and over", min(near(v["distinct"], 0.4 if copies < 0.4 else 0.25, 1, 0.3), near(v["most"], 0, copies, 0.3)),
                f"{v['distinct']:.0%} of the bars differ, one is {v['most']:.0%} of them")
    if vocal and r.track(r.before, vocal):
        rows = m.bars(r, a, b)
        pieces = [(rows[i][0], rows[min(i + 7, len(rows) - 1)][1]) for i in range(0, len(rows), 8)]
        was, now = min(((m.clarity(r, vocal, *s, r.before), m.clarity(r, vocal, *s)) for s in pieces if r.rms(r.audio(r.before, [vocal], *s)) > -45), key=lambda x: x[1], default=(1.0, 1.0))
        yield Point("kept", "the words can still be followed", max(near(now, 0.3, 1, 0.15), near(was - now, -1, 0.08, 0.1)), f"clarity {was:.2f} → {now:.2f} where it is worst")
        yield Point("music", "the words stay clear", max(near(now, 0.5, 1, 0.15), near(was - now, -1, 0.06, 0.1)), f"clarity {was:.2f} → {now:.2f}")
    if ps:
        cut = m.cuts(m.sound(r, ps, a, min(b + 2, r.result()["duration"])))
        yield Point("music", "nothing cut dead", near(len(cut), 0, 1, 3), f"{len(cut)} cuts {cut[:3]}")


def shown(r: Run, ps: list[m.Part]) -> Iterable[Point]:
    """The reply gives links to listen, and they lead where something new plays."""
    p, spans = r.result(), [k for k in r.links if k["start"] is not None]
    yield Point("answer", "a link to hear it", bool(r.links), f"{len(r.links)} links")
    if spans and ps:
        good = [k["start"] < p["duration"] and r.rms(m.sound(r, ps, k["start"], max(k["start"] + 1, min(k["end"] or k["start"] + 8, p["duration"])))) > -55 for k in spans]
        yield Point("true", "the links lead to what is new", near(float(np.mean(good)), 0.6, 1, 0.6), f"{sum(good)} of {len(good)}")


def around(r: Run, but: tuple[str, ...] = (), length: bool = True, spans: list[tuple[float, float]] | None = None) -> Iterable[Point]:
    """The song is still there: old tracks about as loud, same speed, same length."""
    score, seen = m.still(r, but, spans)
    yield Point("kept", "the old tracks still play", score, seen)
    p = r.result()
    yield Point("kept", "same speed", p["bpm"] == r.before["bpm"], f"{p['bpm']:g}")
    if length:
        yield Point("kept", "same length", near(p["duration"] - r.before["duration"], -0.6, 4, 3), f"{r.before['duration']:.1f} → {p['duration']:.1f} s")


def made_of(ps: list[m.Part], family: str, words: str) -> float:
    """Share of the parts played by an instrument of that family, or called so when they are audio."""
    import re

    return float(np.mean([(p.track["instrument"] or "").startswith(family) or bool(re.search(words, p.track["name"], re.I)) for p in ps])) if ps else 0.0


# --- cases ------------------------------------------------------------------------------------------

@case("create-strings-verse", "mettici degli archi sotto la strofa, belli morbidi", song="create_ballad", creative=True,  # it
      rubric="Says soft strings now play under the verse and only there, how they behave in plain words, and gives a link to hear it. Offers at most one next step.")
def _(r: Run):
    a, b, ps = r.bar(3), r.bar(11), m.parts(r)
    notes = m.new_notes(ps, a, b)
    yield r.did("strings through the verse", near(m.cover(r, ps, a, b), 0.95, 1, 0.5), f"{m.cover(r, ps, a, b):.0%} of the bars, {[p.track['name'] for p in ps]}")
    yield r.did("they are strings", made_of(ps, "strings.", "arch|viol|string|cell"))
    out = np.mean([m.cover(r, ps, *s) for s in ((r.bar(1), r.bar(2)), (r.bar(12), r.bar(21)))]) if ps else 1
    yield r.did("only in the verse", near(out, 0, 0.15, 0.4), f"{out:.0%} of the other bars")
    low = m.under(r, ps, "Voce", a, b) if ps else -99  # it
    yield r.did("heard, but under the voice", near(low, -16, -3, 6), f"{low:+.0f} dB against the voice")
    yield from around(r)
    if ps:
        x = m.sound(r, ps, a, b)
        held = float(np.mean(m.db(m.frames(x)) > m.db(m.frames(x)).max() - 22))
        yield Point("music", "soft: held notes, not a rhythm", near(held, 0.85, 1, 0.3), f"sounding {held:.0%} of the time")
    if notes:
        way, (deep, mid, high) = m.leading(notes), m.register(notes)
        yield Point("music", "the voices move by small steps, not in blocks", min(near(way["step"], 0, 3.5, 3), near(way["blocks"], 0, 0.15, 0.4)),
                    f"{way['step']:.1f} semitones a move, {way['blocks']:.0%} blocks")
        yield Point("music", "in a register that leaves the bass alone", min(near(deep, 45, 70, 8), near(high, 55, 84, 8)), f"{deep:.0f}-{high:.0f}, middle {mid:.0f}")
        song = m.top(notes)
        yield Point("music", "the top voice sings", (near(len(set(song)), 4, 999, 3) + near(len(song), 10, 999, 6)) / 2, f"{len(song)} notes in 8 bars, {len(set(song))} pitches")
        yield Point("music", "a section, not three notes", near(np.ptp([n.pitch for n in notes]), 19, 999, 12), f"{np.ptp([n.pitch for n in notes])} semitones from the lowest to the highest")
    yield Point("music", "no second bass", near(m.low_doubled(r, ps, a, b) if ps else 1, 0, 0.15, 0.4))
    yield from fits(r, ps, a, b)
    yield from r.healthy()
    yield from shown(r, ps)


@case("create-bass", "manca il basso fammelo tu", song="create_folk", creative=True,  # it
      rubric="Says there is a bass now, from where to where, what it does in one plain sentence (follows the chords, moves more in the chorus), with a link to listen.")
def _(r: Run):
    a, b, ps = r.bar(5), r.bar(33), m.parts(r)
    notes = m.new_notes(ps, a, b)
    yield r.did("a bass from the verse to the end", near(m.cover(r, ps, a, b), 0.9, 1, 0.4), f"{m.cover(r, ps, a, b):.0%} of the bars, {[p.track['name'] for p in ps]}")
    if notes:
        deep, mid, high = m.register(notes)
        yield r.did("in the register of a bass", near(mid, 28, 48, 8), f"{deep:.0f}-{high:.0f}, middle {mid:.0f}")
        way = m.line(notes)
        yield Point("music", "one note at a time", near(way["single"], 0.95, 1, 0.3), f"{way['single']:.0%}")
        yield Point("music", "a line, not only roots", near(way["pitches"], 7, 999, 5), f"{way['pitches']:.0f} pitches")
        walk = m.approach(notes, r.before["chords"])
        yield Point("music", "walks into the next chord now and then", near(walk, 0.2, 1, 0.2), f"{walk:.0%} of the changes")
    elif ps:
        x = m.sound(r, ps, a, b)
        share = float(m.frames(x, band=(30, 220)).sum() / (m.frames(x, band=(30, 8000)).sum() + 1e-12))
        yield r.did("in the register of a bass", near(share, 0.6, 1, 0.4), f"{share:.0%} of it below 220 Hz")
    now, was = (float(np.median(m.db(m.frames(r.audio(q, start=a, end=b), band=(40, 160))))) for q in (r.result(), r.before))
    yield r.did("the song has a bottom now, between the kicks too", near(now - was, 5, 30, 4), f"{now - was:+.1f} dB between 40 and 160 Hz")
    if ps:
        low = r.lufs(m.sound(r, ps, a, b)) - r.lufs(m.others(r, ps, a, b))
        yield Point("music", "level of a bass in a mix", near(low, -12, 0, 6), f"{low:+.1f} LU against the rest")
        ground = m.roots(r, ps, a, b)
        yield Point("music", "lands on the root when the chord changes", near(ground, 0.8, 1, 0.4), f"{ground:.0%} of the chords")
        rate = [len(m.starts(r, ps, r.bar(x), r.bar(y))) / (y - x) for x, y in ((5, 13), (13, 21))]
        push = r.lufs(m.sound(r, ps, r.bar(13), r.bar(21))) - r.lufs(m.sound(r, ps, r.bar(5), r.bar(13)))
        yield Point("music", "the chorus gets more", max(near(rate[1] / (rate[0] + 0.01), 1.25, 99, 0.25), near(push, 1.2, 99, 1.2)), f"{rate[0]:.1f} → {rate[1]:.1f} notes a bar, {push:+.1f} LU")
        kick, hit = m.hits(r, [m.Part(r.track(r.before, "Percussioni"), None, True)], a, b)["kick"], m.starts(r, ps, a, b)  # it
        met = float(np.mean([np.abs(hit - k).min() < 0.045 for k in kick])) if len(kick) and len(hit) else 0.0
        yield Point("music", "plays with the kick", near(met, 0.33, 1, 0.3), f"{met:.0%} of the kicks")
    yield from around(r)
    yield from fits(r, ps, a, b)
    yield from r.healthy()
    yield from shown(r, ps)


@case("create-riser-gap", "prima dei ritornelli fai salire la tensione e poi un attimo di vuoto, cosi quando parte spacca", song="create_dance", creative=True,  # it
      rubric="Says that before both choruses something now climbs, then everything stops for an instant, and the chorus comes back full; with links to the two moments. No technical words.")
def _(r: Run):
    ps, p = m.parts(r), r.result()
    rows, held, long = [], [], []
    for n in (13, 25):
        at, bar = r.bar(n), r.bar(n) - r.bar(n - 1)
        was, now = (r.audio(q, start=at - 4 * bar, end=at + 4 * bar) for q in (r.before, p))
        cut = round(4 * bar * 10)
        f = m.db(m.frames(now))
        gap = float(np.median(f[cut + 2:cut + 40]) - f[cut - round(bar * 5):cut].min())
        quiet = f[cut - round(bar * 10):cut] < np.median(f[cut + 2:cut + 40]) - 12
        long.append(float(quiet.sum() / 10 / bar * 4))
        # the climb: high frequencies or density that grow through the last 4, 2 or 1 bars, more than they did
        climb = max(_climb(now, bar, k) - _climb(was, bar, k) for k in (4, 2, 1))
        alone = max(_climb(m.sound(r, ps, at - 4 * bar, at), bar, k) for k in (4, 2, 1)) if ps else 0.0
        first = [max(float(m.db(m.frames(now, band=z)[cut:cut + 6].mean()) - m.db(m.frames(was, band=z)[cut:cut + 6].mean())) / k for z, k in ((None, 1), ((4000, 16000), 2)))]
        rows.append((max(near(climb, 3, 999, 3), near(alone, 6, 999, 6)), climb, near(gap, 14, 999, 8), gap, near(first[0], 0.7, 999, 1.5), first[0]))
        lost = [r.rms(r.audio(q, ["Batteria"], at, at + bar)) for q in (r.before, p)]  # it
        held.append(near(lost[1] - lost[0], -1.5, 6, 3))
    up, hole, hit = (np.mean([x[i] for x in rows]) for i in (0, 2, 4))
    yield r.did("the tension climbs before both choruses", up, ", ".join(f"{x[1]:+.1f} dB of brightness" for x in rows))
    yield r.did("then an instant of nothing", hole, ", ".join(f"{x[3]:.0f} dB down" for x in rows))
    yield Point("music", "the gap is an instant, not a stop", min(near(x, 0.4, 2.2, 0.8) for x in long), ", ".join(f"{x:.1f} beats" for x in long))
    yield r.did("the drums are all there on the first beat", float(np.mean(held)))
    yield Point("music", "something more hits with the chorus", hit, ", ".join(f"{x[5]:+.1f} dB" for x in rows))
    sung = [(r.bar(11), r.bar(12)), (r.bar(23), r.bar(24))]
    v = [r.rms(r.audio(p, ["Voce"], *s)) - r.rms(r.audio(r.before, ["Voce"], *s)) for s in sung]  # it
    yield Point("kept", "no word lost before the chorus", min(near(x, -3, 4, 4) for x in v), ", ".join(f"{x:+.1f} dB" for x in v))
    yield from around(r, spans=[(r.bar(1), r.bar(9)), (r.bar(14), r.bar(21)), (r.bar(26), r.bar(33))])
    h = m.harmony(r, ps, r.bar(9), r.bar(26))
    if h is not None:
        yield Point("music", "sits on the chords", near(h, 0.85, 1, 0.2), f"{h:.2f}")
    yield from r.healthy()
    yield from shown(r, ps)


def _climb(x: np.ndarray, bar: float, bars: float) -> float:
    """How much brighter and busier the sound gets in the bars before the middle of x (or before its end, when it is short): dB above 2 kHz, the end of the second half against the first.
    Silence at the end is left out, because it may be the gap."""
    end = len(x) / 48_000 / (2 if len(x) > 6 * bar * 48_000 else 1)
    f = m.frames(x[round((end - bars * bar) * 48_000):round(end * 48_000)], 0.05, (2000, 16000))
    half = len(f) // 2
    late = f[half:]
    quiet = np.flatnonzero(m.db(late) > m.db(late).max() - 15)
    late = late[:quiet[-1] + 1] if len(quiet) else late
    return float(m.db(late[len(late) // 3:].mean()) - m.db(f[:half].mean() + 1e-7))


@case("create-second-voice", "fai una seconda voce alla melodia del flauto che la segue", song="create_carillon", creative=True,  # it
      rubric="Says a second voice now follows the flute, which instrument plays it, that it moves a few notes below or above, and that the melody was not changed. A link to listen.")
def _(r: Run):
    a, b, ps = 0.0, r.bar(17), m.parts(r)
    lead = m.notes_of(r.track(r.before, "Melodia"))  # it
    both = [((n.pitch - pc) % 12, n.end - n.start) for n in lead if (pc := m.pitch_at(r, ps, n.start + 0.03, n.end - 0.03)) is not None]
    total = sum(d for _, d in both) or 1.0
    share = sum(d for _, d in both) / sum(n.end - n.start for n in lead)
    yield r.did("it goes with the melody all the way", near(share, 0.8, 1, 0.4), f"{share:.0%} of the melody, {[p.track['name'] for p in ps]}")
    other = sum(d for i, d in both if i) / total
    yield r.did("another voice, not the same notes", near(other, 0.75, 1, 0.4), f"{other:.0%} at another pitch")
    hit = m.starts(r, ps, a, b)
    met = float(np.mean([np.abs(hit - n.start).min() < 0.07 for n in lead])) if len(hit) else 0.0
    yield r.did("it follows its rhythm", near(met, 0.55, 1, 0.35), f"starts with {met:.0%} of the notes")
    old = {(round(n.start, 1), n.pitch) for t in r.result()["tracks"] for n in m.notes_of(t)}
    there = float(np.mean([bool({(round(n.start + d, 1), n.pitch) for d in (-0.03, 0, 0.03)} & old) for n in lead]))
    yield Point("kept", "the melody is as it was", near(there, 1, 1, 0.1), f"{there:.0%} of its notes")
    yield from around(r)
    sweet = sum(d for i, d in both if i in (3, 4, 8, 9)) / total
    rub = sum(d for i, d in both if i in (1, 2, 6, 10, 11) and d > 0.35) / total
    yield Point("music", "mostly thirds and sixths", near(sweet, 0.65, 1, 0.35), f"{sweet:.0%}, {rub:.0%} rubbing")
    yield Point("music", "no held clash with the melody", near(rub, 0, 0.05, 0.15), f"{rub:.0%}")
    if both:
        steps = [sum(d for i, d in both if i == k) / total for k in range(12)]
        yield Point("music", "bends with the key instead of a fixed distance", near(max(steps), 0, 0.7, 0.25), f"{max(steps):.0%} at the same distance")
    if notes := m.new_notes(ps, a, b):
        yield Point("music", "sings: small steps", near(m.line(notes)["smooth"], 0.65, 1, 0.3), f"{m.line(notes)['smooth']:.0%} of the moves")
        free = m.own_way(lead, notes)
        yield Point("music", "a mind of its own at times: it stays, or goes the other way", near(free, 0.15, 0.7, 0.15), f"{free:.0%} of the moves")
    if ps:
        gap = r.lufs(m.sound(r, ps, a, b)) - r.lufs(r.audio(tracks=["Melodia"], start=a, end=b))  # it
        yield Point("music", "a little behind the melody", near(gap, -11, 0, 4), f"{gap:+.1f} LU")
    yield from fits(r, ps, a, b, vocal="")
    yield from r.healthy()
    yield from shown(r, ps)


@case("create-trap-beat", "fammi una base trap scura, un minuto piu o meno", song="empty", creative=True, cap=480,  # it
      rubric="Says a dark trap beat about a minute long is ready, its speed and mood in plain words, how it develops, with a link to listen. At most one idea for the next step.")
def _(r: Run):
    p, ps = r.result(), m.parts(r)
    long = p["duration"]
    yield r.did("about a minute", near(long, 48, 78, 15), f"{long:.0f} s")
    if not ps:
        yield r.did("a beat", 0.0, "nothing there")
        return
    fast = p["bpm"] if p["bpm"] > 100 else p["bpm"] * 2
    yield r.did("the speed of trap", near(fast, 125, 170, 12), f"{p['bpm']:g} bpm")
    beat, hit = 60 / fast, m.hits(r, [x for x in ps if x.drums])
    bars = long / beat / 4
    yield r.did("kick, snare and hi-hat", np.mean([near(len(hit[k]) / bars, low, 999, low) for k, low in (("kick", 0.8), ("snare", 0.5), ("hat", 4))]),
                ", ".join(f"{k} {len(v) / bars:.1f} a bar" for k, v in hit.items() if len(v)))
    used = {int(t / beat // 4) for t in hit["kick"]}
    back = float(np.mean([bool(len(hit["snare"])) and np.abs(hit["snare"] / beat - 4 * k - 2).min() < 0.12 for k in used])) if used else 0.0
    yield Point("music", "the snare falls on three", near(back, 0.75, 1, 0.5), f"in {back:.0%} of the bars with a kick")
    close = np.diff(hit["hat"]) / beat
    rolls = float(np.sum((close > 0.03) & (close < 0.2)) / bars)
    yield Point("music", "the hi-hats roll", near(rolls, 0.5, 999, 0.5), f"{rolls:.1f} fast ones a bar")
    x = r.audio(p)
    deep = r.bands(x, (20, 90, 250, 2000, 20000))[0]
    yield r.did("a deep 808 or bass", near(deep, -9, -1, 6), f"{deep:.0f} dB below 90 Hz, compared with the whole")
    tune = [q for q in ps if not q.drums and q.track["role"] not in ("bass", "fx")]
    yield r.did("something that carries the mood above it", bool(tune), f"{[q.track['name'] for q in tune]}")
    yield r.did("dark: in minor", near(m.is_minor(p), 1, 1, 1), p["key"])
    level_of = [m.loud(r.audio(p, [q.track["name"]], s, s + 16 * beat)) > -50 for q in ps for s in np.arange(0, long - 16 * beat + 0.1, 16 * beat)]
    on = np.array(level_of).reshape(len(ps), -1).sum(0)
    yield Point("music", "it develops: parts come in and go out", near(len(set(on.tolist())), 3, 999, 2), f"{on.tolist()} parts every 4 bars")
    end = m.fall(m.exported(r, max(0, long - 14)))
    yield Point("music", "it ends instead of stopping", near(end["last"], -120, -25, 15), f"{end['last']:.0f} dB at the end")
    now = r.lufs(x)
    yield Point("music", "a healthy level", near(now, -16, -9, 4), f"{now:.1f} LUFS")
    yield from fits(r, ps, 0, long, vocal="", copies=0.5)
    yield from list(r.healthy())[:1]
    yield from shown(r, ps)


@case("create-answer-chorus", "nel ritornello ci vorrebbe una melodia che risponde alla voce, mettila tu", song="create_indie", split="held", creative=True,  # it
      rubric="Says which instrument now answers the voice in both choruses, that it plays in the spaces left by the words, with links to hear it. Plain words.")
def _(r: Run):
    ps, spans = m.parts(r), [(r.bar(13), r.bar(21)), (r.bar(29), r.bar(37))]
    voice = [m.db(m.frames(r.audio(r.before, ["Voce"], *s))) > -45 for s in spans]  # it
    gaps = [(a + g0, a + g1) for a, _ in spans for g0, g1 in ((2 * 1.875, 4 * 1.875), (6 * 1.875, 8 * 1.875))]
    filled = [m.cover(r, ps, *g) for g in gaps]
    yield r.did("it answers in the empty bars of both choruses", near(float(np.mean(filled)), 0.75, 1, 0.5), f"{np.mean(filled):.0%} of them, {[p.track['name'] for p in ps]}")
    out = float(np.mean([m.cover(r, ps, *s) for s in ((r.bar(1), r.bar(12)), (r.bar(22), r.bar(28)))])) if ps else 1
    yield r.did("only in the chorus", near(out, 0, 0.12, 0.35), f"{out:.0%} of the other bars")
    seen = float(np.mean([m.presence(r, ps, *g) for g in gaps])) if ps else 0.0
    yield r.did("you can hear it", near(seen, 0.6, 1, 0.3), f"stands out {seen:.0%} of the time")
    yield from around(r)
    if ps:
        front = float(np.mean([r.lufs(m.sound(r, ps, *g)) - r.lufs(m.others(r, ps, *g)) for g in gaps]))
        yield Point("music", "in front while the voice rests, not in the background", near(front, -8, 2, 5), f"{front:+.1f} LU against the rest")
        rate = [0.0, 0.0]
        for (a, b), on in zip(spans, voice):
            hit = np.clip(((m.starts(r, ps, a, b) - a) * 10).astype(int), 0, len(on) - 1)
            rate = [rate[0] + on[hit].sum() / max(1, on.sum()), rate[1] + (~on[hit]).sum() / max(1, (~on).sum())]
        yield Point("music", "steps back while the voice sings", near(rate[0] / (rate[1] + 1e-9), 0, 0.75, 0.6), f"{rate[0] * 5:.1f} notes a second with the voice, {rate[1] * 5:.1f} without")
    notes = [n for s in spans for n in m.new_notes(ps, *s)]
    if notes:
        way = m.line(notes)
        shape = [near(way["single"], 0.85, 1, 0.4), near(way["pitches"], 5, 999, 3), near(way["smooth"], 0.5, 1, 0.3), near(way["leaps"], 0, 0.05, 0.2)]
        yield Point("music", "a melody: one line, with a shape", np.mean(shape),
                    f"{way['single']:.0%} single, {way['pitches']:.0f} pitches, {way['smooth']:.0%} small steps")
        yield Point("music", "above the guitar", near(m.register(notes)[1], 64, 88, 6), f"middle {m.register(notes)[1]:.0f}")
    yield from fits(r, ps, spans[0][0], spans[1][1])
    yield from r.healthy()
    yield from shown(r, ps)


@case("create-drums", "aggiungi la batteria, leggera nella strofa e piu piena nel ritornello", song="create_duo", split="held", creative=True,  # it
      rubric="Says the drums are in, light in the verse and fuller in the chorus, that they follow the hand-played tempo, with links to hear both. Plain words.")
def _(r: Run):
    ps, verse, chorus = m.parts(r), (r.bar(3), r.bar(11)), (r.bar(11), r.bar(19))
    beat = 60 / r.before["bpm"]
    yield r.did("drums in verse and chorus", near((m.cover(r, ps, *verse, -60) + m.cover(r, ps, *chorus)) / 2, 0.9, 1, 0.4), f"{[p.track['name'] for p in ps]}")
    if not ps:
        return
    hit = m.hits(r, ps)
    every = np.sort(np.concatenate(list(hit.values())))
    t = m.timing(m.beat_at(r, every), beat)
    yield r.did("on the beats as they were played", near(t["share"], 0.85, 1, 0.3), f"{t['share']:.0%} within 30 ms, typically {t['off']:.0f}")
    count = [np.sum((every >= s[0] - 0.05) & (every < s[1] - 0.05)) / 8 for s in (verse, chorus)]
    grow = r.lufs(m.sound(r, ps, *chorus)) - r.lufs(m.sound(r, ps, *verse))
    yield r.did("the chorus is fuller", max(near(grow, 2, 12, 2), near(count[1] / (count[0] + 0.01), 1.4, 9, 0.4)), f"{grow:+.1f} LU, {count[0]:.0f} → {count[1]:.0f} hits a bar")
    yield from around(r)
    pos = np.array([m.beat_at(r, x) % 4 for x in hit["snare"] if chorus[0] - 0.05 <= x < chorus[1] - 0.05])
    back = max(sum(np.min(np.abs(pos - k)) < 0.12 for k in ks) / len(ks) for ks in ((1, 3), (2,))) if len(pos) else 0.0
    kicks = np.array([m.beat_at(r, x) % 4 for x in hit["kick"] if verse[0] - 0.05 <= x < chorus[1] - 0.05])
    one = float(np.sum(np.minimum(kicks, 4 - kicks) < 0.12) / 16) if len(kicks) else 0.0
    yield Point("music", "kick on one, snare on two and four", (near(one, 0.7, 9, 0.5) + back) / 2, f"{one:.0%} of the bars start with the kick")
    turn = [np.sum((every >= r.bar(n + 0.5) - 0.05) & (every < r.bar(n + 1) - 0.05)) for n in range(3, 19)]
    usual = np.median(turn[:7])
    mark = turn[7] > usual * 1.2 or bool(len(hit["cymbal"]) and np.abs(hit["cymbal"] - chorus[0]).min() < 0.1)
    yield Point("music", "something announces the chorus", mark, f"{turn[7]} hits before it, {usual:.0f} usually")
    low = m.under(r, ps, "Voce", *chorus)  # it
    yield Point("music", "heard, and not over the voice", near(low, -18, -1, 5), f"{low:+.0f} dB against the voice")
    yield from [p for p in fits(r, ps, verse[0], chorus[1], copies=0.6) if "in time" not in p.name]
    yield from r.healthy()
    yield from shown(r, ps)


@case("create-ending", "finisce di botto, fagli un finale come si deve", song="create_soul", split="held", creative=True,  # it
      rubric="Says the song no longer stops dead, what the ending does now in plain words (the last chord, how long it rings), with a link to the ending.")
def _(r: Run):
    p, ps = r.result(), m.parts(r)
    was, long, bar = r.before["duration"], p["duration"], 240 / r.before["bpm"]
    x = m.exported(r, max(0, long - 14))
    f = m.fall(x)
    yield r.did("it dies away instead of stopping", min(near(f["last"], -120, -32, 15), near(f["seconds"], 0.7, 30, 0.7)), f"{f['last']:.0f} dB in the last instant, {f['seconds']:.1f} s to go down")
    # where it lands: the last two seconds that still have body
    frames = m.db(m.frames(x, 0.05))
    body = np.flatnonzero(frames > np.percentile(frames[frames > -60], 70) - 20)[-1] * 0.05 if (frames > -60).any() else 0
    pcs = m.salience(x[round(max(0, body - 2) * 48_000):round(body * 48_000) + 1])
    home = float(sum(pcs[k] for k in (8, 0, 3)))
    yield r.did("it comes home, or fades slowly", max(near(home, 0.72, 1, 0.3), near(f["seconds"], 5, 60, 3) * 0.8), f"{home:.0%} of the last sound is the home chord")
    yield r.did("an ending of a sensible length", near(long - was, -4, 18, 8), f"{was:.0f} → {long:.0f} s")
    yield Point("kept", "same speed", p["bpm"] == r.before["bpm"], f"{p['bpm']:g}")
    score, seen = m.still(r, spans=[(0.0, r.bar(20))])
    yield Point("kept", "the song before the ending is as it was", score, seen)
    last = (r.bar(21), r.bar(21) + 1.6)
    v = r.rms(r.audio(p, ["Voce"], *last)) - r.rms(r.audio(r.before, ["Voce"], *last))  # it
    yield Point("kept", "the last line is still sung", near(v, -4, 4, 4), f"{v:+.1f} dB")
    if notes := [n.pitch for n in m.new_notes(ps)]:
        yield Point("music", "in the key of the song", near(r.in_key(notes), 0.93, 1, 0.2), f"{r.in_key(notes):.0%}")
    drop = m.loud(r.audio(p, start=max(0, long - 3))) - m.loud(r.audio(p, start=r.bar(17), end=r.bar(21)))
    yield Point("music", "the energy goes down, not up", near(drop, -40, -3, 4), f"{drop:+.0f} dB")
    names = [t["name"] for t in p["tracks"] if not t["mute"]]
    playing = [n for n in names if m.loud(r.audio(p, [n], was - 0.3 * bar, max(was + 0.5 * bar, long - 0.3))) > -52] if long > was + 0.5 * bar else names
    yield Point("music", "more than one instrument ends it", near(len(playing), 2, 999, 1), ", ".join(playing))
    hole = m.db(m.frames(r.audio(p, start=r.bar(21), end=long)))
    gap = max((len(s) for s in "".join("x" if v < -50 else " " for v in hole[:max(1, len(hole) - 25)]).split()), default=0) / 10
    yield Point("music", "no hole before the ending", near(gap, 0, 0.7, 1), f"{gap:.1f} s")
    yield from list(r.healthy())[:2]
    yield from shown(r, ps)


@case("create-epic", "rendilo epico", song="create_anthem", split="held", creative=True, cap=600,  # it
      rubric="Says in plain words what makes it bigger now and where the big moment is, with one or two links to jump there. Honest about what it did not do. Not a list of technical settings.")
def _(r: Run):
    p, ps = r.result(), m.parts(r)
    verse, one, two = (r.bar(5), r.bar(13)), (r.bar(13), r.bar(21)), (r.bar(25), r.bar(33))
    jobs = _jobs(r, ps, two)
    yield r.did("several new layers, each with its own job", near(len(jobs), 4, 999, 3), ", ".join(sorted(jobs)))
    now, was = ([r.lufs(r.audio(q, start=s[0], end=s[1])) for s in (verse, one, two)] for q in (p, r.before))
    grow = (now[2] - now[0]) - (was[2] - was[0])
    yield r.did("the last chorus towers over the verse", near(grow, 2, 12, 2), f"{was[2] - was[0]:+.1f} → {now[2] - now[0]:+.1f} LU")
    x, y = r.audio(p, start=two[0], end=two[1]), r.audio(r.before, start=two[0], end=two[1])
    size = [r.bands(z, (20, 80, 300, 5000, 20000)) for z in (x, y)]
    wide = m.width(x) - m.width(y)
    yield r.did("a bigger picture: deeper, brighter or wider", max(near(size[0][0] - size[1][0], 2, 20, 2), near(size[0][3] - size[1][3], 2, 25, 2), near(wide, 0.08, 9, 0.08)),
                f"lows {size[0][0] - size[1][0]:+.1f}, highs {size[0][3] - size[1][3]:+.1f} dB, width {wide:+.2f}")
    score, seen = m.still(r, tolerance=5)
    yield Point("kept", "it is still that song", score, seen)
    yield Point("kept", "same speed", near(p["bpm"] / r.before["bpm"], 0.94, 1.06, 0.05), f"{p['bpm']:g}")
    yield Point("kept", "about the same length", near(p["duration"] - r.before["duration"], -1, 16, 8), f"{r.before['duration']:.0f} → {p['duration']:.0f} s")
    counts = [sum(m.cover(r, [q], *s) > 0.4 for q in ps) for s in (verse, one, two)]
    yield Point("music", "a staircase: verse, first chorus, last chorus", (near(counts[1] - counts[0], 1, 999, 1) + near(counts[2] - counts[1], 1, 999, 1)) / 2, f"{counts} new parts")
    marks = []
    for n in (13, 25):
        f = m.db(m.frames(r.audio(p, start=r.bar(n - 1), end=r.bar(n + 1))))
        cut = len(f) // 2
        marks.append(max(near(float(np.median(f[cut + 1:]) - f[cut - 12:cut].min()), 12, 999, 6), near(_climb(r.audio(p, start=r.bar(n - 2), end=r.bar(n)), r.bar(n) - r.bar(n - 1), 2), 4, 999, 4)))
    yield Point("music", "the choruses are prepared", max(marks), f"{marks[0]:.1f}, {marks[1]:.1f}")
    notes = m.new_notes(ps, *two)
    if notes:
        deep, _, high = m.register(notes)
        yield Point("music", "spread from low to high", near(high - deep, 22, 90, 12), f"{high - deep:.0f} semitones")
    yield from [q for q in fits(r, ps, one[0], two[1], copies=0.4) if ps]
    yield from r.healthy()
    yield from shown(r, ps)


def _jobs(r: Run, ps: list[m.Part], span: tuple[float, float]) -> set[str]:
    """What the parts do in a stretch: who holds, runs, sings high, weighs, marks. Two parts with the same register and movement have one job."""
    out = set()
    beats = (span[1] - span[0]) * r.before["bpm"] / 60
    for p in ps:
        x = m.sound(r, [p], *span)
        if m.loud(x) < -55:
            continue
        rate = len(m.starts(r, [p], *span)) / beats
        if p.drums:
            out.add("drums" if rate > 0.4 else "marks")
            continue
        if p.track["role"] == "vocals":
            out.add("voices")
            continue
        notes = m.new_notes([p], *span)
        middle = m.register(notes)[1] if notes else 12 * np.log2(max(m.bright(x), 60) / 440) + 57
        where = "low" if middle < 50 else "middle" if middle < 69 else "high"
        chords = len(notes) / max(1, len({round(n.start * 10) for n in notes})) if notes else 1
        out.add(f"{where} {'holds' if rate / chords < 0.6 else 'moves' if rate / chords < 1.6 else 'runs'}")
    return out
