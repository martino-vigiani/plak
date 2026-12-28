"""Turns down the breaths between sung phrases, without erasing them."""
import numpy as np
from scipy.signal import resample_poly

from plak.core import lang

PARAMETERS = {
    "track": ("vocals", "sung track", "track"),
    "db": (12.0, "how many dB to lower the breaths (6 a little, 18 a lot)", [1, 60]),
}
ALIASES = {"traccia": "track", "di": "db"}  # it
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


def _misura(x):
    """Ogni 10 ms a 16 kHz: volume (dB) e periodicità (vicino a 1 = nota cantata, basso = fiato o rumore)."""
    finestra, n = np.hanning(512), (len(x) - 512) // 160 + 1
    propria = np.fft.irfft(np.abs(np.fft.rfft(finestra, 1024)) ** 2)[:229]
    db, per = np.zeros(n), np.zeros(n)
    for i in range(0, n, 2000):
        pezzi = np.lib.stride_tricks.sliding_window_view(x, 512)[i * 160: min(n, i + 2000) * 160: 160]
        ac = np.fft.irfft(np.abs(np.fft.rfft(pezzi * finestra, 1024)) ** 2)[:, :229]
        db[i: i + len(pezzi)] = 10 * np.log10(np.mean(pezzi ** 2, 1) + 1e-12)
        per[i: i + len(pezzi)] = (ac[:, 32:] / (ac[:, :1] + 1e-9) / (propria[32:] / propria[0])).max(1)
    return db, per


def run(o, track, db):
    t = o.track(track)
    dur = o.project["duration"]
    parti = [o.audio(t["id"], da, min(dur, da + 30), dry=True).mean(1) for da in np.arange(0.0, dur - 0.01, 30.0)]
    x = resample_poly(np.concatenate(parti or [np.zeros(1)]), 1, 3)
    if len(x) < 8000 or np.abs(x).max() < 1e-3:
        raise ValueError(o.say("“{name}” is silent: there are no breaths to lower", name=t["name"]))
    volume, per = _misura(x)
    cantate = volume[(per > 0.7) & (volume > -50)]
    if cantate.size < 20:
        raise ValueError(o.say("No singing recognized on “{name}”: this tool works on separated vocals", name=t["name"]))
    rif = float(np.percentile(cantate, 75))
    fiato = (volume < rif - 9) & (volume > max(rif - 42, -62)) & (per < 0.5)
    bordi = np.flatnonzero(np.diff(np.r_[0, fiato.astype(np.int8), 0])).reshape(-1, 2)
    uniti = []
    for a, b in bordi:
        if uniti and a - uniti[-1][1] <= 4:
            uniti[-1][1] = b
        else:
            uniti.append([a, b])
    parole = [w for v in o.lyrics(t["id"]) for w in v["words"]]
    zone = []
    for a, b in uniti:
        s, e = a * 0.01 + 0.016, b * 0.01 + 0.016
        # un fiato sta fra le parole: se ne copre una, è una consonante e non si tocca
        dentro = any(min(e, w["end"]) - max(s, w["start"]) > min(0.08, 0.35 * (w["end"] - w["start"])) for w in parole)
        if 0.12 <= (b - a) * 0.01 <= 1.0 and not dentro:
            zone.append((float(s), float(min(e, dur)), -abs(float(db))))
    if not zone:
        return o.say("No breaths stand out from the singing on “{name}”: nothing changed", name=t["name"])
    livello = float(np.mean([volume[int(a * 100): int(b * 100)].mean() for a, b, _ in zone]))
    punti = _automazione(t["automation"].get("gainDb", []), t["gainDb"], zone, 0.025, 0.025)
    o.apply([{"op": "automation.set", "trackId": t["id"], "param": "gainDb", "points": punti}], lang.t("Lowered breaths on “{name}”", name=t["name"]))
    dove = ", ".join(o.bar(a) for a, _, _ in zone[:6])
    return o.say("Lowered {n} breaths on “{name}” by {db:g} dB (they were at {level:.0f} dB, the singing at {singing:.0f}); the first at bar {bars}. Running the tool twice lowers them twice.",
                 n=len(zone), name=t["name"], db=abs(float(db)), level=livello, singing=rif, bars=dove)


def test(o):
    t = np.arange(int(8 * SR)) / SR
    nota = sum(np.sin(2 * np.pi * 220 * k * t) / k for k in (1, 2, 3))
    canto = ((t > 1) & (t < 2.5)) | ((t > 3.2) & (t < 4.8)) | ((t > 5.6) & (t < 7))
    fiato = ((t > 2.7) & (t < 3.05)) | ((t > 5.1) & (t < 5.45))
    x = (0.2 * nota * canto + 0.015 * np.random.default_rng(3).standard_normal(len(t)) * fiato).astype(np.float32)
    tid = o.new_track("Vocals", np.stack([x, x], 1), role="vocals")
    forza = lambda da, a: float(np.sqrt(np.mean(o.audio(tid, da, a) ** 2)))
    prima, cantato = forza(2.75, 3.0), forza(1.2, 2.3)
    testo = run(o, "vocals", 12.0)
    assert "2 breaths" in testo, testo
    assert abs(20 * np.log10(forza(2.75, 3.0) / prima) + 12) < 1 and abs(20 * np.log10(forza(5.15, 5.4) / prima) + 12) < 1.5
    assert abs(forza(1.2, 2.3) / cantato - 1) < 0.01 and abs(forza(3.25, 3.4) / cantato - 1) < 0.05
