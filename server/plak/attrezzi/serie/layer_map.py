"""Who plays on each beat, track by track: entries, gaps and layers."""
import numpy as np

PARAMETERS = {"start": ("", "start (“bar 9”, “chorus 3”), empty = from the beginning"),
              "end": ("", "end, empty = to the end; at most 32 bars at a time")}
ALIASES = {"da": "start", "a": "end"}  # it
SR, PASSO, FONDO = 48_000, 4.0, -60.0       # dB per cifra; sotto non si sente niente
LEGENDA = f"9 = loudest, each digit down is {PASSO:g} dB less, “·” = silent"


def livelli(x, bordi):
    """dB di ogni pezzo di `x` fra due bordi (in secondi da quando comincia)."""
    tagli = [round(b * SR) for b in bordi]
    return [20 * np.log10(max(1e-6, float(np.sqrt(np.mean(np.square(x[a:b])))))) if a < b <= len(x) + SR // 100 and a < len(x) else -120.0 for a, b in zip(tagli, tagli[1:])]


def disegna(righe, per):
    """Una riga di cifre per traccia. `righe`: [(nome, livelli)], `per`: movimenti a battuta. Chi non suona mai non c'è."""
    forte = max([-120.0, *(v for _, db in righe for v in db)])
    fatte = []
    for nome, db in righe:
        segni = ["·" if v < max(FONDO, forte - PASSO * 9) else str(max(0, min(9, round(9 - (forte - v) / PASSO)))) for v in db]
        if set(segni) != {"·"}:
            fatte.append(f"  {'|'.join(''.join(segni[i:i + per]) for i in range(0, len(segni), per))}  {nome}")
    return fatte


def run(o, start, end):
    p = o.project
    per, m = p["timeSignature"][0], o.beats()
    if len(m) < 2 or p["duration"] <= 0:
        raise ValueError("The project is empty or its tempo is unknown")
    prima, ultima = int(float(o.bar(o.seconds(start) if start else 0.0))), int(float(o.bar(min(p["duration"], o.seconds(end) if end else p["duration"]) - 0.05)))
    tagliata, ultima = ultima - prima >= 32, min(ultima, prima + 31)
    inizi = [o.seconds(f"bar {b}") for b in range(prima, ultima + 2)]
    bordi = [x + (y - x) * k / per for x, y in zip(inizi, inizi[1:]) for k in range(per)] + [inizi[-1]]
    righe, entrate, basi = [], {}, []
    for t in o.tracks():
        db = livelli(o.audio(t["id"], bordi[0], min(p["duration"], bordi[-1])), [b - bordi[0] for b in bordi])
        righe.append((t["name"], db))
        suona = [v > -45 for v in db]
        for i in range(1, len(db)):
            if suona[i] and not any(suona[max(0, i - per):i]) and sum(suona[i:i + 2]) and i >= per:
                entrate.setdefault(f"{prima + i // per}{f'.{i % per + 1}' if i % per else ''}", []).append(t["name"])
        if t["role"] in ("drums", "bass"):
            basi.append(suona)
    testo = [f"One mark per beat, “|” at each bar, from bar {prima} to {ultima} ({LEGENDA}):", *disegna(righe, per)]
    testo.append("Coming in: " + "; ".join(f"bar {b} {', '.join(n)}" for b, n in entrate.items()) if entrate else "Nothing new comes in after the start.")
    vuoti = [i for i in range(len(bordi) - 1) if basi and not any(s[i] for s in basi) and any(s[j] for s in basi for j in range(max(0, i - 4), i))]
    if vuoti:
        testo.append("Drums and bass drop out at: " + ", ".join(f"{prima + i // per}.{i % per + 1}" for i in vuoti[:16]) + ".")
    return "\n".join(testo) + ("\nAt most 32 bars at a time: get the rest with another `start`." if tagliata else "")


def test(o):
    t = np.arange(int(16 * SR)) / SR
    tono = lambda da, a: np.stack([(0.3 * np.sin(2 * np.pi * 220 * t) * ((t >= da) & (t < a))).astype(np.float32)] * 2, 1)
    o.new_track("Choir", tono(8, 16), role="other")
    testo = run(o, "bar 3", "bar 8")
    riga = next(r for r in testo.splitlines() if r.endswith("  Choir"))
    assert riga.strip().startswith("····|····|") and "·" not in riga.split("|", 2)[2].split("  ")[0], testo
    assert "bar 5 Choir" in testo, testo
