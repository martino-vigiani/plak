"""Small, exact changes: the bread and butter. Right thing, right place, nothing else."""
from typing import Any

import numpy as np

from ..kit import SR, Point, Run, case, near
from ..songs import drums, grid, level, play, song, spoken, track


# --- songs -----------------------------------------------------------------------------------

def _chords(prog: list[tuple[str, int, tuple[int, ...]]], bars: int, beat: float, hits: tuple[float, ...], size: float, up: int = 0,
            only: set[int] | None = None) -> list[tuple[float, float, int, float]]:
    return [((b * 4 + k) * beat, size * beat, p + up, 0.65) for b in range(bars) if only is None or b in only for k in hits for p in prog[b % len(prog)][2]]


def _roots(prog: list[tuple[str, int, tuple[int, ...]]], bars: int, beat: float, hits: tuple[tuple[float, int], ...], size: float, first: int = 0) -> list[tuple[float, float, int, float]]:
    return [((b * 4 + k) * beat, size * beat, prog[b % len(prog)][1] + step, 0.8) for b in range(first, bars) for k, step in hits]


@song
def edits_rock() -> dict[str, Any]:
    """132 bpm, E minor, 40 bars (72.7 s): intro 0-4, verse 4-12, chorus 12-20, verse 20-28, chorus 28-36, ending 36-40. Reverb on the vocals."""
    bpm, bars, beat = 132.0, 40, 60 / 132
    secs, bar = bars * 4 * beat, 4 * beat
    prog = [("Em", 40, (52, 59, 64)), ("G", 43, (55, 59, 62)), ("D", 38, (50, 57, 62)), ("C", 36, (48, 55, 60))]
    chorus = {*range(12, 20), *range(28, 36)}
    kit = drums(bars, beat, {36: "x.....x.x.x.....", 38: "....x.......x...", 42: "x.x.x.x.x.x.x.x."}, fills={11: {38: "....x...x.x.xxxx"}, 27: {38: "....x...x.x.xxxx"}})
    lines = [(4 * bar + 0.3, "sei ore di strada nel buio"), (6 * bar + 0.3, "la pioggia sul vetro che batte"),  # it
             (8 * bar + 0.3, "accendi il motore e andiamo"), (10 * bar + 0.3, "nessuno ci aspetta stanotte"),  # it
             (12 * bar + 0.2, "corri più forte di me"), (16 * bar + 0.2, "non ti voltare mai"),  # it
             (20 * bar + 0.3, "un cane abbaia lontano"), (22 * bar + 0.3, "la benzina è quasi finita"),  # it
             (24 * bar + 0.3, "tu dormi con le scarpe addosso"), (26 * bar + 0.3, "io conto le luci dei camion"),  # it
             (28 * bar + 0.2, "corri più forte di me"), (32 * bar + 0.2, "non ti voltare mai")]  # it
    voice, words, rows = spoken(lines, secs, "Eddy (Italian (Italy))", 190)
    return {**grid(bpm, bars, [c[0] for c in prog], [(0, 4, "Intro"), (4, 12, "Strofa"), (12, 20, "Ritornello"), (20, 28, "Strofa"), (28, 36, "Ritornello"), (36, 40, "Finale")]),  # it
            "name": "Sei ore di strada", "key": "E minor", "words": words, "lines": rows, "truth": {"words": words},  # it
            "tracks": [track("Voce", "vocals", level(voice, -18), effects=[{"type": "reverb", "params": {"space": "hall", "mix": 0.4, "decay": 3.0}}]),  # it
                       track("Batteria", "drums", level(play("drums.rock", kit, secs), -20)),  # it
                       track("Basso", "bass", level(play("bass.electric.picked", _roots(prog, bars, beat, tuple((k / 2, 0) for k in range(8)), 0.45), secs), -21)),  # it
                       track("Chitarra", "guitar", level(play("guitar.electric.overdrive", _chords(prog, bars, beat, (0, 1.5, 3), 1.2), secs), -23)),  # it
                       track("Organo", "keys", level(play("organ.hammond", _chords(prog, bars, beat, (0,), 3.9, 12, chorus), secs), -27))]}  # it


@song
def edits_funk() -> dict[str, Any]:
    """104 bpm, D minor, 24 bars (55.4 s), nobody sings: intro 0-4, theme 4-12, bridge 12-16, theme 16-24. The bass is too loud."""
    bpm, bars, beat = 104.0, 24, 60 / 104
    secs = bars * 4 * beat
    prog = [("Dm7", 38, (57, 60, 65)), ("G7", 43, (59, 62, 65)), ("Dm7", 38, (57, 60, 65)), ("A7", 45, (57, 61, 67))]
    theme = {*range(4, 12), *range(16, 24)}
    kit = drums(bars, beat, {36: "x..x..x...x.....", 38: "....x..o.o..x..o", 42: "xoxoxoxoxoxoxoxo"})
    horns = [((b * 4 + k) * beat, d * beat, p, 0.8) for b in theme for k, d, p in ((0, 0.4, 74), (0.75, 0.4, 77), (1.5, 1.2, 72 if b % 2 else 81))]
    return {**grid(bpm, bars, [c[0] for c in prog], [(0, 4, "Intro"), (4, 12, "Tema"), (12, 16, "Ponte"), (16, 24, "Tema")]), "name": "Martedì grasso", "key": "D minor",  # it
            "tracks": [track("Batteria", "drums", level(play("drums.80s", kit, secs), -20)),  # it
                       track("Basso", "bass", level(play("bass.electric.finger", _roots(prog, bars, beat, ((0, 0), (0.75, 12), (1.5, 0), (2.5, 7), (3.25, 10)), 0.4), secs), -15)),  # it
                       track("Piano elettrico", "keys", level(play("keys.wurlitzer", _chords(prog, bars, beat, (0.5, 1.75, 3), 0.4), secs), -23)),  # it
                       track("Fiati", "brass", level(play("brass.horns", horns, secs), -24))]}  # it


@song
def edits_bossa() -> dict[str, Any]:
    """92 bpm, C major, 32 bars (83.5 s): intro 0-4, verse 4-10, chorus 10-18, verse 18-24, chorus 24-32. The flute plays everywhere, and in the choruses it covers the vocals."""
    bpm, bars, beat = 92.0, 32, 60 / 92
    secs, bar = bars * 4 * beat, 4 * beat
    prog = [("Cmaj7", 48, (60, 64, 71)), ("Am7", 45, (60, 64, 67)), ("Dm7", 38, (60, 65, 69)), ("G7", 43, (59, 65, 67))]
    kit = drums(bars, beat, {36: "x..xx..xx..xx..x", 37: "x..x..x...x..x..", 42: "oooooooooooooooo"})
    tune, chorus = (76, 79, 74, 77), {*range(10, 18), *range(24, 32)}
    flute = [((b * 4 + k) * beat, d * beat, tune[b % 4] + s, 0.9 if b in chorus else 0.45) for b in range(bars) for k, d, s in ((0, 1.4, 0), (1.5, 0.9, 2 if b % 4 != 3 else 0), (2.5, 1.4, 0))]
    lines = [(4 * bar + 0.3, "il mare stamattina è fermo"), (6 * bar + 0.3, "la barca non ha più un nome"), (8 * bar + 0.3, "tu ridi e mi rubi il caffè"),  # it
             (10 * bar + 0.2, "resta ancora un minuto"), (12 * bar + 0.2, "il sole non ha fretta"), (14 * bar + 0.2, "resta ancora un minuto"), (16 * bar + 0.2, "che domani è lontano"),  # it
             (18 * bar + 0.3, "la sabbia nelle tasche"), (20 * bar + 0.3, "un disco che salta sempre"), (22 * bar + 0.3, "e il gatto sul balcone"),  # it
             (24 * bar + 0.2, "resta ancora un minuto"), (26 * bar + 0.2, "il sole non ha fretta"), (28 * bar + 0.2, "resta ancora un minuto"), (30 * bar + 0.2, "che domani è lontano")]  # it
    voice, words, rows = spoken(lines, secs, "Alice", 165)
    return {**grid(bpm, bars, [c[0] for c in prog], [(0, 4, "Intro"), (4, 10, "Strofa"), (10, 18, "Ritornello"), (18, 24, "Strofa"), (24, 32, "Ritornello")]),  # it
            "name": "Ancora un minuto", "key": "C major", "words": words, "lines": rows,  # it
            "tracks": [track("Voce", "vocals", level(voice, -21)), track("Batteria", "drums", level(play("drums.brush", kit, secs), -26)),  # it
                       track("Basso", "bass", level(play("bass.upright", _roots(prog, bars, beat, ((0, 0), (1.5, 7), (2, 7), (3.5, 0)), 0.9), secs), -22)),  # it
                       track("Chitarra", "guitar", level(play("guitar.classical", _chords(prog, bars, beat, (0, 1.5, 2.5), 1.0), secs), -24)),  # it
                       track("Flauto", "winds", level(play("winds.flute", flute, secs), -17))]}  # it


@song
def edits_house() -> dict[str, Any]:
    """124 bpm, F minor, 40 bars (77.4 s): intro 0-8, verse 8-16, chorus 16-24, verse 24-32, chorus 32-40. It plays at full strength to the last beat; dry vocals, nothing panned."""
    bpm, bars, beat = 124.0, 40, 60 / 124
    secs, bar = bars * 4 * beat, 4 * beat
    prog = [("Fm", 41, (56, 60, 65)), ("Db", 37, (56, 61, 65)), ("Ab", 44, (56, 60, 63)), ("Eb", 39, (55, 58, 63))]
    chorus = {*range(16, 24), *range(32, 40)}
    kit = drums(bars, beat, {36: "x...x...x...x...", 39: "....x.......x...", 46: "..x...x...x...x."})
    lines = [(8 * bar + 0.3, "metto il telefono in tasca"), (10 * bar + 0.3, "la fila non finisce mai"),  # it
             (12 * bar + 0.3, "qualcuno mi chiama per nome"), (14 * bar + 0.3, "ma io guardo le luci"),  # it
             (16 * bar + 0.2, "balla finché fa giorno"), (20 * bar + 0.2, "balla finché fa giorno"),  # it
             (24 * bar + 0.3, "il barista mi conosce già"), (26 * bar + 0.3, "due monete sul bancone"),  # it
             (28 * bar + 0.3, "fuori comincia l'inverno"), (30 * bar + 0.3, "dentro nessuno lo sa"),  # it
             (32 * bar + 0.2, "balla finché fa giorno"), (36 * bar + 0.2, "balla finché fa giorno")]  # it
    voice, words, rows = spoken(lines, secs, "Flo (Italian (Italy))", 185)
    return {**grid(bpm, bars, [c[0] for c in prog], [(0, 8, "Intro"), (8, 16, "Strofa"), (16, 24, "Ritornello"), (24, 32, "Strofa"), (32, 40, "Ritornello")]),  # it
            "name": "Finché fa giorno", "key": "F minor", "words": words, "lines": rows,  # it
            "tracks": [track("Voce", "vocals", level(voice, -19)), track("Batteria", "drums", level(play("drums.house", kit, secs), -18)),  # it
                       track("Basso", "bass", level(play("bass.house", _roots(prog, bars, beat, ((0.5, 0), (1.5, 0), (2.5, 0), (3.5, 12)), 0.4), secs), -21)),  # it
                       track("Piano", "piano", level(play("piano.grand", _chords(prog, bars, beat, (0, 0.75, 1.5, 2.5), 0.6), secs), -23)),  # it
                       track("Archi", "strings", level(play("strings.synth", _chords(prog, bars, beat, (0,), 4, 12, chorus), secs), -27))]}  # it


# --- measures --------------------------------------------------------------------------------

def _alike(r: Run, name: str, was: tuple[float, float], now: float) -> tuple[float, float]:
    """The stretch `was` of a track, looked for at `now` in the result (60 ms of play): (likeness 0-1, dB louder)."""
    from scipy.signal import correlate

    a, b, room = *was, 0.06
    x = r.audio(r.before, [name], a, b).mean(1)
    lead = min(room, now)
    y = r.audio(None, [name], now - lead, now + b - a + room).mean(1)
    loud = r.rms(np.stack([x, x], 1)), r.rms(np.stack([y, y], 1))
    if max(loud) <= -60:
        return 1.0, 0.0
    if min(loud) <= -100:
        return 0.0, loud[1] - loud[0]
    y = np.pad(y, (0, max(0, len(x) + round(2 * room * SR) - len(y))))
    c = correlate(y, x, "valid")
    k = int(c.argmax())
    part = y[k:k + len(x)]
    return float(c[k] / (np.linalg.norm(x) * np.linalg.norm(part) + 1e-9)), float(20 * np.log10((np.linalg.norm(part) + 1e-9) / (np.linalg.norm(x) + 1e-9)))


def _same(r: Run, kind: str, name: str, was: tuple[float, float], now: float | None = None, tracks: list[str] | None = None) -> Point:
    """The stretch `was` is heard at `now` (default: where it was), track by track, at the same level."""
    rows = []
    for t in tracks or [t["name"] for t in r.before["tracks"]]:
        like, db = _alike(r, t, was, was[0] if now is None else now)
        rows.append((min(near(like, 0.9, 1, 0.4), near(db, -1, 1, 2)), f"{t} {like:.2f}, {db:+.1f} dB"))
    return Point(kind, name, min(s for s, _ in rows), min(rows)[1])


def _fade(r: Run, end: float, back: float) -> float:
    """dB of the backing half a second long, `back` seconds before the end of the result, against the same music before the request. `end`: where that end was."""
    p = r.result()
    names = [t["name"] for t in r.before["tracks"] if t["role"] != "vocals"]
    stop = p["duration"]
    return r.rms(r.audio(p, names, stop - back - 0.5, stop - back)) - r.rms(r.audio(r.before, names, end - back - 0.5, end - back))


def _lean(r: Run, project: dict[str, Any], name: str) -> float:
    """dB louder on the right than on the left."""
    e = (r.audio(project, [name]) ** 2).mean(0) + 1e-10
    return float(10 * np.log10(e[1] / e[0]))


def _wet(r: Run, name: str) -> float:
    """How much reverb a track has in the result, 0-1."""
    t = r.track(r.result(), name)
    return sum(float(e["params"].get("mix", 0.25)) for e in t["effects"] if e["type"] == "reverb" and e["enabled"]) if t else 0.0


# --- cases -----------------------------------------------------------------------------------

@case("vocals-up", "la voce si sente poco alzala un pò", song="pop", rubric="Says the vocals are louder, in one or two plain sentences.")  # it
def _(r: Run):
    up = r.level_change("Voce")  # it
    yield r.did("vocals louder by a step you can hear", near(up, 1.2, 4.5, 1.2), f"{up:+.1f} dB")
    rest = {t["name"]: _alike(r, t["name"], (0, r.before["duration"]), 0) for t in r.before["tracks"] if t["name"] != "Voce"}  # it
    spread = max(db for _, db in rest.values()) - min(db for _, db in rest.values())        # turning the whole backing down is a way to do it too
    yield Point("kept", "the backing sounds the same, in the same balance", min(near(spread, 0, 0.5, 1.5), near(min(like for like, _ in rest.values()), 0.95, 1, 0.3)), f"{spread:.1f} dB apart")
    yield Point("kept", "same speed and length", r.result()["bpm"] == r.before["bpm"] and abs(r.result()["duration"] - r.before["duration"]) < 0.6)
    yield from r.healthy()


@case("drums-out-verse", "togli la batteria nella prima strofa ma lasciami la rullata che porta al ritornello, il resto lascialo cosi", song="edits_rock",  # it
      rubric="Says the drums are gone from the first verse only, that the roll into the chorus is still there, and that they come back in the chorus. Short, better with a link to listen there.")
def _(r: Run):
    a, z = r.bar(5), r.bar(13)
    quiet = r.silent(r.audio(None, ["Batteria"], a, r.bar(12)))  # it
    yield r.did("no drums in the first verse", near(quiet, 0.9, 1, 0.3), f"{quiet:.0%} silent up to the bar of the roll")
    yield _same(r, "did", "the roll is still there", (r.bar(12.75) + 0.03, z), tracks=["Batteria"])  # it
    yield _same(r, "kept", "drums as before in the intro", (0, a - 0.05), tracks=["Batteria"])  # it
    yield _same(r, "kept", "drums as before from the chorus on", (z + 0.05, r.before["duration"]), tracks=["Batteria"])  # it
    yield from r.kept(but=["Batteria"])  # it
    yield from r.healthy()


@case("bass-down-not-bridge", "il basso è troppo forte abbassalo un po, pero nel ponte va bene com è. la batteria non la toccare", song="edits_funk",  # it
      rubric="Says the bass is quieter everywhere but in the bridge, and that the drums were left alone, in one or two plain sentences.")
def _(r: Run):
    for name, a, z in (("before the bridge", 1, 13), ("after the bridge", 17, 25)):
        down = r.level_change("Basso", r.bar(a) + 0.2, r.bar(z) - 0.2)  # it
        yield r.did(f"bass quieter {name}, by a step you can hear", near(down, -7, -1.8, 1.2), f"{down:+.1f} dB")
    yield _same(r, "kept", "bass as before in the bridge", (r.bar(13) + 0.2, r.bar(17) - 0.2), tracks=["Basso"])  # it
    yield from r.kept(but=["Basso"])  # it
    yield from r.healthy()


@case("start-at-word", "fai partire la canzone da quando dice accendi il motore, quello prima non mi serve", song="edits_rock",  # it
      rubric="Says the song now starts at those words and how long it is now. If it starts a moment earlier, on the beat, it says so.")
def _(r: Run):
    word = next(w["start"] for w in r.truth["words"] if w["text"] == "accendi")  # it
    p, end = r.result(), r.before["duration"]
    lead = p["duration"] - (end - word)        # how long after the new start the word comes
    yield r.did("it starts at the word, or at most on the beat before it", near(lead, -0.05, 2.3, 0.6), f"{lead:.2f} s before the word")
    at = max(lead, 0)
    yield _same(r, "did", "the word is where the cut says", (word + 0.05, word + 1.5), at + 0.05, ["Voce"])  # it
    before = r.silent(r.audio(None, ["Voce"], 0, at - 0.1), -45) if at > 0.2 else 1.0  # it
    yield r.did("nothing sung before it", near(before, 0.8, 1, 0.4), f"{before:.0%} silent")
    yield _same(r, "kept", "from there on all as before", (word + 1, end - 0.1), at + 1)
    yield Point("kept", "same speed", p["bpm"] == r.before["bpm"], f"{p['bpm']:g}")
    yield from r.healthy()


@case("undo-half", "abbassa un po il piano elettrico e alza la batteria", "no la batteria era meglio prima", song="edits_funk",  # it
      rubric="Says the drums are back as they were, and that the electric piano stays quieter. Short.")
def _(r: Run):
    down = r.level_change("Piano elettrico")  # it
    yield r.did("the electric piano is still quieter", near(down, -8, -1.2, 1), f"{down:+.1f} dB")
    yield from r.kept(but=["Piano elettrico"])  # it
    yield from r.healthy()


@case("fade-left-dry", "sfuma il finale negli ultimi 8 secondi, metti la chitarra tutta a sinistra e leva il riverbero dalla voce", song="edits_rock",  # it
      rubric="Confirms all three things (fade over the last 8 seconds, guitar on the left, vocals without reverb), short, no jargon.")
def _(r: Run):
    end = r.before["duration"]
    last, mid, early = _fade(r, end, 0.0), _fade(r, end, 3.5), _fade(r, end, 8.7)
    yield r.did("it fades away at the end", near(last, -120, -12, 8), f"{last:+.1f} dB in the last half second")
    yield r.did("it does so little by little, over about 8 s", min(near(mid, -30, -1.5, 4), near(early, -2, 1, 3)), f"{early:+.1f} dB at -8.7 s, {mid:+.1f} at -3.5 s")
    lean = _lean(r, r.result(), "Chitarra")  # it
    yield r.did("guitar all on the left", near(-lean, 10, 200, 6), f"{lean:+.1f} dB right against left")
    wet = _wet(r, "Voce")  # it
    yield r.did("vocals without reverb", near(wet, 0, 0.02, 0.1), f"mix {wet:.2f}")
    yield _same(r, "kept", "the other tracks as before until the fade", (0, end - 9), tracks=["Batteria", "Basso", "Organo"])  # it
    yield Point("kept", "same length", near(r.result()["duration"] - end, -0.6, 0.6, 1), f"{end:.1f} → {r.result()['duration']:.1f} s")
    yield from r.healthy()


@case("chorus-again", "alla fine ripeti il ritornello un altra volta", song="edits_bossa", split="held",  # it
      rubric="Says the last chorus is now heard twice in a row, from when to when, and how long the song is now.")
def _(r: Run):
    a, z, size = r.bar(25), r.bar(33), r.bar(33) - r.bar(25)
    longer = r.result()["duration"] - r.before["duration"]
    yield r.did("longer by one chorus", near(longer, size - 0.3, size + 3, 1.5), f"{longer:+.1f} s, the chorus is {size:.1f}")
    yield _same(r, "did", "the chorus again right after the last one", (a + 0.1, z - 0.15), z + 0.1)
    yield _same(r, "kept", "all as before up to there", (0, z - 0.1))
    yield Point("kept", "same speed", r.result()["bpm"] == r.before["bpm"], f"{r.result()['bpm']:g}")
    yield from r.healthy()


@case("flute-down-in-chorus", "nel ritornello il flauto copre la voce, abbassalo ma solo li", song="edits_bossa", split="held",  # it
      rubric="Says the flute is quieter in the choruses (both) and as before elsewhere. Plain words, better with links to listen.")
def _(r: Run):
    for n, (a, z) in enumerate(((11, 19), (25, 33)), 1):
        down = r.level_change("Flauto", r.bar(a) + 0.2, r.bar(z) - 0.2)  # it
        yield r.did(f"quieter in chorus {n}", near(down, -12, -2, 1.5), f"{down:+.1f} dB")
    for n, (a, z) in enumerate(((1, 11), (19, 25)), 1):
        yield _same(r, "kept", f"flute as before outside the choruses, {n}", (r.bar(a) + 0.2, r.bar(z) - 0.2), tracks=["Flauto"])  # it
    yield from r.kept(but=["Flauto"])  # it
    yield from r.healthy()


@case("drop-verse-and-fade", "è troppo lunga, leva la seconda strofa e fai sfumare la fine", song="edits_house", split="held",  # it
      rubric="Says the second verse is gone, that the end fades, and how long the song is now (about 1:02 instead of 1:17). A link to the joint helps.")
def _(r: Run):
    a, z, end = r.bar(25), r.bar(33), r.before["duration"]
    now = r.result()["duration"]
    yield r.did("shorter by the second verse", near(end - now, z - a - 2, z - a + 2, 2), f"{end:.1f} → {now:.1f} s")
    yield _same(r, "did", "the first chorus goes straight into the second", (z + 0.1, z + 5), a + 0.1)
    last, mid = _fade(r, end, 0.0), _fade(r, end, 1.5)
    yield r.did("it fades away at the end", near(last, -120, -12, 8), f"{last:+.1f} dB in the last half second")
    yield r.did("little by little", near(mid, -40, -1, 1.5), f"{mid:+.1f} dB at -1.5 s")
    yield _same(r, "kept", "all as before up to the cut", (0, a - 0.1))
    yield Point("kept", "same speed", r.result()["bpm"] == r.before["bpm"], f"{r.result()['bpm']:g}")
    yield from r.healthy()


@case("reverb-touch-pan-touch", "un filo di riverbero sulla voce e il piano un po piu a destra, gli archi non toccarli", song="edits_house", split="held",  # it
      rubric="Confirms both things, says they are light, and that the strings were left alone. Two plain sentences at most.")
def _(r: Run):
    wet, was, lean = _wet(r, "Voce"), _lean(r, r.before, "Piano"), _lean(r, r.result(), "Piano")  # it
    yield r.did("a touch of reverb on the vocals", near(wet, 0.05, 0.3, 0.1), f"mix {wet:.2f}")
    yield r.did("the piano leans to the right, not all the way", near(lean - was, 1, 10, 3 if lean > was + 1 else 0.8), f"{was:+.1f} → {lean:+.1f} dB right against left")
    voice, piano = (10 * np.log10((r.audio(None, [n]) ** 2).sum() / (r.audio(r.before, [n]) ** 2).sum() + 1e-9) for n in ("Voce", "Piano"))  # it
    yield Point("kept", "vocals and piano as loud as before", min(near(voice, -1.5, 2, 2), near(piano, -2, 2, 2)), f"{voice:+.1f}, {piano:+.1f} dB")
    yield from r.kept(but=["Voce", "Piano"])  # it
    yield from r.healthy()
