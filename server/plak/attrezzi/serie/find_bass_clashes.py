"""Stretches where two basses play at once and fight."""
import numpy as np
from scipy.signal import butter, sosfilt

PARAMETERS = {
    "minimum": (1.0, "shortest overlap to report, in beats", [0.25, 16]),
}
ALIASES = {"minimo": "minimum"}  # it
SR = 48_000
NOMI = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")


def _basse(o, tid):
    """La parte sotto i 160 Hz di una traccia, ridotta a 1 kHz."""
    dur, filtro = o.project["duration"], butter(6, 160, fs=SR, output="sos")
    stato, out = np.zeros((len(filtro), 2)), []
    for da in np.arange(0.0, dur - 0.01, 30.0):
        y, stato = sosfilt(filtro, o.audio(tid, da, min(dur, da + 30)).mean(1), zi=stato)
        out.append(y[::48])
    return np.concatenate(out or [np.zeros(1)])


def _nota(x):
    """La nota più forte fra 30 e 180 Hz."""
    spettro = np.abs(np.fft.rfft(x * np.hanning(len(x)), 8192))
    f = np.fft.rfftfreq(8192, 0.001)
    dentro = (f >= 30) & (f <= 180)
    hz = f[dentro][np.argmax(spettro[dentro])]
    return int(round(69 + 12 * np.log2(hz / 440))) % 12


def run(o, minimum):
    quali = [t for t in o.tracks() if t["role"] not in ("mix", "drums", "kick", "snare", "toms", "hihat", "cymbals", "vocals")]
    if len(quali) < 2:
        return o.say("At most one track can act as bass: no doubling possible.")
    basse = {t["id"]: _basse(o, t["id"]) for t in quali}
    n = min(len(x) for x in basse.values()) // 100
    livelli = {i: 10 * np.log10((x[: n * 100].reshape(n, 100) ** 2).mean(1) + 1e-12) for i, x in basse.items()}
    forte = max((np.percentile(v, 95) for v in livelli.values()), default=-120)
    attive = {i: v > max(forte - 16, -42) for i, v in livelli.items()}
    lungo = max(0.2, float(minimum) * 60 / o.project["bpm"])
    trovati = []
    for k, u in enumerate(quali):
        for v in quali[k + 1:]:
            insieme = attive[u["id"]] & attive[v["id"]]
            bordi = np.flatnonzero(np.diff(np.r_[0, insieme.astype(np.int8), 0])).reshape(-1, 2)
            uniti = []
            for a, b in bordi:
                if uniti and a - uniti[-1][1] <= 5:
                    uniti[-1][1] = b
                else:
                    uniti.append([a, b])
            for a, b in uniti:
                if (b - a) * 0.1 >= lungo:
                    note = [_nota(basse[t["id"]][a * 100: min(b * 100, a * 100 + 4000)]) for t in (u, v)]
                    trovati.append((a * 0.1, b * 0.1, u["name"], v["name"], note))
    if not trovati:
        return o.say("No stretch with two basses at once.")
    trovati.sort()
    totale = sum(b - a for a, b, *_ in trovati)
    righe = [o.say("bars {a}→{b}: {first} and {second}, different notes ({x} against {y})", a=o.bar(a), b=o.bar(b), first=u, second=v, x=NOMI[x], y=NOMI[y]) if x != y
             else o.say("bars {a}→{b}: {first} and {second}, same note", a=o.bar(a), b=o.bar(b), first=u, second=v) for a, b, u, v, (x, y) in trovati[:10]]
    return "\n".join([o.say("{n} stretches with two basses at once ({long:.0f} s in all):", n=len(trovati), long=totale), *righe,
                      *([o.say("…and more.")] if len(trovati) > 10 else []),
                      o.say("Fix: a 150 Hz high-pass filter on one of the two tracks, or mute it in those stretches.")])


def test(o):
    t = np.arange(int(10 * SR)) / SR

    def due(x):
        return np.stack([x, x], 1).astype(np.float32)

    o.new_track("Bass", due(0.3 * np.sin(2 * np.pi * 55 * t) * (t < 8)), role="bass")
    o.new_track("Other bass", due(0.25 * np.sin(2 * np.pi * 73.4 * t) * ((t > 4) & (t < 9)) + 0.2 * np.sin(2 * np.pi * 900 * t)), role="synth")
    testo = run(o, 1.0)
    assert "1 stretches" in testo and "bars 3→5" in testo and "different notes (A against D)" in testo, testo
    o.apply([{"op": "track.update", "trackId": o.track("Other bass")["id"], "patch": {"mute": True}}], "Mute")
    assert "no doubling" in run(o, 1.0)
