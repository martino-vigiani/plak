"""Tratti in cui due bassi suonano insieme e si pestano."""
import numpy as np
from scipy.signal import butter, sosfilt

PARAMETRI = {"minimo": (1.0, "movimenti: sovrapposizioni più corte non si segnalano")}
SR = 48_000
NOMI = ("Do", "Do#", "Re", "Mib", "Mi", "Fa", "Fa#", "Sol", "Lab", "La", "Sib", "Si")


def _basse(o, tid):
    """La parte sotto i 160 Hz di una traccia, ridotta a 1 kHz."""
    dur, filtro = o.progetto["duration"], butter(6, 160, fs=SR, output="sos")
    stato, out = np.zeros((len(filtro), 2)), []
    for da in np.arange(0.0, dur - 0.01, 30.0):
        y, stato = sosfilt(filtro, o.audio(tid, da, min(dur, da + 30)).mean(1), zi=stato)
        out.append(y[::48])
    return np.concatenate(out or [np.zeros(1)])


def _nota(x):
    """La nota più forte fra 30 e 180 Hz."""
    spettro = np.abs(np.fft.rfft(x * np.hanning(len(x)), 8192))
    f = np.fft.rfftfreq(8192, 0.001)
    dentro = (f >= 30) & (f <= 180)
    hz = f[dentro][np.argmax(spettro[dentro])]
    return int(round(69 + 12 * np.log2(hz / 440))) % 12


def esegui(o, minimo):
    quali = [t for t in o.tracce() if t["role"] not in ("mix", "drums", "kick", "snare", "toms", "hihat", "cymbals", "vocals")]
    if len(quali) < 2:
        return "C'è al massimo una traccia che può fare da basso: nessun doppione possibile."
    basse = {t["id"]: _basse(o, t["id"]) for t in quali}
    n = min(len(x) for x in basse.values()) // 100
    livelli = {i: 10 * np.log10((x[: n * 100].reshape(n, 100) ** 2).mean(1) + 1e-12) for i, x in basse.items()}
    forte = max((np.percentile(v, 95) for v in livelli.values()), default=-120)
    attive = {i: v > max(forte - 16, -42) for i, v in livelli.items()}
    lungo = max(0.2, float(minimo) * 60 / o.progetto["bpm"])
    trovati = []
    for k, u in enumerate(quali):
        for v in quali[k + 1:]:
            insieme = attive[u["id"]] & attive[v["id"]]
            bordi = np.flatnonzero(np.diff(np.r_[0, insieme.astype(np.int8), 0])).reshape(-1, 2)
            uniti = []
            for a, b in bordi:
                if uniti and a - uniti[-1][1] <= 5:
                    uniti[-1][1] = b
                else:
                    uniti.append([a, b])
            for a, b in uniti:
                if (b - a) * 0.1 >= lungo:
                    note = [_nota(basse[t["id"]][a * 100: min(b * 100, a * 100 + 4000)]) for t in (u, v)]
                    trovati.append((a * 0.1, b * 0.1, u["name"], v["name"], note))
    if not trovati:
        return "Nessun tratto con due bassi insieme."
    trovati.sort()
    totale = sum(b - a for a, b, *_ in trovati)
    righe = [f"battute {o.battuta(a)}→{o.battuta(b)}: {u} e {v}" + (f", note diverse ({NOMI[x]} contro {NOMI[y]})" if x != y else ", stessa nota")
             for a, b, u, v, (x, y) in trovati[:10]]
    return (f"{len(trovati)} tratti con due bassi insieme ({totale:.0f} s in tutto):\n" + "\n".join(righe)
            + ("\n…e altri." if len(trovati) > 10 else "")
            + "\nRimedio: su una delle due tracce un filtro passa-alto a 150 Hz, o silenziarla in quei tratti.")


def prova(o):
    t = np.arange(int(10 * SR)) / SR

    def due(x):
        return np.stack([x, x], 1).astype(np.float32)

    o.nuova_traccia("Basso", due(0.3 * np.sin(2 * np.pi * 55 * t) * (t < 8)), ruolo="bass")
    o.nuova_traccia("Altro basso", due(0.25 * np.sin(2 * np.pi * 73.4 * t) * ((t > 4) & (t < 9)) + 0.2 * np.sin(2 * np.pi * 900 * t)), ruolo="synth")
    testo = esegui(o, 1.0)
    assert "1 tratti" in testo and "battute 3→5" in testo and "note diverse (La contro Re)" in testo, testo
    o.applica([{"op": "track.update", "trackId": o.traccia("Altro basso")["id"], "patch": {"mute": True}}], "Zitto")
    assert "nessun doppione" in esegui(o, 1.0)
