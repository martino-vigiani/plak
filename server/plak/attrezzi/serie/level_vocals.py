"""Pareggia le frasi cantate troppo piano o troppo forte, con automazioni di volume."""
import numpy as np

PARAMETRI = {"traccia": ("voce", "la traccia da pareggiare"),
             "quanto": (0.7, "quanta differenza togliere, da 0 a 1"),
             "massimo": (6.0, "correzione massima in dB")}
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


def esegui(o, traccia, quanto, massimo):
    t = o.traccia(traccia)
    dur = o.progetto["duration"]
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
        raise ValueError(f"«{t['name']}» è in silenzio: non c'è niente da pareggiare")
    soglia = max(float(np.percentile(db[db > -55], 95)) - 24, -52)
    versi = o.parole(t["id"])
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
        raise ValueError("Serve almeno un paio di frasi cantate per confrontarle: qui ce n'è meno")
    livelli = np.array([m[3] for m in misure])
    meta = float(np.median(livelli))
    zone, note = [], []
    for a, b, detto, livello, cima in misure:
        d = float(np.clip((meta - livello) * min(1.0, max(0.0, quanto)), -abs(massimo), abs(massimo)))
        d = min(d, max(0.0, -1.0 - 20 * np.log10(cima + 1e-12))) if d > 0 else d
        if abs(d) >= 1.0:
            zone.append((max(0.0, a - 0.02), min(dur, b + 0.03), round(d, 2)))
            note.append((abs(d), f"battuta {o.battuta(a)} {d:+.1f} dB" + (f" «{detto[:30]}»" if detto else "")))
    if not zone:
        return f"Le {len(misure)} frasi di «{t['name']}» sono già pari (scarto {livelli.std():.1f} dB): niente da fare"
    punti = _automazione(t["automation"].get("gainDb", []), t["gainDb"], zone, 0.06, 0.06)
    o.applica([{"op": "automation.set", "trackId": t["id"], "param": "gainDb", "points": punti}], f"Frasi pareggiate su «{t['name']}»")
    corretti = [m[3] + next((z[2] for z in zone if abs(z[0] - max(0.0, m[0] - 0.02)) < 1e-6), 0.0) for m in misure]
    grandi = ", ".join(n for _, n in sorted(note, reverse=True)[:5])
    return (f"Ritoccate {len(zone)} frasi su {len(misure)} di «{t['name']}»: lo scarto passa da {livelli.std():.1f} a "
            f"{np.std(corretti):.1f} dB. Le correzioni più grosse: {grandi}.")


def prova(o):
    t = np.arange(int(10 * SR)) / SR
    livelli = [(1, 2.5, 0.2), (3, 4.5, 0.05), (5, 6.5, 0.2), (7, 8.5, 0.55)]
    x = sum(g * np.sin(2 * np.pi * 300 * t) * ((t >= a) & (t < b)) for a, b, g in livelli).astype(np.float32)
    tid = o.nuova_traccia("Voce", np.stack([x, x], 1), ruolo="vocals")
    forza = lambda da, a: float(np.abs(o.audio(tid, da, a)).max())
    testo = esegui(o, "voce", 1.0, 6.0)
    assert "Ritoccate 2 frasi su 4" in testo, testo
    assert abs(20 * np.log10(forza(3.2, 4.3) / 0.05) - 6) < 0.3 and abs(20 * np.log10(forza(7.2, 8.3) / 0.55) + 6) < 0.3
    assert abs(forza(1.2, 2.3) - 0.2) < 0.005 and forza(0, 10) < 0.9
