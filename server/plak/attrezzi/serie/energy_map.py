"""Energy bar by bar: the song’s full parts, gaps, builds and drops."""
import numpy as np

PARAMETERS = {
    "start": ("", "start", "moment"),
    "end": ("", "end", "moment"),
}
ALIASES = {"da": "start", "a": "end"}  # it
SR = 48_000


def _battute(o):
    """L'inizio di ogni battuta, più la fine dell'ultima."""
    p = o.project
    d = list(p["downbeats"] or [])
    passo = float(np.median(np.diff(d))) if len(d) > 1 else 60 / p["bpm"] * p["timeSignature"][0]
    d = d or [0.0]
    while d[-1] < p["duration"] - 0.05:
        d.append(d[-1] + passo)
    return np.array(d)


def _potenze(o, tid, d):
    """Potenza media di ogni battuta."""
    dur, out = o.project["duration"], np.zeros(len(d) - 1)
    for i in range(0, len(d) - 1, 16):
        bordi = d[i: i + 17]
        x = o.audio(tid, bordi[0], min(dur, bordi[-1])) if bordi[0] < dur else np.zeros((0, 2))
        for k in range(len(bordi) - 1):
            seg = x[int((bordi[k] - bordi[0]) * SR): int((bordi[k + 1] - bordi[0]) * SR)]
            out[i + k] = float(np.mean(seg ** 2)) if len(seg) else 0.0
    return out


def run(o, start, end):
    dur = o.project["duration"]
    if dur <= 0:
        raise ValueError(o.say("The project is empty: import a song or add a track first"))
    d = _battute(o)
    primo = o.seconds(start) if start else 0.0
    ultimo = o.seconds(end) if end else dur
    quali = [i for i in range(len(d) - 1) if d[i] < min(ultimo, dur) - 0.05 and d[i + 1] > primo + 0.05]
    if not quali:
        raise ValueError(o.say("There are no bars between `start` and `end`: check the two points"))
    db = 10 * np.log10(_potenze(o, None, d) + 1e-10)
    ritmo = [t["id"] for t in o.tracks("drums", "kick", "snare", "toms", "hihat", "cymbals")]
    batteria = sum((_potenze(o, t, d) for t in ritmo), np.zeros(len(d) - 1))
    suona = db[db > -50]
    mezzo = float(np.percentile(suona, 65)) if suona.size else -50.0      # il livello di quando è pieno
    senza = (batteria < 0.05 * np.percentile(batteria, 90)) if batteria.max() > 1e-6 else np.zeros(len(db), bool)

    def tipo(i):
        if db[i] < -50 or db[i] < mezzo - 7:
            return "empty"
        if senza[i]:
            return "no drums"
        return "light" if db[i] < mezzo - 2.5 else "full"

    nomi = {i: tipo(i) for i in quali}
    cali = [i for i in quali[1:-1] if nomi[i] != "full" and nomi[i - 1] == nomi[i + 1] == "full"]
    nomi.update({i: "full" for i in cali})         # una battuta sola non spezza il tratto: si dice a parte
    gruppi = []
    for i in quali:
        if gruppi and gruppi[-1][0] == nomi[i]:
            gruppi[-1][2] = i
        else:
            gruppi.append([nomi[i], i, i])
    botti = [i for i in quali if i and db[i] - db[i - 1] >= 3.5 and db[i] >= mezzo - 0.5 and i - 1 not in cali]
    salite = []
    for i in quali:
        if i >= 2 and db[i] - db[i - 2] >= 2.5 and db[i - 1] - db[i - 2] > 0.5 and db[i] - db[i - 1] > 0.5:
            salite.append(f"{i - 1}–{i + 1}")
    scala = np.clip((db - (mezzo - 14)) / 17 * 7, 0, 7).round().astype(int)
    barre = "".join("▁▂▃▄▅▆▇█"[scala[i]] + (" " if (n + 1) % 8 == 0 else "") for n, i in enumerate(quali)).strip()
    detti = {"empty": o.say("empty##energy"), "no drums": o.say("no drums"), "light": o.say("light##energy"), "full": o.say("full##energy")}
    tratti = [f"{x + 1}{f'–{y + 1}' if y > x else ''} {detti[nome]} ({np.median(db[x:y + 1]):.0f} dB)" for nome, x, y in gruppi]
    testo = (o.say("Bars {first}–{last}, one mark per bar, in groups of 8:\n{marks}", first=quali[0] + 1, last=quali[-1] + 1, marks=barre) + "\n"
             + "; ".join(tratti) + ". " + o.say("Level when full {level:.0f} dB.", level=mezzo))
    for titolo, voci in ((o.say("Drops at"), [str(i + 1) for i in botti]), (o.say("Builds"), salite), (o.say("One-bar gaps"), [str(i + 1) for i in cali])):
        if voci:
            testo += f" {titolo}: {', '.join(voci[:12])}."
    return testo


def test(o):
    t = np.arange(int(16 * SR)) / SR
    livello = np.where(t < 8, 0.08, 0.4)
    livello[(t >= 12) & (t < 14)] = 0.0
    x = (livello * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    o.new_track("Synth", np.stack([x, x], 1), role="synth")
    testo = run(o, "", "")
    assert "Drops at: 5" in testo and "One-bar gaps: 7" in testo and "1–4 empty" in testo and "5–8 full" in testo, testo
    assert run(o, "bar 5", "bar 7").startswith("Bars 5–6,")
