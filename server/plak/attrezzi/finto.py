"""Il brano finto su cui un attrezzo si prova: un progetto vero, che nessuno vede e che dopo sparisce.

120 bpm, 4/4, La minore, 8 battute (16 s): Strofa 1-4, Ritornello 5-8, un accordo a battuta (Am F C G due volte). I nomi (tracce,
sezioni, progetto) sono nella lingua di chi usa Plak; le parole cantate sono sempre quelle, italiane.
Voce: quattro frasi di una battuta e mezza (battute 1, 3, 5, 7), poi silenzio. Batteria: cassa su 1 e 3, rullante su 2 e 4.
Basso: la fondamentale a ogni movimento. Tastiera: gli accordi, a note."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from typing import Any

import numpy as np

from plak.core import files, paths
from plak.core.lang import t
from plak.core.models import new_id
from plak.core.store import HIDDEN, trash_dir

SR, BPM, BATTUTE = 48_000, 120, 8
MOVIMENTO = 60 / BPM
BATTUTA = 4 * MOVIMENTO
DURATA = BATTUTE * BATTUTA
ACCORDI = (("Am", (57, 60, 64)), ("F", (53, 57, 60)), ("C", (55, 60, 64)), ("G", (55, 59, 62)))
VERSI = ("prova la voce uno", "il tempo resta fermo", "adesso sale il coro", "e poi finisce qui")  # it


def _hz(nota: float) -> float:
    return 440 * 2 ** ((nota - 69) / 12)


def _metti(dove: np.ndarray, suono: np.ndarray, quando: float) -> None:
    i = round(quando * SR)
    pezzo = suono[:max(0, len(dove) - i)]
    dove[i:i + len(pezzo)] += pezzo


def _stereo(mono: np.ndarray) -> np.ndarray:
    return np.repeat(mono.astype(np.float32)[:, None], 2, axis=1)


def _nota(hz: float, durata: float, armoniche: int, vibrato: float = 0.0) -> np.ndarray:
    t = np.arange(round(durata * SR)) / SR
    fase = 2 * np.pi * (hz * t + vibrato * np.sin(2 * np.pi * 5.5 * t))
    bordo = np.minimum(1, np.minimum(t, durata - t) / 0.02)
    return sum(np.sin(k * fase) / k for k in range(1, armoniche + 1)) * bordo


@cache
def suoni() -> dict[str, np.ndarray]:
    n, caso = round(DURATA * SR), np.random.default_rng(7)
    voce, batteria, basso = np.zeros(n), np.zeros(n), np.zeros(n)
    t = np.arange(round(0.25 * SR)) / SR
    cassa = np.sin(2 * np.pi * (50 * t + 6 * (1 - np.exp(-30 * t)))) * np.exp(-14 * t)
    rullante = (0.6 * caso.standard_normal(len(t)) + 0.5 * np.sin(2 * np.pi * 190 * t)) * np.exp(-22 * t)
    piatto = np.diff(caso.standard_normal(len(t) + 1)) * np.exp(-90 * t)
    for k in range(BATTUTE * 4):
        _metti(batteria, 0.7 * (rullante if k % 2 else cassa), k * MOVIMENTO)
        _metti(basso, 0.28 * _nota(_hz(ACCORDI[k // 4 % 4][1][0] - 24), MOVIMENTO * 0.9, 4), k * MOVIMENTO)
    for k in range(BATTUTE * 8):
        _metti(batteria, 0.12 * piatto, k * MOVIMENTO / 2)
    for w in parole():
        _metti(voce, 0.16 * _nota(_hz(w["pitch"]), w["end"] - w["start"], 8, 0.02), w["start"])
    return {"vocals": _stereo(voce), "drums": _stereo(batteria), "bass": _stereo(basso)}


def parole() -> list[dict[str, Any]]:
    """Ogni parola dura un movimento, su una nota dell'accordo."""
    out = []
    for v, verso in enumerate(VERSI):
        pezzi = verso.split()
        passo = 1.5 * BATTUTA / len(pezzi)
        for i, testo in enumerate(pezzi):
            inizio = 2 * v * BATTUTA + i * passo
            out.append({"start": round(inizio, 3), "end": round(inizio + passo * 0.9, 3), "text": testo, "sure": 0.95, "pitch": ACCORDI[2 * v % 4][1][i % 3] + 12})
    return out


def _tracce(asset: dict[str, str]) -> list[dict[str, Any]]:
    def audio(nome: str, ruolo: str) -> dict[str, Any]:
        return {"name": nome, "kind": "audio", "role": ruolo, "clips": [{"name": nome, "start": 0.0, "duration": DURATA, "assetId": asset[ruolo]}]}

    note = [{"pitch": p, "start": b * BATTUTA, "duration": BATTUTA * 0.95, "velocity": 0.6} for b in range(BATTUTE) for p in ACCORDI[b % 4][1]]
    tastiera = {"name": t("Keys##test"), "kind": "midi", "role": "keys", "instrument": "pad.warm", "gainDb": -8.0,
                "clips": [{"name": t("Chords##test"), "start": 0.0, "duration": DURATA, "notes": note}]}
    return [audio(t("Vocals##test"), "vocals"), audio(t("Drums##test"), "drums"), audio(t("Bass##test"), "bass"), tastiera]


@contextmanager
def progetto(store: Any, vuoto: bool = False) -> Iterator[str]:
    """L'id di un brano finto, che esiste solo qui dentro. `vuoto`: 120 bpm e nient'altro."""
    from plak.music import lyrics

    griglia = [i * MOVIMENTO for i in range(BATTUTE * 4)]
    pid = new_id(HIDDEN.rstrip("_"))
    voce = None
    try:
        if vuoto:
            store.create(t("Test song"), bpm=BPM, id=pid)
            yield pid
            return
        store.create(t("Test song"), bpm=BPM, key="A minor", id=pid, beats=griglia, downbeats=griglia[::4],
                     chords=[{"start": b * BATTUTA, "end": (b + 1) * BATTUTA, "name": ACCORDI[b % 4][0]} for b in range(BATTUTE)],
                     sections=[{"start": 0.0, "end": DURATA / 2, "label": t("Verse##test")}, {"start": DURATA / 2, "end": DURATA, "label": t("Chorus##test")}])
        asset = {nome: store.add_asset(pid, suono).id for nome, suono in suoni().items()}
        voce, cantate = asset["vocals"], [{k: v for k, v in w.items() if k != "pitch"} for w in parole()]
        quante = [len(v.split()) for v in VERSI]
        versi = [[sum(quante[:i]), sum(quante[:i + 1]) - 1] for i in range(len(quante))]
        lyrics.remember(voce, {"version": lyrics.VERSION, "language": "it", "words": cantate, "lines": versi})
        store.apply(pid, [{"op": "track.add", "track": x} for x in _tracce(asset)], label=t("Test song"), author="sistema", record=False)
        yield pid
    finally:
        if voce:
            lyrics._memory(voce).unlink(missing_ok=True)
        if (paths.projects_dir() / pid / "project.json").exists():
            store.delete(pid)
            files.remove(trash_dir() / pid, paths.projects_dir())
        else:
            files.remove(paths.projects_dir() / pid, paths.projects_dir())
