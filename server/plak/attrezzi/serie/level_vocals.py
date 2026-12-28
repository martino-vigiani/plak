"""Evens out phrases sung too quietly or too loud, with volume automation."""
import numpy as np

from plak.core import lang

PARAMETERS = {
    "track": ("vocals", "track to even out", "track"),
    "amount": (0.7, "how much of the difference to remove (1 = all)", [0, 1]),
    "max_db": (6.0, "largest correction, in dB", [0.5, 24]),
}
ALIASES = {"traccia": "track", "quanto": "amount", "massimo": "max_db"}  # it
SR = 48_000


def _automazione(punti, base, zone, prima, dopo):
    """I punti che ci sono, più `zone` [(da, a, dB in più)] sommate con rampe."""
    tt = sorted({round(max(0.0, s), 4) for a, b, _ in zone for s in (a - prima, a, b, b + dopo)} | {q["time"] for q in punti})
    delta = np.zeros(len(tt))
    for a, b, v in zone:
        z = np.interp(tt, [a - prima, a, b, b + dopo], [0, v, v, 0])
        delta = np.where(np.abs(z) > np.abs(delta), z, delta)
    vecchi = np.interp(tt, [q["time"] for q in punti], [q["value"] for q in punti]) if punti else np.full(len(tt), base)
    return [{"time": float(s), "value": round(float(np.clip(v, -100, 24)), 3)} for s, v in zip(tt, vecchi + delta)]


def run(o, track, amount, max_db):
    t = o.track(track)
    dur = o.project["duration"]
    potenze, picchi = [], []
    for da in np.arange(0.0, dur - 0.01, 30.0):
        x = o.audio(t["id"], da, min(dur, da + 30))
        m = len(x) // 480
        x = x[: m * 480].reshape(m, 960)
        potenze.append((x ** 2).mean(1))
        picchi.append(np.abs(x).max(1))
    potenza, picco = np.concatenate(potenze or [np.zeros(1)]), np.concatenate(picchi or [np.zeros(1)])
    db = 10 * np.log10(potenza + 1e-12)
    if not (db > -55).any():
        raise ValueError(o.say("“{name}” is silent: there is nothing to even out", name=t["name"]))
    soglia = max(float(np.percentile(db[db > -55], 95)) - 24, -52)
    versi = o.lyrics(t["id"])
    frasi = [(v["start"], v["end"], v["text"]) for v in versi]
    if not frasi:
        bordi = np.flatnonzero(np.diff(np.r_[0, (db > soglia).astype(np.int8), 0])).reshape(-1, 2) * 0.01
        uniti = []
        for a, b in bordi:
            if uniti and a - uniti[-1][1] < 0.3:
                uniti[-1][1] = b
            else:
                uniti.append([a, b])
        frasi = [(float(a), float(b), "") for a, b in uniti if b - a >= 0.3]
    misure = []
    for a, b, detto in frasi:
        dentro = slice(int(a * 100), int(b * 100) + 1)
        vive = potenza[dentro][db[dentro] > soglia]
        if vive.size >= 10:
            misure.append((a, b, detto, 10 * np.log10(vive.mean()), float(picco[dentro].max())))
    if len(misure) < 2:
        raise ValueError(o.say("Comparing needs at least a couple of sung phrases: there are fewer here"))
    livelli = np.array([m[3] for m in misure])
    meta = float(np.median(livelli))
    zone, note = [], []
    for a, b, detto, livello, cima in misure:
        d = float(np.clip((meta - livello) * min(1.0, max(0.0, amount)), -abs(max_db), abs(max_db)))
        d = min(d, max(0.0, -1.0 - 20 * np.log10(cima + 1e-12))) if d > 0 else d
        if abs(d) >= 1.0:
            zone.append((max(0.0, a - 0.02), min(dur, b + 0.03), round(d, 2)))
            note.append((abs(d), o.say("bar {bar}", bar=o.bar(a)) + f" {d:+.1f} dB" + (f" “{detto[:30]}”" if detto else "")))
    if not zone:
        return o.say("The {n} phrases of “{name}” are already even (spread {spread:.1f} dB): nothing to do", n=len(misure), name=t["name"], spread=livelli.std())
    punti = _automazione(t["automation"].get("gainDb", []), t["gainDb"], zone, 0.06, 0.06)
    o.apply([{"op": "automation.set", "trackId": t["id"], "param": "gainDb", "points": punti}], lang.t("Evened out phrases on “{name}”", name=t["name"]))
    corretti = [m[3] + next((z[2] for z in zone if abs(z[0] - max(0.0, m[0] - 0.02)) < 1e-6), 0.0) for m in misure]
    grandi = ", ".join(n for _, n in sorted(note, reverse=True)[:5])
    return o.say("Adjusted {n} of {all} phrases on “{name}”: the spread goes from {before:.1f} to {after:.1f} dB. Biggest corrections: {list}.",
                 n=len(zone), all=len(misure), name=t["name"], before=livelli.std(), after=np.std(corretti), list=grandi)


def test(o):
    t = np.arange(int(10 * SR)) / SR
    livelli = [(1, 2.5, 0.2), (3, 4.5, 0.05), (5, 6.5, 0.2), (7, 8.5, 0.55)]
    x = sum(g * np.sin(2 * np.pi * 300 * t) * ((t >= a) & (t < b)) for a, b, g in livelli).astype(np.float32)
    tid = o.new_track("Vocals", np.stack([x, x], 1), role="vocals")
    forza = lambda da, a: float(np.abs(o.audio(tid, da, a)).max())
    testo = run(o, "vocals", 1.0, 6.0)
    assert "Adjusted 2 of 4 phrases" in testo, testo
    assert abs(20 * np.log10(forza(3.2, 4.3) / 0.05) - 6) < 0.3 and abs(20 * np.log10(forza(7.2, 8.3) / 0.55) + 6) < 0.3
    assert abs(forza(1.2, 2.3) - 0.2) < 0.005 and forza(0, 10) < 0.9
