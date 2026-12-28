"""A reversed tail that swells into a word or a hit."""
import numpy as np
from scipy.signal import butter, fftconvolve, sosfilt

from plak.core import lang

PARAMETERS = {
    "at": ("", "onset to lead into: the start of a word or a hit", "moment"),
    "track": ("vocals", "track to take the sound from", "track"),
    "beats": (4.0, "length of the swell, in beats", [0.5, 16]),
    "level": (-6.0, "volume next to the source sound, in dB", [-40, 12]),
}
ALIASES = {"punto": "at", "traccia": "track", "movimenti": "beats", "livello": "level"}  # it
SR = 48_000


def run(o, at, track, beats, level):
    if not at:
        raise ValueError(o.say("Give `at`: the onset to lead into, for example “bar 9”"))
    t = o.track(track)
    dur, movimento = o.project["duration"], 60 / o.project["bpm"]
    a = o.seconds(at)
    if a >= dur - 0.05:
        raise ValueError(o.say("The point is at the end of the song or past it ({length:.1f} s): a sound is needed right after it", length=dur))
    x = np.array(o.audio(t["id"], a, min(dur, a + movimento), dry=True), np.float64)
    picco = float(np.abs(x).max(initial=0))
    if picco < 1e-3:
        raise ValueError(o.say("“{name}” is silent right after the point: move the point onto the onset or change track", name=t["name"]))
    lungo = min(max(0.5, min(16.0, float(beats))) * movimento, a)
    n = int(lungo * SR)
    if n < SR // 5:
        raise ValueError(o.say("The point is too close to the start of the song: there is no room before it for the swell"))
    f = min(480, len(x) // 4)
    x[:f // 4] *= np.linspace(0, 1, f // 4)[:, None]
    x[len(x) - f:] *= np.linspace(1, 0, f)[:, None]
    rumore = np.random.default_rng(0).standard_normal((n, 2)) * np.exp(-5.5 * np.arange(n) / n)[:, None]
    coda = fftconvolve(x, rumore, axes=0)[:n]
    coda /= max(1e-9, np.abs(coda).max())
    coda[: min(n, len(x))] += 0.6 * x[:n] / picco
    y = sosfilt(butter(2, 200, "highpass", fs=SR, output="sos"), coda, axis=0)[::-1].copy()
    su = int(n * 0.25)
    y[:su] *= np.linspace(0, 1, su)[:, None]
    y[n - 240:] *= np.linspace(1, 0, 240)[:, None]
    y *= min(0.9, picco * 10 ** (float(level) / 20)) / max(1e-9, np.abs(y).max())
    inizio = max(0.0, a - n / SR)
    nome = lang.t("Reverse at {bar}", bar=o.bar(a))
    o.apply([{"op": "track.add", "track": {"name": nome, "kind": "audio", "role": "fx", "gainDb": t["gainDb"], "pan": t["pan"],
                "clips": [{"start": inizio, "duration": n / SR, "assetId": o.new_audio(y), "name": nome}]}}], nome)
    return o.say("Reversed tail of “{name}” from bar {first} to {last} ({start:.2f}–{end:.2f} s), on the track “{new}”.",
                 name=t["name"], first=o.bar(inizio), last=o.bar(a), start=inizio, end=a, new=nome)


def test(o):
    t = np.arange(int(8 * SR)) / SR
    x = (0.4 * np.sin(2 * np.pi * 600 * t) * ((t >= 4) & (t < 4.5))).astype(np.float32)
    voce = o.new_track("Vocals", np.stack([x, x], 1), role="vocals")
    testo = run(o, "4", "vocals", 4.0, -6.0)
    assert "2.00–4.00" in testo, testo
    y = o.audio(next(q["id"] for q in o.tracks() if q["id"] != voce), dry=True)[:, 0]
    forza = lambda da, a: float(np.sqrt(np.mean(y[int(da * SR): int(a * SR)] ** 2)))
    assert forza(2.0, 2.5) < forza(2.5, 3.0) < forza(3.5, 3.99) and np.abs(y[int(4.0 * SR) + 100:]).max(initial=0) < 1e-4
    assert np.abs(y).max() < 0.21 and abs(y[int(2 * SR)]) < 1e-3
    for dove in ("6", "0.05", "7.99", ""):
        try:
            run(o, dove, "vocals", 4.0, -6.0)
        except ValueError as e:
            assert len(str(e)) > 20
        else:
            raise AssertionError(dove)
