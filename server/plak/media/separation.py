"""Separazione in tracce. Il modello gira in un processo a parte (sep_worker), che resta caldo mezzo minuto:
ricaricarlo costa meno di un secondo, tenerlo quasi 3 GB.

`6stem`: BS-RoFormer SW -> vocals, drums, bass, guitar, piano, other.
Gli strumenti melodici passano poi da un secondo modello (MVSep Mega, 53 strumenti) e da un secondo parere: vedi `strumenti.py`.
Batteria: MDX23C DrumSep -> kick, snare, toms, hihat, cymbals.
Le tracce sommate ridanno il mix: quello che i modelli non assegnano finisce in `other`
(per la batteria, in `cymbals`, il pezzo a banda larga dove si nota meno).
"""
from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np

from plak.core import lang, ram
from plak.core.fetching import compact, fetching

from . import strumenti, weights
from .processo import Processo, scambio

STEMS = ("vocals", "drums", "bass", "guitar", "piano", "other")
DRUM_STEMS = ("kick", "snare", "toms", "hihat", "cymbals")
# Where each model can come from, the lightest download first.
FONTI = {"6stem": (*weights.ROFORMER_SW_16, weights.ROFORMER_SW), "drums": (weights.DRUMSEP_16, weights.DRUMSEP), "mega": (weights.MEGA,)}
MODELLI = {n: f[0] for n, f in FONTI.items()}
_NOMI = {"6stem": weights.ROFORMER_SW.sha256, "drums": weights.DRUMSEP.sha256, "mega": weights.MEGA_SHA}
QUALE = {"6stem": lang.mark("the separation model"), "drums": lang.mark("the drum model"), "mega": lang.mark("the instrument recognition model")}
MUTO_LUFS = -50.0      # sotto questo livello una traccia è solo perdite…
SOTTO_IL_MIX = 30.0   # …purché stia almeno 30 dB sotto il brano (un brano piano ha tracce piane)

Progress = Callable[[float, str], None]
Cancelled = Callable[[], bool]

_processo = Processo("separazione", lambda: [sys.executable, "-m", "plak.media.sep_worker"])


def separate(audio: np.ndarray, model: str = "6stem", progress: Progress | None = None,
             cancelled: Cancelled | None = None) -> dict[str, np.ndarray]:
    """(frames, 2) a 48 kHz -> una traccia della stessa forma per ogni voce di STEMS."""
    if model != "6stem":
        raise weights.ErroreModello(lang.t("Unknown separation model: “{model}”. Available: 6stem", model=model))
    return _separa(audio, "6stem", STEMS, progress, cancelled)


def separate_drums(audio: np.ndarray, progress: Progress | None = None,
                   cancelled: Cancelled | None = None) -> dict[str, np.ndarray]:
    return _separa(audio, "drums", DRUM_STEMS, progress, cancelled)


def _separa(audio, model, nomi, progress, cancelled) -> dict[str, np.ndarray]:
    audio = np.ascontiguousarray(audio, dtype=np.float32)
    if audio.ndim != 2 or audio.shape[1] != 2:
        raise ValueError(lang.t("expected audio (frames, 2), not {shape}", shape=audio.shape))
    if len(audio) == 0:
        return {n: audio.copy() for n in nomi}
    ram.only("separazione")
    prepara(model, (lambda f, m: progress(0.0, m)) if progress else None, cancelled)
    resto = nomi.index("cymbals" if model == "drums" else "other")
    with scambio(len(nomi), *audio.shape) as (nome, voci):
        voci[resto] = audio  # il posto del residuo, che è il mix meno le altre
        _processo.chiama("separa", {"model": model, "audio": nome, "frame": len(audio), "nomi": nomi, "pesi": str(convertito(model))}, progress, cancelled)
        return dict(zip(nomi, voci))


def riconosci(voci: dict[str, np.ndarray], progress: Progress | None = None, cancelled: Cancelled | None = None, a_fondo: bool = False) -> tuple[dict[str, np.ndarray], dict[str, str]]:
    """Pianoforte, chitarra e «Altro» diventano ciò che c'è davvero: (tracce, nomi). La somma non cambia.
    Ciò che non si riconosce resta in `other`. `a_fondo`: ascolta tutto il brano anche quando un terzo basterebbe."""
    dentro = {n: a for n, a in voci.items() if n in ("piano", "guitar", "other")}
    if not dentro:
        return voci, {}
    ram.only("separazione")
    prepara("mega", (lambda f, m: progress(0.0, m)) if progress else None, cancelled)
    forma = next(iter(dentro.values())).shape
    with scambio(len(strumenti.POSTI), *forma) as (nome, posti):
        for n, a in dentro.items():
            posti[strumenti.POSTI.index(n)] = a
        nomi = _processo.chiama("riconosci", {"audio": nome, "frame": forma[0], "nomi": strumenti.POSTI, "pesi": str(convertito("mega")), "a_fondo": a_fondo}, progress, cancelled)
        trovate = {n: posti[i] for i, n in enumerate(strumenti.POSTI) if n in nomi or (n == "other" and posti[i].any())}
        return {n: a for n, a in voci.items() if n not in dentro} | trovate, nomi


def convertito(model: str) -> Path:
    return (weights.cartella() / MODELLI[model].file).with_name(f"{_NOMI[model][:12]}-f16.safetensors")


def prepara(model: str, progress: Progress | None = None, cancelled: Cancelled | None = None) -> None:
    """Scarica (con sha256) e converte in safetensors, una volta sola. Il file scaricato poi non serve più."""
    dest = convertito(model)
    if dest.exists():
        return
    fonti = tuple((p,) for p in FONTI[model])
    with fetching(model) as tell:
        peso, = weights.scarica_una(fonti, QUALE[model], progress, cancelled, tell)
        arrivato = weights.cartella() / peso.file
        if progress:
            progress(1.0, lang.t("Preparing the model, first time only"))
        if arrivato.suffix == ".safetensors":       # it is already what the network reads
            arrivato.rename(dest)
        else:
            _processo.chiama("converti", {"origine": str(arrivato), "dest": str(dest), "model": model}, None, cancelled)
        if model == "mega":     # half of its weights are zeros; the others would not shrink
            compact(dest)
        weights.butta(*fonti)


def solo_presenti(voci: dict[str, np.ndarray], mix: np.ndarray, resto: str = "other") -> dict[str, np.ndarray]:
    """Toglie le voci in cui lo strumento non c'è (solo perdite degli altri), senza perdere niente:
    quel poco che contengono passa in `resto`, così la somma ridà ancora il mix."""
    from .livelli import lufs

    livelli = {n: lufs(a) for n, a in voci.items()}
    soglia = min(MUTO_LUFS, lufs(mix) - SOTTO_IL_MIX)
    via = [n for n, l in livelli.items() if l < soglia and n != resto]
    out = {n: a for n, a in voci.items() if n not in via}
    if via:
        out[resto] = out[resto] + np.sum([voci[n] for n in via], axis=0, dtype=np.float32)
    if len(out) > 1 and lufs(out[resto]) < soglia:
        piu_forte = max((n for n in out if n != resto), key=livelli.get)
        out[piu_forte] = out[piu_forte] + out.pop(resto)
    return out


def chiudi() -> None:
    _processo.chiudi()


ram.register("separazione", chiudi)
