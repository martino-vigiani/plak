"""Processo dell'analisi (MLX). Si avvia da analysis.py; le reti e le scelte stanno in `musica`."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import mlx.core as mx
import numpy as np
import soxr

from plak.core import lang

from . import weights
from .musica import accordi, beat, forma, reti
from .servizio import Contesto, condivisa, salva, servi

FINESTRA = 300 * 24_000   # l'encoder guarda al massimo cinque minuti alla volta, come in addestramento


def converti(ctx: Contesto, fonte: str, cartella: str, dest: str) -> dict:
    """One file of 0.8 GB with only what is needed. `fonte`: "q8" or "f32", the downloads in `cartella`; "f16", the file of an earlier version, which is `cartella` itself."""
    if fonte == "f16":
        pesi = mx.load(cartella)
    else:
        d = Path(cartella)
        ss, ts = d / "sheetsage2-refined", d / "tsumugi-chords"
        teste = {"beat": "beat-v7u", "melodia": "melody-m4", "massima": "chord-detail-c3", "sezioni": "section-s3", "tonalita": "key-k10"}
        pesi = reti.converti({} if fonte == "q8" else mx.load(str(ss / "sheetsage2/model.safetensors")),
                             {n: mx.load(str(ss / f"heads/{f}.safetensors")) for n, f in teste.items()} | {"accordi": mx.load(str(ts / "chord-model.safetensors"))})  # it
        if fonte == "q8":
            pesi |= reti.da_mlx(ss / "encoder-q8.tratti", weights.ENCODER_8.tratti)
        for f in ("semi_tables.npz", "chord_lm.npz"):
            with np.load(ts / f) as z:
                pesi |= {f"conta.{k}": mx.array(z[k].astype(np.float32)) for k in z.files}
    salva(reti.stringi(pesi), Path(dest))
    mx.clear_cache()
    return {}


def _leggi(pesi: str) -> reti.Pesi:
    """The heads work in 32 bits, though they are kept in 16."""
    return {k: v.astype(mx.float32) if v.dtype == mx.float16 and not k.startswith("encoder.") else v for k, v in mx.load(pesi).items()}


def _ascolta(ctx: Contesto, w: reti.Pesi, mono: np.ndarray) -> dict[str, np.ndarray]:
    """Un passaggio dell'encoder, letto dalle tre teste: tutto a 25 Hz."""
    encoder = reti.Encoder(reti.sotto(w, "encoder."))
    teste = [reti.Testa(reti.sotto(w, n + ".")) for n in ("beat", "melodia", "massima")]
    medie = mx.array([[1 / (b - a) if a <= i < b else 0.0 for i in range(reti.STATI)] for a, b in reti.GRUPPI])
    miscele = mx.concatenate([medie, *(t.miscele for t in teste)])
    finestre = range(0, len(mono), FINESTRA)
    fatti, pezzi = 0, []

    def passo() -> None:
        nonlocal fatti
        fatti += 1
        ctx.avanza(0.05 + 0.55 * fatti / (len(finestre) * (reti.STATI - 1)), lang.t("Tempo and key"))

    with ThreadPoolExecutor(2) as fili:
        for a in finestre:
            x, tieni = mono[a:a + FINESTRA], None
            if len(x) <= 1024:                                             # un avanzo troppo corto per lo spettro
                tieni, x = len(x) // 960, np.pad(x, (0, 24_000 - len(x)))
            stati = encoder(mx.array(x), miscele, passo)
            n, usciti = 3, []
            for t in teste:
                usciti.append(t(stati[n:n + len(t.miscele)], fili))
                n += len(t.miscele)
            b, m, c = usciti
            bar, riga = b("bar"), m("line")
            nota = mx.softmax(riga[:, :89], -1)
            f = {"beat": mx.sigmoid(b("binary")[:, 2]), "downbeat": mx.sigmoid(b("binary")[:, 3]), "bar_beats": mx.softmax(bar[:, :16], -1),
                 "beats_left": mx.softmax(bar[:, 16:32], -1), "bar_unit": mx.softmax(b("unit"), -1), "beat_offset": b("offset")[:, 0],
                 "pitch": nota, "sung": (1 - nota[:, 0]) * mx.sigmoid(riga[:, -1]), "states": stati[:3].swapaxes(0, 1),
                 "chord": mx.concatenate([mx.softmax(c("root"), -1), mx.softmax(c("bass"), -1), mx.sigmoid(c("tones"))], -1)}
            mx.eval(f)
            pezzi.append({k: np.array(v)[:tieni] for k, v in f.items()})
    return {k: np.concatenate([p[k] for p in pezzi]) for k in pezzi[0]}


def analizza(ctx: Contesto, audio: str, frame: int, pesi: str) -> dict:
    """`audio`: nome della memoria comune, float32 stereo a 48 kHz, interlacciato. Restituisce i dati grezzi dei modelli, in secondi."""
    ctx.avanza(0.02, lang.t("Tempo and key"))
    w = _leggi(pesi)
    x = np.frombuffer(condivisa(audio, frame * 8), np.float32).reshape(-1, 2)
    f = _ascolta(ctx, {k: v for k, v in w.items() if not k.startswith(("accordi.", "conta."))}, soxr.resample(x.mean(1), 48_000, 24_000, "HQ").astype(np.float32))  # it
    w = {k: v for k, v in _leggi(pesi).items() if not k.startswith("encoder.")}   # l'encoder ha finito: la sua memoria torna al Mac
    mx.clear_cache()
    ctx.avanza(0.62, lang.t("Tempo and key"))
    out = beat.segui(f) | {"keys": [], "sections": [], "chords": []}
    b, primi = np.array(out["beats"]), np.array(out["downbeats"])
    if len(b) < 2:
        return out
    d = forma.ingressi(f, b, primi)
    bordi = np.append(b[d["inizi"]], max(frame / 48_000, b[-1]))
    out["keys"] = forma.tonalita(reti.sotto(w, "tonalita."), d, bordi)
    ctx.avanza(0.68, lang.t("Song sections"))
    out["sections"] = forma.sezioni(reti.sotto(w, "sezioni."), d, bordi)
    ctx.avanza(0.7, lang.t("Chords"))
    onda = np.ascontiguousarray(soxr.resample(x, 48_000, reti.ACCORDI_SR, "HQ").T.astype(np.float32))
    p = accordi.probabilita(reti.Accordi(reti.sotto(w, "accordi.")), onda, out, lambda q: ctx.avanza(0.7 + 0.28 * q, lang.t("Chords")))  # it
    out["chords"] = accordi.scegli(*p, out, accordi.tabelle({k: np.array(v).astype(float) for k, v in reti.sotto(w, "conta.").items()}))
    mx.clear_cache()
    return out


if __name__ == "__main__":
    mx.set_cache_limit(512 << 20)
    servi({"analizza": analizza, "converti": converti}, quiete=2)
