"""Rhythmic chops and gate: everything, or one track, cuts out and back in, in time."""
import numpy as np

from plak.core import lang

PARAMETERS = {
    "start": ("bar 5", "where they begin"),
    "end": ("bar 7", "where they end: from there everything is back"),
    "keep": ("vocals", "what you always hear: one or more tracks, comma separated"),
    "only": ("", "only these tracks are chopped (the “gate” on an organ); empty = everything except `keep`"),
    "step": ("1/8", "how long each chop lasts: 1/4, 1/8, 1/16, 1/32, 1/8t"),
    "pattern": ("x.", "repeats: x = on, . = off (“x..x..x.”)"),
    "tighten": (False, "speeds up: second half at half the step, last quarter halved again"),
    "rise": (0.0, "how many dB quieter it starts, to reach the usual volume"),
}
ALIASES = {"da": "start", "a": "end", "resta": "keep", "cosa": "only", "passo": "step", "schema": "pattern", "stringe": "tighten", "cresce": "rise"}  # it
ZITTO, SCATTO = -100.0, 0.006


def run(o, start, end, keep, only, step, pattern, tighten, rise):
    inizio, fine = o.seconds(start), min(o.seconds(end), o.project["duration"])
    segni = [s for s in str(pattern).lower() if s in "x."]
    if not segni or "." not in segni:
        raise ValueError("`pattern` is written with x and dots, for example “x.”: the dot is where it cuts out")
    try:
        sotto = str(step).lower()
        quanto = 4 / int(sotto.rstrip("t").split("/")[1]) * (2 / 3 if sotto.endswith("t") else 1)
    except (IndexError, ValueError, ZeroDivisionError):
        raise ValueError(f"`step` {step!r} isn’t understood: 1/4, 1/8, 1/16 or 1/8t") from None
    griglia = o.beats()
    if len(griglia) < 2 or fine <= inizio:
        raise ValueError("There is nothing to chop in that span")
    n = np.arange(len(griglia), dtype=float)
    lungo = float(np.median(np.diff(griglia)))
    griglia, n = np.append(griglia, griglia[-1] + lungo * np.arange(1, 9)), np.append(n, n[-1] + np.arange(1, 9))
    primo, ultimo = np.interp([inizio, fine], griglia, n)
    if ultimo - primo < quanto * 2:
        raise ValueError("The span is too short for these chops: it needs at least two steps")
    tagli, qui = [], primo
    while qui < ultimo - 1e-6:
        fatto = (qui - primo) / (ultimo - primo)
        tagli.append(qui)
        qui += quanto / (4 if tighten and fatto >= 0.75 - 1e-6 else 2 if tighten and fatto >= 0.5 - 1e-6 else 1)
    tempi = np.interp([*tagli, ultimo], n, griglia)
    acceso = [segni[i % len(segni)] == "x" for i in range(len(tagli))]
    quali = lambda testo: {o.track(r.strip())["id"] for r in str(testo).split(",") if r.strip()}
    scelte = quali(only)
    fermi = set() if scelte else quali(keep)
    altre = [t for t in o.tracks() if (t["id"] in scelte if scelte else t["id"] not in fermi)]
    if not altre:
        raise ValueError("There is nothing else to cut")
    ops = []
    for t in altre:
        curva = t["automation"].get("gainDb") or [{"time": 0.0, "value": t["gainDb"]}]
        com_era = lambda s: float(np.interp(s, [p["time"] for p in curva], [p["value"] for p in curva]))
        punti = []
        for s, e, si in zip(tempi, tempi[1:], acceso):
            for x in (s, max(s + SCATTO, e - SCATTO)):
                punti.append((float(x), com_era(x) - rise * (fine - x) / (fine - inizio) if si else ZITTO))
        ops.append(o.curve(t["id"], punti))
    o.apply(ops, lang.t("Rhythmic chops from bar {first} to {last}", first=o.bar(inizio), last=o.bar(fine)))
    return f"{acceso.count(False)} chops from bar {o.bar(inizio)} to {o.bar(fine)}, step {step}{', tightening' if tighten else ''}: {'chopped' if scelte else 'kept'} {', '.join(t['name'] for t in o.tracks() if t['id'] in (scelte or fermi))}."


def test(o):
    prima = o.audio(o.track("drums")["id"], 0, 16)
    testo = run(o, "bar 5", "bar 7", "vocals", "", "1/8", "x.", False, 0)
    dopo = o.audio(o.track("drums")["id"], 0, 16)
    assert "8 chops" in testo, testo
    pezzo = lambda x, s, e: float(np.sqrt(np.mean(x[int(s * 48_000):int(e * 48_000)] ** 2)))
    assert np.allclose(prima[:int(7.95 * 48_000)], dopo[:int(7.95 * 48_000)], atol=1e-4), "something changed before the span"
    assert pezzo(dopo, 12.1, 15.9) > 0.9 * pezzo(prima, 12.1, 15.9), "not everything is back after the span"
    for k in range(8):
        assert pezzo(dopo, 8.26 + k * 0.5, 8.48 + k * 0.5) < 0.002, k
        assert pezzo(dopo, 8.01 + k * 0.5, 8.2 + k * 0.5) > 0.5 * pezzo(prima, 8.01 + k * 0.5, 8.2 + k * 0.5), k
    assert "tightening" in run(o, "bar 1", "bar 3", "vocals, bass", "", "1/4", "x.", True, 0)
    basso, voce = (o.audio(o.track(n)["id"], 12, 16) for n in ("bass", "vocals"))
    run(o, "bar 7", "bar 9", "", "bass", "1/16", "x.", False, 12)
    dopo = o.audio(o.track("bass")["id"], 12, 16)
    assert np.allclose(voce, o.audio(o.track("vocals")["id"], 12, 16), atol=1e-4), "the vocals went off too"
    assert pezzo(dopo, 0.14, 0.24) < 0.002 < 0.02 < pezzo(basso, 0.14, 0.24), "the bass is not chopped"
    assert pezzo(dopo, 0.01, 0.11) < 0.4 * pezzo(basso, 0.01, 0.11), "it does not start quieter"
