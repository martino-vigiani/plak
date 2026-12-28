"""Where you can cut without breaking a word or a note."""
import numpy as np

PARAMETERS = {
    "near": ("", "point to cut near", "moment"),
    "count": (5, "how many points to suggest", [1, 20]),
}
ALIASES = {"vicino": "near", "quanti": "count"}  # it
SR = 48_000
TONALI = ("bass", "other", "piano", "guitar", "keys", "synth", "pad", "strings", "brass", "winds", "lead")


def _potenze(o, tracce):
    """Potenza ogni 10 ms della somma di queste tracce."""
    dur, tot = o.project["duration"], np.zeros(int(o.project["duration"] * 100) + 1)
    for t in tracce:
        for k, da in enumerate(np.arange(0.0, dur - 0.01, 30.0)):
            x = o.audio(t["id"], da, min(dur, da + 30))
            m = len(x) // 480
            tot[k * 3000: k * 3000 + m] += (x[: m * 480] ** 2).reshape(m, 960).mean(1)[: len(tot) - k * 3000]
    return tot


def _db(env, a, b):
    seg = env[max(0, int(a * 100)): max(0, int(b * 100))]
    return 10 * np.log10(seg.mean() + 1e-10) if seg.size else -100.0


def _rif(env):
    """Il livello «forte» di una traccia, per giudicare il resto."""
    db = 10 * np.log10(env + 1e-10)
    return float(np.percentile(db[db > -60], 90)) if (db > -60).any() else 0.0


def run(o, near, count):
    p = o.project
    dur, movimento = p["duration"], 60 / p["bpm"]
    voci = o.tracks("vocals")
    altre = o.tracks(*TONALI) or o.tracks("mix")
    ritmo = o.tracks("drums", "kick", "snare")
    if dur <= 0 or not (voci or altre or ritmo):
        raise ValueError(o.say("There is no audio to search: import a song first"))
    v, n, b = (_potenze(o, x) for x in (voci, altre, ritmo))
    rv, rn = _rif(v), _rif(n)
    parole = [w for riga in o.lyrics() for w in riga["words"]]
    punto = o.seconds(near) if near else None
    movimenti = o.beats()
    if punto is not None:
        movimenti = movimenti[np.abs(movimenti - punto) <= 2 * p["timeSignature"][0] * movimento]
    def sporco(t):
        """La parola in corso in quell'istante (se la voce lì si sente) e quanto si sta cantando, da 0 a 1."""
        canta = float(np.clip((_db(v, t - 0.02, t + 0.02) - (rv - 28)) / 20, 0, 1)) if rv else 0.0
        parola = next((w["text"] for w in parole if w["start"] + 0.04 < t < w["end"] - 0.04), None)
        return parola if canta > 0.25 else None, canta

    voti = []
    for battito in movimenti[(movimenti > 0.05) & (movimenti < dur - 0.05)]:
        # il respiro buono sta spesso un soffio prima del movimento: si cerca lì intorno
        intorno = [battito + s for s in np.arange(-0.25, 0.03, 0.01) * movimento if 0 < battito + s < dur]
        t = min(intorno, key=lambda s: 2 * bool(sporco(s)[0]) + sporco(s)[1] + abs(s - battito) / movimento)
        dentro, canta = sporco(t)
        perche, voto = [], 0.0
        if dentro:
            voto, perche = voto + 2, [o.say("in the middle of “{word}”", word=dentro)]
        if canta > 0.3:
            voto, perche = voto + canta, perche or [o.say("the voice is holding")]
        prima, dopo = _db(n, t - 0.09, t - 0.02), _db(n, t + 0.01, t + 0.08)
        if rn and min(prima, dopo) > rn - 10 and dopo - prima < 2.5:
            voto, perche = voto + 0.6, perche + [o.say("a held note runs across")]
        if _db(b, t, t + 0.05 + battito - t) - _db(b, t - 0.07, t - 0.02) > 6:
            voto -= 0.25
        etichetta = o.bar(battito)
        inizio = "." not in etichetta and abs(battito - o.seconds(f"bar {etichetta}")) < 0.1
        voti.append((voto, inizio, float(t), etichetta, ", ".join(perche)))
    if not voti:
        raise ValueError(o.say("There are no beats near that point: give a point inside the song"))
    dove = lambda x: o.say("bar {bar} (at {time:.2f} s)", bar=x[3], time=x[2])
    if punto is not None:
        buoni = sorted((x for x in voti if x[0] < 0.7), key=lambda x: (abs(x[2] - punto) - 0.3 * x[1], x[0]))[: max(1, count)]
        if buoni:
            testo = o.say("Clean cuts near {bar}: {list}.", bar=o.bar(punto), list=", ".join(map(dove, buoni)))
        else:
            meno = sorted(voti, key=lambda x: (round(x[0], 1), abs(x[2] - punto)))[: max(1, count)]
            testo = o.say("No cut is clean near {bar}. The least bad: {list}. Better to cut only the instruments and leave the vocals whole.",
                          bar=o.bar(punto), list="; ".join(f"{dove(x)}, {x[4]}" for x in meno))
        male = sorted((x for x in voti if x[0] >= 0.7), key=lambda x: abs(x[2] - punto))[:4]
        return testo + ("\n" + o.say("Avoid: {list}.", list="; ".join(f"{x[3]} {x[4]}" for x in male)) if male and buoni else "")
    inizi = [x for x in voti if x[1]]
    puliti = [x for x in inizi if x[0] < 0.7]
    elenco = ", ".join(f"{x[3]} ({x[2]:.2f} s)" for x in puliti[:40]) or o.say("none##cuts")
    testo = o.say("Bar starts that cut clean, with the exact time: {list}.", list=elenco)
    sporchi = sorted((x for x in inizi if x[0] >= 0.7), key=lambda x: -x[0])[:6]
    return testo + ("\n" + o.say("The worst: {list}.", list="; ".join(f"{x[3]} {x[4]}" for x in sporchi)) if sporchi else "")


def test(o):
    def suono(x):
        return np.stack([x, x], 1).astype(np.float32)

    t = np.arange(int(10 * SR)) / SR
    o.new_track("Vocals", suono(0.3 * np.sin(2 * np.pi * 300 * t) * ((t > 1) & (t < 5.3))), role="vocals")
    o.new_track("Drums", suono(np.where(t % 0.5 < 0.03, 0.5, 0.0) * np.sin(2 * np.pi * 90 * t)), role="drums")
    testo = run(o, "", 5)
    assert "4 (" in testo and "5 (" in testo and "2 the voice is holding" in testo and "3 (" not in testo, testo
    vicino = run(o, "bar 2.3", 3)
    assert "clean near 2.3" not in vicino and "bar 1.4" not in vicino and "the voice is holding" in vicino, vicino
    assert "Clean cuts" in run(o, "0", 2)
