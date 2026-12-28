"""Controllo degli strumenti con misure: intonazione, volume, note mute, scatti, tempi. `python -m plak.instruments.verifica [id…]`"""
from __future__ import annotations

import sys
import time

import numpy as np
from scipy.signal import butter, sosfilt

from plak.core.models import Note

from . import catalog
from .calibra import NON_INTONATI, frase_di_prova, sonorita
from .campioni import misura_cent
from .nucleo import SR
from .render import render_notes


# voci scordate apposta o vibrato largo: la media oscilla con i battimenti, si accetta di più
BATTIMENTI = ("synth.", "pad.", "pluck.supersaw", "lead.hoover", "lead.theremin", "lead.supersaw", "strings.synth", "bass.reese", "choir.")
# registri da 16 piedi e oscillatori un'ottava sotto: fanno parte del suono
OTTAVA_SOTTO = ("organ.hammond", "organ.house", "synth.", "lead.saw", "lead.moog", "lead.hoover", "pad.", "bass.")


def ottava(x: np.ndarray, atteso: float) -> int:
    """Di quante ottave la fondamentale vera dista da quella attesa (0 se torna). Autocorrelazione normalizzata, come YIN."""
    m = x[int(.15 * SR): int(.45 * SR)].mean(1).astype(np.float64)
    if len(m) < 8000 or not m.any():
        return 0
    n = len(m) // 2
    F = np.fft.rfft(m, 2 * len(m))
    G = np.fft.rfft(m[:n], 2 * len(m))
    r = np.fft.irfft(F * np.conj(G))[:n]
    e = np.concatenate([[0], np.cumsum(m ** 2)])
    d = e[n] + (e[n: 2 * n] - e[:n]) - 2 * r
    d = d * np.arange(n) / np.maximum(np.cumsum(d), 1e-12)
    def v(o: int) -> float:
        t = SR / (atteso * 2 ** o)
        a, b = int(t * .97), int(t * 1.03) + 2
        return float(d[a:b].min()) if a > 4 and b < n else 9.0
    val = {o: v(o) for o in (-2, -1, 0, 1, 2)}
    if val[0] < .12:  # torna: ma se torna anche un'ottava sopra, la nota vera è quella
        return next((o for o in (2, 1) if val[o] < .12 and val[o] < val[0] + .06), 0)
    return next((o for o in (1, -1, 2, -2) if val[o] < .1), 0)


def intonazione(sid: str) -> list[tuple[int, float, float, int]]:
    """(nota, scarto in cent, fiducia) su tre ottave attorno al centro."""
    i = catalog.get(sid)
    c = min(max(60 if i.family != "Bassi" else 40, i.low + 12), max(i.low, i.high - 12))
    note = sorted({k for k in (c - 12, c - 5, c, c + 7, c + 12) if i.low <= k <= i.high})
    spenti = {k: 0.0 for k in ("chiesa", "spazio", "pedale", "umanizza") if k in i.params}
    if "scivolata" in i.params:
        spenti["scivolata"] = 0.0
    out = []
    for k in note:
        x = render_notes(sid, [Note(pitch=k, start=0, duration=2.3, velocity=.6)], 2.3, spenti)[: int(2.3 * SR)]
        dev, fid = misura_cent(x, SR, 440 * 2 ** ((k - 69) / 12), 70)
        out.append((k, dev, fid, ottava(x, 440 * 2 ** ((k - 69) / 12))))
    return out


def estensione(sid: str) -> tuple[list[int], float]:
    """Note mute e dislivello (dB) tra la più forte e la più debole, suonando ogni tasto da solo."""
    i = catalog.get(sid)
    tasti = list(range(i.low, i.high + 1))
    note = [Note(pitch=k, start=j * .8, duration=.5, velocity=.7) for j, k in enumerate(tasti)]
    spenti = {k: 0.0 for k in ("chiesa", "spazio") if k in i.params}
    x = render_notes(sid, note, len(tasti) * .8, spenti)
    liv = np.array([np.sqrt((x[int(j * .8 * SR): int((j * .8 + .5) * SR)] ** 2).mean()) for j in range(len(tasti))])
    db = 20 * np.log10(liv + 1e-9)
    return [k for k, d in zip(tasti, db) if d < np.median(db) - 34 or d < -75], float(np.percentile(db, 95) - np.percentile(db, 5))


def scatti(sid: str) -> float:
    """Quanto salta l'energia sopra i 15 kHz in 1 ms al momento dello spegnimento, in dB sulla tenuta. Oltre 20 si sente."""
    i = catalog.get(sid)
    k = min(max(60, i.low), i.high)
    spenti = {q: 0.0 for q in ("chiesa", "spazio") if q in i.params}
    x = render_notes(sid, [Note(pitch=k, start=.1, duration=.9, velocity=.8)], 1.6, spenti)
    y = sosfilt(butter(6, 15000, "high", fs=SR, output="sos"), x.mean(1))
    n = SR // 1000
    e = 10 * np.log10((y[: len(y) // n * n].reshape(-1, n) ** 2).mean(1) + 1e-12)
    return float(e[995:1030].max() - max(np.percentile(e[700:990], 95), -95))


def controlla(sid: str) -> dict:
    s = catalog.strumento(sid)
    note, durata = frase_di_prova(s)
    t = time.perf_counter()
    x = render_notes(sid, note, durata)
    r = {"id": sid, "ms": round((time.perf_counter() - t) * 1000), "lufs": round(sonorita(x), 1), "picco": round(float(np.abs(x).max()), 2), "guai": []}
    if not np.isfinite(x).all():
        r["guai"].append("valori non finiti")
    if abs(float(x.mean())) > .003:
        r["guai"].append(f"continua {x.mean():.4f}")
    if len(x) < round(durata * SR) or np.abs(x[-1]).max() > 1e-3 or np.abs(x[0]).max() > .03:
        r["guai"].append("bordi")
    if not s.kit:
        mute, dislivello = estensione(sid)
        r["dislivello"] = round(dislivello, 1)
        if mute:
            r["guai"].append(f"mute {mute}")
        r["scatto"] = round(scatti(sid), 1)
        if r["scatto"] > 20:
            r["guai"].append(f"scatto {r['scatto']} dB")
        if sid not in NON_INTONATI:
            m = intonazione(sid)
            r["cent"] = [(k, round(d, 1), round(f, 2)) for k, d, f, _ in m]
            if male := [(k, round(d, 1)) for k, d, f, _ in m if abs(d) > (12 if sid.startswith(BATTIMENTI) else 3) and f > .3]:
                r["guai"].append(f"cent {male}")
            if ott := [(k, o) for k, _, _, o in m if o and not (o < 0 and sid.startswith(OTTAVA_SOTTO))]:
                r["guai"].append(f"ottava {ott}")
    return r


def main() -> None:
    scelti = sys.argv[1:] or [i.id for i in catalog.list_instruments()]
    male = 0
    for sid in scelti:
        r = controlla(sid)
        male += bool(r["guai"])
        cent = " ".join(f"{k}:{d:+.1f}" + ("?" if f <= .3 else "") for k, d, f in r.get("cent", []))
        print(f"{sid:32s} {r['ms']:5d} ms {r['lufs']:6.1f} LUFS picco {r['picco']:.2f} dislivello {r.get('dislivello', '-')} scatto {r.get('scatto', '-')} cent {cent} {'<<< ' + '; '.join(r['guai']) if r['guai'] else ''}", flush=True)
    print(f"{len(scelti)} strumenti, {male} da guardare")


if __name__ == "__main__":
    main()
