"""Analisi musicale: tempo, battute, metro, tonalità, accordi, sezioni.

I modelli girano in un processo a parte (analisi_worker.py), che si chiude da solo appena ha finito; qui si preparano
i pesi e si traducono i risultati nel vocabolario di Plak: accordi semplici sui beat, etichette nella lingua dell'utente.
"""
from __future__ import annotations

import hashlib
import re
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import numpy as np

from plak.core import lang, paths, ram
from plak.core.fetching import fetching
from plak.core.harmony import transpose_key

from . import weights
from .processo import Processo, scambio

Progress = Callable[[float, str], None]
Cancelled = Callable[[], bool]

_processo = Processo("analisi", lambda: [sys.executable, "-m", "plak.media.analisi_worker"])
_pesi = threading.Lock()        # whoever reads the file, and whoever puts another in its place


def analyze(audio: np.ndarray, stems: dict[str, np.ndarray] | None = None, progress: Progress | None = None,
            cancelled: Cancelled | None = None) -> dict:
    """bpm, beats, downbeats, time_signature, key, chords, sections. Tempi in secondi.

    I modelli sono addestrati sul mix intero, quindi gli `stems`, se ci sono, si risommano.
    """
    if audio is None and stems:
        audio = np.sum(list(stems.values()), axis=0)
    durata = len(audio) / 48_000
    if durata < 2.0 or np.sqrt(np.mean(np.square(audio[::7]))) < 1e-4:
        return _vuota()
    ram.only("analisi")
    prepara((lambda f, m: progress(0.0, m)) if progress else None, cancelled)
    with scambio(*audio.shape) as (nome, dove):
        dove[:] = audio
        with _pesi:
            grezzi = _processo.chiama("analizza", {"audio": nome, "frame": len(audio), "pesi": str(convertito())}, progress, cancelled)
    return traduci(grezzi, durata)


def _vuota() -> dict:
    return {"bpm": 120.0, "beats": [], "downbeats": [], "time_signature": (4, 4), "key": "", "chords": [], "sections": []}


# --- preparazione ----------------------------------------------------------------------------------

def _file(precisione: str) -> Path:
    impronta = hashlib.sha256("".join(p.sha256 for p in weights.ANALISI).encode()).hexdigest()[:12]
    return weights.cartella() / "analisi" / f"{impronta}-{precisione}.safetensors"


def convertito() -> Path:
    """The file to read: the 8-bit one, or the 16-bit one of an earlier version until `rinnova` has gone by."""
    nuovo, vecchio = _file("q8"), _file("f16")
    return vecchio if vecchio.exists() and not nuovo.exists() else nuovo


def da_rinnovare() -> bool:
    """Only in Plak's own folder: elsewhere the earlier file is read as it is."""
    return _file("f16").exists() and paths.ours(_file("f16"))


def rinnova(cancelled: Cancelled | None = None) -> None:
    """The 16-bit file of an earlier version becomes the 8-bit one, without downloading anything. It goes only once the new one is in its place."""
    nuovo, vecchio = _file("q8"), _file("f16")
    if not da_rinnovare() or not _pesi.acquire(blocking=False):
        return                      # an analysis is running: another time
    try:
        if not nuovo.exists():
            _processo.chiama("converti", {"fonte": "f16", "cartella": str(vecchio), "dest": str(nuovo)}, None, cancelled)
        vecchio.unlink()
    finally:
        _pesi.release()


def da_scaricare() -> int:
    """MB che servono ancora prima di poter analizzare: 0 se è tutto pronto."""
    return 0 if convertito().exists() else round(weights.mancano(weights.ANALISI_8) / 1e6)


def prepara(progress: Progress | None = None, cancelled: Cancelled | None = None) -> None:
    """Scarica (con sha256) e converte in un file solo, una volta sola. Gli originali poi non servono più."""
    dest = convertito()
    if dest.exists():
        return
    fonti = (weights.ANALISI_8, weights.ANALISI)
    with fetching("analysis") as tell:
        fonte = weights.scarica_una(fonti, lang.mark("the analysis models"), progress, cancelled, tell)
        if progress:
            progress(1.0, lang.t("Preparing the models, first time only"))
        _processo.chiama("converti", {"fonte": "q8" if fonte is weights.ANALISI_8 else "f32", "cartella": str(weights.cartella()), "dest": str(dest)}, None, cancelled)
        weights.butta(*fonti)


# --- traduzione ------------------------------------------------------------------------------------

def traduci(g: dict, durata: float) -> dict:
    beats = np.array([b for b in g["beats"] if 0 <= b <= durata], float)
    if len(beats) < 4:
        return _vuota()
    downbeats = np.array([d for d in g["downbeats"] if 0 <= d <= durata], float)
    metro = _metro(g.get("bars", []))
    beats, downbeats, metro = _tempo_sensato(beats, downbeats, metro)
    return {
        "bpm": _bpm(beats), "beats": [round(float(b), 4) for b in beats], "downbeats": [round(float(d), 4) for d in downbeats],
        "time_signature": metro, "key": _tonalita(g["keys"]), "chords": _accordi(g["chords"], beats, durata),
        "sections": _sezioni(g["sections"], durata),
    }


def _metro(bars: list[dict]) -> tuple[int, int]:
    """Il metro più frequente, senza contare la prima e l'ultima battuta, spesso tronche."""
    conta: dict[tuple[int, int], int] = {}
    for b in bars[1:-1] or bars:
        m = (int(b["beats"]), int(b.get("unit") or 4))
        conta[m] = conta.get(m, 0) + m[0]
    return max(conta, key=conta.get) if conta else (4, 4)


def _tempo_sensato(beats: np.ndarray, downbeats: np.ndarray, metro: tuple[int, int]):
    """Riporta a un tempo che si batterebbe col piede quando il modello conta il doppio o la metà."""
    bpm = 60 / np.median(np.diff(beats))
    if bpm > 215 and metro[1] == 4 and metro[0] % 2 == 0:
        primo = int(np.argmin(np.abs(beats - downbeats[0]))) % 2 if len(downbeats) else 0
        n = metro[0] // 2
        return beats[primo::2], (downbeats[::2] if n < 3 else downbeats), (4, 4) if n < 3 else (n, 4)
    if bpm < 48 and metro[1] == 4:
        doppi = np.sort(np.concatenate([beats, (beats[:-1] + beats[1:]) / 2]))
        return doppi, downbeats, (metro[0] * 2, 4)
    return beats, downbeats, metro


def _bpm(beats: np.ndarray) -> float:
    """Retta sui beat se il tempo è costante (più precisa), altrimenti l'intervallo mediano."""
    passo = float(np.median(np.diff(beats)))
    n = np.concatenate([[0], np.cumsum(np.maximum(1, np.rint(np.diff(beats) / passo)))])
    m, q = np.polyfit(n, beats, 1)
    if np.median(np.abs(beats - (m * n + q))) < 0.02:
        passo = float(m)
    bpm = 60 / passo
    return float(round(bpm)) if abs(bpm - round(bpm)) < 0.06 else round(bpm, 2)


_MINORI = ("minor", "dorian", "phrygian", "aeolian", "locrian", "harmonic")


def _tonalita(keys: list[dict]) -> str:
    """La tonalità che copre più brano, come «A minor»; i modi si riportano a maggiore o minore."""
    durate: dict[str, float] = {}
    for k in keys:
        tonica, _, modo = k["key"].partition(":")
        if not modo:
            continue
        minore = modo.startswith(_MINORI) and "dominant" not in modo
        nome = f"{tonica} {'minor' if minore else 'major'}"
        durate[nome] = durate.get(nome, 0) + k["end"] - k["start"]
    return transpose_key(max(durate, key=durate.get), 0) if durate else ""      # «Eb major», non «D# major»


def nome_semplice(simbolo: str, quality: str | None) -> str:
    """«F#m7(9)/E» -> «F#m7». Restano maggiore, minore, 7, maj7, m7, dim, m7b5, sus, aug."""
    if quality is None or simbolo == "N":
        return "N"
    radice = re.match(r"[A-G][#b]?", simbolo)[0]
    base = re.sub(r"\(.*\)", "", quality)
    return radice + {
        "5": "5", "-5": "", "6": "", "69": "", "add9": "", "m6": "m", "m69": "m", "madd9": "m", "mM7": "m", "M7": "maj7", "augM7": "aug",
        "aug7": "aug", "7-5": "7", "m7-5": "m7b5", "7sus4": "sus4", "dim7": "dim",
    }.get(base, base)


def _accordi(chords: list[dict], beats: np.ndarray, durata: float) -> list[dict]:
    """Cambi sul beat più vicino, nomi semplici, accordi uguali di fila uniti."""
    griglia = np.concatenate([[0.0], beats[(beats > 0.05) & (beats < durata - 0.05)], [durata]])
    tratti: list[dict] = []
    for c in chords:
        a, b = (float(griglia[np.argmin(np.abs(griglia - t))]) for t in (c["start"], min(c["end"], durata)))
        if b <= a:
            continue
        nome = nome_semplice(c["symbol"], c["quality"])
        if tratti and tratti[-1]["name"] == nome:
            tratti[-1]["end"] = b
            continue
        if tratti:
            tratti[-1]["end"] = a
        tratti.append({"start": a, "end": b, "name": nome})
    if tratti:
        tratti[0]["start"], tratti[-1]["end"] = 0.0, durata
    return [{**t, "start": round(t["start"], 4), "end": round(t["end"], 4)} for t in tratti if t["end"] > t["start"]]


_ETICHETTE = {"intro": lang.mark("Intro"), "verse": lang.mark("Verse##section"), "pre-chorus": lang.mark("Pre-chorus"), "prechorus": lang.mark("Pre-chorus"), "chorus": lang.mark("Chorus##section"),
              "bridge": lang.mark("Bridge##section"), "interlude": lang.mark("Instrumental##section"), "inst": lang.mark("Instrumental##section"), "solo": lang.mark("Instrumental##section"),
              "outro": lang.mark("Outro##section"), "silence": lang.mark("Silence##section")}
_SICURE = ("intro", "outro", "silence")


def _sezioni(sections: list[dict], durata: float) -> list[dict]:
    """Frasi vicine con la stessa etichetta diventano una sezione.

    Strofa e ritornello hanno senso insieme: se il modello non riconosce entrambi, i nomi sono lettere neutre.
    """
    tipi = {s["label"] for s in sections}
    lettere: dict[str, str] = {}

    def nome(tipo: str) -> str:
        if {"verse", "chorus"} <= tipi or tipo in _SICURE:
            return lang.t(_ETICHETTE[tipo]) if tipo in _ETICHETTE else tipo.capitalize()
        return lettere.setdefault(tipo, chr(ord("A") + len(lettere)))

    out: list[dict] = []
    for s in sections:
        inizio, fine, n = max(0.0, s["start"]), min(s["end"], durata), nome(s["label"])
        if fine <= inizio:
            continue
        if not out and inizio < 2:  # il brano comincia con la prima sezione, non un attimo dopo
            inizio = 0.0
        if out and out[-1]["label"] == n:
            out[-1]["end"] = round(fine, 4)
        else:
            out.append({"start": round(inizio, 4), "end": round(fine, 4), "label": n})
    return out


def chiudi() -> None:
    _processo.chiudi()


ram.register("analisi", chiudi)
