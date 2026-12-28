"""The N-bar loop that repeats best, with how well its two edges match."""
import numpy as np

PARAMETERS = {
    "bars": (4, "loop length, in bars", [1, 64]),
    "start": ("", "start", "moment"),
    "end": ("", "end", "moment"),
}
ALIASES = {"battute": "bars", "da": "start", "a": "end"}  # it
SR = 48_000


def _battute(o):
    p = o.project
    d = list(p["downbeats"] or [])
    passo = float(np.median(np.diff(d))) if len(d) > 1 else 60 / p["bpm"] * p["timeSignature"][0]
    d = d or [0.0]
    while d[-1] < p["duration"] - 0.05:
        d.append(d[-1] + passo)
    return np.array(d)


def _mix(o):
    dur = o.project["duration"]
    return np.concatenate([o.audio(None, da, min(dur, da + 30)).mean(1) for da in np.arange(0.0, dur - 0.01, 30.0)])


def _impronta(x, a, b, istanti=16):
    """Spettro a 24 bande (dB) per ogni istante fra `a` e `b` secondi."""
    q = np.linspace(a * SR, b * SR, istanti + 1).astype(int)
    out = np.full((istanti, 24), -70.0)
    for k in range(istanti):
        seg = x[max(0, q[k]): max(0, q[k + 1])]
        if len(seg) < 256:
            continue
        spettro = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2 / len(seg)
        banda = np.digitize(np.fft.rfftfreq(len(seg), 1 / SR), np.geomspace(40, 16000, 25))
        out[k] = 10 * np.log10(np.bincount(banda, spettro, 26)[1:25] + 1e-7)
    return out


def _simili(a, b, pavimento):
    """1 = uguali; scende di un centesimo ogni 0,2 dB di differenza media (il quasi silenzio non conta)."""
    return max(0.0, 1.0 - float(np.abs(np.maximum(a, pavimento) - np.maximum(b, pavimento)).mean()) / 20)


def run(o, bars, start, end):
    dur, n = o.project["duration"], int(bars)
    if n < 1:
        raise ValueError(o.say("A loop must last at least one bar"))
    if dur <= 0:
        raise ValueError(o.say("The project is empty: import a song first"))
    d = _battute(o)
    intere = int(np.sum(d[1:] <= dur + 0.05))
    primo = o.seconds(start) if start else 0.0
    ultimo = o.seconds(end) if end else dur
    inizi = [i for i in range(intere - n + 1) if d[i] >= primo - 0.1 and d[i + n] <= ultimo + 0.1]
    if not inizi:
        raise ValueError(o.say("{n} whole bars don’t fit there: widen `start`/`end` or shorten the loop", n=n))
    x = _mix(o)
    impronte = [_impronta(x, d[i], d[i + 1]) for i in range(intere)]
    parole = [w for riga in o.lyrics() for w in riga["words"]]
    battito = 60 / o.project["bpm"]
    forte = float(np.sqrt(np.mean(x ** 2)))
    pav = float(np.percentile(impronte, 99)) - 45

    def uguale(i, j):
        return float(np.mean([_simili(impronte[i + k], impronte[j + k], pav) for k in range(n)]))

    voti = []
    for i in inizi:
        j = i + n
        if np.sqrt(np.mean(x[int(d[i] * SR): int(d[j] * SR)] ** 2)) < forte * 0.35:
            continue
        ripete = uguale(i, j) if j + n <= intere else uguale(i - n, i) if i >= n else None
        lati = [_simili(_impronta(x, d[i] + s, d[i] + s + battito, 4), _impronta(x, d[j] + s, d[j] + s + battito, 4), pav)
                for s in (-battito, 0.0) if d[i] + s >= 0 and d[j] + s + battito <= dur + 0.05]
        bordi = float(np.mean(lati)) if lati else _simili(impronte[i], impronte[j - 1], pav)
        rotte = sum(any(w["start"] + 0.04 < d[k] < w["end"] - 0.04 for w in parole) for k in (i, j))
        voto = 0.5 * bordi + 0.5 * (bordi if ripete is None else ripete) - 0.08 * rotte
        voti.append((voto, -i, i, bordi, ripete, rotte))
    if not voti:
        raise ValueError(o.say("That span is almost silent: pick another one"))
    scelti = []
    for v in sorted(voti, reverse=True):
        if all(abs(v[2] - w[2]) >= n for w in scelti):
            scelti.append(v)
        if len(scelti) == 3:
            break
    righe = []
    for _, _, i, bordi, ripete, rotte in scelti:
        nota = o.say(", it repeats {alike:.0%} alike", alike=ripete) if ripete is not None else ""
        nota += o.say(", careful: an edge falls on a word") if rotte else ""
        righe.append(o.say("bars {a}–{b} (from {start:.2f} to {end:.2f} s): edges {alike:.0%} alike", a=i + 1, b=i + n, start=d[i], end=d[i + n], alike=bordi) + nota)
    return o.say("{n}-bar loops, best first.", n=n) + "\n" + "\n".join(righe)


def test(o):
    t = np.arange(int(2 * SR)) / SR
    colpi = np.where(t % 0.5 < 0.1, 1.0, 0.25)

    def battuta(f):
        return (0.3 * colpi * np.sin(2 * np.pi * f * t)).astype(np.float32)

    x = np.concatenate([battuta(f) for f in (110, 170, 500, 500, 500, 500, 900, 1500)])
    o.new_track("Synth", np.stack([x, x], 1), role="synth")
    testo = run(o, 2, "", "")
    primo = testo.split("\n")[1]
    assert primo.startswith(("bars 3–4", "bars 4–5")) and "edges 100% alike" in primo, testo
    assert "bars 1–1" in run(o, 1, "", "bar 2")
