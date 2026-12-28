"""Il giro di N battute che si ripete meglio, con quanto combaciano i due bordi."""
import numpy as np

PARAMETRI = {"battute": (4, "lunghezza del giro"),
             "da": ("", "cerca solo da qui («battuta 9», «ritornello»), vuoto = tutto"),
             "a": ("", "cerca fino a qui, vuoto = alla fine")}
SR = 48_000


def _battute(o):
    p = o.progetto
    d = list(p["downbeats"] or [])
    passo = float(np.median(np.diff(d))) if len(d) > 1 else 60 / p["bpm"] * p["timeSignature"][0]
    d = d or [0.0]
    while d[-1] < p["duration"] - 0.05:
        d.append(d[-1] + passo)
    return np.array(d)


def _mix(o):
    dur = o.progetto["duration"]
    return np.concatenate([o.audio(None, da, min(dur, da + 30)).mean(1) for da in np.arange(0.0, dur - 0.01, 30.0)])


def _impronta(x, a, b, istanti=16):
    """Spettro a 24 bande (dB) per ogni istante fra `a` e `b` secondi."""
    q = np.linspace(a * SR, b * SR, istanti + 1).astype(int)
    out = np.full((istanti, 24), -70.0)
    for k in range(istanti):
        seg = x[max(0, q[k]): max(0, q[k + 1])]
        if len(seg) < 256:
            continue
        spettro = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2 / len(seg)
        banda = np.digitize(np.fft.rfftfreq(len(seg), 1 / SR), np.geomspace(40, 16000, 25))
        out[k] = 10 * np.log10(np.bincount(banda, spettro, 26)[1:25] + 1e-7)
    return out


def _simili(a, b, pavimento):
    """1 = uguali; scende di un centesimo ogni 0,2 dB di differenza media (il quasi silenzio non conta)."""
    return max(0.0, 1.0 - float(np.abs(np.maximum(a, pavimento) - np.maximum(b, pavimento)).mean()) / 20)


def esegui(o, battute, da, a):
    dur, n = o.progetto["duration"], int(battute)
    if n < 1:
        raise ValueError("Il giro deve durare almeno una battuta")
    if dur <= 0:
        raise ValueError("Il progetto è vuoto: prima importa un brano")
    d = _battute(o)
    intere = int(np.sum(d[1:] <= dur + 0.05))
    primo = o.secondi(da) if da else 0.0
    ultimo = o.secondi(a) if a else dur
    inizi = [i for i in range(intere - n + 1) if d[i] >= primo - 0.1 and d[i + n] <= ultimo + 0.1]
    if not inizi:
        raise ValueError(f"Lì non ci stanno {n} battute intere: allarga «da»/«a» o accorcia il giro")
    x = _mix(o)
    impronte = [_impronta(x, d[i], d[i + 1]) for i in range(intere)]
    parole = [w for riga in o.parole() for w in riga["words"]]
    battito = 60 / o.progetto["bpm"]
    forte = float(np.sqrt(np.mean(x ** 2)))
    pav = float(np.percentile(impronte, 99)) - 45

    def uguale(i, j):
        return float(np.mean([_simili(impronte[i + k], impronte[j + k], pav) for k in range(n)]))

    voti = []
    for i in inizi:
        j = i + n
        if np.sqrt(np.mean(x[int(d[i] * SR): int(d[j] * SR)] ** 2)) < forte * 0.35:
            continue
        ripete = uguale(i, j) if j + n <= intere else uguale(i - n, i) if i >= n else None
        lati = [_simili(_impronta(x, d[i] + s, d[i] + s + battito, 4), _impronta(x, d[j] + s, d[j] + s + battito, 4), pav)
                for s in (-battito, 0.0) if d[i] + s >= 0 and d[j] + s + battito <= dur + 0.05]
        bordi = float(np.mean(lati)) if lati else _simili(impronte[i], impronte[j - 1], pav)
        rotte = sum(any(w["start"] + 0.04 < d[k] < w["end"] - 0.04 for w in parole) for k in (i, j))
        voto = 0.5 * bordi + 0.5 * (bordi if ripete is None else ripete) - 0.08 * rotte
        voti.append((voto, -i, i, bordi, ripete, rotte))
    if not voti:
        raise ValueError("In quel tratto c'è quasi silenzio: scegline un altro")
    scelti = []
    for v in sorted(voti, reverse=True):
        if all(abs(v[2] - w[2]) >= n for w in scelti):
            scelti.append(v)
        if len(scelti) == 3:
            break
    righe = []
    for _, _, i, bordi, ripete, rotte in scelti:
        nota = f", si ripete uguale al {ripete:.0%}" if ripete is not None else ""
        nota += ", attenzione: un bordo cade su una parola" if rotte else ""
        righe.append(f"battute {i + 1}–{i + n} (da {d[i]:.2f} a {d[i + n]:.2f} s): bordi simili al {bordi:.0%}{nota}")
    return f"Giri di {n} battute, il migliore per primo.\n" + "\n".join(righe)


def prova(o):
    t = np.arange(int(2 * SR)) / SR
    colpi = np.where(t % 0.5 < 0.1, 1.0, 0.25)

    def battuta(f):
        return (0.3 * colpi * np.sin(2 * np.pi * f * t)).astype(np.float32)

    x = np.concatenate([battuta(f) for f in (110, 170, 500, 500, 500, 500, 900, 1500)])
    o.nuova_traccia("Synth", np.stack([x, x], 1), ruolo="synth")
    testo = esegui(o, 2, "", "")
    primo = testo.split("\n")[1]
    assert primo.startswith(("battute 3–4", "battute 4–5")) and "bordi simili al 100%" in primo, testo
    assert "battute 1–1" in esegui(o, 1, "", "battuta 2")
