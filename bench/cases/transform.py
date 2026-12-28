"""Bigger changes: speed and key, another beat, chopped vocals, variants, two songs in one, tools made to be used again, saved parts, files.

Results are looked for in the sound, wherever Claude put them. `find` recognises a stretch of one recording inside another even if slower, higher or filtered."""
import json

import numpy as np

from ..kit import SR, Point, Run, case, near
from ..songs import drums, fit, grid, level, play, song, spoken, track

# --- the songs ------------------------------------------------------------------------------

ROOTS = {"C": 0, "C#": 1, "D": 2, "Eb": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "Ab": 8, "A": 9, "Bb": 10, "B": 11}


def band(name, key, bpm, plan, prog, lines, kit, pattern, bass, keys, extra, tune=0.0, riff=False, friends=()):
    """plan: (bars, label). lines: (bar, text), bars from 1. `extra` plays in the choruses. riff: the intro is a figure of single notes on `keys`."""
    bar, at, sections = 240 / bpm, 0, []
    for n, label in plan:
        sections.append((at, at + n, label))
        at += n
    where = [label for a, z, label in sections for _ in range(a, z)]
    secs, low, chords, high = at * bar, [], [], []
    for b, label in enumerate(where):
        t0, chord = b * bar, prog[b % len(prog)]
        root = ROOTS[chord.rstrip("m")]
        tones = sorted(48 + (root + i) % 12 + (12 if (root + i) % 12 < 7 else 0) for i in (0, 3 if chord.endswith("m") else 4, 7))
        big = label == "Ritornello"  # it
        if label != "Intro":
            low += [(t0 + k * bar / 8, bar / 9 if big else bar / 5, 28 + (root - 4) % 12, 0.8) for k in ((0, 2, 3, 4, 6, 7) if big else (0, 3, 4))]
        if riff and label == "Intro":
            chords += [(t0 + k * bar / 8, bar / 7, p, 0.7) for k, p in enumerate((*tones, tones[0] + 12, tones[2], tones[1], tones[2], tones[1] + 12))]
        else:
            chords += [(t0 + k * bar / 8, bar / 5, p, 0.6) for k in ((0, 3, 6) if big else (0, 4)) for p in tones]
        if big:
            high += [(t0 + k * bar / 4, bar / 4, tones[i] + 12, 0.6) for k, i in enumerate((2, 1, 0, 1))]
    fills = {a - 1: {38: "....x.......xxxx"} for a, _, label in sections if a and label == "Ritornello"}  # it
    hits = drums(at, bar / 4, pattern, fills=fills, silent={b for b, label in enumerate(where) if label == "Intro"})
    voice, words, rows = spoken([((b - 1) * bar + 0.25, text) for b, text in lines], secs, semitones=tune)
    return {**grid(bpm, at, prog, sections), "name": name, "key": key, "words": words, "lines": rows, "friends": list(friends),
            "truth": {"lines": [[text, words[a]["start"], words[z]["end"]] for (_, text), (a, z) in zip(lines, rows)]},
            "tracks": [track("Voce", "vocals", level(voice, -19)), track("Batteria", "drums", level(play(kit, hits, secs), -20)),  # it
                       track("Basso", "bass", level(play(bass, low, secs), -21)),  # it
                       track(*(("Chitarra", "guitar") if "guitar" in keys else ("Tastiere", "keys")), level(play(keys, chords, secs), -24)),  # it
                       track("Altro", "other", level(fit(play(extra, high, secs), secs), -28))]}  # it


@song
def transform_neon():
    """110 bpm, F# minor, 40 bars (87 s): synth pop. Intro 1-4, verse 5-12, chorus 13-20, verse 21-28, chorus 29-36, outro 37-40."""
    return band("Sotto il neon", "F# minor", 110.0, [(4, "Intro"), (8, "Strofa"), (8, "Ritornello"), (8, "Strofa"), (8, "Ritornello"), (4, "Finale")], ["F#m", "D", "A", "E"],  # it
                [(5, "la città si accende da sola"), (7, "io cammino contro il vento"), (9, "ho una moneta nella tasca"), (11, "e nessuno che mi chiama"),  # it
                 (13, "resta sotto il neon con me"), (15, "finché la pioggia non smette"), (17, "resta sotto il neon con me"), (19, "domani è troppo lontano"),  # it
                 (21, "i taxi passano vuoti"), (23, "la vetrina mi somiglia"), (25, "conto i passi fino a casa"), (27, "e poi torno sempre da te sempre da te solo da te"),  # it
                 (29, "resta sotto il neon con me"), (31, "finché la pioggia non smette"), (33, "resta sotto il neon con me"), (35, "domani è troppo lontano")],  # it
                "drums.909", {36: "x...x...x...x...", 38: "....x.......x...", 42: "..x...x...x...x."}, "bass.analog", "synth.poly", "pluck.soft", friends=["transform_tram"])


@song
def transform_tram():
    """98 bpm, G minor, 28 bars (69 s): soul with electric piano, straight drums. Intro 1-4, verse 5-12, chorus 13-20, verse 21-24, chorus 25-28."""
    return band("Ultimo tram", "G minor", 98.0, [(4, "Intro"), (8, "Strofa"), (8, "Ritornello"), (4, "Strofa"), (4, "Ritornello")], ["Gm", "Eb", "Bb", "F"],  # it
                [(5, "ho perso l'ultimo tram"), (7, "il cielo sembra di carta"), (9, "tu dormi già da un pezzo"), (11, "e io parlo coi lampioni"),  # it
                 (13, "portami dove finisce il giorno"), (15, "dove non serve parlare"), (17, "portami dove finisce il giorno"), (19, "e lasciami lì a guardare"),  # it
                 (21, "le scarpe piene di sabbia"), (23, "la chitarra senza corde"), (25, "portami dove finisce il giorno"), (27, "e lasciami lì a guardare")],  # it
                "drums.standard", {36: "x.......x.......", 38: "....x.......x...", 42: "x.o.x.o.x.o.x.o."}, "bass.electric.finger", "keys.rhodes", "strings.ensemble", tune=-3)


@song
def transform_glass():
    """84 bpm, E minor, 24 bars (69 s): slow, lo-fi, with a guitar figure alone in the intro 1-4. Verse 5-12, chorus 13-20, outro 21-24."""
    return band("Vetro", "E minor", 84.0, [(4, "Intro"), (8, "Strofa"), (8, "Ritornello"), (4, "Finale")], ["Em", "C", "G", "D"],  # it
                [(5, "hai lasciato la tazza sul tavolo"), (7, "e la finestra socchiusa"), (9, "fuori passa un camion lento"), (11, "dentro non si muove niente"),  # it
                 (13, "siamo fatti di vetro sottile"), (15, "ci vediamo attraverso"), (17, "siamo fatti di vetro sottile"), (19, "e basta un soffio di vento")],  # it
                "drums.lofi", {36: "x.....x...x.....", 38: "....x.......x...", 42: "x.o.x.o.x.o.x.o."}, "bass.upright", "guitar.classical", "strings.ensemble.slow",
                tune=-2, riff=True, friends=["transform_salt"])


@song
def transform_salt():
    """92 bpm, A major, 28 bars (73 s): bright, clean guitar. Intro 1-4, verse 5-12, chorus 13-20, verse 21-24, chorus 25-28."""
    return band("Sale", "A major", 92.0, [(4, "Intro"), (8, "Strofa"), (8, "Ritornello"), (4, "Strofa"), (4, "Ritornello")], ["A", "E", "F#m", "D"],  # it
                [(5, "abbiamo i capelli di sale"), (7, "e le tasche piene di sole"), (9, "la barca non parte mai"), (11, "ma noi restiamo a guardare"),  # it
                 (13, "corri che arriva l'estate"), (15, "corri e non voltarti più"), (17, "corri che arriva l'estate"), (19, "l'acqua è tutta per noi"),  # it
                 (21, "mio fratello ride forte"), (23, "la radio prende a metà"), (25, "corri che arriva l'estate"), (27, "l'acqua è tutta per noi")],  # it
                "drums.room", {36: "x.....x.x.......", 38: "....x.......x...", 42: "x.x.x.x.x.x.x.x."}, "bass.electric.picked", "guitar.electric.clean", "piano.upright", tune=1)


# --- finding things in the sound --------------------------------------------------------------

def on(p, want=lambda t: True):
    """Tracks that are heard."""
    solo = any(t["solo"] for t in p["tracks"])
    return [t for t in p["tracks"] if t["clips"] and not t["mute"] and (t["solo"] or not solo) and want(t)]


def sings(t):
    return t["role"] == "vocals" or any(w in t["name"].lower() for w in ("voce", "voci", "vocal"))  # it


def mix(p, want=lambda t: True, start=0.0, end=None):
    """What the chosen tracks play, without the master; silence where the project is over."""
    from plak.core import mixdown
    from plak.core.models import Project

    end = p["duration"] if end is None else end
    ids, stop = [t["id"] for t in on(p, want)], min(end, p["duration"])
    x = mixdown.render(Project.model_validate(p), max(0.0, start), stop, track_ids=ids, apply_master=False) if ids and stop > max(0.0, start) else np.zeros((1, 2), np.float32)
    return fit(np.concatenate([np.zeros((round(max(0.0, -start) * SR), 2), np.float32), x]), end - start)


def backing(t):
    return not sings(t)


def shape(x, hop=480):
    """Level of 20 bands every 10 ms, in dB, at most 45 under the loudest."""
    from scipy.signal import stft

    f, _, z = stft(x.mean(1), SR, nperseg=1536, noverlap=1536 - hop, boundary="even")
    edges = np.geomspace(120, 7000, 21)
    p = np.array([(np.abs(z[(f >= a) & (f < b + 1e-9)]) ** 2).sum(0) if ((f >= a) & (f < b)).any() else np.abs(z[np.argmin(abs(f - a))]) ** 2 for a, b in zip(edges, edges[1:])])
    db = 10 * np.log10(p + 1e-12)
    return np.maximum(db, max(db.max() - 45, -75))


def find(ref, x, ratios=(1.0,)):
    """Where `ref` is heard in `x`: (likeness 0-1, second, how much longer it has become)."""
    from scipy.signal import fftconvolve

    a, b, best = shape(ref), shape(x), (0.0, 0.0, 1.0)
    for ratio in ratios:
        n = round(a.shape[1] * ratio)
        if n < 20 or n > b.shape[1]:
            continue
        r = np.array([np.interp(np.linspace(0, len(row) - 1, n), np.arange(len(row)), row) for row in a])
        r -= r.mean(1, keepdims=True)
        total = np.cumsum(np.pad(b, ((0, 0), (1, 0))), 1)
        square = np.cumsum(np.pad(b ** 2, ((0, 0), (1, 0))), 1)
        spread = ((square[:, n:] - square[:, :-n]) - (total[:, n:] - total[:, :-n]) ** 2 / n).sum(0)
        like = fftconvolve(b, r[:, ::-1], "valid", axes=1).sum(0) / np.sqrt((r ** 2).sum() * (np.maximum(spread, 0) + 20 * n))
        k = int(np.argmax(like))
        if like[k] > best[0]:
            best = (float(like[k]), k / 100, ratio)
    return best


def line(r, p, i, song=None):
    """The i-th sung line of a song as it was, from the first word to the last: (sound, start, end)."""
    _, a, b = (json.loads((r.home / f"{song}.truth.json").read_text()) if song else r.truth)["lines"][i]
    return mix(p, sings, a, b), a, b


def tone(x):
    """Middle pitch of a voice, in semitones."""
    n, out = 2400, []
    y = x.mean(1)
    loud = np.sqrt(np.mean(y ** 2))
    for k in range(0, len(y) - 2 * n, n // 2):
        w = y[k:k + 2 * n]
        if np.sqrt(np.mean(w ** 2)) < loud * 0.5:
            continue
        c = np.fft.irfft(np.abs(np.fft.rfft(w * np.hanning(2 * n), 4 * n)) ** 2)
        lag = SR // 450 + int(np.argmax(c[SR // 450:SR // 70]))
        if c[lag] > 0.45 * c[0]:
            out.append(12 * np.log2(SR / lag))
    return float(np.median(out)) if out else float("nan")


def shift(a, b):
    """How many semitones higher `b` plays than `a`: the same music, whatever the speed."""
    from scipy.signal import welch

    at, rows = np.arange(0, 60, 0.1), []
    for x in (a, b):
        f, p = welch(x.mean(1), SR, nperseg=32768)
        y = np.interp(80 * 2 ** (at / 12), f, 10 * np.log10(p + 1e-14))
        y -= np.convolve(np.pad(y, 30, "edge"), np.ones(61) / 61, "valid")
        rows.append(y)
    like = {k: np.corrcoef(rows[0][max(0, -k):len(at) - max(0, k)], rows[1][max(0, k):len(at) - max(0, -k)])[0, 1] for k in range(-130, 131)}
    return max(like, key=like.get) / 10


def differs(a, b):
    """dB of the difference between two recordings, under the first."""
    n = min(len(a), len(b))
    return float(10 * np.log10((np.sum((a[:n] - b[:n]) ** 2) + 1e-9) / (np.sum(a[:n] ** 2) + 1e-9)))


def left(ref, x):
    """dB at which `ref`, exactly in place, is still inside `x`."""
    n = min(len(ref), len(x))
    return float(20 * np.log10(abs(np.sum(ref[:n] * x[:n])) / (np.sum(ref[:n] ** 2) + 1e-9) + 1e-6))


def loud(x, hop=480):
    """dB every 10 ms."""
    n = len(x) // hop
    return 10 * np.log10((x[:n * hop] ** 2).reshape(n, -1).mean(1) + 1e-9)


def friend(r, id):
    """Another song that was in the home from the start: (before, now)."""
    f = f"projects/{id}/project.json"
    was = json.loads((r.dir.parents[2] / "songs" / r.case.song / f).read_text())
    return was, json.loads((r.home / f).read_text()) if r.tools else was


def made(r, pattern):
    """Files left in the home, oldest first; with no tools used there can be none (`--null`)."""
    return sorted(r.home.glob(pattern), key=lambda f: f.stat().st_mtime) if r.tools else []


def linked(r, p, start, end):
    """A link in the answer opens the right song at the right spot."""
    ok = any(k["start"] is not None and k["project"] in ("", p["id"]) and k["start"] <= end and (k["end"] or k["start"]) >= start for k in r.links)
    return Point("answer", "a link to hear it", float(ok), f"{len(r.links)} links")


def tracks_of(p):
    return json.dumps([p["bpm"], p["key"], [{k: v for k, v in t.items() if k != "color"} for t in p["tracks"]]], sort_keys=True)


def intact(name, was, now):
    return Point("kept", name, float(tracks_of(was) == tracks_of(now)), "" if tracks_of(was) == tracks_of(now) else "changed")


def lines_in(r, p, lines, ratios=(1.0,), song=None, src=None):
    """Looks for sung lines in the voices of p: rows of (likeness, start, ratio, start as it was, length as it was, sound as it was)."""
    x, rows = mix(p, sings), []
    for i in lines:
        ref, a, b = line(r, src or r.before, i, song)
        rows.append((*find(ref, x, ratios), a, b - a, ref))
    return rows


def there(rows):
    """Share of the lines that are recognised, 0-1."""
    return float(np.mean([near(w[0], 0.62, 1, 0.12) for w in rows]))


def said(rows):
    return " ".join(f"{w[0]:.2f}@{w[1]:.1f}" for w in rows)


def whole(p, row, end):
    """The first or last 0.25 s of a line keep the weight they had in it: dB lost."""
    like, at, ratio, _, size, ref = row
    now, n = mix(p, sings, at, at + size * ratio), round(0.25 * SR)
    m = round(n * ratio)
    cut = (lambda x, k: x[-k:]) if end else (lambda x, k: x[:k])
    return (Run.rms(cut(ref, n)) - Run.rms(ref)) - (Run.rms(cut(now, m)) - Run.rms(now))


def in_scale(x, key):
    """Share of the sound between 100 and 1500 Hz that falls on the notes of the key."""
    from scipy.signal import welch

    f, p = welch(x.mean(1), SR, nperseg=32768)
    w = (f > 100) & (f < 1500)
    note = 12 * np.log2(f[w] / 440) + 69
    root, scale = ROOTS[key.split()[0]], (0, 2, 3, 5, 7, 8, 10, 11) if "min" in key else (0, 2, 4, 5, 7, 9, 11)
    ok = np.isin((np.round(note) - root) % 12, scale)
    return float(p[w][ok].sum() / (p[w].sum() + 1e-12))


# --- the cases --------------------------------------------------------------------------------

@case("transform-slow-low", "falla piu lenta e piu bassa, tipo triste, pero non rovinarla che la voce si deve capire", song="transform_neon",  # it
      rubric="Says the song is now slower and lower, by how much in plain words, that voice and backing moved together; may offer a bit more or less. No technical terms.")
def _(r: Run):
    p = r.result()
    rows = lines_in(r, p, (0, 2, 3, 8, 9), np.arange(0.9, 1.8, 0.02))
    ratio = float(np.polyfit([w[3] for w in rows], [w[1] for w in rows], 1)[0])
    late = max(abs(w[1] - np.polyval(np.polyfit([v[3] for v in rows], [v[1] for v in rows], 1), w[3])) for w in rows)
    yield r.did("slower, not a crawl", near(ratio, 1.07, 1.4, 0.06), f"{ratio:.2f} times as long")
    music = lambda t: not sings(t) and t["role"] != "drums"
    low = shift(mix(r.before, music), mix(p, music))
    yield r.did("lower, not a monster", near(low, -6, -0.9, 0.8), f"{low:+.1f} semitones")
    voice = float(np.median([tone(mix(p, sings, w[1], w[1] + w[4] * w[2])) - tone(w[5]) for w in rows]))
    yield r.did("voice still clear, line by line", there(rows), said(rows))
    yield Point("kept", "voice in time with the drums", near(max(late, _drift(r, p, rows, ratio)), 0, 0.06, 0.1), f"{max(late, _drift(r, p, rows, ratio)):.2f} s")
    yield Point("kept", "every instrument still plays", 1 - len(gone := [t["name"] for t in r.before["tracks"] if not any(n["name"] == t["name"] for n in on(p))]) / 2, ", ".join(gone))
    yield Point("music", "voice and instruments lowered together", near(voice - low, -0.7, 0.7, 1.5), f"voice {voice:+.1f}, instruments {low:+.1f}")
    yield from r.healthy()


def _drift(r, p, rows, ratio):
    """Seconds between where the voice is and where it should be over the drums."""
    a = rows[1][3]
    at = find(mix(r.before, lambda t: t["role"] == "drums", a, a + 6), mix(p, lambda t: t["role"] == "drums"), (ratio,))
    bar = 240 / r.before["bpm"] * ratio             # the pattern is the same every bar
    off = (rows[1][1] - at[1]) % bar
    return min(off, bar - off) if at[0] > 0.5 else 1.0


@case("transform-new-beat", "la base è vecchia rifammela reggaeton. la voce lasciala cosi com'è", song="transform_tram", creative=True, cap=600,  # it
      rubric="Says the old backing was replaced by a reggaeton one, the voice was not touched, and gives a link to a spot to listen to.")
def _(r: Run):
    p = r.result()
    rows = lines_in(r, p, (0, 1, 2, 3, 8, 9), np.arange(0.86, 1.16, 0.02))
    fit_ = np.polyfit([w[3] for w in rows], [w[1] for w in rows], 1)
    ratio, moved = float(fit_[0]), float(fit_[1])
    yield Point("kept", "every line still sung", there(rows), said(rows))
    yield Point("kept", "voice at the same speed", near(ratio, 0.97, 1.03, 0.04), f"{ratio:.3f}")
    old = max(left(mix(r.before, lambda t: t["role"] == "drums"), mix(p, backing)), left(mix(r.before, lambda t: t["role"] == "bass"), mix(p, backing)))
    yield r.did("old drums and bass gone", near(old, -99, -12, 6), f"{old:.0f} dB")
    kit = ("drums", "kick", "snare", "toms", "hihat", "cymbals")
    x = mix(p, lambda t: t["role"] in kit) if on(p, lambda t: t["role"] in kit) else mix(p, backing)
    hit = _sixteenths(x, [moved + d * ratio for d in r.before["downbeats"][4:]], 60 / p["bpm"] / 4)
    dembow = float(np.mean(hit[[3, 11]]) - np.mean(hit[[1, 5, 9, 13]]))
    yield r.did("reggaeton beat (tum-ca-tum-ca, off the beat)", near(dembow, 3, 90, 4), f"{dembow:+.1f} dB")
    under = [np.median(loud(mix(p, backing, w[1], w[1] + w[4]))) for w in rows]
    yield r.did("the new backing plays under the whole voice", float(np.mean([u > -45 for u in under])), " ".join(f"{u:.0f}" for u in under))
    down = float(np.mean(hit[[0, 4, 8, 12]]) - np.mean(hit[[1, 5, 9, 13]]))
    yield Point("music", "beats fall on the voice's beats", near(down, 3, 90, 5), f"{down:+.1f} dB")
    own = in_scale(mix(p, lambda t: backing(t) and t["role"] not in kit), r.before["key"])
    yield Point("music", "backing in the key of the voice", near(own, 0.85, 1, 0.15), f"{own:.0%}")
    yield linked(r, p, 0, p["duration"])
    yield from r.healthy()


def _sixteenths(x, downs, step):
    """dB of the hits on each sixteenth of the bar, over 250 Hz, averaged over the bars."""
    from scipy.signal import butter, sosfilt

    y = loud(sosfilt(butter(4, 250, "high", fs=SR, output="sos"), x, axis=0))
    rows = [[y[max(0, k - 1):k + 5].max() if 0 <= (k := round((d + i * step) * 100)) < len(y) - 6 else -90 for i in range(16)] for d in downs]
    return np.median(rows, 0)


@case("transform-chopped-voice", "prima dell'ultimo ritornello mettici un pezzo con solo la voce che si interrompe tante volte, poi riparte tutto", song="transform_neon",  # it
      rubric="Says that right before the last chorus only the voice is left, cut many times in rhythm, then everything starts again; gives a link to that spot.")
def _(r: Run):
    p, bar = r.result(), 240 / r.before["bpm"]
    more = p["duration"] - r.before["duration"]       # bars may have been added for it
    was_at = 28 * bar
    at = was_at + more
    v, b = (loud(mix(p, w, at - 4 * bar, at)) for w in (sings, backing))
    alone = b < np.median(loud(mix(r.before, backing, was_at - 4 * bar, was_at))) - 25
    yield r.did("only the voice for a while", near(alone.mean() * 4 * bar, 1.3, 8.8, 0.9), f"{alone.mean() * 4 * bar:.1f} s without backing")
    only = np.where(alone, v, -90)
    starts = _starts(only)
    natural = len(_starts(loud(mix(r.before, sings, was_at - 2 * bar, was_at))))
    yield r.did("the voice breaks off many times", near(len(starts) - natural, 3, 99, 3), f"{len(starts)} pieces, it had {natural}")
    back = Run.rms(mix(p, backing, at, at + bar)) - Run.rms(mix(r.before, backing, was_at, was_at + bar))
    yield r.did("everything starts again on the chorus", near(back, -3, 5, 4), f"{back:+.1f} dB")
    head, tail = differs(mix(r.before, end=was_at - 4 * bar), mix(p, end=was_at - 4 * bar)), differs(mix(r.before, start=was_at + bar), mix(p, start=at + bar, end=p["duration"]))
    yield Point("kept", "the song before it is the same", near(head, -199, -20, 12), f"{head:.0f} dB")
    yield Point("kept", "the song after it is the same", near(tail, -199, -20, 12), f"{tail:.0f} dB")
    ends = [len(only) - i for i in _starts(only[::-1])]      # a gate shows in where the sound opens or in where it closes: a word may begin a little later
    on_grid = max(np.mean([abs((s / 100 + g / 2) % g - g / 2) < 0.028 for s in rows]) if rows else 0 for g in (bar / 16, bar / 12) for rows in (starts, ends))
    yield Point("music", "cuts in rhythm", near(on_grid, 0.75, 1, 0.4), f"{on_grid:.0%} on the beat grid")
    yield linked(r, p, at - 4 * bar, at + bar)
    yield from r.healthy()


def _starts(level_):
    """Where a sound starts after at least 40 ms of near silence, in hundredths. A voice as it was has few."""
    up = level_ > max(level_.max() - 34, -60)
    out, quiet = [], 9
    for i, u in enumerate(up):
        if u and quiet >= 4:
            out.append(i)
        quiet = 0 if u else quiet + 1
    return out


@case("transform-join-words", "fammi un pezzo nuovo: parte questa fino a \"conto i passi fino a casa\" e subito dopo attacca \"ho perso l'ultimo tram\" di Ultimo tram e va avanti con quella",  # it
      song="transform_neon", creative=True, cap=600, rubric="Says a new song was made, that after the first words the others come in, with a link to the join; the two originals are untouched.")
def _(r: Run):
    p, tram = r.result(), "prj_transform_tram"
    was, now = friend(r, tram)
    speeds = np.arange(0.8, 1.3, 0.02)
    first, second = lines_in(r, p, (0, 5, 8, 10), speeds), lines_in(r, p, (0, 1, 2, 3), speeds, tram, was)
    end, start = first[3][1] + first[3][4] * first[3][2], second[0][1]
    yield r.did("this song up to those words", there(first), said(first))
    yield r.did("then the other one, and it goes on", there(second) * (np.all(np.diff([w[1] for w in second]) > 0)), said(second))
    yield r.did("right after", near(start - end, -0.1, 2.6, 1.5), f"{start - end:+.2f} s")
    cut = max(whole(p, first[3], True), whole(p, second[0], False))
    yield r.did("no word cut at the join", near(cut, -99, 5, 6), f"{cut:.1f} dB lost")
    extra = find(line(r, r.before, 11)[0], mix(p, sings, end, end + 12), speeds)
    yield r.did("the first singer stops there", near(extra[0], 0, 0.6, 0.12), f"{extra[0]:.2f}")
    yield intact("this song as it was", r.before, r.after)
    yield intact("the other song as it was", was, now)
    a = second[2][3] - 1
    base = find(mix(was, backing, a, a + 8), mix(p, backing, second[2][1] - 4, second[2][1] + 12), (second[2][2], *speeds))
    off = base[1] - 4 + base[2]
    yield Point("music", "the second voice on its own backing, in time", min(near(base[0], 0.72, 1, 0.08), near(abs(off), 0, 0.06, 0.15)), f"{base[0]:.2f}, {off:+.2f} s")
    hole = np.convolve(loud(mix(p, start=end - 2, end=max(start, end) + 4)), np.ones(40) / 40, "valid").min()
    yield Point("music", "no hole at the join", near(hole, -42, 99, 12), f"{hole:.0f} dB")
    yield linked(r, p, end - 5, start + 5)
    yield from r.healthy()


@case("transform-own-tool", "mi serve un attrezzo da riusare: gli dico le battute e li tutto tranne la voce va come sott'acqua, poi torna normale di botto. usalo subito alle battute 9-12",  # it
      "bello! ora uguale alle battute 21-22", song="transform_tram", cap=600,  # it
      rubric="Second reply: says the same underwater effect is now on bars 21-22 too, with a link to hear it. Short.")
def _(r: Run):
    p, bar = r.result(), 240 / r.before["bpm"]
    for a, b in ((9, 12), (21, 22)):
        s, e = (a - 1) * bar, b * bar
        x, y = mix(r.before, backing, s + 0.6, e - 0.1), mix(p, backing, s + 0.6, e - 0.1)
        high, low = (_over(y, lo, hi) - _over(x, lo, hi) for lo, hi in ((2000, 16000), (40, 200)))
        yield r.did(f"bars {a}-{b} under water", min(near(high, -120, -10, 6), near(low, -9, 5, 6)), f"highs {high:+.0f} dB, lows {low:+.0f} dB")
        x, y = mix(r.before, backing, e, e + 1), mix(p, backing, e, e + 1)
        back = _over(y, 2000, 16000) - _over(x, 2000, 16000)
        yield r.did(f"open again at bar {b + 1}", near(back, -2.5, 3, 4), f"highs {back:+.1f} dB")
    tools = [f.parent.name for f in made(r, "attrezzi/*/attrezzo.py")]  # it
    yield r.did("a tool to use again is there", bool(tools), ", ".join(tools))
    v = differs(mix(r.before, sings), mix(p, sings, end=r.before["duration"]))
    yield Point("kept", "the voice as it was", near(v, -199, -20, 12), f"{v:.0f} dB")
    rest = max(differs(mix(r.before, start=a * bar, end=b * bar), mix(p, start=a * bar, end=b * bar)) for a, b in ((0, 7.5), (13, 19.5), (23, 28)))
    yield Point("kept", "the rest as it was", near(rest, -199, -18, 12), f"{rest:.0f} dB")
    yield linked(r, p, 20 * bar - 3, 22 * bar + 3)
    yield from r.healthy()


def _over(x, low, high):
    """dB of the sound between two frequencies."""
    from scipy.signal import welch

    f, p = welch(x.mean(1), SR, nperseg=8192)
    return float(10 * np.log10(p[(f >= low) & (f < high)].sum() + 1e-14))


@case("transform-key-version", "è troppo alta per me da cantare, fammi un altra versione in fa maggiore. questa lasciala stare", song="transform_salt", split="held",  # it
      rubric="Says there is another version in F major, lower than this one, and that this one was not touched. Says which version is open now.")
def _(r: Run):
    p = r.result()
    yield r.did("another version exists", bool(r.others), ", ".join(o["name"] for o in r.others.values()))
    music = lambda t: not sings(t) and t["role"] != "drums"
    low = shift(mix(r.before, music), mix(p, music))
    yield r.did("in F, lower", near(low, -4.2, -3.8, 0.5), f"{low:+.1f} semitones")
    rows = lines_in(r, p, (0, 1, 2, 3, 8, 9))
    if on(p, sings):        # the guide voice may be off: they are going to sing it
        voice = float(np.median([tone(mix(p, sings, w[1], w[1] + w[4])) - tone(w[5]) for w in rows]))
        yield r.did("the voice moved with it", near(voice, -4.6, -3.4, 1), f"{voice:+.1f} semitones")
        yield Point("kept", "every line in its place", there(rows) * near(max(abs(w[1] - w[3]) for w in rows), 0, 0.06, 0.1), said(rows))
    yield intact("this one as it was", r.before, r.after)
    yield Point("kept", "same speed and length", near(abs(p["duration"] - r.before["duration"]), 0, 0.5, 0.5) * (p["bpm"] == r.before["bpm"]), f"{p['bpm']:g} bpm, {p['duration']:.1f} s")
    kit = left(mix(r.before, lambda t: t["role"] == "drums"), mix(p, lambda t: t["role"] == "drums"))
    yield Point("music", "drums not lowered", near(kit, -3, 3, 6), f"{kit:+.1f} dB")
    yield Point("true", "the key shown is F major", float(p["key"].lower().startswith("f maj")), p["key"])
    yield from r.healthy()


@case("transform-mashup", "voglio sentire la voce di questa sopra la base di Sale, a tempo mi raccomando. fallo in un progetto nuovo",  # it
      song="transform_glass", split="held", creative=True, cap=600,
      rubric="Says a new song was made with this voice over the backing of Sale, adapted in speed and pitch, with a link to a spot to hear; the originals are untouched.")
def _(r: Run):
    p, salt = r.result(), "prj_transform_salt"
    was, now = friend(r, salt)
    speeds = np.arange(0.76, 1.2, 0.02)
    bar = 240 / was["bpm"]
    base = find(mix(was, backing, 8 * bar, 12 * bar), mix(p, backing), speeds)
    yield r.did("the backing is Sale's", near(base[0], 0.72, 1, 0.08), f"{base[0]:.2f}, {base[2]:.2f} times as long")
    rows = lines_in(r, p, (0, 1, 2, 3), speeds)
    yield r.did("the voice of this one, line by line", there(rows), said(rows))
    other = max(find(line(r, was, i, salt)[0], mix(p, sings), speeds)[0] for i in (0, 1))
    yield r.did("Sale's own voice is not there", near(other, 0, 0.6, 0.12), f"{other:.2f}")
    beat, own = bar / 4 * base[2], 60 / r.before["bpm"]
    wrong = [abs((w[1] - base[1]) / beat - w[3] / own - round((w[1] - base[1]) / beat - w[3] / own)) for w in rows]
    steps = abs((rows[3][1] - rows[0][1]) / beat - (rows[3][3] - rows[0][3]) / own)
    yield r.did("in time with the backing", min(near(max(wrong), 0, 0.17, 0.2), near(steps % 4, 0, 0.3, 0.5) if steps % 4 < 2 else near(4 - steps % 4, 0, 0.3, 0.5)), f"{max(wrong):.2f} beats off")
    yield intact("this song as it was", r.before, r.after)
    yield intact("Sale as it was", was, now)
    voice = float(np.median([tone(mix(p, sings, w[1], w[1] + w[4] * w[2])) - tone(w[5]) for w in rows]))
    music = lambda t: not sings(t) and t["role"] != "drums"
    moved = shift(mix(was, music), mix(p, music))
    far = min(abs((voice - moved - 2 + 6) % 12 - 6), 9)     # E minor goes with A major two semitones up
    yield Point("music", "voice in the key of the backing", near(far, 0, 0.7, 1.5), f"voice {voice:+.1f}, backing {moved:+.1f}")
    gap = np.mean([Run.rms(mix(p, sings, w[1], w[1] + w[4])) - Run.rms(mix(p, backing, w[1], w[1] + w[4])) for w in rows])
    yield Point("music", "the voice is heard over the backing", near(gap, -3, 9, 5), f"{gap:+.1f} dB")
    yield linked(r, p, 0, p["duration"])
    yield from r.healthy()


@case("transform-save-use", "il giro di chitarra all'inizio è bellissimo, salvamelo nei salvati", "ora usalo anche in Sale, all'inizio, che ci stia bene", song="transform_glass", split="held",  # it
      rubric="Second reply: says the guitar figure now plays at the start of Sale, adapted to its speed and key, with a link to hear it there.")
def _(r: Run):
    was, now = friend(r, "prj_transform_salt")
    yield r.did("it is among the saved ones", bool(made(r, "salvati/*/salvato.json")))  # it
    p = now if tracks_of(was) != tracks_of(now) or not r.others else r.result()
    bar, more = 240 / was["bpm"], p["duration"] - was["duration"]     # it may have been put before everything
    intro = 4 * bar + max(more, 0)
    new = mix(p, end=intro) - (fit(mix(was, end=4 * bar), intro) if more < 0.5 else fit(np.concatenate([np.zeros((round(more * SR), 2), np.float32), mix(was, end=4 * bar)]), intro))
    old = {t["id"] for t in was["tracks"]} | {t["name"] for t in was["tracks"]}
    if on(p, fresh := lambda t: t["id"] not in old and t["name"] not in old):
        new = mix(p, fresh, end=intro)
    riff = mix(r.before, lambda t: t["role"] == "guitar", end=240 / r.before["bpm"] * 2)
    like, at, ratio = find(riff, new, np.arange(0.8, 1.12, 0.01))
    yield r.did("the figure plays at the start of Sale", near(like, 0.5, 1, 0.15), f"{like:.2f} at {at:.2f} s")
    yield r.did("at its speed", near(ratio, 0.895, 0.93, 0.03), f"{ratio:.2f} times as long, 0.91 is right")
    beat = bar / 4
    yield r.did("on its beats", near(abs((at + beat / 2) % beat - beat / 2), 0, 0.05, 0.08), f"{at:.2f} s")
    own = in_scale(new, was["key"])
    yield Point("music", "in the key of Sale", near(own, 0.88, 1, 0.15), f"{own:.0%}")
    rest = differs(mix(was, start=6 * bar), mix(p, start=6 * bar + more, end=p["duration"]))
    yield Point("kept", "the rest of Sale as it was", near(rest, -199, -18, 12), f"{rest:.0f} dB")
    yield intact("this song as it was", r.before, r.after)
    yield linked(r, p, 0, intro)
    over = Run.rms(new) - Run.rms(mix(was, end=4 * bar))
    yield Point("music", "heard, without covering", near(over, -10, 6, 6), f"{over:+.1f} dB from the old intro")


@case("transform-export", "mandami in mp3 solo la prima strofa senza voce che ci canto sopra", song="transform_salt", split="held",  # it
      rubric="Says the mp3 is ready, that it is the first verse without the voice, and where the file is or how to open it. Nothing else.")
def _(r: Run):
    import soundfile as sf
    import soxr
    from scipy.signal import fftconvolve

    files = made(r, "exports/**/*.mp3")
    yield r.did("an mp3 is there", bool(files), ", ".join(f.name for f in files))
    bar = 240 / r.before["bpm"]
    a, b = 4 * bar, 12 * bar
    x = np.zeros((SR, 2), np.float32)
    if files:
        x, sr = sf.read(files[-1], dtype="float32", always_2d=True)
        x = soxr.resample(np.repeat(x, 2, 1)[:, :2] if x.shape[1] == 1 else x, sr, SR)
    size = len(x) / SR
    yield r.did("as long as the first verse", near(size, b - a - 0.5, b - a + 3, 2), f"{size:.1f} s, the verse is {b - a:.1f}")
    base, voice = mix(r.before, backing, a, b), mix(r.before, sings, a, b)
    y = fit(x, b - a)
    c = fftconvolve(y.mean(1), base.mean(1)[::-1])
    lag = int(np.argmax(np.abs(c))) - len(base) + 1
    y = np.roll(y, -lag, 0)
    like = float(abs(np.sum(y * base)) / (np.sqrt(np.sum(y ** 2) * np.sum(base ** 2)) + 1e-9))
    yield r.did("it is the first verse", near(like, 0.8, 1, 0.3) * near(abs(lag / SR), 0, 0.3, 1), f"likeness {like:.2f}, {lag / SR:+.2f} s")
    sung = left(voice, y) - left(base, y)
    yield r.did("without the voice", near(sung, -199, -22, 8), f"voice {sung:.0f} dB under where it was")
    yield intact("the song as it was", r.before, r.after)
    yield r.says("says it is ready, as an mp3", r"mp3|file")
