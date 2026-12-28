"""Stutter: repeats the last quarter, eighth or sixteenth right before a point."""
import numpy as np

from plak.core import lang

PARAMETERS = {
    "at": ("", "where the stutter ends, usually the start of a chorus", "moment"),
    "slice": ("1/8", "length of each repeat", ["1/4", "1/8", "1/16", "1/32"]),
    "repeats": (4, "how many times", [2, 32]),
    "tracks": ("all", "track", "track"),
}
ALIASES = {"punto": "at", "fetta": "slice", "ripetizioni": "repeats", "tracce": "tracks"}  # it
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


def run(o, at, slice, repeats, tracks):
    if not at:
        raise ValueError(o.say("Give `at`: where the stutter must end, for example “bar 9”"))
    try:
        num, den = (int(v) for v in str(slice).split("/"))
        lunga = 60 / o.project["bpm"] * 4 * num / den
        assert lunga >= 0.02
    except (ValueError, ZeroDivisionError, AssertionError):
        raise ValueError(o.say("`slice` is written as a note fraction: 1/4, 1/8, 1/16, 1/32")) from None
    a, quante = o.seconds(at), int(min(32, max(2, repeats)))
    dur = o.project["duration"]
    da = a - quante * lunga
    if a > dur + 0.01:
        raise ValueError(o.say("The point is past the end of the song ({length:.1f} s)", length=dur))
    if da < 0:
        raise ValueError(o.say("The point is too close to the start: at most {n} repeats of {slice} fit", n=int(a // lunga), slice=slice))
    a = min(a, dur)

    def ripeti(x):
        m = min(len(x), int(round(lunga * SR)))
        pezzo = x[:m].copy()
        f = min(int(0.003 * SR), m // 4)
        pezzo[:f] *= np.linspace(0, 1, f)[:, None]
        pezzo[m - f:] *= np.linspace(1, 0, f)[:, None]
        return np.tile(pezzo, (len(x) // m + 1, 1))[: len(x)]

    quali = o.tracks() if tracks in ("", "all", "tutte") else [o.track(tracks)]  # it
    toccate = _sostituisci(o, quali, da, a, ripeti, lang.t("Stutter"))
    return o.say("Stutter of {n} × {slice} from bar {first} to {last} ({start:.2f}–{end:.2f} s) on {tracks}. Listen from one bar before.",
                 n=quante, slice=slice, first=o.bar(da), last=o.bar(a), start=da, end=a, tracks=", ".join(toccate))


def test(o):
    rng = np.random.default_rng(1)
    x = (rng.uniform(-0.3, 0.3, int(8 * SR))).astype(np.float32)
    tid = o.new_track("Drums", np.stack([x, x], 1), role="drums")
    o.new_track("Blank", np.zeros((SR * 8, 2), np.float32))
    testo = run(o, "4", "1/8", 4, "all")
    assert "3.00–4.00" in testo and "Blank" not in testo, testo
    y = o.audio(tid, dry=True)[:, 0]
    fetta = lambda s: y[int(s * SR) + 300: int((s + 0.25) * SR) - 300]
    assert all(np.abs(fetta(s) - x[int(3 * SR) + 300: int(3.25 * SR) - 300]).max() < 1e-4 for s in (3.0, 3.25, 3.5, 3.75))
    for da, a in ((0.0, 2.9), (4.1, 7.9)):     # ai bordi estremi il motore sfuma 2 ms
        assert np.abs(y[int(da * SR): int(a * SR)] - x[int(da * SR): int(a * SR)]).max() < 1e-4
    run(o, "8", "1/16", 4, "drums")
    assert abs(o.project["duration"] - 8) < 0.01
    try:
        run(o, "0.2", "1/4", 4, "all")
    except ValueError as e:
        assert "too close" in str(e)
    else:
        raise AssertionError("should have refused")
