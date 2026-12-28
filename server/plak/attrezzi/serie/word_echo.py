"""A tempo-synced echo tail on just the last word of a line (or a word you pick)."""
import re
from difflib import SequenceMatcher

import numpy as np
from scipy.signal import butter, sosfilt

from plak.core import lang

PARAMETERS = {
    "at": ("", "moment in the line: the echo goes on its last word", "moment"),
    "word": ("", "exact word, instead of the last one"),
    "every": ("1/4", "distance between echoes", ["1/2", "1/4", "3/16", "1/8", "1/16"]),
    "repeats": (4, "how many echoes", [1, 12]),
    "feedback": (0.6, "how much is left at each repeat", [0.2, 0.9]),
    "track": ("vocals", "sung track", "track"),
}
ALIASES = {"punto": "at", "parola": "word", "ogni": "every", "ripetizioni": "repeats", "forza": "feedback", "traccia": "track"}  # it
SR = 48_000


def _scegli(o, versi, parola, punto):
    """(inizio, fine, testo) della parola, dai versi noti."""
    piano = lambda s: re.sub(r"\W+", "", s.lower())
    if parola:
        trovate = [(k == len(v["words"]) - 1, -abs(w["start"] - (punto or 0.0)), w) for v in versi for k, w in enumerate(v["words"])
                   if SequenceMatcher(None, piano(parola), piano(w["text"])).ratio() >= 0.75]
        if not trovate:
            raise ValueError(o.say("The word “{word}” isn’t among the known ones: check it with `read_lyrics`", word=parola[:30]))
        w = max(trovate, key=lambda x: (x[1], x[0]) if punto is not None else (x[0], x[1]))[2]
    else:
        primi = [v for v in versi if v["start"] <= punto + 0.3]
        dentro = [v for v in primi if punto <= v["end"]]
        w = (dentro or primi or versi)[-1]["words"][-1]
    return w["start"], w["end"], w["text"]


def run(o, at, word, every, repeats, feedback, track):
    t = o.track(track)
    dur = o.project["duration"]
    quando = o.seconds(at) if at else None
    if quando is None and not word:
        raise ValueError(o.say("Point to the line with `at` (for example “bar 9”) or give the `word`"))
    if quando is not None and quando > dur + 0.01:
        raise ValueError(o.say("The point is past the end of the song ({length:.1f} s)", length=dur))
    try:
        num, den = (int(v) for v in str(every).split("/"))
        passo = 60 / o.project["bpm"] * 4 * num / den
        assert passo > 0.02
    except (ValueError, ZeroDivisionError, AssertionError):
        raise ValueError(o.say("`every` is written as a note fraction: 1/4, 1/8, 3/16, 1/2")) from None
    versi = o.lyrics(t["id"])
    if versi:
        s, e, detta = _scegli(o, versi, word, quando)
    else:
        if quando is None:
            raise ValueError(o.say("The words of this track are unknown: set `at` at the end of the word"))
        da = max(0.0, quando - 2.0)
        x = o.audio(t["id"], da, min(dur, quando + 0.2), dry=True)
        m = len(x) // 480
        forti = np.abs(x[: m * 480]).reshape(m, -1).max(1) if m else np.zeros(1)
        vivi = np.flatnonzero(forti > max(0.01, forti.max() * 0.1))
        if not vivi.size:
            raise ValueError(o.say("The track is silent before that point: put `at` right after the word"))
        e = da + (vivi[-1] + 1) * 0.01
        buchi = np.flatnonzero(np.diff(vivi) > 8)
        s = max(e - 0.6, da + vivi[buchi[-1] + 1 if buchi.size else 0] * 0.01)
        detta = lang.t("last bit")
    s, e = max(0.0, s - 0.02), min(dur, e + 0.06)
    x = np.array(o.audio(t["id"], s, e, dry=True), np.float64) if e - s > 0.03 else np.zeros((0, 2))
    if np.abs(x).max(initial=0) < 1e-3:
        raise ValueError(o.say("The vocals are silent there: pick another point"))
    fi, fo = int(0.01 * SR), min(int(0.06 * SR), len(x) // 2)
    x[:fi] *= np.linspace(0, 1, fi)[:, None]
    x[len(x) - fo:] *= np.linspace(1, 0, fo)[:, None]
    quante, resta = int(min(12, max(1, repeats))), float(min(0.9, max(0.2, feedback)))
    d = int(passo * SR)
    out = np.zeros(((quante - 1) * d + len(x) + SR // 20, 2))
    for k in range(quante):
        filtro = butter(2, [250, max(1400, 7000 * 0.75 ** k)], "bandpass", fs=SR, output="sos")
        eco = sosfilt(filtro, np.pad(x, ((0, SR // 20), (0, 0))), axis=0) * resta ** (k + 1)
        eco[:, k % 2] *= 0.6          # un po' a destra e un po' a sinistra
        out[k * d: k * d + len(eco)] += eco
    out *= min(1.0, 0.8 / max(1e-9, np.abs(out).max()))
    out[-480:] *= np.linspace(1, 0, 480)[:, None]
    inizio = s + passo
    nome = lang.t("Echo “{word}”", word=detta[:30])
    o.apply([{"op": "track.add", "track": {
        "name": nome, "kind": "audio", "role": "fx", "gainDb": t["gainDb"], "pan": t["pan"],
        "effects": [{"type": "reverb", "params": {"space": "plate", "mix": 0.22, "decay": 1.2}}],
        "clips": [{"start": inizio, "duration": len(out) / SR, "assetId": o.new_audio(out), "name": nome}]}}], nome)
    fine = inizio + len(out) / SR
    dopo = o.audio(t["id"], e, min(dur, fine)) if min(dur, fine) - e > 0.05 else np.zeros((0, 2))
    coperto = float(np.mean(np.abs(dopo[: len(dopo) // 960 * 960]).reshape(-1, 1920).max(1) > 0.03)) if len(dopo) >= 960 else 0.0
    nota = o.say("The vocals come back in there: if they clash, use fewer repeats or less feedback.") if coperto > 0.4 else o.say("The vocals leave room there.")
    return o.say("Echo on “{word}” (bar {bar}, {start:.2f} s): {n} repeats every {step:.2f} s, up to bar {last}, on the track “{new}”.",
                 word=detta, bar=o.bar(s), start=s, n=quante, step=passo, last=o.bar(fine), new=nome) + " " + nota


def test(o):
    t = np.arange(int(8 * SR)) / SR
    x = (0.4 * np.sin(2 * np.pi * 800 * t) * ((t >= 1.0) & (t < 1.3))).astype(np.float32)
    voce = o.new_track("Vocals", np.stack([x, x], 1), role="vocals")
    testo = run(o, "1.3", "", "1/4", 3, 0.6, "vocals")
    assert "3 repeats every 0.50 s" in testo and "leave room" in testo, testo
    eco = next(q for q in o.tracks() if q["id"] != voce)
    y = o.audio(eco["id"], dry=True)[:, :].max(1)
    forza = lambda s: float(np.abs(y[int(s * SR): int((s + 0.2) * SR)]).max())
    primo, secondo, terzo = forza(1.55), forza(2.05), forza(2.55)
    assert forza(1.0) < 1e-4 and 0.3 > primo > secondo > terzo > 0.05, (primo, secondo, terzo)
    for sbagliato in (("", "", "1/4"), ("1.3", "", "fast"), ("6", "", "1/4")):
        try:
            run(o, *sbagliato, 3, 0.6, "vocals")
        except ValueError:
            continue
        raise AssertionError(sbagliato)
