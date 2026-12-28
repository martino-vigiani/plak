"""How far and where the drums stray from the grid."""
import numpy as np
from scipy.signal import find_peaks

PARAMETERS = {
    "track": ("drums", "drums to check", "track"),
    "threshold": (25.0, "milliseconds beyond which a hit is off", [5, 100]),
    "start": ("", "start", "moment"),
    "end": ("", "end", "moment"),
}
ALIASES = {"traccia": "track", "soglia": "threshold", "da": "start", "a": "end"}  # it
SR = 48_000


def _colpi(o, tid, da, a):
    """L'istante di ogni attacco, al millisecondo."""
    pezzi = []
    for s in np.arange(da, a - 0.01, 30.0):
        x = o.audio(tid, s, min(a, s + 30), dry=True)
        m = len(x) // 48
        pezzi.append(np.abs(x[: m * 48]).reshape(m, 96).max(1))
    env = np.concatenate(pezzi or [np.zeros(1)])
    if len(env) < 100 or env.max() < 0.005:
        return np.zeros(0)
    # quanto il suono sale rispetto al massimo dei 30 ms precedenti
    prima = np.lib.stride_tricks.sliding_window_view(np.pad(env, (33, 0)), 30).max(1)[: len(env)]
    salita = np.maximum(0.0, env - prima)
    picchi, _ = find_peaks(salita, height=max(0.02, 0.12 * np.percentile(env, 99.5)), distance=70)
    out = []
    for p in picchi:
        inizio = max(0, p - 20)
        zona = env[inizio: p + 8]
        base = np.median(env[max(0, inizio - 20): inizio + 1])
        out.append(inizio + int(np.argmax(zona > base + 0.3 * (zona.max() - base))))
    return da + np.array(out) * 0.001


def run(o, track, threshold, start, end):
    t = o.track(track)
    dur = o.project["duration"]
    primo = o.seconds(start) if start else 0.0
    ultimo = min(dur, o.seconds(end)) if end else dur
    if ultimo - primo < 1:
        raise ValueError(o.say("The span is too short or outside the song: check `start` and `end`"))
    colpi = _colpi(o, t["id"], primo, ultimo)
    movimenti = o.beats()
    if len(movimenti) > 1:
        passo = float(np.median(np.diff(movimenti)))
        movimenti = np.r_[movimenti, movimenti[-1] + passo * np.arange(1, 4)]
        movimenti = np.r_[movimenti[0] - passo * np.arange(int(movimenti[0] / passo) + 1, 0, -1), movimenti]
    if len(colpi) < 8 or len(movimenti) < 4:
        raise ValueError(o.say("“{name}” has too few clear hits to judge: widen the span or change track", name=t["name"]))

    def scarti(parti):
        griglia = np.concatenate([u + (v - u) * np.arange(parti) / parti for u, v in zip(movimenti, movimenti[1:])])
        k = np.clip(np.searchsorted(griglia, colpi), 1, len(griglia) - 1)
        vicino = np.where(colpi - griglia[k - 1] < griglia[k] - colpi, griglia[k - 1], griglia[k])
        return (colpi - vicino) * 1000

    # sedicesimi, o terzine se spiegano molto meglio i colpi
    quarti, terzine = scarti(4), scarti(6)
    errore = lambda v, parti: float(np.median(np.abs(v - np.median(v)))) * parti
    d, nome = (terzine, o.say("triplet##grid")) if errore(terzine, 6) < 0.6 * errore(quarti, 4) else (quarti, o.say("sixteenth##grid"))
    fisso = float(np.median(d))
    resto = d - fisso
    fuori = np.abs(resto) > threshold
    # le rullate di charleston non sono errori: chi cade preciso su trentaduesimi o terzine è a posto
    colpi = colpi - fisso / 1000
    rullate = fuori & np.logical_or.reduce([np.abs(scarti(parti)) <= min(12.0, threshold / 2) for parti in (3, 6, 8)])
    fuori &= ~rullate
    peggiori = {}
    for s, v in zip(colpi[fuori], resto[fuori]):
        battuta = int(o.bar(s).split(".")[0])
        if abs(v) > abs(peggiori.get(battuta, 0)):
            peggiori[battuta] = v
    testo = o.say("“{name}”: {n} hits on the {grid} grid. Constant delay {delay:+.0f} ms, typical jitter {jitter:.0f} ms, off by more than {threshold:g} ms: {off} ({share:.0%}).",
                  name=t["name"], n=len(colpi), grid=nome, delay=fisso, jitter=np.median(np.abs(resto)), threshold=threshold, off=fuori.sum(), share=fuori.mean())
    if rullate.sum():
        testo += " " + o.say("Another {n} are accurate but on thirty-seconds or triplets (rolls).", n=rullate.sum())
    if peggiori:
        righe = sorted(peggiori.items(), key=lambda x: -abs(x[1]))[:8]
        testo += " " + o.say("Worst bars: {list}.", list=", ".join(f"{b} ({v:+.0f} ms)" for b, v in righe))
    if abs(fisso) > 15:
        testo += " " + (o.say("The whole track is late: move the clips by {by:+.3f} s.", by=-fisso / 1000) if fisso > 0
                        else o.say("The whole track is early: move the clips by {by:+.3f} s.", by=-fisso / 1000))
    elif fuori.mean() < 0.05:
        testo += " " + o.say("It’s on time.")
    return testo


def test(o):
    x = np.zeros(int(16 * SR), np.float32)
    colpo = (0.5 * np.exp(-np.arange(2400) / 300) * np.sin(2 * np.pi * 180 * np.arange(2400) / SR)).astype(np.float32)
    colpo[:48] *= np.linspace(0, 1, 48, dtype=np.float32)
    for k in range(31):
        s = 0.5 * k + 0.02 + (0.04 if k == 17 else 0.0)        # tutti 20 ms dopo, uno altri 40
        x[int(s * SR): int(s * SR) + 2400] += colpo
    o.new_track("Drums", np.stack([x, x], 1), role="drums")
    testo = run(o, "drums", 25.0, "", "")
    assert "31 hits" in testo and "Constant delay +2" in testo and "off by more than 25 ms: 1 " in testo, testo
    assert "Worst bars: 5 (+4" in testo and "is late" in testo, testo
    try:
        run(o, "drums", 25.0, "15.8", "")
    except ValueError:
        return
    raise AssertionError("should have refused")
