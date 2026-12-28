"""Shortens or lengthens the song: removes or repeats bars, with joins you don’t hear."""
import numpy as np

from plak.core import lang

PARAMETERS = {
    "duration": ("", "length wanted, such as 2:30"),
    "preview": (False, "only say what would change"),
}
ALIASES = {"durata": "duration", "anteprima": "preview"}  # it
SR = 48_000
INCROCIO, ANTICIPO = 0.02, 0.012


def _battute(o):
    p = o.project
    d = list(p["downbeats"] or [])
    passo = float(np.median(np.diff(d))) if len(d) > 1 else 60 / p["bpm"] * p["timeSignature"][0]
    d = d or [0.0]
    while d[-1] < p["duration"] - 0.05:
        d.append(d[-1] + passo)
    return np.array(d)


def _somiglianze(x, d, n):
    """Quanto ogni battuta somiglia a ogni altra (24 bande in 16 istanti)."""
    f = np.full((n, 16, 24), -70.0)
    for i in range(n):
        q = np.linspace(d[i] * SR, d[i + 1] * SR, 17).astype(int)
        for k in range(16):
            seg = x[q[k]: q[k + 1]]
            if len(seg) >= 256:
                spettro = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2 / len(seg)
                banda = np.digitize(np.fft.rfftfreq(len(seg), 1 / SR), np.geomspace(40, 16000, 25))
                f[i, k] = 10 * np.log10(np.bincount(banda, spettro, 26)[1:25] + 1e-7)
    f = np.maximum(f, np.percentile(f, 99) - 45).reshape(n, -1)       # il quasi silenzio non conta
    return np.array([1 - np.abs(f - r).mean(1) / 20 for r in f])


def _scegli(s, d, rotte, canto, fiacche, manca, allunga):
    """I blocchi (prima battuta, quante, volte) da togliere o ripetere, al massimo quattro."""
    n, passo = len(s), float(np.median(np.diff(d)))
    usate, scelte = set(), []
    while manca > passo / 2 and len(scelte) < 4:
        meglio = None
        for k in range(1, n - 1):
            frase = 0.0 if k % 4 == 0 else 0.06 if k % 2 == 0 else 0.18
            for i in range(1, n - k):
                lungo = d[i + k] - d[i]
                if lungo > manca + passo / 2 or usate.intersection(range(i - 1, i + k + 1)):
                    continue
                volte = int(min(4, max(1, (manca + passo / 2) // lungo))) if allunga else 1
                salto = 2 - s[i + k, i] - s[i + k - 1, i - 1]
                voto = salto + frase + 0.25 * (rotte[i] + rotte[i + k]) - 0.5 * min(1.0, volte * lungo / manca)
                if allunga:     # meglio ripetere una volta un pezzo pieno e senza parole, non l'introduzione o la coda
                    voto += 0.3 * canto[i:i + k].mean() + 0.8 * fiacche[i:i + k].mean() + 0.12 * (volte - 1)
                if meglio is None or voto < meglio[0]:
                    meglio = (voto, i, k, volte, float(s[i + k, i]))
        if meglio is None:
            break
        _, i, k, volte, simile = meglio
        scelte.append((i, k, volte, simile))
        usate.update(range(i, i + k))
        manca -= volte * (d[i + k] - d[i])
    return sorted(scelte)


def _aggiusta(x, fine, inizio):
    """Sposta l'attacco del pezzo che segue (±30 ms) dove combacia meglio con ciò che si lascia."""
    w, m = int(0.06 * SR), int(0.03 * SR)
    a, b = int(fine * SR), int(inizio * SR)
    if a - w < 0 or a + w > len(x) or b - w - m < 0 or b + w + m > len(x):
        return inizio
    rif, zona = x[a - w: a + w], x[b - w - m: b + w + m]
    prodotti = np.correlate(zona, rif, "valid")
    energia = np.convolve(zona ** 2, np.ones(len(rif)), "valid")
    voti = prodotti / np.sqrt(energia * np.sum(rif ** 2) + 1e-12)
    return inizio + (int(np.argmax(voti)) - m) / SR if voti.max() > 0.3 else inizio


def _pezzo(c, a, b, dove, entra, esce, midi):
    """La parte di clip dentro [a, b) della vecchia linea, portata a `dove`."""
    cs, ce = c["start"], c["start"] + c["duration"]
    lo, hi = max(a, cs), min(b, ce)
    if hi - lo < 0.005:
        return None
    start, offset, lungo = dove + lo - a, c["offset"] + lo - cs, hi - lo
    fi = c["fadeIn"] if lo - cs < 0.005 else 0.0
    fo = c["fadeOut"] if ce - hi < 0.005 else 0.0
    nuova = {k: c[k] for k in ("name", "gainDb", "muted", "transpose")}
    if midi:
        nuova["notes"] = [{"pitch": n["pitch"], "velocity": n["velocity"], "start": max(0.0, n["start"] - offset),
                           "duration": min(n["start"] + n["duration"], offset + lungo) - max(n["start"], offset)}
                          for n in c["notes"] or [] if n["start"] < offset + lungo - 0.01 and n["start"] + n["duration"] > offset + 0.03]
        offset = 0.0
    else:
        nuova |= {"assetId": c["assetId"], "stretch": c["stretch"]}
        h = INCROCIO / 2
        if entra and lo - a < 0.001:
            if lo - cs >= h and start >= h:
                start, offset, lungo, fi = start - h, offset - h, lungo + h, INCROCIO
            else:
                fi = max(fi, 0.005)
        if esce and b - hi < 0.001:
            if ce - hi >= h:
                lungo, fo = lungo + h, INCROCIO
            else:
                fo = max(fo, 0.005)
    return nuova | {"start": start, "offset": offset, "duration": lungo, "fadeIn": min(fi, lungo), "fadeOut": min(fo, lungo)}


def _rimonta(o, pezzi):
    """Le operazioni che rimettono in fila i pezzi [a, b) del brano: clip, automazioni, griglia, accordi e sezioni."""
    p = o.project
    dove = np.cumsum([0.0] + [b - a for a, b in pezzi])
    stacco = [k > 0 and abs(a - pezzi[k - 1][1]) > 1e-6 for k, (a, _) in enumerate(pezzi)] + [False]
    ops = []
    for t in p["tracks"]:
        for c in t["clips"]:
            nuove = [x for k, (a, b) in enumerate(pezzi)
                     if (x := _pezzo(c, a, b, float(dove[k]), stacco[k], stacco[k + 1], t["kind"] == "midi"))]
            ops.append({"op": "clip.remove", "trackId": t["id"], "clipId": c["id"]})
            ops += [{"op": "clip.add", "trackId": t["id"], "clip": x} for x in nuove]
        for param, punti in t["automation"].items():
            tt, vv = [q["time"] for q in punti], [q["value"] for q in punti]
            nuovi = {}
            for k, (a, b) in enumerate(pezzi):
                e0, e1 = 0.005 * stacco[k], 0.005 * stacco[k + 1]
                for s in [a + e0, *[s for s in tt if a + e0 < s < b - e1], b - e1]:
                    nuovi[round(float(dove[k] + s - a), 4)] = float(np.interp(s, tt, vv))
            ops.append({"op": "automation.set", "trackId": t["id"], "param": param,
                        "points": [{"time": s, "value": v} for s, v in sorted(nuovi.items())]})
    griglia = {nome: [round(max(0.0, float(dove[k]) + s - a), 4) for k, (a, b) in enumerate(pezzi)
                      for s in p[nome] if a - 0.03 <= s < b - 0.03] for nome in ("beats", "downbeats") if p[nome]}
    for nome, chiave in (("chords", "name"), ("sections", "label")):
        voci = []
        for k, (a, b) in enumerate(pezzi):
            for v in p[nome]:
                lo, hi = max(v["start"], a), min(v["end"], b)
                if hi - lo <= 0.15:
                    continue
                s, e = round(float(dove[k]) + lo - a, 4), round(float(dove[k]) + hi - a, 4)
                if voci and voci[-1][chiave] == v[chiave] and abs(voci[-1]["end"] - s) < 0.2:
                    voci[-1]["end"] = e
                else:
                    voci.append({"start": s, "end": e, chiave: v[chiave]})
        if p[nome]:
            griglia[nome] = voci
    return ops + ([{"op": "project.update", "patch": griglia}] if griglia else [])


def _t(s):
    s = round(float(s), 1)
    return f"{int(s // 60)}:{s % 60:04.1f}"


def run(o, duration, preview):
    p = o.project
    dur = p["duration"]
    if dur <= 0:
        raise ValueError(o.say("The project is empty: import a song first"))
    if not str(duration).strip():
        raise ValueError(o.say("Give the length you want, for example “2:30” or 150 seconds"))
    meta = o.seconds(duration)
    d = _battute(o)
    n = int(np.sum(d[1:] <= dur + 0.05))
    passo = float(np.median(np.diff(d)))
    if n < 4:
        raise ValueError(o.say("The song is too short to work in bars: it needs at least four"))
    if abs(meta - dur) <= passo / 2:
        raise ValueError(o.say("The song already lasts {length}: it won’t move by less than half a bar ({half:.1f} s)", length=_t(dur), half=passo / 2))
    if meta < passo * 3:
        raise ValueError(o.say("It can’t be that short: at least {least} are needed", least=_t(passo * 3)))
    x = np.concatenate([o.audio(None, da, min(dur, da + 30)).mean(1) for da in np.arange(0.0, dur - 0.01, 30.0)])
    s = _somiglianze(x, d, n)
    parole = [w for riga in o.lyrics() for w in riga["words"]]
    rotte = [float(any(w["start"] + 0.04 < t < w["end"] - 0.04 for w in parole)) for t in d]
    canto = np.array([np.mean([any(w["start"] < t < w["end"] for w in parole) for t in np.linspace(d[i], d[i + 1], 16)])
                      for i in range(n)])
    allunga = meta > dur
    forza = np.array([np.mean(x[int(d[i] * SR): int(d[i + 1] * SR)] ** 2) for i in range(n)])
    fiacche = (forza < 0.25 * np.percentile(forza, 65)).astype(float)
    scelte = _scegli(s, d[: n + 1], rotte, canto, fiacche, abs(meta - dur), allunga)
    if not scelte:
        raise ValueError(o.say("No whole bars to use: try a length further from the current one"))
    taglio = lambda t: max(0.0, float(t) - ANTICIPO)
    pezzi, pos = [], 0.0
    for i, k, volte, _ in scelte:
        if allunga:
            pezzi.append((pos, taglio(d[i + k])))
            pezzi += [(taglio(d[i]), taglio(d[i + k]))] * volte
            pos = taglio(d[i + k])
        else:
            pezzi.append((pos, taglio(d[i])))
            pos = taglio(d[i + k])
    pezzi.append((pos, dur))
    if p["beats"]:
        for k in range(1, len(pezzi)):
            a, b = pezzi[k]
            if abs(a - pezzi[k - 1][1]) > 1e-6:
                pezzi[k] = (_aggiusta(x, pezzi[k - 1][1], a), b)
    pezzi = [(a, b) for a, b in pezzi if b - a > 0.02]
    nuova = sum(b - a for a, b in pezzi)
    cosa = "; ".join(o.say("bars {a}–{b} ({from_}–{to}) {n} times, join {alike:.0%} alike", a=i + 1, b=i + k, from_=_t(d[i]), to=_t(d[i + k]), n=volte, alike=simile) if volte > 1
                     else o.say("bars {a}–{b} ({from_}–{to}), join {alike:.0%} alike", a=i + 1, b=i + k, from_=_t(d[i]), to=_t(d[i + k]), alike=simile) for i, k, volte, simile in scelte)
    giunte = np.cumsum([b - a for a, b in pezzi])[:-1]
    stacchi = [float(g) for g, prima, dopo in zip(giunte, pezzi, pezzi[1:]) if abs(dopo[0] - prima[1]) > 1e-6]
    dati = {"old": _t(dur), "new": _t(nuova), "what": cosa, "joins": ", ".join(_t(g) for g in stacchi)}
    testo = (o.say("From {old} to {new}: repeating {what}. Joins in the new song at {joins}.", **dati) if allunga
             else o.say("From {old} to {new}: removing {what}. Joins in the new song at {joins}.", **dati))
    if preview:
        return o.say("This is what I would do (nothing changed).") + " " + testo
    if min(simile for *_, simile in scelte) < 0.75:
        testo += " " + o.say("Where the likeness is under 75% the join may be heard: check it.")
    o.apply(_rimonta(o, pezzi), lang.t("Lengthened to {time}", time=_t(nuova)) if allunga else lang.t("Shortened to {time}", time=_t(nuova)))
    return testo + " " + o.say("Listen to a couple of bars around each join.")


def test(o):
    t = np.arange(int(2 * SR)) / SR
    colpi = np.where(t % 0.5 < 0.1, 1.0, 0.25) * np.minimum(1, (t % 0.5) / 0.005)

    def giro(f, quante):
        return np.tile((0.3 * colpi * np.sin(2 * np.pi * f * t)).astype(np.float32), quante)

    x = np.concatenate([giro(200, 4), giro(600, 8), giro(1500, 4)])
    tid = o.new_track("Synth", np.stack([x, x], 1), role="synth")
    o.apply([{"op": "automation.set", "trackId": tid, "param": "gainDb",
                "points": [{"time": 24.0, "value": 0.0}, {"time": 32.0, "value": -12.0}]},
               {"op": "project.update", "patch": {"sections": [{"start": 0, "end": 8, "label": "Intro"},
                {"start": 8, "end": 24, "label": "Verse"}, {"start": 24, "end": 32, "label": "Outro"}]}}], "Base")
    assert "nothing changed" in run(o, "24", True) and o.project["duration"] == 32
    testo = run(o, "0:24", False)
    assert abs(o.project["duration"] - 24) < 0.05 and "100%" in testo, testo
    sezioni = [(s["label"], round(s["start"]), round(s["end"])) for s in o.project["sections"]]
    assert sezioni == [("Intro", 0, 8), ("Verse", 8, 16), ("Outro", 16, 24)], sezioni
    punti = o.track(tid)["automation"]["gainDb"]
    assert abs(max(q["time"] for q in punti) - 24) < 0.05 and min(q["value"] for q in punti) < -11.9
    y = o.audio(tid, dry=True)[:, 0]
    assert np.abs(np.diff(y)).max() < 0.075 and np.abs(y).max() < 0.45, "click at the join"
    quanta = lambda da, f: abs(np.exp(-2j * np.pi * f * np.arange(SR) / SR) @ y[int(da * SR): int(da * SR) + SR])
    assert quanta(2, 200) > 10 * quanta(2, 600) and quanta(10, 600) > 10 * quanta(10, 200) and quanta(18, 1500) > 10 * quanta(18, 600)
    testo = run(o, "32", False)
    assert abs(o.project["duration"] - 32) < 0.05 and "repeating" in testo, testo
    y = o.audio(tid, dry=True)[:, 0]
    assert np.abs(np.diff(y)).max() < 0.075 and abs(y[int(10 * SR): int(11 * SR)]).max() > 0.2
