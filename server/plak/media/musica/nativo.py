"""I calcoli che vanno un passo alla volta, nel motore Rust (engine/src/musica.rs)."""
from __future__ import annotations

import ctypes as C
import functools

import numpy as np

from plak.core import engine_native


@functools.lru_cache(1)
def _lib() -> C.CDLL:
    lib = engine_native.library()
    lib.oe_gru.argtypes = [C.c_void_p] * 3 + [C.c_size_t, C.c_size_t, C.c_bool, C.c_void_p]
    lib.oe_battiti.argtypes, lib.oe_battiti.restype = [C.c_void_p] * 14, C.c_size_t
    lib.oe_accordi.argtypes = [C.c_void_p] * 18
    lib.oe_gru.restype = lib.oe_accordi.restype = None
    return lib


def _p(a: np.ndarray) -> int:
    return a.ctypes.data


def gru(x: np.ndarray, w_ih: np.ndarray, w_hh: np.ndarray, b_ih: np.ndarray, b_hh: np.ndarray, rovescio: bool) -> np.ndarray:
    """(t, n) -> (t, h), pesi come in PyTorch."""
    h = w_hh.shape[1]
    b = b_ih + b_hh
    b[2 * h:] = b_ih[2 * h:]   # quella del «nuovo» si moltiplica per la porta di reset: resta a parte
    a = np.ascontiguousarray(x @ w_ih.T + b, np.float32)
    w, bn, out = np.ascontiguousarray(w_hh.T, np.float32), np.ascontiguousarray(b_hh[2 * h:], np.float32), np.empty((len(x), h), np.float32)
    _lib().oe_gru(_p(a), _p(w), _p(bn), len(x), h, rovescio, _p(out))
    return out


class _Griglia(C.Structure):
    _fields_ = [(n, C.c_size_t) for n in ("frame", "righe", "tempi", "metri", "largo_beat", "largo_bar", "mezzo")]


def battiti(taus, prima, ultima, beat_src, beat_val, bar_src, bar_val, metro_tr, forte, debole, prove, mezzo: int) -> tuple[np.ndarray, np.ndarray]:
    """Frame dei beat, e quali aprono una battuta, in ordine di tempo."""
    n = len(forte)
    i, f = (lambda a: np.ascontiguousarray(a, np.int64)), (lambda a: np.ascontiguousarray(a, np.float64))
    dati = [i(taus), i(prima), i(ultima), i(beat_src), f(beat_val), i(bar_src), f(bar_val), f(metro_tr), f(forte), f(debole), f(prove)]
    beat, primo = np.empty(n, np.int64), np.empty(n, np.uint8)
    g = _Griglia(n, prove.shape[1], len(taus), len(prima), beat_src.shape[1], bar_src.shape[1], mezzo)
    quanti = _lib().oe_battiti(C.byref(g), *map(_p, dati), _p(beat), _p(primo))
    return beat[:quanti][::-1], primo[:quanti][::-1].astype(bool)


class _Regole(C.Structure):
    _fields_ = [(n, C.c_size_t) for n in ("candidati", "accordi", "durate", "toniche", "massimi")] + [(n, C.c_double) for n in ("cambio", "cambio_basso", "max_beat", "lungo")]  # it


def accordi(cp, bp, spc, g_acc, g_resta, u, pos_c, pos_b, dur_c, dur_b, soglie, trans, tonica, estraneo, abito, massimi: int, cambio: float,
            cambio_basso: float, max_beat: float, lungo: float) -> tuple[np.ndarray, np.ndarray]:
    """Per ogni tratto fra due candidati: l'indice dell'accordo tenuto e il basso."""
    m = len(cp) - 1
    dati = [np.ascontiguousarray(a, np.float64) for a in (cp, bp, spc, g_acc, g_resta, u, pos_c, pos_b, dur_c, dur_b, soglie, trans)]
    dati += [np.ascontiguousarray(tonica, np.int64), np.ascontiguousarray(estraneo, np.float64), np.ascontiguousarray(abito, np.float64)]
    chi, basso = np.empty(m, np.int64), np.empty(m, np.int64)
    g = _Regole(m, cp.shape[1], len(dur_c), len(trans), massimi, cambio, cambio_basso, max_beat, lungo)
    _lib().oe_accordi(C.byref(g), *map(_p, dati), _p(chi), _p(basso))
    return chi, basso
