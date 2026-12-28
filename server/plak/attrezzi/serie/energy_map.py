"""Energia battuta per battuta: pieni, vuoti, salite ed esplosioni del brano."""
import numpy as np

PARAMETRI = {"da": ("", "inizio («battuta 9», «1:23», «ritornello»), vuoto = dall'inizio"),
             "a": ("", "fine, vuoto = alla fine")}
SR = 48_000


def _battute(o):
    """L'inizio di ogni battuta, più la fine dell'ultima."""
    p = o.progetto
    d = list(p["downbeats"] or [])
    passo = float(np.median(np.diff(d))) if len(d) > 1 else 60 / p["bpm"] * p["timeSignature"][0]
    d = d or [0.0]
    while d[-1] < p["duration"] - 0.05:
        d.append(d[-1] + passo)
    return np.array(d)


def _potenze(o, tid, d):
    """Potenza media di ogni battuta."""
    dur, out = o.progetto["duration"], np.zeros(len(d) - 1)
    for i in range(0, len(d) - 1, 16):
        bordi = d[i: i + 17]
        x = o.audio(tid, bordi[0], min(dur, bordi[-1])) if bordi[0] < dur else np.zeros((0, 2))
        for k in range(len(bordi) - 1):
            seg = x[int((bordi[k] - bordi[0]) * SR): int((bordi[k + 1] - bordi[0]) * SR)]
            out[i + k] = float(np.mean(seg ** 2)) if len(seg) else 0.0
    return out


def esegui(o, da, a):
    dur = o.progetto["duration"]
    if dur <= 0:
        raise ValueError("Il progetto è vuoto: prima importa un brano o aggiungi una traccia")
    d = _battute(o)
    primo = o.secondi(da) if da else 0.0
    ultimo = o.secondi(a) if a else dur
    quali = [i for i in range(len(d) - 1) if d[i] < min(ultimo, dur) - 0.05 and d[i + 1] > primo + 0.05]
    if not quali:
        raise ValueError("Fra «da» e «a» non ci sono battute: controlla i due punti")
    db = 10 * np.log10(_potenze(o, None, d) + 1e-10)
    ritmo = [t["id"] for t in o.tracce("drums", "kick", "snare", "toms", "hihat", "cymbals")]
    batteria = sum((_potenze(o, t, d) for t in ritmo), np.zeros(len(d) - 1))
    suona = db[db > -50]
    mezzo = float(np.percentile(suona, 65)) if suona.size else -50.0      # il livello di quando è pieno
    senza = (batteria < 0.05 * np.percentile(batteria, 90)) if batteria.max() > 1e-6 else np.zeros(len(db), bool)

    def tipo(i):
        if db[i] < -50 or db[i] < mezzo - 7:
            return "vuoto"
        if senza[i]:
            return "senza batteria"
        return "leggero" if db[i] < mezzo - 2.5 else "pieno"

    nomi = {i: tipo(i) for i in quali}
    cali = [i for i in quali[1:-1] if nomi[i] != "pieno" and nomi[i - 1] == nomi[i + 1] == "pieno"]
    nomi.update({i: "pieno" for i in cali})         # una battuta sola non spezza il tratto: si dice a parte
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
    tratti = [f"{x + 1}{f'–{y + 1}' if y > x else ''} {nome} ({np.median(db[x:y + 1]):.0f} dB)" for nome, x, y in gruppi]
    testo = (f"Battute {quali[0] + 1}–{quali[-1] + 1}, una tacca a battuta, a gruppi di 8: {barre}\n"
             + "; ".join(tratti) + f". Livello da pieno {mezzo:.0f} dB.")
    for titolo, voci in (("Esplosioni a", [str(i + 1) for i in botti]), ("Salite", salite), ("Vuoti di una battuta", [str(i + 1) for i in cali])):
        if voci:
            testo += f" {titolo}: {', '.join(voci[:12])}."
    return testo


def prova(o):
    t = np.arange(int(16 * SR)) / SR
    livello = np.where(t < 8, 0.08, 0.4)
    livello[(t >= 12) & (t < 14)] = 0.0
    x = (livello * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    o.nuova_traccia("Synth", np.stack([x, x], 1), ruolo="synth")
    testo = esegui(o, "", "")
    assert "Esplosioni a: 5" in testo and "Vuoti di una battuta: 7" in testo and "1–4 vuoto" in testo and "5–8 pieno" in testo, testo
    assert esegui(o, "battuta 5", "battuta 7").startswith("Battute 5–6,")
