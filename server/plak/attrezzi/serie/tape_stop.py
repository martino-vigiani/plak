"""Tape stop: a turntable slowdown right before a point."""
import numpy as np

from plak.core import lang

PARAMETERS = {
    "at": ("", "where the song restarts", "moment"),
    "beats": (2.0, "length of the slowdown, in beats", [0.25, 16]),
    "tracks": ("all", "track", "track"),
}
ALIASES = {"punto": "at", "movimenti": "beats", "tracce": "tracks"}  # it
SR = 48_000


def _sostituisci(o, quali, da, a, trasforma, nome):
    """Al posto di [da, a) mette `trasforma(suono asciutto)`: nelle tracce audio cambiano le clip, quelle a note tacciono lì."""
    ops, toccate, note = [], [], None
    for t in quali:
        midi = t["kind"] == "midi"
        x = o.audio(t["id"], da, a, dry=not midi)
        if np.abs(x).max(initial=0) < 1e-4:
            continue
        y = trasforma(np.array(x, np.float64))
        toccate.append(t["name"])
        if midi:
            note = y if note is None else note + y
            punti = t["automation"].get("gainDb", [])
            tt = sorted({round(v, 4) for v in (da - 0.004, da, a, a + 0.004)} | {q["time"] for q in punti})
            vecchi = np.interp(tt, [q["time"] for q in punti], [q["value"] for q in punti]) if punti else np.full(len(tt), t["gainDb"])
            via = np.interp(tt, [da - 0.004, da, a, a + 0.004], [0, -200, -200, 0])
            ops.append({"op": "automation.set", "trackId": t["id"], "param": "gainDb",
                        "points": [{"time": v, "value": float(np.clip(w, -100, 24))} for v, w in zip(tt, vecchi + via)]})
            continue
        for c in t["clips"]:
            cs, ce = c["start"], c["start"] + c["duration"]
            if c["muted"] or ce <= da + 1e-4 or cs >= a - 1e-4:
                continue
            base = {"trackId": t["id"], "clipId": c["id"]}
            coda = {"start": a, "offset": c["offset"] + a - cs, "duration": ce - a, "fadeIn": 0.004, "fadeOut": min(c["fadeOut"], ce - a)}
            testa = da - cs > 0.005
            if testa:
                ops.append({"op": "clip.update", **base, "patch": {"duration": da - cs, "fadeOut": 0.004}})
            if ce - a > 0.005:
                if testa:
                    copia = {k: c[k] for k in ("name", "gainDb", "assetId", "transpose", "stretch")}
                    ops.append({"op": "clip.add", "trackId": t["id"], "clip": copia | coda})
                else:
                    ops.append({"op": "clip.update", **base, "patch": coda})
            elif not testa:
                ops.append({"op": "clip.remove", **base})
        ops.append({"op": "clip.add", "trackId": t["id"], "clip": {"name": nome, "start": da, "duration": len(y) / SR,
                    "assetId": o.new_audio(y), "fadeIn": 0.004, "fadeOut": 0.004}})
    if note is not None:
        ops.append({"op": "track.add", "track": {"name": nome, "kind": "audio", "role": "fx", "clips": [
            {"name": nome, "start": da, "duration": len(note) / SR, "assetId": o.new_audio(note), "fadeIn": 0.004, "fadeOut": 0.004}]}})
    if not toccate:
        raise ValueError(o.say("Nothing plays there: pick another point or another track"))
    o.apply(ops, lang.t("{name} at bar {bar}", name=nome, bar=o.bar(a)))
    return toccate


def _frena(x):
    """La testina rallenta in linea retta fino a zero; in fondo si spegne."""
    n = len(x)
    u = np.arange(n) / n
    dove = n * (u - u * u / 2)
    y = np.stack([np.interp(dove, np.arange(n), x[:, k]) for k in (0, 1)], 1)
    f = max(1, n // 8)
    y[n - f:] *= np.cos(np.linspace(0, np.pi / 2, f))[:, None]
    return y


def run(o, at, beats, tracks):
    if not at:
        raise ValueError(o.say("Give `at`: where the tape is stopped, for example “bar 9”"))
    a = o.seconds(at)
    dur = o.project["duration"]
    lungo = max(0.25, min(16.0, float(beats))) * 60 / o.project["bpm"]
    if a > dur + 0.01:
        raise ValueError(o.say("The point is past the end of the song ({length:.1f} s)", length=dur))
    a = min(a, dur)
    da = a - lungo
    if da < 0:
        raise ValueError(o.say("The point is too close to the start: use fewer `beats` or a later point"))
    quali = o.tracks() if tracks in ("", "all", "tutte") else [o.track(tracks)]  # it
    toccate = _sostituisci(o, quali, da, a, _frena, lang.t("Tape stop"))
    return o.say("Tape stop from bar {first} to {last} ({start:.2f}–{end:.2f} s) on {tracks}. At that point the song restarts at once.",
                 first=o.bar(da), last=o.bar(a), start=da, end=a, tracks=", ".join(toccate))


def test(o):
    t = np.arange(int(8 * SR)) / SR
    x = (0.3 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    tid = o.new_track("Synth", np.stack([x, x], 1), role="synth")
    assert "3.00–4.00" in run(o, "4", 2.0, "all")
    y = o.audio(tid, dry=True)[:, 0]
    hz = lambda s: np.sum(np.diff(np.signbit(y[int(s * SR): int((s + 0.05) * SR)]).astype(int)) != 0) * 10
    assert abs(hz(2.0) - 1000) <= 20 and hz(3.05) > 900 and 400 < hz(3.5) < 600 and hz(3.85) < 250, (hz(3.05), hz(3.5), hz(3.85))
    assert abs(hz(4.2) - 1000) <= 20 and np.abs(np.diff(y)).max() < 0.05
    for troppo in (("0.3", 2.0), ("20", 2.0), ("", 2.0)):
        try:
            run(o, *troppo, "all")
        except ValueError:
            continue
        raise AssertionError(troppo)
