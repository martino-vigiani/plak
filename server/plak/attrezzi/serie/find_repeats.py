"""Tratti dello stesso brano quasi identici: servono per accorciare o allungare."""
import numpy as np

PARAMETRI = {"minimo": (4, "lunghezza minima in battute"),
             "somiglianza": (0.9, "da 0.7 (parenti) a 0.97 (praticamente copie)"),
             "voce": (True, "falso = confronta solo la base: trova i tratti con la stessa musica ma parole diverse")}
SR = 48_000


def _battute(o):
    p = o.progetto
    d = list(p["downbeats"] or [])
    passo = float(np.median(np.diff(d))) if len(d) > 1 else 60 / p["bpm"] * p["timeSignature"][0]
    d = d or [0.0]
    while d[-1] < p["duration"] - 0.05:
        d.append(d[-1] + passo)
    return np.array(d)


def _impronte(o, quali, d, intere):
    """Per ogni battuta: 24 bande (dB) in 16 istanti, della somma di queste tracce (None = il mix)."""
    dur = o.progetto["duration"]
    x = sum(np.concatenate([o.audio(t, da, min(dur, da + 30)).mean(1) for da in np.arange(0.0, dur - 0.01, 30.0)]) for t in quali)
    out = np.full((intere, 16, 24), -70.0)
    for i in range(intere):
        q = np.linspace(d[i] * SR, d[i + 1] * SR, 17).astype(int)
        for k in range(16):
            seg = x[q[k]: q[k + 1]]
            if len(seg) >= 256:
                spettro = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2 / len(seg)
                banda = np.digitize(np.fft.rfftfreq(len(seg), 1 / SR), np.geomspace(40, 16000, 25))
                out[i, k] = 10 * np.log10(np.bincount(banda, spettro, 26)[1:25] + 1e-7)
    return np.maximum(out, np.percentile(out, 99) - 45).reshape(intere, -1)     # il quasi silenzio non conta


def esegui(o, minimo, somiglianza, voce):
    n = max(1, int(minimo))
    if o.progetto["duration"] <= 0:
        raise ValueError("Il progetto è vuoto: prima importa un brano")
    d = _battute(o)
    intere = int(np.sum(d[1:] <= o.progetto["duration"] + 0.05))
    if intere < 2 * n:
        raise ValueError(f"Il brano ha {intere} battute: per confrontare tratti di {n} ne servono almeno {2 * n}")
    base = [] if voce else [t["id"] for t in o.tracce() if t["role"] not in ("vocals", "mix")]
    f = _impronte(o, base or [None], d, intere)
    s = np.array([1 - np.abs(f - r).mean(1) / 20 for r in f])
    vive = f.max(1) > -20  # il silenzio somiglia sempre al silenzio
    trovati = []
    for salto in range(n, intere - n + 1):
        ok = (np.diagonal(s, salto) >= somiglianza) & vive[:-salto] & vive[salto:]
        bordi = np.flatnonzero(np.diff(np.r_[0, ok.astype(np.int8), 0]))
        for a, b in bordi.reshape(-1, 2):
            lungo = min(int(b - a), salto)
            if lungo >= n:
                trovati.append((lungo, float(np.diagonal(s, salto)[a: a + lungo].mean()), int(a), salto))
    scelti = []
    for lungo, voto, a, salto in sorted(trovati, key=lambda x: (x[0], x[1]), reverse=True):
        coperti = any(a >= c - 1 and a + lungo <= c + m + 1 and b >= e - 1 and b + lungo <= e + m + 1
                      for m, _, c, e in [(m, v, c, c + k) for m, v, c, k in scelti] for b in [a + salto])
        if not coperti:
            scelti.append((lungo, voto, a, salto))
        if len(scelti) == 6:
            break
    if not scelti:
        return f"Nessun tratto di almeno {n} battute si ripete sopra il {somiglianza:.0%}: prova con somiglianza più bassa"
    righe = [f"battute {a + 1}–{a + m} ≈ {a + k + 1}–{a + k + m} ({v:.0%})" for m, v, a, k in scelti]
    cosa = "la base (voce esclusa)" if base else "tutto"
    return f"Tratti che si somigliano (confrontato: {cosa}), i più lunghi per primi:\n" + "\n".join(righe)


def prova(o):
    t = np.arange(int(8 * SR)) / SR
    a = (0.3 * np.where(t % 0.5 < 0.1, 1.0, 0.3) * np.sin(2 * np.pi * np.repeat([200, 300, 400, 500], 2 * SR) * t))
    b = 0.3 * np.sin(2 * np.pi * np.repeat([1200, 1700, 2500, 3500], 2 * SR) * t)
    x = np.concatenate([a, b, a]).astype(np.float32)
    o.nuova_traccia("Synth", np.stack([x, x], 1), ruolo="synth")
    testo = esegui(o, 4, 0.95, True)
    assert "battute 1–4 ≈ 9–12 (100%)" in testo, testo
    assert "Nessun tratto" in esegui(o, 6, 0.99, True)
    canto = np.zeros(len(x), np.float32)
    canto[: len(a)] = 0.2 * np.sin(2 * np.pi * 800 * t)
    o.nuova_traccia("Voce", np.stack([canto, canto], 1), ruolo="vocals")
    assert "Nessun tratto" in esegui(o, 4, 0.95, True)
    assert "1–4 ≈ 9–12 (100%)" in esegui(o, 4, 0.95, False)
