"""Stutter: ripete l'ultimo quarto, ottavo o sedicesimo subito prima di un punto."""
import numpy as np

PARAMETRI = {"punto": ("", "dove finisce lo stutter, di solito l'attacco di un ritornello: «battuta 9»"),
             "fetta": ("1/8", "lunghezza di ogni ripetizione: 1/4, 1/8, 1/16, 1/32"),
             "ripetizioni": (4, "quante volte, da 2 a 32"),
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


def esegui(o, punto, fetta, ripetizioni, tracce):
    if not punto:
        raise ValueError("Indica «punto»: dove deve finire lo stutter, per esempio «battuta 9»")
    try:
        num, den = (int(v) for v in str(fetta).split("/"))
        lunga = 60 / o.progetto["bpm"] * 4 * num / den
        assert lunga >= 0.02
    except (ValueError, ZeroDivisionError, AssertionError):
        raise ValueError("«fetta» si scrive come frazione di nota: 1/4, 1/8, 1/16, 1/32") from None
    a, quante = o.secondi(punto), int(min(32, max(2, ripetizioni)))
    dur = o.progetto["duration"]
    da = a - quante * lunga
    if a > dur + 0.01:
        raise ValueError(f"Il punto è oltre la fine del brano ({dur:.1f} s)")
    if da < 0:
        raise ValueError(f"Il punto è troppo vicino all'inizio: ci stanno al massimo {int(a // lunga)} ripetizioni da {fetta}")
    a = min(a, dur)

    def ripeti(x):
        m = min(len(x), int(round(lunga * SR)))
        pezzo = x[:m].copy()
        f = min(int(0.003 * SR), m // 4)
        pezzo[:f] *= np.linspace(0, 1, f)[:, None]
        pezzo[m - f:] *= np.linspace(1, 0, f)[:, None]
        return np.tile(pezzo, (len(x) // m + 1, 1))[: len(x)]

    quali = o.tracce() if tracce in ("", "tutte") else [o.traccia(tracce)]
    toccate = _sostituisci(o, quali, da, a, ripeti, "Stutter")
    return (f"Stutter di {quante} × {fetta} da battuta {o.battuta(da)} a {o.battuta(a)} ({da:.2f}–{a:.2f} s) "
            f"su {', '.join(toccate)}. Ascolta da una battuta prima.")


def prova(o):
    rng = np.random.default_rng(1)
    x = (rng.uniform(-0.3, 0.3, int(8 * SR))).astype(np.float32)
    tid = o.nuova_traccia("Batteria", np.stack([x, x], 1), ruolo="drums")
    o.nuova_traccia("Vuota", np.zeros((SR * 8, 2), np.float32))
    testo = esegui(o, "4", "1/8", 4, "tutte")
    assert "3.00–4.00" in testo and "Vuota" not in testo, testo
    y = o.audio(tid, asciutta=True)[:, 0]
    fetta = lambda s: y[int(s * SR) + 300: int((s + 0.25) * SR) - 300]
    assert all(np.abs(fetta(s) - x[int(3 * SR) + 300: int(3.25 * SR) - 300]).max() < 1e-4 for s in (3.0, 3.25, 3.5, 3.75))
    for da, a in ((0.0, 2.9), (4.1, 7.9)):     # ai bordi estremi il motore sfuma 2 ms
        assert np.abs(y[int(da * SR): int(a * SR)] - x[int(da * SR): int(a * SR)]).max() < 1e-4
    esegui(o, "8", "1/16", 4, "batteria")
    assert abs(o.progetto["duration"] - 8) < 0.01
    try:
        esegui(o, "0.2", "1/4", 4, "tutte")
    except ValueError as e:
        assert "troppo vicino" in str(e)
    else:
        raise AssertionError("doveva rifiutare")
