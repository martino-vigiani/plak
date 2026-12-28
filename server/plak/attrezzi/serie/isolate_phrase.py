"""Porta una frase cantata su una traccia nuova, cercandola per parole o per tempi."""
import re
import unicodedata
from difflib import SequenceMatcher

import numpy as np

PARAMETRI = {"frase": ("", "le parole della frase, anche a memoria; vuoto se si usano «da» e «a»"),
             "da": ("", "inizio (o, con «frase», vicino a dove cercarla)"),
             "a": ("", "fine"),
             "traccia": ("voce", "la traccia da cui staccare"),
             "togli": (True, "vero = sull'originale la frase tace; falso = resta e se ne fa una copia")}
SR = 48_000


def _piano(testo):
    t = unicodedata.normalize("NFKD", testo.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", " ", t).split()


def _trova(parole, frase, vicino):
    """Il tratto di parole che somiglia di più alla frase."""
    voluta = _piano(frase)
    voti = []
    for n in range(max(1, len(voluta) - 1), len(voluta) + 2):
        for i in range(len(parole) - n + 1):
            detto = " ".join(w for p in parole[i: i + n] for w in _piano(p["text"]))
            voto = SequenceMatcher(None, " ".join(voluta), detto, autojunk=False).ratio()
            voti.append((round(voto, 2), -abs(parole[i]["start"] - vicino), -i, i, n))
    if not voti or max(voti)[0] < 0.6:
        raise ValueError(f"Non trovo «{frase[:40]}» fra le parole: controlla con lo strumento «parole» o usa «da» e «a»")
    _, _, _, i, n = max(voti)
    return i, i + n - 1


def _quieto(x, t0, da, a):
    """L'istante più silenzioso fra `da` e `a` (x comincia a t0)."""
    punti = np.arange(da, a, 0.005)
    if not len(punti):
        return da
    forza = [np.mean(x[max(0, int((s - t0 - 0.004) * SR)): int((s - t0 + 0.004) * SR) + 1] ** 2) for s in punti]
    return float(punti[int(np.argmin(forza))])


def esegui(o, frase, da, a, traccia, togli):
    t = o.traccia(traccia)
    dur = o.progetto["duration"]
    if frase:
        parole = [w for v in o.parole(t["id"]) for w in v["words"]]
        if not parole:
            raise ValueError("Di questa traccia non si conoscono le parole: usa lo strumento «parole» oppure passa «da» e «a»")
        i, k = _trova(parole, frase, o.secondi(da) if da else 0.0)
        s, e = parole[i]["start"], parole[k]["end"]
        t0 = max(0.0, s - 0.3)
        x = o.audio(t["id"], t0, min(dur, e + 0.4), asciutta=True)
        prima = parole[i - 1]["end"] - 0.02 if i else 0.0
        dopo = parole[k + 1]["start"] + 0.02 if k + 1 < len(parole) else dur
        s = _quieto(x, t0, max(t0, min(s - 0.01, max(prima, s - 0.12))), s + 0.02)
        e = _quieto(x, t0, e - 0.01, max(e, min(dopo, e + 0.2, dur)))
        nome = " ".join(w["text"] for w in parole[i: k + 1])
    elif da and a:
        s, e = o.secondi(da), min(dur, o.secondi(a))
        nome = f"{o.battuta(s)}–{o.battuta(e)}"
    else:
        raise ValueError("Dimmi quale frase: le parole in «frase», oppure «da» e «a»")
    if e - s < 0.05 or s >= dur:
        raise ValueError("Il tratto è vuoto o fuori dal brano: controlla «da» e «a»")
    x = np.array(o.audio(t["id"], s, e, asciutta=True))
    if np.abs(x).max(initial=0) < 1e-4:
        raise ValueError(f"In quel tratto «{t['name']}» è in silenzio: scegli altri tempi")
    fi, fo = min(int(0.008 * SR), len(x) // 2), min(int(0.02 * SR), len(x) // 2)
    x[:fi] *= np.linspace(0, 1, fi)[:, None]
    x[len(x) - fo:] *= np.linspace(1, 0, fo)[:, None]
    punti = t["automation"].get("gainDb", [])
    volume = float(np.interp(s, [q["time"] for q in punti], [q["value"] for q in punti])) if punti else t["gainDb"]
    nuova = {"name": f"Frase «{nome[:30]}»", "kind": "audio", "role": "vocals", "gainDb": round(max(-100.0, min(24.0, volume)), 2),
             "pan": t["pan"], "effects": [{k: f[k] for k in ("type", "params", "enabled")} for f in t["effects"] if f["type"] != "duck"],
             "clips": [{"start": s, "duration": len(x) / SR, "assetId": o.nuovo_audio(x), "name": nome[:60]}]}
    ops = [{"op": "track.add", "track": nuova}]
    if togli:
        tt = sorted({round(max(0.0, v), 4) for v in (s - 0.004, s + 0.006, e - 0.006, e + 0.004)} | {q["time"] for q in punti})
        vecchi = np.interp(tt, [q["time"] for q in punti], [q["value"] for q in punti]) if punti else np.full(len(tt), t["gainDb"])
        via = np.interp(tt, [s - 0.004, s + 0.006, e - 0.006, e + 0.004], [0, -200, -200, 0])
        ops.append({"op": "automation.set", "trackId": t["id"], "param": "gainDb",
                    "points": [{"time": v, "value": float(np.clip(w, -100, 24))} for v, w in zip(tt, vecchi + via)]})
    o.applica(ops, f"Staccata la frase «{nome[:40]}»")
    return (f"Frase «{nome}» (battuta {o.battuta(s)}, {s:.2f}–{e:.2f} s) sulla traccia «{nuova['name']}»"
            + (f"; su «{t['name']}» lì ora tace." if togli else "; l'originale è rimasto."))


def prova(o):
    t = np.arange(int(8 * SR)) / SR
    x = (0.3 * np.sin(2 * np.pi * 300 * t) * (((t > 1) & (t < 2)) | ((t > 3) & (t < 4)))).astype(np.float32)
    tid = o.nuova_traccia("Voce", np.stack([x, x], 1), ruolo="vocals")
    testo = esegui(o, "", "2.9", "4.1", "voce", True)
    assert "tace" in testo, testo
    nuova = next(q for q in o.tracce() if q["name"].startswith("Frase"))
    livello = lambda i, da, a: float(np.abs(o.audio(i, da, a)).max())
    assert livello(nuova["id"], 3.2, 3.8) > 0.29 and livello(nuova["id"], 1.2, 1.8) < 1e-4
    assert livello(tid, 3.1, 3.9) < 1e-3 and livello(tid, 1.2, 1.8) > 0.29
    assert np.abs(o.audio(None, 3.2, 3.8)).max() < 0.33
    for senza in (("ciao", "", ""), ("", "", ""), ("", "6", "7")):
        try:
            esegui(o, *senza, tid, True)
        except ValueError as e:
            assert len(str(e)) > 20
        else:
            raise AssertionError(senza)
