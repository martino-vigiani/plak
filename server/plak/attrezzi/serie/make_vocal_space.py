"""Fa spazio alla voce: scava le frequenze medie della base solo mentre si canta."""
import numpy as np

PARAMETRI = {"quanto": (4.0, "di quanti dB scavare (2 leggero, 6 deciso)"),
             "voce": ("voce", "la traccia che comanda"),
             "basi": ("", "tracce da scavare separate da virgola, vuoto = tutti gli strumenti tranne batteria e basso"),
             "solo_medie": (True, "vero = scava solo intorno a 2 kHz; falso = abbassa tutto il volume")}
SR = 48_000
BASI = ("other", "piano", "guitar", "keys", "synth", "pad", "strings", "brass", "winds", "lead")


def _automazione(punti, base, zone, prima, dopo):
    """I punti che ci sono, più `zone` [(da, a, dB in più)] sommate con rampe."""
    tt = sorted({round(max(0.0, s), 4) for a, b, _ in zone for s in (a - prima, a, b, b + dopo)} | {q["time"] for q in punti})
    delta = np.zeros(len(tt))
    for a, b, v in zone:
        z = np.interp(tt, [a - prima, a, b, b + dopo], [0, v, v, 0])
        delta = np.where(np.abs(z) > np.abs(delta), z, delta)
    vecchi = np.interp(tt, [q["time"] for q in punti], [q["value"] for q in punti]) if punti else np.full(len(tt), base)
    return [{"time": float(s), "value": round(float(np.clip(v, -100, 24)), 3)} for s, v in zip(tt, vecchi + delta)]


def esegui(o, quanto, voce, basi, solo_medie):
    v = o.traccia(voce)
    quali = [o.traccia(n.strip()) for n in basi.split(",") if n.strip()] if basi else o.tracce(*BASI)
    quali = [t for t in quali if t["id"] != v["id"]]
    if not quali:
        raise ValueError("Non ci sono strumenti da scavare: separa prima il brano o nominali in «basi»")
    dur = o.progetto["duration"]
    pezzi = []
    for da in np.arange(0.0, dur - 0.01, 30.0):
        x = o.audio(v["id"], da, min(dur, da + 30))
        m = len(x) // 480
        pezzi.append((x[: m * 480] ** 2).reshape(m, 960).mean(1))
    db = 10 * np.log10(np.concatenate(pezzi or [np.zeros(1)]) + 1e-12)
    if not (db > -50).any():
        raise ValueError(f"«{v['name']}» è in silenzio: non c'è un canto a cui fare spazio")
    canta = db > max(float(np.percentile(db[db > -50], 95)) - 24, -50)
    bordi = np.flatnonzero(np.diff(np.r_[0, canta.astype(np.int8), 0])).reshape(-1, 2) * 0.01
    zone = []
    for a, b in bordi:
        if zone and a - zone[-1][1] < 0.5:
            zone[-1][1] = b
        else:
            zone.append([a, b])
    giu = -min(24.0, abs(float(quanto)))
    zone = [(max(0.0, float(a) - 0.02), min(dur, float(b)), giu) for a, b in zone if b - a >= 0.15]
    if not zone:
        raise ValueError("Il canto è fatto solo di schegge brevissime: controlla che la traccia sia quella giusta")
    ops = []
    for t in quali:
        if solo_medie:
            eq = "fx_spazio_" + t["id"][-10:]
            param = f"{eq}.midGain"
            if not any(f["id"] == eq for f in t["effects"]):
                ops.append({"op": "effect.add", "target": t["id"],
                            "effect": {"id": eq, "type": "eq", "params": {"midFreq": 2000, "midQ": 0.7, "midGain": 0}}})
            punti = _automazione([], 0.0, zone, 0.12, 0.25)          # rifatto da capo: usarlo due volte non raddoppia
        else:
            param = "gainDb"
            punti = _automazione(t["automation"].get("gainDb", []), t["gainDb"], zone, 0.12, 0.25)
        ops.append({"op": "automation.set", "trackId": t["id"], "param": param, "points": punti})
    o.applica(ops, f"Spazio alla voce ({giu:g} dB)")
    totale = sum(b - a for a, b, _ in zone)
    come = "scavando intorno a 2 kHz" if solo_medie else "abbassando il volume"
    return (f"Fatto spazio a «{v['name']}» {come} di {-giu:g} dB su {', '.join(t['name'] for t in quali)}, "
            f"solo nei {len(zone)} tratti cantati ({totale:.0f} s su {dur:.0f}).")


def prova(o):
    t = np.arange(int(8 * SR)) / SR

    def due(x):
        return np.stack([x, x], 1).astype(np.float32)

    o.nuova_traccia("Voce", due(0.3 * np.sin(2 * np.pi * 500 * t) * ((t > 2) & (t < 4))), ruolo="vocals")
    tid = o.nuova_traccia("Pianoforte", due(0.1 * np.sin(2 * np.pi * 2000 * t) + 0.1 * np.sin(2 * np.pi * 100 * t)), ruolo="piano")

    def quanta(f, da):
        y = o.audio(tid, da, da + 1)[:, 0]
        return 20 * np.log10(2 * abs(np.exp(-2j * np.pi * f * np.arange(len(y)) / SR) @ y) / len(y) + 1e-9)

    medie, basse = quanta(2000, 2.5), quanta(100, 2.5)
    testo = esegui(o, 6.0, "voce", "", True)
    assert "Pianoforte" in testo and "1 tratti" in testo, testo
    assert abs(quanta(2000, 2.5) - medie + 6) < 0.7 and abs(quanta(100, 2.5) - basse) < 0.3 and abs(quanta(2000, 5.5) - medie) < 0.3
    esegui(o, 6.0, "voce", "", True)
    assert len(o.traccia(tid)["effects"]) == 1 and abs(quanta(2000, 2.5) - medie + 6) < 0.7
    esegui(o, 6.0, "voce", "Pianoforte", False)
    assert quanta(100, 2.5) < basse - 5 and abs(quanta(100, 5.5) - basse) < 0.3
