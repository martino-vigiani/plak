"""Moves a sung phrase to a new track, finding it by its words or by times."""
import re
import unicodedata
from difflib import SequenceMatcher

import numpy as np

from plak.core import lang

PARAMETERS = {
    "phrase": ("", "words of the phrase, even from memory (or leave them out and give the stretch)"),
    "start": ("", "start (with `phrase`: where to look near)", "moment"),
    "end": ("", "end", "moment"),
    "track": ("vocals", "track to take it from", "track"),
    "remove": (True, "silence it on the original track"),
}
ALIASES = {"frase": "phrase", "da": "start", "a": "end", "traccia": "track", "togli": "remove"}  # it
SR = 48_000


def _piano(testo):
    t = unicodedata.normalize("NFKD", testo.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", " ", t).split()


def _trova(o, parole, frase, vicino):
    """Il tratto di parole che somiglia di più alla frase."""
    voluta = _piano(frase)
    voti = []
    for n in range(max(1, len(voluta) - 1), len(voluta) + 2):
        for i in range(len(parole) - n + 1):
            detto = " ".join(w for p in parole[i: i + n] for w in _piano(p["text"]))
            voto = SequenceMatcher(None, " ".join(voluta), detto, autojunk=False).ratio()
            voti.append((round(voto, 2), -abs(parole[i]["start"] - vicino), -i, i, n))
    if not voti or max(voti)[0] < 0.6:
        raise ValueError(o.say("“{phrase}” isn’t among the words: check with `read_lyrics` or use `start` and `end`", phrase=frase[:40]))
    _, _, _, i, n = max(voti)
    return i, i + n - 1


def _quieto(x, t0, da, a):
    """L'istante più silenzioso fra `da` e `a` (x comincia a t0)."""
    punti = np.arange(da, a, 0.005)
    if not len(punti):
        return da
    forza = [np.mean(x[max(0, int((s - t0 - 0.004) * SR)): int((s - t0 + 0.004) * SR) + 1] ** 2) for s in punti]
    return float(punti[int(np.argmin(forza))])


def run(o, phrase, start, end, track, remove):
    t = o.track(track)
    dur = o.project["duration"]
    if phrase:
        parole = [w for v in o.lyrics(t["id"]) for w in v["words"]]
        if not parole:
            raise ValueError(o.say("The words of this track are unknown: use `read_lyrics`, or pass `start` and `end`"))
        i, k = _trova(o, parole, phrase, o.seconds(start) if start else 0.0)
        s, e = parole[i]["start"], parole[k]["end"]
        t0 = max(0.0, s - 0.3)
        x = o.audio(t["id"], t0, min(dur, e + 0.4), dry=True)
        prima = parole[i - 1]["end"] - 0.02 if i else 0.0
        dopo = parole[k + 1]["start"] + 0.02 if k + 1 < len(parole) else dur
        s = _quieto(x, t0, max(t0, min(s - 0.01, max(prima, s - 0.12))), s + 0.02)
        e = _quieto(x, t0, e - 0.01, max(e, min(dopo, e + 0.2, dur)))
        nome = " ".join(w["text"] for w in parole[i: k + 1])
    elif start and end:
        s, e = o.seconds(start), min(dur, o.seconds(end))
        nome = f"{o.bar(s)}–{o.bar(e)}"
    else:
        raise ValueError(o.say("Which phrase? Give its words in `phrase`, or `start` and `end`"))
    if e - s < 0.05 or s >= dur:
        raise ValueError(o.say("The span is empty or outside the song: check `start` and `end`"))
    x = np.array(o.audio(t["id"], s, e, dry=True))
    if np.abs(x).max(initial=0) < 1e-4:
        raise ValueError(o.say("“{name}” is silent in that span: pick other times", name=t["name"]))
    fi, fo = min(int(0.008 * SR), len(x) // 2), min(int(0.02 * SR), len(x) // 2)
    x[:fi] *= np.linspace(0, 1, fi)[:, None]
    x[len(x) - fo:] *= np.linspace(1, 0, fo)[:, None]
    punti = t["automation"].get("gainDb", [])
    volume = float(np.interp(s, [q["time"] for q in punti], [q["value"] for q in punti])) if punti else t["gainDb"]
    nuova = {"name": lang.t("Phrase “{words}”", words=nome[:30]), "kind": "audio", "role": "vocals", "gainDb": round(max(-100.0, min(24.0, volume)), 2),
             "pan": t["pan"], "effects": [{k: f[k] for k in ("type", "params", "enabled")} for f in t["effects"] if f["type"] != "duck"],
             "clips": [{"start": s, "duration": len(x) / SR, "assetId": o.new_audio(x), "name": nome[:60]}]}
    ops = [{"op": "track.add", "track": nuova}]
    if remove:
        tt = sorted({round(max(0.0, v), 4) for v in (s - 0.004, s + 0.006, e - 0.006, e + 0.004)} | {q["time"] for q in punti})
        vecchi = np.interp(tt, [q["time"] for q in punti], [q["value"] for q in punti]) if punti else np.full(len(tt), t["gainDb"])
        via = np.interp(tt, [s - 0.004, s + 0.006, e - 0.006, e + 0.004], [0, -200, -200, 0])
        ops.append({"op": "automation.set", "trackId": t["id"], "param": "gainDb",
                    "points": [{"time": v, "value": float(np.clip(w, -100, 24))} for v, w in zip(tt, vecchi + via)]})
    o.apply(ops, lang.t("Isolated the phrase “{words}”", words=nome[:40]))
    dati = {"phrase": nome, "bar": o.bar(s), "start": s, "end": e, "new": nuova["name"], "name": t["name"]}
    return (o.say("Phrase “{phrase}” (bar {bar}, {start:.2f}–{end:.2f} s) on the track “{new}”; “{name}” is now silent there.", **dati) if remove
            else o.say("Phrase “{phrase}” (bar {bar}, {start:.2f}–{end:.2f} s) on the track “{new}”; the original is still there.", **dati))


def test(o):
    t = np.arange(int(8 * SR)) / SR
    x = (0.3 * np.sin(2 * np.pi * 300 * t) * (((t > 1) & (t < 2)) | ((t > 3) & (t < 4)))).astype(np.float32)
    tid = o.new_track("Vocals", np.stack([x, x], 1), role="vocals")
    testo = run(o, "", "2.9", "4.1", "vocals", True)
    assert "now silent" in testo, testo
    nuova = next(q for q in o.tracks() if q["id"] != tid)
    livello = lambda i, da, a: float(np.abs(o.audio(i, da, a)).max())
    assert livello(nuova["id"], 3.2, 3.8) > 0.29 and livello(nuova["id"], 1.2, 1.8) < 1e-4
    assert livello(tid, 3.1, 3.9) < 1e-3 and livello(tid, 1.2, 1.8) > 0.29
    assert np.abs(o.audio(None, 3.2, 3.8)).max() < 0.33
    for senza in (("hello", "", ""), ("", "", ""), ("", "6", "7")):
        try:
            run(o, *senza, tid, True)
        except ValueError as e:
            assert len(str(e)) > 20
        else:
            raise AssertionError(senza)
