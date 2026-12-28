"""Dove entra e dove esce ogni strumento, in battute e tempi."""
import numpy as np

PARAMETRI = {"traccia": ("", "una sola traccia, vuoto = tutte quelle che si sentono"),
             "pausa": (1.0, "battute di silenzio sotto cui non conta come uscita")}
SR = 48_000


def _livelli(o, tid, passo=0.01):
    """Volume in dB ogni `passo` secondi, leggendo a pezzi."""
    n, dur, out = round(passo * SR), o.progetto["duration"], []
    for da in np.arange(0.0, dur - passo, 30.0):
        x = o.audio(tid, da, min(dur, da + 30))
        m = len(x) // n
        out.append((x[: m * n] ** 2).reshape(m, 2 * n).mean(1))
    return 10 * np.log10(np.concatenate(out or [np.zeros(1)]) + 1e-12)


def _tratti(acceso, passo, buco, minimo):
    """Gli intervalli in secondi in cui `acceso` è vero: pause sotto `buco` unite, tratti sotto `minimo` via."""
    bordi = np.flatnonzero(np.diff(np.r_[0, acceso.astype(np.int8), 0]))
    out = []
    for a, b in bordi.reshape(-1, 2) * passo:
        if out and a - out[-1][1] < buco:
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(float(a), float(b)) for a, b in out if b - a >= minimo]


def _t(s):
    s = round(float(s), 1)
    return f"{int(s // 60)}:{s % 60:04.1f}"


def esegui(o, traccia, pausa):
    p = o.progetto
    scelte = [o.traccia(traccia)] if traccia else o.tracce()
    scelte = [t for t in scelte if t["role"] != "mix"] or scelte
    if not scelte or p["duration"] <= 0:
        raise ValueError("Il progetto è vuoto: prima importa un brano o aggiungi una traccia")
    movimento = 60 / p["bpm"]
    righe = []
    for i, t in enumerate(scelte):
        o.avanza(i / len(scelte), t["name"])
        db = _livelli(o, t["id"])
        vivi = db[db > -65]
        tratti = []
        if vivi.size:
            soglia = max(np.percentile(vivi, 95) - 28, -52)
            tratti = _tratti(db > soglia, 0.01, pausa * movimento * p["timeSignature"][0], movimento / 2)
        if not tratti:
            righe.append(f"{t['name']}: in silenzio")
            continue
        pezzi = [f"{o.battuta(a)}→{o.battuta(b)} ({_t(a)}–{_t(b)})" for a, b in tratti[:10]]
        righe.append(f"{t['name']}: " + ", ".join(pezzi) + (f", e altri {len(tratti) - 10}" if len(tratti) > 10 else ""))
    return "Entrate→uscite in battute (l'uscita è il punto in cui smette).\n" + "\n".join(righe)


def prova(o):
    def tono(f, da, a, tot=12.0):
        t = np.arange(int(tot * SR)) / SR
        x = (0.3 * np.sin(2 * np.pi * f * t) * ((t >= da) & (t < a))).astype(np.float32)
        return np.stack([x, x], 1)

    o.nuova_traccia("Batteria", tono(200, 4, 8), ruolo="drums")
    o.nuova_traccia("Basso", tono(80, 2, 10), ruolo="bass")
    o.nuova_traccia("Vuota", tono(80, 0, 0), ruolo="other")
    testo = esegui(o, "", 1.0)
    assert "Batteria: 3→5 (0:04.0–0:08.0)" in testo, testo
    assert "Basso: 2→6" in testo and "Vuota: in silenzio" in testo, testo
    assert esegui(o, "Basso", 1.0).count("\n") == 1
