"""Banco General MIDI con FluidSynth via ctypes: interpolazione sinc a 11 punti, riverbero e chorus interni spenti."""
from __future__ import annotations

import ctypes as C
import threading
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt

from plak.core.lang import t
from plak.core.models import Note
from plak.core.paths import instruments_dir

from .nucleo import SR

BLOCCO = 64
_ALTO = butter(1, 10, "high", fs=SR, output="sos").astype(np.float32)
GEN_TAGLIO, GEN_ATTACCO, GEN_RILASCIO = 8, 34, 38
_lucchetto = threading.Lock()
_stato: dict = {}


def percorso() -> Path:
    return instruments_dir() / "MuseScore_General.sf2"


def _apri():
    if _stato:
        return _stato
    nome = next((p for p in ("/opt/homebrew/lib/libfluidsynth.3.dylib", "/usr/local/lib/libfluidsynth.3.dylib") if Path(p).exists()), None)
    if nome is None:
        raise RuntimeError(t("FluidSynth isn’t installed (brew install fluid-synth)"))
    L = C.CDLL(nome)
    P, I, D, S = C.c_void_p, C.c_int, C.c_double, C.c_char_p
    for f, arg, res in [("new_fluid_settings", [], P), ("fluid_settings_setnum", [P, S, D], I), ("fluid_settings_setint", [P, S, I], I),
                        ("new_fluid_synth", [P], P), ("fluid_synth_sfload", [P, S, I], I), ("fluid_synth_set_interp_method", [P, I, I], I),
                        ("fluid_synth_program_select", [P, I, I, I, I], I), ("fluid_synth_noteon", [P, I, I, I], I),
                        ("fluid_synth_noteoff", [P, I, I], I), ("fluid_synth_system_reset", [P], I), ("fluid_synth_set_gen", [P, I, I, C.c_float], I),
                        ("fluid_synth_write_float", [P, I, P, I, I, P, I, I], I), ("fluid_set_log_function", [I, P, P], P),
                        ("fluid_synth_get_active_voice_count", [P], I), ("fluid_synth_cc", [P, I, I, I], I),
                        ("fluid_synth_activate_key_tuning", [P, I, I, S, P, I], I), ("fluid_synth_activate_tuning", [P, I, I, I, I], I),
                        ("fluid_synth_deactivate_tuning", [P, I, I], I), ("fluid_synth_get_sfont_by_id", [P, I], P), ("fluid_synth_add_sfont", [P, P], I),
                        ("fluid_synth_remove_sfont", [P, P], I), ("delete_fluid_synth", [P], None)]:
        g = getattr(L, f)
        g.argtypes, g.restype = arg, res
    for liv in range(5):
        L.fluid_set_log_function(liv, None, None)
    s = L.new_fluid_settings()
    for k, v in (("synth.sample-rate", float(SR)), ("synth.gain", 0.35)):
        L.fluid_settings_setnum(s, k.encode(), v)
    for k, v in (("synth.reverb.active", 0), ("synth.chorus.active", 0), ("synth.polyphony", 512), ("synth.dynamic-sample-loading", 1),
                 ("synth.lock-memory", 0), ("synth.threadsafe-api", 0), ("synth.cpu-cores", 1)):
        L.fluid_settings_setint(s, k.encode(), v)
    syn = L.new_fluid_synth(s)
    font = L.fluid_synth_sfload(syn, str(percorso()).encode(), 0)
    if font < 0:
        raise RuntimeError(t("The General MIDI bank won’t open: run scripts/install-instruments.py"))
    _stato.update(L=L, impostazioni=s, tiene=syn, font=font, banco=L.fluid_synth_get_sfont_by_id(syn, font), usati=[])
    return _stato


def _nuovo(z: dict, banco: int, programma: int, canale: int):
    """Un sintetizzatore nuovo per ogni resa: le voci riusate portano con sé tracce della resa prima e il risultato cambia di poco.
    Il banco è in comune; chi lo tiene aperto ricorda gli ultimi 16 suoni, uno per canale, così i campioni restano in memoria."""
    L = z["L"]
    if (banco, programma) not in z["usati"]:
        posto = z["giro"] = (z.get("giro", -1) + 1) % 16
        if L.fluid_synth_program_select(z["tiene"], posto, z["font"], banco, programma):
            raise RuntimeError(t("The bank has no program {bank}:{program}", bank=banco, program=programma))
        z["usati"][posto:posto + 1] = [(banco, programma)]
    syn = L.new_fluid_synth(z["impostazioni"])
    font = L.fluid_synth_add_sfont(syn, z["banco"])
    L.fluid_synth_set_interp_method(syn, -1, 5)  # a -68 dB dal sinc a 25 punti; il cubico di serie si ferma a -47
    if L.fluid_synth_program_select(syn, canale, font, banco, programma):
        L.fluid_synth_remove_sfont(syn, z["banco"])
        L.delete_fluid_synth(syn)
        raise RuntimeError(t("The bank has no program {bank}:{program}", bank=banco, program=programma))
    return syn


def rendi(banco: int, programma: int, note: list[Note], minimo: int, massimo: int | None = None, *, attacco: float = 1.0,
          rilascio: float = 1.0, brillantezza: float = 0.0, trasponi: int = 0, accordatura: dict[int, float] | None = None) -> np.ndarray:
    # una nota ribattuta sullo stesso tasto chiude la precedente: si accorcia quella, o il suo spegnimento taglierebbe la nuova
    ordinate = sorted(note, key=lambda n: (n.start, n.pitch))
    prossima: dict[int, float] = {}
    eventi: list[tuple[int, int, int, int]] = []
    for n in reversed(ordinate):
        k = n.pitch + trasponi
        fine = min(n.start + n.duration, prossima.get(k, 1e12) - 0.003)
        prossima[k] = n.start
        if not 0 <= k <= 127:
            continue
        a = max(0, round(n.start * SR / BLOCCO))
        eventi.append((a, 1, k, max(1, min(127, round(n.velocity * 127)))))
        eventi.append((max(a + 1, round(fine * SR / BLOCCO)), 0, k, 0))
    eventi.sort()
    with _lucchetto:
        z = _apri()
        L, canale = z["L"], 9 if banco == 128 else 0
        syn = _nuovo(z, banco, programma, canale)
        try:
            x = _suona(L, syn, canale, eventi, minimo, massimo, attacco, rilascio, brillantezza, accordatura)
        finally:
            L.fluid_synth_remove_sfont(syn, z["banco"])
            L.delete_fluid_synth(syn)
    return sosfilt(_ALTO, x, axis=0)  # qualche campione del banco ha un po' di continua


def _suona(L, syn, canale: int, eventi: list, minimo: int, massimo: int | None, attacco: float, rilascio: float, brillantezza: float,
           accordatura: dict[int, float] | None) -> np.ndarray:
    L.fluid_synth_set_gen(syn, canale, GEN_TAGLIO, brillantezza * 3000)
    L.fluid_synth_set_gen(syn, canale, GEN_ATTACCO, 1200 * float(np.log2(max(attacco, 0.05))))
    L.fluid_synth_set_gen(syn, canale, GEN_RILASCIO, 1200 * float(np.log2(max(rilascio, 0.05))))
    L.fluid_synth_cc(syn, canale, 7, 127)
    if accordatura:  # correzione in cent, tasto per tasto, misurata in fase di taratura
        alt = np.arange(128, dtype=np.float64) * 100
        for k, c in accordatura.items():
            alt[k] += c
        L.fluid_synth_activate_key_tuning(syn, 0, 0, b"plak", alt.ctypes.data, 0)
        L.fluid_synth_activate_tuning(syn, canale, 0, 0, 0)
    tetto = (massimo or minimo + 30 * SR) // BLOCCO + 1
    fine_ev = (eventi[-1][0] if eventi else 0) + 1
    buf = np.zeros((max(minimo // BLOCCO + 1, fine_ev) * BLOCCO, 2), np.float32)
    pos = 0

    def scrivi(fino: int) -> None:
        nonlocal pos
        if fino > pos:
            p = buf.ctypes.data + pos * BLOCCO * 8
            L.fluid_synth_write_float(syn, (fino - pos) * BLOCCO, p, 0, 2, p, 1, 2)
            pos = fino
    for t, tipo, k, v in eventi:
        scrivi(min(t, len(buf) // BLOCCO))
        if tipo:
            L.fluid_synth_noteon(syn, canale, k, v)
        else:
            L.fluid_synth_noteoff(syn, canale, k)
    scrivi(len(buf) // BLOCCO)
    coda = []
    while L.fluid_synth_get_active_voice_count(syn) > 0 and pos < tetto:
        b = np.zeros((BLOCCO * 32, 2), np.float32)
        L.fluid_synth_write_float(syn, len(b), b.ctypes.data, 0, 2, b.ctypes.data, 1, 2)
        coda.append(b)
        pos += 32
        if np.abs(b).max() < 1e-5:
            break
    return np.concatenate([buf, *coda]) if coda else buf
