"""Coda rovesciata che cresce e porta dentro a una parola o a un colpo."""
import numpy as np
from scipy.signal import butter, fftconvolve, sosfilt

PARAMETRI = {"punto": ("", "l'attacco a cui portare: l'inizio di una parola o di un colpo («battuta 9», secondi)"),
             "traccia": ("voce", "da quale traccia prendere il suono"),
             "movimenti": (4.0, "quanto dura la salita, in movimenti (4 = una battuta)"),
             "livello": (-6.0, "volume in dB rispetto al suono di partenza")}
SR = 48_000


def esegui(o, punto, traccia, movimenti, livello):
    if not punto:
        raise ValueError("Indica «punto»: l'attacco a cui deve portare, per esempio «battuta 9»")
    t = o.traccia(traccia)
    dur, movimento = o.progetto["duration"], 60 / o.progetto["bpm"]
    a = o.secondi(punto)
    if a >= dur - 0.05:
        raise ValueError(f"Il punto è alla fine del brano o oltre ({dur:.1f} s): serve un suono subito dopo")
    x = np.array(o.audio(t["id"], a, min(dur, a + movimento), asciutta=True), np.float64)
    picco = float(np.abs(x).max(initial=0))
    if picco < 1e-3:
        raise ValueError(f"Subito dopo il punto «{t['name']}» è in silenzio: sposta il punto sull'attacco o cambia traccia")
    lungo = min(max(0.5, min(16.0, float(movimenti))) * movimento, a)
    n = int(lungo * SR)
    if n < SR // 5:
        raise ValueError("Il punto è troppo vicino all'inizio del brano: davanti non c'è spazio per la salita")
    f = min(480, len(x) // 4)
    x[:f // 4] *= np.linspace(0, 1, f // 4)[:, None]
    x[len(x) - f:] *= np.linspace(1, 0, f)[:, None]
    rumore = np.random.default_rng(0).standard_normal((n, 2)) * np.exp(-5.5 * np.arange(n) / n)[:, None]
    coda = fftconvolve(x, rumore, axes=0)[:n]
    coda /= max(1e-9, np.abs(coda).max())
    coda[: min(n, len(x))] += 0.6 * x[:n] / picco
    y = sosfilt(butter(2, 200, "highpass", fs=SR, output="sos"), coda, axis=0)[::-1].copy()
    su = int(n * 0.25)
    y[:su] *= np.linspace(0, 1, su)[:, None]
    y[n - 240:] *= np.linspace(1, 0, 240)[:, None]
    y *= min(0.9, picco * 10 ** (float(livello) / 20)) / max(1e-9, np.abs(y).max())
    inizio = max(0.0, a - n / SR)
    nome = f"Reverse a {o.battuta(a)}"
    o.applica([{"op": "track.add", "track": {"name": nome, "kind": "audio", "role": "fx", "gainDb": t["gainDb"], "pan": t["pan"],
                "clips": [{"start": inizio, "duration": n / SR, "assetId": o.nuovo_audio(y), "name": nome}]}}], nome)
    return (f"Coda rovesciata di «{t['name']}» da battuta {o.battuta(inizio)} a {o.battuta(a)} ({inizio:.2f}–{a:.2f} s), "
            f"sulla traccia «{nome}».")


def prova(o):
    t = np.arange(int(8 * SR)) / SR
    x = (0.4 * np.sin(2 * np.pi * 600 * t) * ((t >= 4) & (t < 4.5))).astype(np.float32)
    o.nuova_traccia("Voce", np.stack([x, x], 1), ruolo="vocals")
    testo = esegui(o, "4", "voce", 4.0, -6.0)
    assert "2.00–4.00" in testo, testo
    y = o.audio(o.traccia("Reverse a 3")["id"], asciutta=True)[:, 0]
    forza = lambda da, a: float(np.sqrt(np.mean(y[int(da * SR): int(a * SR)] ** 2)))
    assert forza(2.0, 2.5) < forza(2.5, 3.0) < forza(3.5, 3.99) and np.abs(y[int(4.0 * SR) + 100:]).max(initial=0) < 1e-4
    assert np.abs(y).max() < 0.21 and abs(y[int(2 * SR)]) < 1e-3
    for dove in ("6", "0.05", "7.99", ""):
        try:
            esegui(o, dove, "voce", 4.0, -6.0)
        except ValueError as e:
            assert len(str(e)) > 20
        else:
            raise AssertionError(dove)
