"""Dove si può tagliare senza rompere una parola o una nota."""
import numpy as np

PARAMETRI = {"vicino": ("", "il punto desiderato («battuta 9», «1:23»), vuoto = tutto il brano"),
             "quanti": (5, "quanti punti proporre vicino al punto")}
SR = 48_000
TONALI = ("bass", "other", "piano", "guitar", "keys", "synth", "pad", "strings", "brass", "winds", "lead")


def _potenze(o, tracce):
    """Potenza ogni 10 ms della somma di queste tracce."""
    dur, tot = o.progetto["duration"], np.zeros(int(o.progetto["duration"] * 100) + 1)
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


def esegui(o, vicino, quanti):
    p = o.progetto
    dur, movimento = p["duration"], 60 / p["bpm"]
    voci = o.tracce("vocals")
    altre = o.tracce(*TONALI) or o.tracce("mix")
    ritmo = o.tracce("drums", "kick", "snare")
    if dur <= 0 or not (voci or altre or ritmo):
        raise ValueError("Non c'è audio in cui cercare: prima importa un brano")
    v, n, b = (_potenze(o, x) for x in (voci, altre, ritmo))
    rv, rn = _rif(v), _rif(n)
    parole = [w for riga in o.parole() for w in riga["words"]]
    punto = o.secondi(vicino) if vicino else None
    movimenti = o.movimenti()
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
            voto, perche = voto + 2, [f"a metà di «{dentro}»"]
        if canta > 0.3:
            voto, perche = voto + canta, perche or ["la voce sta tenendo"]
        prima, dopo = _db(n, t - 0.09, t - 0.02), _db(n, t + 0.01, t + 0.08)
        if rn and min(prima, dopo) > rn - 10 and dopo - prima < 2.5:
            voto, perche = voto + 0.6, perche + ["nota tenuta a cavallo"]
        if _db(b, t, t + 0.05 + battito - t) - _db(b, t - 0.07, t - 0.02) > 6:
            voto -= 0.25
        etichetta = o.battuta(battito)
        inizio = "." not in etichetta and abs(battito - o.secondi(f"battuta {etichetta}")) < 0.1
        voti.append((voto, inizio, float(t), etichetta, ", ".join(perche)))
    if not voti:
        raise ValueError("Vicino a quel punto non ci sono movimenti: indica un punto dentro il brano")
    dove = lambda x: f"battuta {x[3]} (a {x[2]:.2f} s)"
    if punto is not None:
        buoni = sorted((x for x in voti if x[0] < 0.7), key=lambda x: (abs(x[2] - punto) - 0.3 * x[1], x[0]))[: max(1, quanti)]
        if buoni:
            testo = f"Tagli puliti vicino a {o.battuta(punto)}: {', '.join(map(dove, buoni))}."
        else:
            meno = sorted(voti, key=lambda x: (round(x[0], 1), abs(x[2] - punto)))[: max(1, quanti)]
            testo = (f"Vicino a {o.battuta(punto)} nessun taglio è pulito. I meno peggio: "
                     + "; ".join(f"{dove(x)}, {x[4]}" for x in meno) + ". Meglio tagliare solo gli strumenti e lasciare intera la voce.")
        male = sorted((x for x in voti if x[0] >= 0.7), key=lambda x: abs(x[2] - punto))[:4]
        return testo + (f"\nDa evitare: {'; '.join(f'{x[3]} {x[4]}' for x in male)}." if male and buoni else "")
    inizi = [x for x in voti if x[1]]
    puliti = [x for x in inizi if x[0] < 0.7]
    elenco = ", ".join(f"{x[3]} ({x[2]:.2f} s)" for x in puliti[:40]) or "nessuno"
    testo = f"Inizi di battuta dove si taglia pulito, con l'istante esatto: {elenco}."
    sporchi = sorted((x for x in inizi if x[0] >= 0.7), key=lambda x: -x[0])[:6]
    return testo + (f"\nI peggiori: {'; '.join(f'{x[3]} {x[4]}' for x in sporchi)}." if sporchi else "")


def prova(o):
    def suono(x):
        return np.stack([x, x], 1).astype(np.float32)

    t = np.arange(int(10 * SR)) / SR
    o.nuova_traccia("Voce", suono(0.3 * np.sin(2 * np.pi * 300 * t) * ((t > 1) & (t < 5.3))), ruolo="vocals")
    o.nuova_traccia("Batteria", suono(np.where(t % 0.5 < 0.03, 0.5, 0.0) * np.sin(2 * np.pi * 90 * t)), ruolo="drums")
    testo = esegui(o, "", 5)
    assert "4 (" in testo and "5 (" in testo and "2 la voce sta tenendo" in testo and "3 (" not in testo, testo
    vicino = esegui(o, "battuta 2.3", 3)
    assert "Vicino a 2.3 nessun" not in vicino and "battuta 1.4" not in vicino and "la voce sta tenendo" in vicino, vicino
    assert "Tagli puliti" in esegui(o, "0", 2)
