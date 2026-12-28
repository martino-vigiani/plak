"""Lettore SFZ per il sottoinsieme che serve: eredità dei gruppi, #include/#define, valori di default dei CC,
keyswitch, round robin, rilasci. I file sono dati non fidati: si leggono solo percorsi dentro la libreria."""
from __future__ import annotations

import re
from pathlib import Path

_NOTE = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
_TESTA = re.compile(r"<(\w+)>")
_OPC = re.compile(r"([\w#$]+)=(.*?)(?=\s+[\w#$]+=|\s*$)")
_CC_BASE = {7: 100.0, 10: 64.0, 11: 127.0}


def nota(v: str) -> int:
    v = v.strip().lower()
    m = re.fullmatch(r"([a-g])([#b]?)(-?\d+)", v)
    if m:
        return _NOTE[m[1]] + {"#": 1, "b": -1, "": 0}[m[2]] + 12 * (int(m[3]) + 1)
    return int(float(v))


def _num(v, base=0.0) -> float:
    try:
        return float(str(v).split()[0])
    except (ValueError, IndexError):
        return base


def _trova(radice: Path, base: Path, nome: str) -> Path | None:
    """Percorso dentro la libreria, senza badare alle maiuscole (i set nascono su Windows)."""
    p = (base / nome.replace("\\", "/").strip()).resolve()
    r = radice.resolve()
    if not p.is_relative_to(r):
        return None
    if p.exists():
        return p
    q = r
    for parte in p.relative_to(r).parts:
        n = next((x for x in q.iterdir() if x.name.lower() == parte.lower()), None) if q.is_dir() else None
        if n is None:
            return None
        q = n
    return q


def _righe(p: Path, radice: Path, base: Path, definiti: dict[str, str], livello=0):
    testo = re.sub(r"/\*.*?\*/", " ", p.read_text("utf-8", "replace"), flags=re.S)
    for riga in testo.splitlines():
        riga = re.sub(r"(^|\s)//.*", "", riga).strip()
        if m := re.match(r"#define\s+(\$\w+)\s+(\S*)", riga):
            definiti[m[1]] = m[2]
            continue
        for k in sorted(definiti, key=len, reverse=True):
            riga = riga.replace(k, definiti[k])
        while m := re.search(r'#include\s+"([^"]+)"', riga):
            if m.start():
                yield riga[:m.start()]
            q = _trova(radice, base, m[1])
            if q is not None and livello < 8:
                yield from _righe(q, radice, base, definiti, livello + 1)
            riga = riga[m.end():]
        if riga:
            yield riga


def leggi(p: Path, radice: Path, *, sw: str | None = None, cc: dict[int, float] | None = None, base: str | None = None) -> list[dict]:
    """Regioni attive con i controlli a riposo. `sw` sceglie l'articolazione, `cc` forza dei controlli, `base` dice dove stanno i campioni se non sono accanto al file."""
    liv: dict[str, dict] = {"control": {}, "global": {}, "master": {}, "group": {}, "region": {}}
    ordine = ["global", "master", "group", "region"]
    corrente, fuori = "control", []
    ctrl: dict[str, str] = {}

    def chiudi() -> None:
        if corrente == "region" and liv["region"] is not None:
            r: dict[str, str] = {}
            for k in ordine:
                r.update(liv[k])
            r["_base"] = ctrl.get("default_path", "")
            r["_off"] = str(int(_num(ctrl.get("note_offset", 0)) + 12 * _num(ctrl.get("octave_offset", 0))))
            fuori.append(r)

    for riga in _righe(p, radice, p.parent, {}):
        pezzi = _TESTA.split(riga)
        for i, t in enumerate(pezzi):
            if i % 2:
                chiudi()
                corrente = t if t in liv else "altro"
                if corrente in ordine:
                    for k in ordine[ordine.index(corrente):]:
                        liv[k] = {}
                continue
            for k, v in _OPC.findall(t.strip()):
                if corrente == "control":
                    ctrl[k] = v.strip()
                elif corrente in ordine:
                    liv[corrente][k] = v.strip()
    chiudi()

    vcc = dict(_CC_BASE)
    for k, v in ctrl.items():
        if m := re.fullmatch(r"set_(?:hd)?cc(\d+)", k):
            vcc[int(m[1])] = _num(v) * (127 if "hdcc" in k else 1)
    vcc.update(cc or {})
    res = []
    for r in fuori:
        x = _regione(r, radice / base if base else p.parent, radice, vcc, sw)
        if x is not None:
            res.append(x)
    return res


def _regione(r: dict, base: Path, radice: Path, vcc: dict[int, float], sw: str | None) -> dict | None:
    if "sample" not in r or r["sample"].startswith("*"):
        return None
    if r.get("trigger", "attack") in ("legato", "release_key"):
        return None
    if "sw_last" in r:
        scelto = sw if sw is not None else r.get("sw_default")
        if scelto is None or nota(scelto) != nota(r["sw_last"]):
            return None
    amp = _num(r.get("amplitude", 100), 100) / 100
    vol = _num(r.get("volume", r.get("gain", 0)))
    vol += _num(r.get("group_volume", 0)) + _num(r.get("master_volume", 0)) + _num(r.get("global_volume", 0))
    tune = _num(r.get("tune", r.get("pitch", 0)))
    piu = {k: _num(r.get(k, d), d) for k, d in (("pan", 0), ("ampeg_attack", 0), ("ampeg_hold", 0), ("ampeg_decay", 0), ("ampeg_sustain", 100), ("ampeg_release", 0))}
    for k, v in r.items():
        m = re.fullmatch(r"(\w+?)(?:_on|_)?(lo|hi)?(?:hd)?cc(\d+)", k)
        if not m:
            continue
        nome, lato, c = m[1], m[2], vcc.get(int(m[3]), 0.0)
        if int(_num(r.get(f"{nome}_curvecc{m[3]}", 0))) == 1:
            c = 2 * c - 127  # curva 1 di ARIA: bipolare, il centro vale zero
        val = _num(v)
        if k.startswith(("on_lo", "on_hi", "start_lo", "start_hi")):
            return None
        if lato == "lo" and not nome.startswith("xf") and k.startswith("locc") and c < val:
            return None
        if lato == "hi" and k.startswith("hicc") and c > val:
            return None
        if nome in ("volume", "gain", "group_volume", "master_volume", "global_volume"):
            vol += val * c / 127
        elif nome == "amplitude":
            amp *= val / 100 * c / 127 if "amplitude" not in r or _num(r["amplitude"]) else 0
            if "amplitude" in r and _num(r["amplitude"]) == 0:
                amp = max(amp, val / 100 * c / 127)
        elif nome in ("tune", "pitch"):
            tune += val * c / 127
        elif nome in piu and not lato:
            piu[nome] += val * c / 127
    if re.search(r"locc\d+=", " ".join(f"{k}={v}" for k, v in r.items() if k.startswith("locc"))):
        for k, v in r.items():
            if (m := re.fullmatch(r"locc(\d+)", k)) and vcc.get(int(m[1]), 0.0) < _num(v):
                return None
    for lato, verso in (("xfin", 1), ("xfout", -1)):  # dissolvenze sui CC al loro valore di riposo
        for k in [k for k in r if re.fullmatch(lato + r"_locc\d+", k)]:
            n = int(k.split("cc")[1])
            a, b = _num(r[k]), _num(r.get(f"{lato}_hicc{n}", r[k]))
            c = vcc.get(n, 0.0)
            q = (c >= b if b <= a else min(1.0, max(0.0, (c - a) / (b - a)))) * 1.0
            amp *= (q if verso > 0 else 1 - q) ** 0.5
    if amp <= 1e-4 or vol < -70:
        return None
    f = _trova(radice, base, r["_base"].replace("\\", "/") + r["sample"].replace("\\", "/"))
    if f is None or not f.is_file():
        return None
    o = int(r["_off"])
    chiave = nota(r["key"]) + o if "key" in r and r["key"] != "-1" else None
    lo = nota(r["lokey"]) + o if "lokey" in r else (chiave if chiave is not None else 0)
    hi = nota(r["hikey"]) + o if "hikey" in r else (chiave if chiave is not None else 127)
    if hi < 0 or lo < 0:
        return None
    pk = r.get("pitch_keycenter")
    root = "sample" if pk == "sample" else nota(pk) + o if pk is not None else chiave if chiave is not None else 60
    return {
        "file": f, "lo": lo, "hi": hi, "lv": int(_num(r.get("lovel", 0))), "hv": int(_num(r.get("hivel", 127), 127)),
        "root": root, "cent": tune + 100 * _num(r.get("transpose", 0)), "track": _num(r.get("pitch_keytrack", 100), 100),
        "gain": amp * 10 ** (vol / 20), "pan": max(-1.0, min(1.0, piu["pan"] / 100)),
        "off": int(_num(r.get("offset", 0))), "end": int(_num(r["end"])) if "end" in r else None,
        "loop": r.get("loop_mode") or r.get("loopmode"), "ls": _opt(r, "loop_start", "loopstart"), "le": _opt(r, "loop_end", "loopend"),
        "xf": _num(r.get("loop_crossfade", 0)),
        "att": max(0.0, piu["ampeg_attack"]), "hold": max(0.0, piu["ampeg_hold"]), "dec": max(0.0, piu["ampeg_decay"]),
        "sus": max(0.0, min(1.0, piu["ampeg_sustain"] / 100)), "ril": max(0.0, piu["ampeg_release"]),
        "vt": _num(r.get("amp_veltrack", 100), 100) / 100,
        "rr": (int(_num(r.get("seq_position", 1), 1)), int(_num(r.get("seq_length", 1), 1))),
        "rand": (_num(r.get("lorand", 0)), _num(r.get("hirand", 1), 1)),
        "trigger": r.get("trigger", "attack"), "rt": _num(r.get("rt_decay", 0)),
        "xv": tuple(int(_num(r.get(k, d), d)) for k, d in (("xfin_lovel", 0), ("xfin_hivel", 0), ("xfout_lovel", 127), ("xfout_hivel", 127))),
        "gruppo": int(_num(r.get("group", r.get("polyphony_group", 0)))), "off_by": int(_num(r.get("off_by", 0))),
        "vel1": _num(r["amp_velcurve_1"]) if "amp_velcurve_1" in r else None, "etichetta": r.get("group_label", "") + r.get("region_label", ""),
    }


def _opt(r: dict, *nomi: str) -> int | None:
    return next((int(_num(r[n])) for n in nomi if n in r), None)
