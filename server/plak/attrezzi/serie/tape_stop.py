"""Nastro che si ferma: rallentamento da giradischi subito prima di un punto."""
import numpy as np

PARAMETRI = {"punto": ("", "dove il disco è fermo e il brano riparte: «battuta 9»"),
             "movimenti": (2.0, "quanto dura il rallentamento, in movimenti (1 = un quarto)"),
             "tracce": ("tutte", "«tutte» o una sola: «batteria», «voce»")}
SR = 48_000


def _sostituisci(o, quali, da, a, trasforma, nome):
    """Al posto di [da, a) mette `trasforma(suono asciutto)`: nelle tracce audio cambiano le clip, quelle a note tacciono lì."""
    ops, toccate, note = [], [], None
    for t in quali:
        midi = t["kind"] == "midi"
        x = o.audio(t["id"], da, a, asciutta=not midi)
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
                    "assetId": o.nuovo_audio(y), "fadeIn": 0.004, "fadeOut": 0.004}})
    if note is not None:
        ops.append({"op": "track.add", "track": {"name": nome, "kind": "audio", "role": "fx", "clips": [
            {"name": nome, "start": da, "duration": len(note) / SR, "assetId": o.nuovo_audio(note), "fadeIn": 0.004, "fadeOut": 0.004}]}})
    if not toccate:
        raise ValueError("Lì non suona niente: scegli un altro punto o un'altra traccia")
    o.applica(ops, f"{nome} a battuta {o.battuta(a)}")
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


def esegui(o, punto, movimenti, tracce):
    if not punto:
        raise ValueError("Indica «punto»: dove il nastro è fermo, per esempio «battuta 9»")
    a = o.secondi(punto)
    dur = o.progetto["duration"]
    lungo = max(0.25, min(16.0, float(movimenti))) * 60 / o.progetto["bpm"]
    if a > dur + 0.01:
        raise ValueError(f"Il punto è oltre la fine del brano ({dur:.1f} s)")
    a = min(a, dur)
    da = a - lungo
    if da < 0:
        raise ValueError("Il punto è troppo vicino all'inizio: usa meno «movimenti» o un punto più avanti")
    quali = o.tracce() if tracce in ("", "tutte") else [o.traccia(tracce)]
    toccate = _sostituisci(o, quali, da, a, _frena, "Nastro fermo")
    return (f"Nastro che si ferma da battuta {o.battuta(da)} a {o.battuta(a)} ({da:.2f}–{a:.2f} s) su {', '.join(toccate)}. "
            "A quel punto il brano riparte di colpo.")


def prova(o):
    t = np.arange(int(8 * SR)) / SR
    x = (0.3 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    tid = o.nuova_traccia("Synth", np.stack([x, x], 1), ruolo="synth")
    assert "3.00–4.00" in esegui(o, "4", 2.0, "tutte")
    y = o.audio(tid, asciutta=True)[:, 0]
    hz = lambda s: np.sum(np.diff(np.signbit(y[int(s * SR): int((s + 0.05) * SR)]).astype(int)) != 0) * 10
    assert abs(hz(2.0) - 1000) <= 20 and hz(3.05) > 900 and 400 < hz(3.5) < 600 and hz(3.85) < 250, (hz(3.05), hz(3.5), hz(3.85))
    assert abs(hz(4.2) - 1000) <= 20 and np.abs(np.diff(y)).max() < 0.05
    for troppo in (("0.3", 2.0), ("20", 2.0), ("", 2.0)):
        try:
            esegui(o, *troppo, "tutte")
        except ValueError:
            continue
        raise AssertionError(troppo)
