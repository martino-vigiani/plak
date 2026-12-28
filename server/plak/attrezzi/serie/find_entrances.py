"""Where each instrument comes in and drops out, in bars and times."""
import numpy as np

PARAMETERS = {
    "track": ("", "track to look at", "track"),
    "pause": (1.0, "bars of silence that count as dropping out", [0.25, 16]),
}
ALIASES = {"traccia": "track", "pausa": "pause"}  # it
SR = 48_000


def _livelli(o, tid, passo=0.01):
    """Volume in dB ogni `passo` secondi, leggendo a pezzi."""
    n, dur, out = round(passo * SR), o.project["duration"], []
    for da in np.arange(0.0, dur - passo, 30.0):
        x = o.audio(tid, da, min(dur, da + 30))
        m = len(x) // n
        out.append((x[: m * n] ** 2).reshape(m, 2 * n).mean(1))
    return 10 * np.log10(np.concatenate(out or [np.zeros(1)]) + 1e-12)


def _tratti(acceso, passo, buco, minimo):
    """Gli intervalli in secondi in cui `acceso` è vero: pause sotto `buco` unite, tratti sotto `minimo` via."""
    bordi = np.flatnonzero(np.diff(np.r_[0, acceso.astype(np.int8), 0]))
    out = []
    for a, b in bordi.reshape(-1, 2) * passo:
        if out and a - out[-1][1] < buco:
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(float(a), float(b)) for a, b in out if b - a >= minimo]


def _t(s):
    s = round(float(s), 1)
    return f"{int(s // 60)}:{s % 60:04.1f}"


def run(o, track, pause):
    p = o.project
    scelte = [o.track(track)] if track else o.tracks()
    scelte = [t for t in scelte if t["role"] != "mix"] or scelte
    if not scelte or p["duration"] <= 0:
        raise ValueError(o.say("The project is empty: import a song or add a track first"))
    movimento = 60 / p["bpm"]
    righe = []
    for i, t in enumerate(scelte):
        o.progress(i / len(scelte), t["name"])
        db = _livelli(o, t["id"])
        vivi = db[db > -65]
        tratti = []
        if vivi.size:
            soglia = max(np.percentile(vivi, 95) - 28, -52)
            tratti = _tratti(db > soglia, 0.01, pause * movimento * p["timeSignature"][0], movimento / 2)
        if not tratti:
            righe.append(o.say("{name}: silent", name=t["name"]))
            continue
        pezzi = [f"{o.bar(a)}→{o.bar(b)} ({_t(a)}–{_t(b)})" for a, b in tratti[:10]]
        righe.append(f"{t['name']}: " + ", ".join(pezzi) + (o.say(", and {n} more", n=len(tratti) - 10) if len(tratti) > 10 else ""))
    return o.say("In→out in bars (out is the point where it stops).") + "\n" + "\n".join(righe)


def test(o):
    def tono(f, da, a, tot=12.0):
        t = np.arange(int(tot * SR)) / SR
        x = (0.3 * np.sin(2 * np.pi * f * t) * ((t >= da) & (t < a))).astype(np.float32)
        return np.stack([x, x], 1)

    o.new_track("Drums", tono(200, 4, 8), role="drums")
    o.new_track("Bass", tono(80, 2, 10), role="bass")
    o.new_track("Blank", tono(80, 0, 0), role="other")
    testo = run(o, "", 1.0)
    assert "Drums: 3→5 (0:04.0–0:08.0)" in testo, testo
    assert "Bass: 2→6" in testo and "Blank: silent" in testo, testo
    assert run(o, "Bass", 1.0).count("\n") == 1
