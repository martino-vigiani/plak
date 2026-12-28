"""Costruisce i pacchi di campioni dalle librerie scaricate (lo lancia scripts/install-instruments.py)."""
from __future__ import annotations

import collections
import time
from pathlib import Path

import numpy as np
import soxr
from scipy.signal import butter, sosfiltfilt

from plak.core.lang import t
from . import campioni as K
from . import sfz
from .nucleo import SR
from .ricette import PACCHI


def _lavora(voce: tuple) -> dict | None:
    """Un file: legge, misura, taglia, cerca il ciclo. Gira in un thread."""
    f, root, cent_sfz, track, loop, ls, le, xf, off, end, o = voce
    try:
        x, sr, meta = K.leggi(f)
    except Exception as e:  # un file rotto non ferma l'installazione, ma si vede
        print(t("    unreadable {name}: {error}", name=f.name, error=e), flush=True)
        return None
    if o.get("mono"):
        x = x.mean(1, keepdims=True)
    if len(x) < 64 or not np.abs(x).max():
        return None
    if o.get("passa_alto"):  # toglie la continua lasciata dai distorsori
        x = sosfiltfilt(butter(2, o["passa_alto"], "high", fs=sr, output="sos"), x, axis=0).astype(np.float32)
    if root == "sample":
        root = meta["nota"] or 60  # it
    off = min(off, len(x) - 64)
    x = x[off:end + 1 if end else None]
    cicli = meta["cicli"]
    ciclo = None
    if loop not in ("no_loop", "one_shot") and not o.get("no_ciclo"):
        if ls is not None and le is not None and le > ls:
            ciclo = (ls - off, le + 1 - off)
        elif cicli:
            ciclo = max(((a - off, b - off) for a, b in cicli), key=lambda c: c[1] - c[0])
        if ciclo and (ciclo[0] < 0 or ciclo[1] > len(x) or ciclo[1] - ciclo[0] < 16):
            ciclo = None
    f0 = 440 * 2 ** ((root - 69) / 12)
    # la nota suonata dal campione è root meno i cent dichiarati: si cerca lì attorno
    dev, fid = (0.0, 0.0)
    if track and not o.get("percussione"):
        dev, fid = K.misura_cent(x, sr, f0 * 2 ** (-cent_sfz / 1200), o.get("cerca", 70))
    if ciclo and xf:
        ciclo = (*ciclo, int(min(xf * sr, ciclo[0], ciclo[1] - ciclo[0])))
    elif ciclo:
        ciclo = (*ciclo, int(min(o.get("xf_file", 0.0) * sr, ciclo[0], ciclo[1] - ciclo[0])))
    if ciclo is None and o.get("ciclo_auto"):
        ciclo = K.trova_ciclo(x, sr, f0 * o.get("ottava_f", 1))
        if ciclo is None:
            ciclo_no = True
        else:
            ciclo_no = False
    else:
        ciclo_no = False
    a = K.attacco(x, sr, o.get("attacco_db", -46)) if o.get("taglia", True) else 0
    if ciclo:
        a = min(a, ciclo[0] - ciclo[2])
        z = ciclo[1] + 2
        ciclo = (ciclo[0] - a, ciclo[1] - a, ciclo[2])
    else:
        z = min(K.coda(x, sr, o.get("coda_db", -72)), int(o.get("max_s", 30) * sr) + a)
    x = x[a:z].copy()
    if not ciclo:
        n = int(len(x) * o["sfuma"]) if "sfuma" in o else min(int(0.03 * sr), len(x) // 4)
        x[-n:] *= np.linspace(1, 0, n, dtype=np.float32)[:, None] ** 2
    if a:
        x[:16] *= np.linspace(0, 1, 16, dtype=np.float32)[:, None]
    return {"x": x, "sr": sr, "ciclo": ciclo, "dev": dev, "fid": fid, "root": root, "no_ciclo": ciclo_no}


def da_sfz(pacco: K.Pacco, sid: str, percorsi, radice: Path, **o) -> None:
    """Aggiunge al pacco uno strumento preso da uno o più SFZ."""
    percorsi = [percorsi] if isinstance(percorsi, str) else percorsi
    regioni = []
    for i, p in enumerate(percorsi):
        extra = {}
        if isinstance(p, tuple):
            p, extra = p
        rr = sfz.leggi(radice / p, radice, sw=o.get("sw"), cc=extra.get("cc", o.get("cc")), base=o.get("base"))
        if (mappa := extra.get("mappa")) is not None:  # percussioni: tasto della libreria -> tasto GM
            rr = [{**r, "lo": d, "hi": d, "root": d} for r in rr for a, d in mappa if r["lo"] <= a <= r["hi"]]
        if extra.get("allarga") and rr:
            basso, alto = min(r["lo"] for r in rr), max(r["hi"] for r in rr)
            for r in rr:
                r["lo"] = min(r["lo"], extra["lo"]) if r["lo"] == basso else r["lo"]
                r["hi"] = max(r["hi"], extra["hi"]) if r["hi"] == alto else r["hi"]
        for r in rr:
            r["lo"], r["hi"] = max(r["lo"], extra.get("lo", 0)), min(r["hi"], extra.get("hi", 127))
            r["gain"] *= extra.get("gain", 1.0)
            if extra.get("vel"):
                r["lv"], r["hv"] = extra["vel"]
            if extra.get("trasponi"):
                for k in ("lo", "hi", "root"):
                    r[k] += extra["trasponi"]
        regioni += [r for r in rr if r["lo"] <= r["hi"]]
    if filtro := o.get("filtro"):
        regioni = [r for r in regioni if filtro(r)]
    if not o.get("rilasci", True):
        regioni = [r for r in regioni if r["trigger"] != "release"]
    if not regioni:
        raise RuntimeError(t("{id}: no regions in {paths}", id=sid, paths=percorsi))
    chiavi = {}
    for r in regioni:
        k = (r["file"], r["root"], r["cent"], r["track"], r["loop"], r["ls"], r["le"], r["xf"], r["off"], r["end"])
        r["k"] = k
        rel = r["trigger"] == "release"
        chiavi.setdefault(k, {**o, **({"percussione": True, "ciclo_auto": False, "taglia": False, "no_ciclo": True, "coda_db": -42, "max_s": 2.5, "sfuma": 0.4} if rel else {})})
    fatti = dict(zip(chiavi, K.in_parallelo(_lavora, [(*k, op) for k, op in chiavi.items()])))
    # la stessa nota misurata più volte (dinamiche, round robin) usa la mediana: meno rumore di misura
    dev = collections.defaultdict(list)
    for k, s in fatti.items():
        if s and s["fid"] > 0.35 and abs(s["dev"]) < o.get("cerca", 70):
            dev[s["root"]].append(s["dev"])
    note = {n: float(np.median(v)) for n, v in dev.items()}
    if o.get("accorda") == "singolo":
        note = {}
    # dinamiche con la stessa finestra: round robin
    fuori, senza_ciclo = [], 0
    gruppi = collections.defaultdict(list)
    for r in regioni:
        gruppi[(r["lo"], r["hi"], r["lv"], r["hv"], r["trigger"], r["gruppo"], r["etichetta"] if o.get("strati") else "")].append(r)
    for g in gruppi.values():
        rand = sorted({r["rand"] for r in g})
        for r in g:
            s = fatti[r["k"]]
            if s is None:
                continue
            senza_ciclo += s["no_ciclo"]
            ii = pacco.campione(s["x"], s["sr"], ciclo=s["ciclo"], chiave=(r["k"], sid if o.get("ciclo_auto") else ""),
                                periodo=s["sr"] / (440 * 2 ** ((s["root"] - 69) / 12)))
            d = s["dev"] if o.get("accorda") == "singolo" and s["fid"] > 0.35 else note.get(s["root"], s["dev"] if s["fid"] > 0.35 else 0.0)
            if o.get("accorda") is False or o.get("percussione"):
                d = 0.0
            if o.get("accorda") == "pianoforte" and not 45 <= s["root"] <= 81:  # it
                d *= 0.5  # agli estremi resta metà dell'accordatura allargata naturale: raddrizzarla suona falso
            # root effettivo: quello che suona davvero quando il passo vale 1
            root = s["root"] - r["cent"] / 100 + d / 100
            q, tot = r["rr"]
            if len(rand) > 1 and r["rand"] != (0.0, 1.0):
                q, tot = rand.index(r["rand"]) + 1, len(rand)
            fuori.append({
                "c": ii, "lo": r["lo"], "hi": r["hi"], "lv": r["lv"], "hv": r["hv"], "root": round(root, 4), "tr": r["track"] / 100,
                "g": round(r["gain"], 6), "pan": round(r["pan"], 3), "rr": [q, tot], "vt": o.get("vt", r["vt"]),
                "a": max(o.get("att", r["att"]), 0.0005), "h": r["hold"], "d": r["dec"], "s": r["sus"], "r": max(o.get("ril", r["ril"]), 0.01),
                "un": bool(o.get("colpo", r["loop"] == "one_shot")), **({"xv": r["xv"]} if r["xv"] != (0, 0, 127, 127) else {}),
                **({"rel": 1, "rt": r["rt"]} if r["trigger"] == "release" else {}),
                **({"gr": r["gruppo"]} if r["gruppo"] else {}), **({"ob": r["off_by"]} if r["off_by"] else {}),
            })
    att = [r for r in fuori if not r.get("rel")]
    pacco.strumenti[sid] = {"regioni": fuori, "lo": min(r["lo"] for r in att), "hi": max(r["hi"] for r in att)}
    mis = [abs(v) for v in note.values()]
    print(t("  {id:34s} {regions:5d} regions {files:5d} files  {low}-{high}  max drift {drift:5.1f} cent{extra}", id=sid, regions=len(fuori), files=len(fatti),
            low=pacco.strumenti[sid]["lo"], high=pacco.strumenti[sid]["hi"], drift=max(mis, default=0),
            extra=t("  no loop {n}", n=senza_ciclo) if senza_ciclo else ""), flush=True)


def da_kit(pacco: K.Pacco, sid: str, percorso: str, radice: Path, *, velocita=(14, 34, 52, 68, 84, 100, 114, 126), giri: int = 4, tasti=None,
           max_s: float = 6, **o) -> None:
    """Batteria a più microfoni: per ogni tasto e dinamica somma i microfoni in un colpo stereo solo. Meno voci, stesso suono."""
    regioni = [r for r in sfz.leggi(radice / percorso, radice, cc=o.get("cc")) if r["trigger"] == "attack"]
    for cc, mappa in o.get("aggiunte", ()):  # altre posizioni del pedale, messe su tasti propri
        regioni = [r for r in regioni if not (r["lo"] == r["hi"] and r["lo"] in mappa.values())]
        regioni += [{**r, "lo": mappa[r["lo"]], "hi": mappa[r["lo"]]} for r in sfz.leggi(radice / percorso, radice, cc=cc) if r["trigger"] == "attack" and r["lo"] == r["hi"] and r["lo"] in mappa]
    tagli = [0, *[(a + b) // 2 for a, b in zip(velocita, velocita[1:])], 127]
    fuori, noti, livelli = [], {}, []
    for tasto in sorted({k for r in regioni for k in range(r["lo"], r["hi"] + 1)}):
        if tasti and tasto not in tasti:
            continue
        qui = [r for r in regioni if r["lo"] <= tasto <= r["hi"]]
        for i, v in enumerate(velocita):
            att = [r for r in qui if r["lv"] <= v <= r["hv"]]
            quanti = min(giri, max((r["rr"][1] for r in att), default=1))
            for g in range(quanti):
                sc = [r for r in att if g % r["rr"][1] == r["rr"][0] - 1]
                if not sc:
                    continue
                ch = tuple(sorted((str(r["file"]), round(r["gain"], 4), round(r["pan"], 3), r["cent"]) for r in sc))
                if ch not in noti:
                    pezzi = list(K.in_parallelo(lambda r: (r, *K.leggi(r["file"])[:2]), sc))
                    n = max(int(len(x) * SR / sr) + 2 for _, x, sr in pezzi)
                    mix = np.zeros((min(n, int(max_s * SR)), 2), np.float32)
                    for r, x, sr in pezzi:
                        if sr != SR:
                            x = soxr.resample(x, sr, SR, "VHQ")
                        x = x[r["off"]: r["off"] + len(mix)]
                        for c in (0, 1):
                            mix[: len(x), c] += x[:, c if x.shape[1] == 2 else 0] * r["gain"] * min(1.0, 1 - r["pan"] if c == 0 else 1 + r["pan"])
                    a = K.attacco(mix, SR, -40)
                    mix = mix[a: K.coda(mix, SR, -58)]
                    k = min(len(mix) // 3, 4800)
                    mix[-k:] *= np.linspace(1, 0, k, dtype=np.float32)[:, None] ** 2
                    noti[ch] = pacco.campione(mix, SR)
                    livelli.append(float(np.abs(mix).max()))
                r0 = sc[0]
                fuori.append({"c": noti[ch], "lo": tasto, "hi": tasto, "lv": tagli[i] + (i > 0), "hv": tagli[i + 1], "root": float(tasto), "tr": 1.0, "g": 1.0, "pan": 0.0,
                              "rr": [g + 1, quanti], "vt": o.get("vt", r0["vt"]), "a": .0005, "h": 0, "d": 0, "s": 1, "r": .06, "un": True,
                              **({"gr": 1, "ob": 1} if tasto in (42, 44, 46) else {})})
    pacco.strumenti[sid] = {"regioni": fuori, "lo": min(r["lo"] for r in fuori), "hi": max(r["hi"] for r in fuori)}
    print(t("  {id:34s} {regions:5d} regions {hits:5d} hits  keys {keys}", id=sid, regions=len(fuori), hits=len(noti), keys=sorted({r["lo"] for r in fuori})), flush=True)


def costruisci(src: Path, dest: Path, solo: set[str] | None = None) -> None:
    packs = dest / "packs"
    for nome, (fonti, lavoro) in PACCHI.items():
        if solo and nome not in solo and not solo & set(fonti):
            continue
        manca = [f for f in fonti if not (src / f).exists()]
        if manca:
            print(t("  {name}: skipped, missing {files}", name=nome, files=", ".join(manca)))
            continue
        t0 = time.time()
        p = K.Pacco(packs, nome)
        try:
            lavoro(p, src)
        except BaseException:
            p.f.close()
            p.tmp.unlink(missing_ok=True)
            raise
        print(f"{nome}: {p.chiudi() / 1e6:.0f} MB in {time.time() - t0:.0f} s", flush=True)
