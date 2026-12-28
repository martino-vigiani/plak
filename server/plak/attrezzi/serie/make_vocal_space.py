"""Makes room for the voice: dips the backing’s mids only while someone sings."""
import numpy as np

from plak.core import lang

PARAMETERS = {
    "amount": (4.0, "how many dB to dip (2 gentle, 6 strong)", [0.5, 24]),
    "vocals": ("vocals", "voice that drives it", "track"),
    "backing": ("", "tracks to dip, comma separated (empty = every instrument except drums and bass)"),
    "mids_only": (True, "dip only around 2 kHz, not the whole volume"),
}
ALIASES = {"quanto": "amount", "voce": "vocals", "basi": "backing", "solo_medie": "mids_only"}  # it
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


def run(o, amount, vocals, backing, mids_only):
    v = o.track(vocals)
    quali = [o.track(n.strip()) for n in backing.split(",") if n.strip()] if backing else o.tracks(*BASI)
    quali = [t for t in quali if t["id"] != v["id"]]
    if not quali:
        raise ValueError(o.say("There are no instruments to dip: separate the song first or name them in `backing`"))
    dur = o.project["duration"]
    pezzi = []
    for da in np.arange(0.0, dur - 0.01, 30.0):
        x = o.audio(v["id"], da, min(dur, da + 30))
        m = len(x) // 480
        pezzi.append((x[: m * 480] ** 2).reshape(m, 960).mean(1))
    db = 10 * np.log10(np.concatenate(pezzi or [np.zeros(1)]) + 1e-12)
    if not (db > -50).any():
        raise ValueError(o.say("“{name}” is silent: there is no singing to make room for", name=v["name"]))
    canta = db > max(float(np.percentile(db[db > -50], 95)) - 24, -50)
    bordi = np.flatnonzero(np.diff(np.r_[0, canta.astype(np.int8), 0])).reshape(-1, 2) * 0.01
    zone = []
    for a, b in bordi:
        if zone and a - zone[-1][1] < 0.5:
            zone[-1][1] = b
        else:
            zone.append([a, b])
    giu = -min(24.0, abs(float(amount)))
    zone = [(max(0.0, float(a) - 0.02), min(dur, float(b)), giu) for a, b in zone if b - a >= 0.15]
    if not zone:
        raise ValueError(o.say("The singing is only tiny fragments: check that this is the right track"))
    ops = []
    for t in quali:
        if mids_only:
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
    o.apply(ops, lang.t("Room for the vocals ({db} dB)", db=f"{giu:g}"))
    totale = sum(b - a for a, b, _ in zone)
    dati = {"name": v["name"], "db": -giu, "tracks": ", ".join(t["name"] for t in quali), "n": len(zone), "long": totale, "all": dur}
    return (o.say("Made room for “{name}” by dipping around 2 kHz: {db:g} dB on {tracks}, only in the {n} sung stretches ({long:.0f} s of {all:.0f}).", **dati) if mids_only
            else o.say("Made room for “{name}” by lowering the volume: {db:g} dB on {tracks}, only in the {n} sung stretches ({long:.0f} s of {all:.0f}).", **dati))


def test(o):
    t = np.arange(int(8 * SR)) / SR

    def due(x):
        return np.stack([x, x], 1).astype(np.float32)

    o.new_track("Vocals", due(0.3 * np.sin(2 * np.pi * 500 * t) * ((t > 2) & (t < 4))), role="vocals")
    tid = o.new_track("Piano", due(0.1 * np.sin(2 * np.pi * 2000 * t) + 0.1 * np.sin(2 * np.pi * 100 * t)), role="piano")

    def quanta(f, da):
        y = o.audio(tid, da, da + 1)[:, 0]
        return 20 * np.log10(2 * abs(np.exp(-2j * np.pi * f * np.arange(len(y)) / SR) @ y) / len(y) + 1e-9)

    medie, basse = quanta(2000, 2.5), quanta(100, 2.5)
    testo = run(o, 6.0, "vocals", "", True)
    assert "Piano" in testo and "1 sung stretches" in testo, testo
    assert abs(quanta(2000, 2.5) - medie + 6) < 0.7 and abs(quanta(100, 2.5) - basse) < 0.3 and abs(quanta(2000, 5.5) - medie) < 0.3
    run(o, 6.0, "vocals", "", True)
    assert len(o.track(tid)["effects"]) == 1 and abs(quanta(2000, 2.5) - medie + 6) < 0.7
    run(o, 6.0, "vocals", "Piano", False)
    assert quanta(100, 2.5) < basse - 5 and abs(quanta(100, 5.5) - basse) < 0.3
