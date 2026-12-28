"""Silences hiss and bleed between one sung phrase and the next."""
import numpy as np

from plak.core import lang

PARAMETERS = {
    "track": ("vocals", "track to clean", "track"),
    "pause": (0.4, "shortest pause to clean, in seconds", [0.1, 3]),
    "margin": (0.12, "seconds left untouched around the singing", [0, 1]),
}
ALIASES = {"traccia": "track", "pausa": "pause", "margine": "margin"}  # it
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


def run(o, track, pause, margin):
    t = o.track(track)
    dur = o.project["duration"]
    pezzi = []
    for da in np.arange(0.0, dur - 0.01, 30.0):
        x = o.audio(t["id"], da, min(dur, da + 30))
        m = len(x) // 480
        pezzi.append((x[: m * 480] ** 2).reshape(m, 960).mean(1))
    potenza = np.concatenate(pezzi or [np.zeros(1)])
    db = 10 * np.log10(potenza + 1e-12)
    if not (db > -55).any():
        raise ValueError(o.say("“{name}” is silent: there is nothing to clean", name=t["name"]))
    riferimento = float(np.percentile(db[db > -55], 95))
    canto = db > max(riferimento - 30, -55)
    for w in (w for v in o.lyrics(t["id"]) for w in v["words"]):   # le parole note non si toccano mai
        canto[int(w["start"] * 100): int(w["end"] * 100) + 1] = True
    canto = np.convolve(canto, np.ones(3), "same") >= 2            # un colpetto di 10 ms non è canto
    bordi = np.flatnonzero(np.diff(np.r_[0, canto.astype(np.int8), 0])).reshape(-1, 2) * 0.01
    margine, pausa = max(0.06, float(margin)), max(0.15, float(pause))
    fine = [0.0, *bordi[:, 1]]
    inizi = [*bordi[:, 0], len(db) * 0.01]
    zone = []
    for k, (a, b) in enumerate(zip(fine, inizi)):
        if b - a < pausa:
            continue
        a = a + margine * 1.5 if k else 0.0
        b = b - margine if k < len(fine) - 1 else dur
        if b - a > 0.08:
            zone.append((float(a), float(b), -200.0))
    if not zone:
        return o.say("“{name}” has no pauses of at least {pause:g} s: nothing to clean", name=t["name"], pause=pausa)
    dentro = np.concatenate([potenza[int(a * 100): int(b * 100)] for a, b, _ in zone])
    prima = 10 * np.log10(dentro.mean() + 1e-12) if dentro.size else -120.0
    if prima < -90:
        return o.say("The {n} pauses on “{name}” are already silent", n=len(zone), name=t["name"])
    punti = _automazione(t["automation"].get("gainDb", []), t["gainDb"], zone, 0.05, 0.015)
    o.apply([{"op": "automation.set", "trackId": t["id"], "param": "gainDb", "points": punti}], lang.t("Cleaned pauses on “{name}”", name=t["name"]))
    totale = sum(b - a for a, b, _ in zone)
    return o.say("Silenced {n} pauses on “{name}” ({long:.1f} s in all, the noise there was at {noise:.0f} dB). The first at bar {first}, the last at bar {last}.",
                 n=len(zone), name=t["name"], long=totale, noise=prima, first=o.bar(zone[0][0]), last=o.bar(zone[-1][0]))


def test(o):
    t = np.arange(int(10 * SR)) / SR
    canto = ((t > 1) & (t < 3)) | ((t > 6) & (t < 8))
    x = (0.3 * np.sin(2 * np.pi * 300 * t) * canto + 0.004 * np.random.default_rng(2).standard_normal(len(t))).astype(np.float32)
    tid = o.new_track("Vocals", np.stack([x, x], 1), role="vocals")
    testo = run(o, "vocals", 0.4, 0.12)
    assert "Silenced 3 pauses" in testo, testo
    forza = lambda da, a: float(np.abs(o.audio(tid, da, a)).max())
    assert max(forza(0, 0.8), forza(3.4, 5.8), forza(8.4, 9.9)) < 1e-4
    assert min(forza(1.05, 1.1), forza(2.9, 2.95), forza(6.05, 6.1)) > 0.25
    assert "already silent" in run(o, "vocals", 0.4, 0.12)
