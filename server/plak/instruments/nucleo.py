"""Ponte verso nucleo.c: lo compila al primo uso (circa 2 s) e lo tiene in cache per impronta del sorgente."""
from __future__ import annotations

import ctypes as C
import functools
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from plak.core.lang import t
from plak.core.paths import cache_dir, threads

SR = 48_000
FILI = threads()
_SORGENTE = Path(__file__).with_name("nucleo.c")
_FLAG = ["-O3", "-mcpu=native", "-ffast-math", "-fno-finite-math-only", "-dynamiclib"]

VOCE = np.dtype([
    ("pcm", "u8"), ("rpcm", "u8"), ("frame", "i8"), ("rframe", "i8"), ("inizio", "i8"), ("durata", "i8"),  # it
    ("passo", "f8"), ("rpasso", "f8"), ("partenza", "f8"), ("ls", "i8"), ("le", "i8"), ("xf", "i8"),
    ("periodo", "f8"), ("rda", "f8"), ("gl", "f4"), ("gr", "f4"), ("rgl", "f4"), ("rgr", "f4"),
    ("att", "f4"), ("tenuta", "f4"), ("dec", "f4"), ("sost", "f4"), ("ril", "f4"), ("taglio", "f4"),
    ("incrocio", "f4"), ("canali", "i4"), ("rcanali", "i4")], align=True)

OSC = np.dtype([(k, "f4") for k in ("onda", "livello", "semitoni", "cent", "voci", "largo", "stereo", "pw", "pwm")])  # it
COPPIA = np.dtype([(k, "f4") for k in ("port", "mod", "indice", "dec_i", "sost_i", "livello", "dec", "vel")])
PATCH = np.dtype([("osc", OSC, 3), ("fm", COPPIA, 4)] + [(k, "f4") for k in (
    "a", "d", "s", "r", "taglio", "ris", "env", "fa", "fd", "fs", "fr", "key", "velf", "poli", "drive",
    "lfo_hz", "vib", "lfo_filtro", "trem", "lfo_ritardo", "glide", "p_semi", "p_dec", "click", "passa_alto", "velamp", "sfasa")])
NOTA = np.dtype([("inizio", "i8"), ("durata", "i8"), ("nota", "f4"), ("da_nota", "f4"), ("vel", "f4"), ("pan", "f4"),  # it
                 ("seme", "u4"), ("lega", "i4")], align=True)
CORDA = np.dtype([(k, "f4") for k in ("t60", "t60_alto", "punto", "morbido", "corde", "scorda", "ottava", "ronzio", "simp")]
                 + [(k, "f4", 6) for k in ("corpo_f", "corpo_q", "corpo_g")]
                 + [(k, "f4") for k in ("secco", "pizz_rumore", "ril", "larghezza", "bend")])


@functools.lru_cache(1)
def lib() -> C.CDLL:
    src = _SORGENTE.read_bytes()
    h = hashlib.sha256(src + " ".join(_FLAG).encode()).hexdigest()[:16]
    d = cache_dir() / "instruments"
    d.mkdir(parents=True, exist_ok=True)
    dylib = d / f"nucleo-{h}.dylib"
    if not dylib.exists():
        fd, tmp = tempfile.mkstemp(suffix=".dylib", dir=d)
        os.close(fd)
        try:
            subprocess.run(["/usr/bin/cc", *_FLAG, "-o", tmp, str(_SORGENTE)], check=True, capture_output=True, text=True)
        except (OSError, subprocess.CalledProcessError) as e:
            Path(tmp).unlink(missing_ok=True)
            raise RuntimeError(t("The instrument core won’t compile: {error}", error=getattr(e, "stderr", "") or e)) from e
        os.replace(tmp, dylib)  # atomico anche con più processi insieme
        for vecchia in d.glob("nucleo-*.dylib"):
            if vecchia != dylib:
                vecchia.unlink(missing_ok=True)
    L = C.CDLL(str(dylib))
    L.ott_thread(FILI)
    P, I = C.c_void_p, C.c_int64
    for nome, arg, res in [("ott_dimensione_voce", [], I), ("ott_dimensione_patch", [], I), ("ott_dimensione_nota", [], I),
                           ("ott_dimensione_corda", [], I), ("ott_prepara", [P, I], I), ("ott_campionatore", [P, I, P, I], None),
                           ("ott_fine_synth", [P, P, I], I), ("ott_synth", [P, P, I, P, I], None),
                           ("ott_fine_corda", [P, P, I], I), ("ott_corda", [P, P, I, P, I], None)]:
        f = getattr(L, nome)
        f.argtypes, f.restype = arg, res
    for tipo, nome in ((VOCE, "voce"), (PATCH, "patch"), (NOTA, "nota"), (CORDA, "corda")):  # it
        if getattr(L, f"ott_dimensione_{nome}")() != tipo.itemsize:
            raise RuntimeError(t("Struct {name} differs between Python and C", name=nome))
    return L


def _uscita(minimo: int, frame: int, massimo: int | None) -> np.ndarray:
    n = max(minimo, frame)
    if massimo is not None:
        n = min(n, max(minimo, massimo))
    return np.zeros((n, 2), np.float32)


def campionatore(voci: np.ndarray, minimo: int, massimo: int | None = None) -> np.ndarray:
    voci = np.ascontiguousarray(voci)
    fine = lib().ott_prepara(voci.ctypes.data, len(voci))
    out = _uscita(minimo, fine, massimo)
    lib().ott_campionatore(voci.ctypes.data, len(voci), out.ctypes.data, len(out))
    return out


def sintetizzatore(patch: np.ndarray, note: np.ndarray, minimo: int, massimo: int | None = None) -> np.ndarray:
    note = np.ascontiguousarray(note)
    out = _uscita(minimo, lib().ott_fine_synth(patch.ctypes.data, note.ctypes.data, len(note)), massimo)
    note = np.ascontiguousarray(note[note["inizio"] < len(out)])  # it
    lib().ott_synth(patch.ctypes.data, note.ctypes.data, len(note), out.ctypes.data, len(out))
    return out


def corda(mod: np.ndarray, note: np.ndarray, minimo: int, massimo: int | None = None) -> np.ndarray:
    note = np.ascontiguousarray(note)
    out = _uscita(minimo, lib().ott_fine_corda(mod.ctypes.data, note.ctypes.data, len(note)), massimo)
    note = np.ascontiguousarray(note[note["inizio"] < len(out)])  # it
    lib().ott_corda(mod.ctypes.data, note.ctypes.data, len(note), out.ctypes.data, len(out))
    return out
