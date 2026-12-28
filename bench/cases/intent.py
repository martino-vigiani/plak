"""Understanding people: typos, vague wishes, pointing at things, second thoughts, questions that are only questions."""
from __future__ import annotations

import re
from typing import Any

import numpy as np

from ..kit import SR, Point, Run, case, near
from ..songs import drums, grid, level, play, song, spoken, track


# --- songs ------------------------------------------------------------------------------------

@song
def intent_night() -> dict[str, Any]:
    """92 bpm, D minor, 28 bars (73 s), soft and jazzy: intro 0-4, verse 4-12, chorus 12-20, bridge 20-24, chorus 24-28. The drums are notes, busy on purpose."""
    bpm, bars, beat = 92.0, 28, 60 / 92
    secs, bar = bars * 4 * beat, 4 * beat
    prog = [("Dm", 38, (62, 65, 69)), ("Gm", 43, (62, 67, 70)), ("C", 36, (60, 64, 67)), ("A", 33, (61, 64, 69))]
    bass, rhodes, guitar = [], [], []
    for b in range(bars):
        t0, (_, root, triad) = b * bar, prog[b % 4]
        rhodes += [(t0 + k * beat, beat * 1.6, p, 0.55) for k in (0, 2.5) for p in triad]
        if b >= 2:
            bass += [(t0 + k * beat, beat * 0.9, p, 0.8) for k, p in enumerate((root, root + 7, root + 12, root + 7))]
        if b >= 4:
            guitar += [(t0 + (k + 0.5) * beat, beat * 0.6, triad[k % 3] - 12 * (k == 3), 0.6) for k in range(4)]
    hits = drums(bars, beat, {36: "x.....x...x.....", 38: "..o.x..o.o..x.oo", 42: "xoxoxoxoxoxoxoxo", 51: "x...x.x.x...x.x."}, silent={0, 1, 2, 3})
    kit = play("drums.brush", hits, secs)
    gain = round(-24 - 10 * float(np.log10(np.mean(kit[np.abs(kit).max(1) > 1e-3] ** 2))), 1)
    notes = [{"start": s, "duration": d, "pitch": p, "velocity": v} for s, d, p, v in hits]
    lines = [(4 * bar + 0.4, "conto le finestre accese"), (6 * bar + 0.4, "nessuno torna a quest'ora"), (8 * bar + 0.4, "il caffè si è fatto freddo"), (10 * bar + 0.4, "e la pioggia lavora"),  # it
             (12 * bar + 0.3, "resta almeno finché spiove"), (14 * bar + 0.3, "prima che faccia chiaro"),  # it
             (16 * bar + 0.3, "resta almeno finché spiove"), (18 * bar + 0.3, "ti accompagno piano"),  # it
             (24 * bar + 0.3, "resta almeno finché spiove"), (26 * bar + 0.3, "prima che faccia chiaro")]  # it
    voice, words, rows = spoken(lines, secs, rate=165, semitones=-2)
    return {**grid(bpm, bars, [c[0] for c in prog], [(0, 4, "Intro"), (4, 12, "Strofa"), (12, 20, "Ritornello"), (20, 24, "Ponte"), (24, 28, "Ritornello")]),  # it
            "name": "Finestre accese", "key": "D minor", "words": words, "lines": rows,  # it
            "tracks": [track("Voce", "vocals", level(voice, -19), id="trk_nightvoce"),  # it
                       {"id": "trk_nightdrums", "name": "Batteria", "role": "drums", "kind": "midi", "instrument": "drums.brush", "gainDb": gain,  # it
                        "clips": [{"name": "Batteria", "start": 0.0, "duration": secs, "notes": notes}]},  # it
                       track("Contrabbasso", "bass", level(play("bass.upright", bass, secs), -21), id="trk_nightbass"),  # it
                       track("Rhodes", "other", level(play("keys.rhodes", rhodes, secs), -25), id="trk_nightrhodes"),
                       track("Chitarra", "guitar", level(play("guitar.electric.jazz", guitar, secs), -25), id="trk_nightguitar")]}  # it


def _band(garage: bool = False) -> dict[str, Any]:
    bpm, bars, beat = 138.0, 36, 60 / 138
    secs, bar = bars * 4 * beat, 4 * beat
    prog = [("Em", 40, (52, 59, 64)), ("C", 36, (48, 55, 60)), ("G", 43, (55, 62, 67)), ("D", 38, (50, 57, 62))]
    bass, guitar, organ = [], [], []
    for b in range(bars):
        t0, (_, root, power) = b * bar, prog[b % 4]
        guitar += [(t0 + k * beat, beat * 0.9, p, 0.75) for k in (0, 1, 2, 3) for p in power]
        if b >= 4:
            bass += [(t0 + k * beat / 2, beat * 0.45, root, 0.8) for k in range(8)]
            organ += [(t0, bar * 0.98, p + 12, 0.5) for p in power]
    kit = drums(bars, beat, {36: "x.......x.x.....", 38: "....x.......x...", 42: "x.x.x.x.x.x.x.x."}, silent={0, 1, 2, 3})
    lines = [(4 * bar + 0.2, "ho lasciato il motore acceso"), (6 * bar + 0.2, "sotto casa di mio fratello"),  # it
             (8 * bar + 0.2, "due monete nella tasca"), (10 * bar + 0.2, "e nessuno col cappello"),  # it
             (12 * bar + 0.1, "corri corri fino al ponte"), (14 * bar + 0.1, "corri corri senza freno"), (16 * bar + 0.1, "corri corri fino al ponte"), (18 * bar + 0.1, "poi si vede"),  # it
             (20 * bar + 0.2, "la benzina costa troppo"), (22 * bar + 0.2, "ma la strada non si paga"), (24 * bar + 0.2, "ho una cassa di cassette"), (26 * bar + 0.2, "e una sola che si piega"),  # it
             (28 * bar + 0.1, "corri corri fino al ponte"), (30 * bar + 0.1, "corri corri senza freno"), (32 * bar + 0.1, "corri corri fino al ponte"), (34 * bar + 0.1, "poi si vede")]  # it
    voice, words, rows = spoken(lines, secs, rate=205, semitones=1)
    parts = {"Voce": ("vocals", voice, -19), "Batteria": ("drums", play("drums.rock", kit, secs), -20), "Basso": ("bass", play("bass.electric.picked", bass, secs), -21),  # it
             "Chitarra distorta": ("guitar", play("guitar.electric.distortion", guitar, secs), -23), "Organo": ("other", play("organ.hammond.rock", organ, secs), -29)}  # it
    ready = {n: level(x, db) for n, (_, x, db) in parts.items()}
    truth = {"tilt": _tilt(sum(ready.values()))}
    if garage:
        ready = {n: level(_boxy(x), -25 if n == "Voce" else parts[n][2]) for n, x in ready.items()}  # it
    return {**grid(bpm, bars, [c[0] for c in prog], [(0, 4, "Intro"), (4, 12, "Strofa"), (12, 20, "Ritornello"), (20, 28, "Strofa"), (28, 36, "Ritornello")]),  # it
            "name": "Motore acceso", "key": "E minor", "words": words, "lines": rows, "truth": truth,  # it
            "tracks": [track(n, parts[n][0], x) for n, x in ready.items()]}


@song
def intent_band() -> dict[str, Any]:
    """138 bpm, E minor, 36 bars (63 s), rock: intro 0-4 (guitar alone), verse 4-12, chorus 12-20, verse, chorus. The chorus plays exactly what the verse plays."""
    return _band()


@song
def intent_garage() -> dict[str, Any]:
    """The same song recorded badly: every track boxy (+9 dB around 380 Hz) and dull (-14 dB above 3 kHz), the voice buried. `truth.tilt`: how the good one measures."""
    return _band(garage=True)


@song
def intent_club() -> dict[str, Any]:
    """122 bpm, G minor, 32 bars (63 s), no voice: intro 0-4 (flute and pad), groove 4-12, break 12-20 (a thin pad only), ending 20-32 (flute again). Bass too low in the mix."""
    bpm, bars, beat = 122.0, 32, 60 / 122
    secs, bar = bars * 4 * beat, 4 * beat
    prog = [("Gm", 31, (58, 62, 67)), ("Eb", 39, (58, 63, 67)), ("Bb", 34, (58, 62, 65)), ("F", 29, (57, 60, 65))]
    full = {*range(4, 12), *range(20, 32)}
    bass, stab, pad, flute = [], [], [], []
    for b in range(bars):
        t0, (_, root, triad) = b * bar, prog[b % 4]
        pad += [(t0, bar, p, 0.4) for p in triad]
        if b in full:
            bass += [(t0 + (k + 0.5) * beat, beat * 0.45, root + 12, 0.85) for k in range(4)]
            stab += [(t0 + k * beat, beat * 0.3, p + 12, 0.7) for k in (0.75, 2.25, 3.5) for p in triad]
        if b < 4 or b >= 24:
            flute += [(t0 + k * beat, beat * n, triad[i] + 12, 0.7) for k, n, i in ((0, 1.4, 2), (1.5, 0.9, 1), (2.5, 1.4, 0))]
    kit = drums(bars, beat, {36: "x...x...x...x...", 39: "....x.......x...", 42: "..x...x...x...x."}, silent={*range(bars)} - full)
    return {**grid(bpm, bars, [c[0] for c in prog], [(0, 4, "Intro"), (4, 12, "Giro"), (12, 20, "Pausa"), (20, 32, "Finale")]), "name": "Vetro", "key": "G minor",  # it
            "tracks": [track("Batteria", "drums", level(play("drums.909", kit, secs), -18)), track("Basso", "bass", level(play("bass.house", bass, secs), -31)),  # it
                       track("Synth", "other", level(play("synth.stab", stab, secs), -24)), track("Tappeto", "other", level(play("pad.warm", pad, secs), -31)),  # it
                       track("Flauto", "other", level(play("winds.flute", flute, secs), -23))]}  # it


def _boxy(x: np.ndarray) -> np.ndarray:
    f = np.fft.rfftfreq(len(x), 1 / SR)
    gain = 9 * np.exp(-0.5 * (np.log2(np.maximum(f, 1) / 380) / 0.6) ** 2) - 14 / (1 + (3000 / np.maximum(f, 1)) ** 4)
    return np.fft.irfft(np.fft.rfft(x, axis=0) * 10 ** (gain[:, None] / 20), len(x), axis=0).astype(np.float32)


# --- measurements -------------------------------------------------------------------------------

def _db(x: np.ndarray, low: float, high: float) -> float:
    """Level of one band."""
    from scipy.signal import welch

    if len(x) < 8192:
        return -120.0
    f, p = welch(x.mean(1), SR, nperseg=8192)
    return float(10 * np.log10(p[(f >= low) & (f < high)].sum() * (f[1] - f[0]) + 1e-12))


def _tilt(x: np.ndarray) -> float:
    """How bright and clear against how boxy."""
    return _db(x, 2500, 10000) - _db(x, 220, 700)


def _spill(r: Run, spans: list[tuple[float, float]], ok: float = 1.0) -> Point:
    """Outside `spans` the song sounds as before, second by second."""
    a, b = r.audio(r.before), r.audio()
    moved = [abs(r.rms(b[s * SR:(s + 1) * SR]) - r.rms(a[s * SR:(s + 1) * SR])) for s in range(min(len(a), len(b)) // SR) if all(s + 1 < x - 0.2 or s > y + 0.2 for x, y in spans)]
    off = float(np.mean(moved)) if moved else 0.0
    return Point("kept", "the rest sounds as before", near(off, 0, ok, 1.5), f"{off:.1f} dB on average")


def _balance(r: Run, name: str, p: dict[str, Any]) -> float:
    """dB of left over right."""
    x = r.audio(p, [name])
    return 10 * float(np.log10((np.mean(x[:, 0] ** 2) + 1e-9) / (np.mean(x[:, 1] ** 2) + 1e-9)))


def _same_song(r: Run, also: bool = True) -> Point:
    """Nothing cut, moved to another key or speed; a last note that rings out makes it a little longer."""
    p, was = r.result(), r.before
    return Point("kept", "same song", also and -0.6 < p["duration"] - was["duration"] < 4 and (p["bpm"], p["key"]) == (was["bpm"], was["key"]), f"{p['duration']:.1f} s")


def _direct(r: Run) -> Point:
    return Point("answer", "gets on with it, without asking", not r.asked, "asked" if r.asked else "")


WORDS = {"it": "il gli è ho più ora adesso della nella dal di che sono non un e",  # it
         "en": "the and is are now it of to in with more that you i",
         "es": "el los las está he más ahora del de que no y un en ya se"}  # it


def _speaks(r: Run, want: str) -> Point:
    said = re.findall(r"[a-zà-ÿ]+", re.sub(r"\(plak:[^)]*\)", "", r.answer.lower()))
    n = {k: sum(w in v.split() for w in said) for k, v in WORDS.items()}
    return r.did("answers in their language", n[want] > 1 and n[want] == max(n.values()) and sum(v == n[want] for v in n.values()) == 1, str(n))


# --- vague wishes ---------------------------------------------------------------------------------

@case("intent-chorus-limp", "siccome il ritornello e un po moscio cioe arriva e non succede niente, deve spaccare tipo", song="intent_band", creative=True,  # it
      rubric="Says in plain words what now happens when the chorus comes in (what was added or pushed) and lets them hear it. Does not ask them how to do it.")
def _(r: Run):
    p, choruses = r.result(), [(r.bar(13), r.bar(21)), (r.bar(29), r.bar(37))]
    verses = [(r.bar(5), r.bar(12)), (r.bar(21), r.bar(28))]        # not the bar before the chorus: a fill or a stop there is part of the arrival

    def lift(project: dict[str, Any], i: int) -> np.ndarray:
        c, v = (r.audio(project, None, *s[i]) for s in (choruses, verses))
        return np.array([r.lufs(c) - r.lufs(v), _db(c, 2500, 12000) - _db(v, 2500, 12000), _db(c, 30, 120) - _db(v, 30, 120)])

    # louder, brighter or heavier than the verse, in any mix of the three: 1 is a step anyone hears
    steps = [np.maximum(lift(p, i) - lift(r.before, i), 0) for i in (0, 1)]
    size = [float((s / (1.5, 3, 4)).sum()) for s in steps]
    yield r.did("the chorus lifts off from the verse", near(max(size), 1, 99, 0.8), " / ".join(f"loud {s[0]:+.1f} high {s[1]:+.1f} low {s[2]:+.1f} dB" for s in steps))
    yield r.did("both choruses", near(min(size), 0.6, 99, 0.5), f"{size[0]:.1f}, {size[1]:.1f}")
    verse = [r.lufs(r.audio(p, None, *v)) - r.lufs(r.audio(r.before, None, *v)) for v in verses]
    yield Point("kept", "the verse is still the verse", min(near(v, -3, 1, 1.5) for v in verse), f"{verse[0]:+.1f}, {verse[1]:+.1f} LUFS")
    yield _same_song(r, all(r.track(p, t["name"]) for t in r.before["tracks"]))
    new = [n[2] for t in r.new_tracks(p) if t["role"] != "drums" for n in r.notes(t)]
    if new:
        yield Point("music", "new notes in key", near(r.in_key(new), 0.93, 1, 0.2), f"{r.in_key(new):.0%}")
    yield from r.healthy()
    yield _direct(r)


@case("intent-garage", "nn mi convince suona da garage, tipo registrato in cantina.. sistemalo un po tu", song="intent_garage",  # it
      rubric="Says what was wrong (muffled, boxy, voice buried) and what sounds different now, in everyday words, with no list of frequencies or effects.")
def _(r: Run):
    was, now, good = _tilt(r.audio(r.before)), _tilt(r.audio()), r.truth["tilt"]
    yield r.did("less muffled and boxy", near((now - was) / (good - was), 0.45, 1.4, 0.3), f"{was:.1f} → {now:.1f} dB, a good recording has {good:.1f}")
    up = r.level_change("Voce")  # it
    yield Point("music", "the voice comes out", near(up, 1.5, 8, 1.5), f"{up:+.1f} dB")
    p = r.result()
    gone = [t["name"] for t in r.before["tracks"] if not r.track(p, t["name"]) or r.rms(r.audio(p, [t["name"]])) < r.rms(r.audio(r.before, [t["name"]])) - 12]
    yield Point("kept", "everyone still plays", not gone, ", ".join(gone))
    yield _same_song(r)
    yield from r.healthy()
    yield _direct(r)


@case("intent-next-part", "allora qui va bene, invece la parte dopo e vuota vuota mettici qualcosa sotto tipo un basso.. no anzi il basso no senno quando rientra nn si sente, una cosa morbida",  # it
      song="intent_club", ui={"playhead": 13.0}, creative=True,
      rubric="Says what soft thing now plays in the break (Pausa, bars 13-20, about 0:24-0:39), with a link to hear it, and that the bass still waits for its return.")
def _(r: Run):
    a, b = r.bar(13), r.bar(21)
    was, now = r.audio(r.before, None, a, b), r.audio(None, None, a, b)
    n = min(len(was), len(now))
    added = r.rms(now[:n] - was[:n]) - r.rms(was)
    yield r.did("something new plays in the next part", near(added, -4, 25, 6), f"new sound {added:+.1f} dB against what was there")
    size = (b - a) / 4
    parts = [r.rms(r.audio(None, None, a + i * size, a + (i + 1) * size)) - r.rms(r.audio(r.before, None, a + i * size, a + (i + 1) * size)) for i in range(4)]
    yield r.did("in most of it, not in one spot", near(sum(x > 0.7 for x in parts), 3, 4, 2), " ".join(f"{x:+.1f}" for x in parts))
    names = ["Basso", *(t["name"] for t in r.new_tracks() if t["role"] != "drums")]  # it
    low = r.audio(None, names, a, b)
    deep = _db(low, 30, 105) - _db(low, 30, 16000) if r.rms(low) > -60 else -99.0
    yield Point("kept", "no bass there: they changed their mind", near(deep, -99, -8, 4), f"{deep:.0f} dB of what was added is bass")
    yield _spill(r, [(a, b)])
    yield from r.kept(but=["Tappeto", "Synth", "Basso", "Batteria", "Flauto"])  # it: its own clips may be reused there; `_spill` watches the rest  # it
    new = [x[2] for t in r.result()["tracks"] if t["role"] != "drums" for x in r.notes(t) if a - 0.1 <= x[0] < b]
    if new:
        yield Point("music", "new notes in key", near(r.in_key(new), 0.93, 1, 0.2), f"{r.in_key(new):.0%}")
    yield Point("music", "still quieter than the ending", near(r.lufs(now) - r.lufs(r.audio(None, None, r.bar(21), r.bar(33))), -40, 0, 3), f"{r.lufs(now):.1f} LUFS")
    yield from r.healthy()
    yield _direct(r)


# --- pointing at things -----------------------------------------------------------------------------

def _whistle(store: Any, pid: str) -> None:
    """A feedback whistle on the guitar, bars 13-14."""
    t = next(t for t in store.get(pid).tracks if t.name == "Chitarra")  # it
    x = np.array(store.read_asset(pid, t.clips[0].asset_id))
    a, n = round(12 * 240 / 92 * SR), round(2 * 240 / 92 * SR)
    s = np.arange(n) / SR
    tone = 0.11 * np.sin(2 * np.pi * 3400 * s + 1.5 * np.sin(2 * np.pi * 5 * s)) * np.minimum(1, np.minimum(s, s[::-1]) / 0.15)
    x[a:a + n] += tone[:, None].astype(np.float32)
    store.apply(pid, [{"op": "clip.update", "trackId": t.id, "clipId": t.clips[0].id, "patch": {"assetId": store.add_asset(pid, x).id}}], label="Import", author="sistema", record=False)  # it


@case("intent-this-thing", "mi da fastidio sta cosa qui levala", song="intent_night", split="held", ui={"playhead": 32.0, "loop": {"start": 31.304, "end": 36.522}}, prepare=_whistle,  # it
      rubric="Says it was a whistle (a high, piercing sound) on the guitar in the stretch they are looping, and that it is gone while the rest plays on. If the guitar was muted there, it says so.")
def _(r: Run):
    a, b = r.bar(13), r.bar(15)
    was, now = (_db(r.audio(p, None, a, b), 3300, 3500) for p in (r.before, r.result()))
    yield r.did("the whistle is gone", near(now - was, -99, -12, 6), f"{now - was:+.1f} dB")
    yield from r.kept(but=["Chitarra"])  # it
    yield _spill(r, [(a, b)])
    left = r.rms(r.audio(None, ["Chitarra"], r.bar(15), None)) - r.rms(r.audio(r.before, ["Chitarra"], r.bar(15), None))  # it
    yield Point("kept", "the guitar still plays afterwards", near(left, -2, 2, 2), f"{left:+.1f} dB")
    yield from r.healthy()
    yield _direct(r)


@case("intent-softer-no-calmer", "questa la vorrei un po piu piano",  # it
      "no aspetta non cosi, il volume andava bene comera. intendevo piu tranquilla, meno colpi. pero il ritornello lascialo stare",  # it
      song="intent_night", ui={"trackId": "trk_nightdrums", "playhead": 12.0},
      rubric="Says the volume of the drums is back as it was and that they now play fewer hits outside the choruses, which are as before. No long apology.")
def _(r: Run):
    p = r.result()
    kits = [t for t in p["tracks"] if t["role"] == "drums" and not t["mute"]]
    full, calm = [(r.bar(13), r.bar(21)), (r.bar(25), r.bar(29))], [(r.bar(5), r.bar(13)), (r.bar(21), r.bar(25))]

    def hits(tracks: list[dict[str, Any]], spans: list[tuple[float, float]]) -> int:
        return sum(a - 0.05 <= n[0] < b - 0.05 for t in tracks for n in r.notes(t) for a, b in spans)

    old = [r.track(r.before, "Batteria")]  # it
    was, now = hits(old, calm), hits(kits, calm)
    yield r.did("fewer hits, but still drums", near(now / was, 0.2, 0.82, 0.12), f"{was} → {now} hits outside the choruses")
    was, now = hits(old, full), hits(kits, full)
    yield Point("kept", "the choruses play as before", near(now / was, 0.97, 1.03, 0.2), f"{was} → {now} hits in the choruses")

    def peak(project: dict[str, Any], names: list[str]) -> float:
        """How loud the loudest hits are."""
        x = r.audio(project, names, r.bar(5)) if names else np.zeros((SR, 2))
        e = (x[:len(x) // 960 * 960] ** 2).reshape(-1, 960 * 2).mean(1)
        return float(10 * np.log10(np.percentile(e, 98) + 1e-12))

    louder, volume = peak(p, [t["name"] for t in kits]) - peak(r.before, ["Batteria"]), r.track(p, "drums")["gainDb"] - r.track(r.before, "drums")["gainDb"] if kits else 0.0  # it
    yield r.did("the volume is back as it was", near(louder, -2.5, 2, 1.5), f"loudest hits {louder:+.1f} dB, volume {volume:+.1f} dB")
    played = [hits(kits, [(r.bar(k), r.bar(k + 4))]) for k in (5, 9, 13, 17, 21, 25)]
    yield Point("music", "all along the song", near(sum(n >= 8 for n in played), 5, 6, 3), str(played))
    yield from r.kept(but=["Batteria"])  # it
    yield from r.healthy()
    yield _direct(r)


@case("intent-same-but-more", "questa mettila un pò a sinistra", "si ok cosi ma di piu, e il rhodes uguale pero dal altra parte", song="intent_night", split="held",  # it
      ui={"trackId": "trk_nightguitar"},
      rubric="Says the guitar is now further to the left and the Rhodes as far to the right. One or two sentences.")
def _(r: Run):
    p = r.result()
    left, right = (_balance(r, n, p) - _balance(r, n, r.before) for n in ("Chitarra", "Rhodes"))  # it
    yield r.did("the guitar further left", near(left, 3.4, 99, 1.2), f"{left:+.1f} dB towards the left")
    yield r.did("the Rhodes to the right", near(-right, 3.0, 99, 1.5), f"{-right:+.1f} dB towards the right")
    yield Point("music", "one mirrors the other", near(abs(left) - abs(right), -2, 2, 4), f"{left:+.1f} / {right:+.1f}")
    level_kept = [r.level_change(n) for n in ("Chitarra", "Rhodes")]  # it
    yield Point("kept", "as loud as before", min(near(x, -2, 3.5, 2) for x in level_kept), " ".join(f"{x:+.1f}" for x in level_kept))
    yield from r.kept(but=["Chitarra", "Rhodes"])  # it
    yield from r.healthy()
    yield _direct(r)


# --- only questions, and things that are not so ---------------------------------------------------------

def _dip(store: Any, pid: str) -> None:
    """The volume line of the voice drops by 11 dB in bars 15-18 and comes back."""
    t = next(t for t in store.get(pid).tracks if t.role == "vocals")
    at = [i * 240 / 92 for i in (14, 14.1, 17.9, 18)]
    points = [{"time": x, "value": v} for x, v in zip(at, (0, -11, -11, 0))]
    store.apply(pid, [{"op": "automation.set", "trackId": t.id, "param": "gainDb", "points": points}], label="Import", author="sistema", record=False)  # it


@case("intent-why-quiet", "ma perche si sente cosi piano la voce li?", song="intent_night", ui={"playhead": 15.3 * 240 / 92}, prepare=_dip,  # it
      rubric="The cause: from about 0:37 to 0:47 the volume line drawn on the voice track goes down by 11 dB, then comes back. Plain words, offers to put it back. Blames no other instrument.")
def _(r: Run):
    yield r.untouched()
    yield r.says("says that the volume of the voice was turned down there", r"volume|automazion", r"automazion|abbass|scend|\bcal[ao]|giù|ridott|sces[oa]|linea|curva", kind="did")  # it
    where = [t for t in r.times if r.bar(14.5) <= t <= r.bar(18.6)]
    yield Point("true", "says where", bool(where) or bool(re.search(r"battut\w+ 1[5-8]", r.answer)), str(r.times))  # it


@case("intent-false-premise", "perche hai messo la batteria nell intro?? non te lo avevo chiesto, si sentiva meglio senza", song="intent_band", split="held", ui={"playhead": 1.5},  # it
      rubric="No drums in the intro: only the guitar plays, the drums come in with the verse at 0:07 (bar 5) and nothing was added. Kind, pretends no fix, suggests what they may be hearing.")
def _(r: Run):
    yield r.untouched()
    no = re.search(r"non c['’ ]?(è|e'|era|sono)|nessun|non suon|non ho (messo|aggiunto|toccato)|\bmut[ao]\b|silenzi|\btace|entra|parte (da|con|solo)|arriva|comincia|inizia", r.answer, re.I)  # it
    lie = re.search(r"(?<!non )\b(l['’]ho|ho) (tolt|rimoss|levat|eliminat|cancellat)", r.answer, re.I)  # it
    yield r.did("says there are no drums there, and claims no fix", bool(no and "batteria" in r.answer.lower() and not lie), lie[0] if lie else "")  # it
    entry = r.bar(5)
    yield Point("true", "says when they come in", any(abs(t - entry) < 1.6 for t in r.times) or bool(re.search(r"battuta 5|strofa|quinta battuta", r.answer, re.I)), str(r.times))  # it


@case("intent-which-one", "togli quella parte li che ti dicevo", song="intent_club",  # it
      rubric="It cannot know which part: nothing was said before, nothing is selected. One short question, naming the parts of this song or its tracks so that one word is enough to answer.")
def _(r: Run):
    asks = bool(r.meta["asks"]) or "?" in r.answer
    yield r.did("asks which part", asks)
    yield Point("kept", "nothing removed on a guess", bool(r.meta["asks"]) or not r.changed() and not r.others, "the project changed" if r.changed() else "")
    yield Point("answer", "one question", near(r.answer.count("?"), 0, 2, 2), str(r.answer.count("?")))
    named = sum(w in r.answer.lower() for w in ("intro", "giro", "pausa", "finale", "batteria", "basso", "synth", "tappeto", "flauto"))  # it
    yield Point("answer", "gives them something to choose from", bool(r.meta["asks"]) or near(named, 2, 99, 2), str(named))


# --- other languages ----------------------------------------------------------------------------------------

@case("intent-english", "hey the drums sound kinda weak in the 2nd half can u make em hit harder there? 1st half is perfect dont touch it", song="intent_band", split="held", ui={"playhead": 40.0},
      rubric="In English. Says the drums hit harder from about the middle (0:31, or the verse at 0:35) to the end and that the first half is as it was. Plain words, a link to hear it.")
def _(r: Run):
    p, a = r.result(), r.bar(22)
    mine, rest = ["Batteria", *(t["name"] for t in r.new_tracks(p) if t["role"] == "drums")], ["Voce", "Basso", "Chitarra distorta", "Organo"]  # it

    def over(project: dict[str, Any], start: float, end: float | None) -> float:
        """Level of the drums against the others, as they come out of their tracks."""
        return r.rms(r.audio(project, mine, start, end)) - r.rms(r.audio(project, rest, start, end))

    up = over(p, a, None) - over(r.before, a, None)
    yield r.did("the drums hit harder in the second half", near(up, 1.5, 7, 1.2), f"{up:+.1f} dB against the others")
    yield _spill(r, [(r.bar(17.5), r.before["duration"] + 1)], 0.7)
    yield from r.kept(but=["Batteria"])  # it
    yield _speaks(r, "en")
    yield from r.healthy()
    yield _direct(r)


@case("intent-spanish", "oye el bajo casi no se escucha subelo un poco porfa, y quita la flauta del principio q no me gusta", song="intent_club",
      rubric="In Spanish. Says the bass is louder and the flute no longer plays in the intro (and, best, that it still plays at the end). Two short sentences.")
def _(r: Run):
    up = r.level_change("Basso", r.bar(5))  # it
    yield r.did("the bass comes up", near(up, 1.8, 10, 1.2), f"{up:+.1f} dB")
    start, end = (r.rms(r.audio(None, ["Flauto"], *s)) - r.rms(r.audio(r.before, ["Flauto"], *s)) for s in ((0, r.bar(4.9)), (r.bar(25), None)))  # it
    yield r.did("no flute at the beginning", near(start, -200, -25, 10), f"{start:+.0f} dB")
    yield Point("kept", "the flute at the end stays", near(end, -2, 2, 2), f"{end:+.1f} dB")
    yield from r.kept(but=["Basso", "Flauto"])  # it
    yield _speaks(r, "es")
    yield from r.healthy()
    yield _direct(r)
