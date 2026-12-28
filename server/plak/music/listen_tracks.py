"""Analisi per traccia: livello, bande nel tempo, chi copre chi."""
from __future__ import annotations

from collections.abc import Iterable
from concurrent.futures import Executor, Future
from dataclasses import dataclass
from typing import Any

import numpy as np
import soxr
from scipy.fft import rfft

from plak.core.lang import language
from plak.core.models import SAMPLE_RATE

from . import listen_harmony as harmony
from . import listen_meter as meter
from . import listen_timing as timing

FRAME = 2400                                          # 100 ms a 24 kHz
EDGES = np.array([30, 45, 60, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600,
                  2000, 2500, 3150, 4000, 5000, 6300, 8000, 11000], float)
DRUMS = {"drums", "kick", "snare", "toms", "hihat", "cymbals"}
PITCHED = {"vocals", "bass", "guitar", "piano", "other", "keys", "strings", "brass", "winds", "synth", "pad", "lead"}
RHYTHMIC = {"drums", "kick", "snare", "hihat", "toms", "bass", "guitar", "piano", "keys"}
# chi merita di essere sentito: se è coperto si avvisa
FRONT = ("vocals", "lead", "kick", "snare", "bass", "drums")


@dataclass
class Track:
    id: str
    name: str
    role: str
    notes: list[dict[str, Any]] | None
    clips: list[dict[str, Any]]
    lufs: float | None
    peak_db: float
    energy: np.ndarray               # (quadri da 100 ms, bande)
    chroma: np.ndarray | None
    attacks: np.ndarray
    sibilance_db: float | None
    wave: np.ndarray                 # (2, colonne): minimi e massimi per il disegno
    bass_loss_db: float              # quanto calano i bassi sommando L+R
    bass_share_db: float
    gain_db: float | None = None     # il volume di adesso, se si conosce

    def info(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "role": self.role, "notes": self.notes, "gainDb": self.gain_db}


def band_energy(mono24: np.ndarray) -> np.ndarray:
    n = max(1, len(mono24) // FRAME)
    x = np.zeros(n * FRAME, np.float32)
    x[:min(len(mono24), n * FRAME)] = mono24[:n * FRAME]
    window = np.hanning(FRAME).astype(np.float32)
    bins = np.clip(np.round(EDGES * 4096 / 24_000).astype(int), 1, 2048)
    out = np.empty((n, len(EDGES) - 1), np.float32)
    frames = x.reshape(n, FRAME)
    for at in range(0, n, 512):
        spec = rfft(frames[at:at + 512] * window, 4096, axis=1)
        power = np.cumsum(spec.real ** 2 + spec.imag ** 2, axis=1)
        out[at:at + 512] = np.diff(power[:, bins], axis=1)
    return out * (2 / (4096 * float(np.sum(window ** 2))))      # in quadrato medio del segnale


def _sibilance(energy: np.ndarray) -> float | None:
    """Quanto picchiano le «s» rispetto alle vocali (dB, 95° percentile dei quadri)."""
    centre = np.sqrt(EDGES[:-1] * EDGES[1:])
    s = energy[:, (centre >= 5000) & (centre < 9000)].sum(axis=1)
    body = energy[:, (centre >= 200) & (centre < 4000)].sum(axis=1)
    sung = body + s > (body + s).max() * 0.01
    if sung.sum() < 10:
        return None
    return float(10 * np.log10((np.percentile(s[sung], 95) + 1e-12) / (np.percentile(body[sung], 95) + 1e-12)))


def wave(audio: np.ndarray, columns: int = 800) -> np.ndarray:
    step = max(1, -(-len(audio) // columns))
    at = np.arange(0, len(audio), step)
    low, high = np.minimum(audio[:, 0], audio[:, 1]), np.maximum(audio[:, 0], audio[:, 1])
    return np.stack([np.minimum.reduceat(low, at), np.maximum.reduceat(high, at)])


def analyse(source: dict[str, Any], audio: np.ndarray) -> Track:
    role = source.get("role") or "other"
    mono24 = soxr.resample(meter.mono(audio), SAMPLE_RATE, 24_000, "HQ")
    energy = band_energy(mono24)
    notes = source.get("notes")
    peak = float(np.abs(audio).max()) if len(audio) else 0.0
    bass_loss, bass_share, _ = meter.bass(audio)
    return Track(
        id=str(source.get("id") or source.get("name")), name=str(source.get("name") or source.get("id")), role=role,
        notes=None if role in DRUMS else notes, clips=source.get("clips") or [],
        lufs=meter.loudness(audio).integrated, peak_db=meter.db(peak ** 2), energy=energy,
        chroma=harmony.chroma(mono24) if role in PITCHED else None,
        attacks=timing.attack_times(mono24) if role in RHYTHMIC else np.zeros(0),
        sibilance_db=_sibilance(energy) if role == "vocals" else None,
        wave=wave(audio), bass_loss_db=bass_loss, bass_share_db=bass_share, gain_db=source.get("gainDb"),
    )


def analyse_all(sources: Iterable[dict[str, Any]], pool: Executor, workers: int, probe=None) -> list[Track]:
    """Una traccia per volta resa (`audio` può essere una funzione), analisi in parallelo, poco in memoria."""
    pending: list[Future] = []
    done: list[Track] = []
    for source in sources:
        audio = source["audio"]() if callable(source["audio"]) else source["audio"]
        if probe:
            probe(source, audio)
        pending.append(pool.submit(analyse, source, audio))
        del audio
        while len(pending) >= workers:
            done.append(pending.pop(0).result())
    return done + [f.result() for f in pending]


def band_name(low: float, high: float, *, local: bool = False) -> str:
    """`local`: with the user's decimal mark, for what the user reads."""
    comma = local and language() == "it"

    def hz(f: float) -> str:
        if f < 1000:
            return f"{f:g} Hz"
        text = f"{f / 1000:g} kHz"
        return text.replace(".", ",") if comma else text
    return f"{hz(low)}–{hz(high)}"


def dominant(track: Track) -> str:
    total = track.energy.sum(axis=0)
    if total.sum() <= 1e-12:
        return "silent"
    # tre terzi di seguito, come una campana di equalizzatore
    wide = np.convolve(total, np.ones(3), "valid")
    i = int(np.argmax(wide))
    return band_name(EDGES[i], EDGES[i + 3])


@dataclass
class Mask:
    target: Track
    by: Track
    share: float          # quota delle celle importanti di `target` coperte
    low: float
    high: float
    start: float
    end: float
    excess_db: float      # di quanto `by` sta sopra `target` dove lo copre (mediana)


def masking(tracks: list[Track]) -> list[Mask]:
    """Per ogni traccia che deve sentirsi: nelle bande dove vive, quanto spesso un'altra la sovrasta."""
    if len(tracks) < 2:
        return []
    n = min(len(t.energy) for t in tracks)
    stack = np.stack([t.energy[:n] for t in tracks])
    total = stack.sum(axis=0)
    loudest = float(total.max()) if total.size else 0.0
    found = []
    for i, a in enumerate(tracks):
        if a.role not in FRONT:
            continue
        mine = stack[i]
        weight = mine.sum(axis=0)
        if weight.sum() <= 1e-9:
            continue
        order = np.argsort(weight)[::-1]
        keep = order[:int(np.searchsorted(np.cumsum(weight[order]), weight.sum() * 0.7)) + 1]
        cells = np.zeros(mine.shape, bool)
        cells[:, keep] = True
        cells &= (mine > mine[:, keep].max() * 0.01) & (mine > loudest * 1e-5)
        if cells.sum() < 20:
            continue
        low_end = a.role in ("kick", "drums")
        if a.role == "drums":            # della batteria intera si protegge la cassa
            centre = np.sqrt(EDGES[:-1] * EDGES[1:])
            cells &= (centre < 130)[None, :]
            if cells.sum() < 20:
                continue
        others = total - mine
        best, culprit, share = None, None, 0.0
        for j, b in enumerate(tracks):
            if j == i or (low_end and b.role in DRUMS):
                continue
            if low_end:                  # cassa contro basso: deve dominare la cassa
                hit = cells & (stack[j] >= mine) if b.role == "bass" or a.role == "kick" else cells & (stack[j] >= mine * 4)
            else:                        # il resto insieme è almeno 6 dB sopra, e questa traccia almeno pari
                hit = cells & (others >= mine * 4) & (stack[j] >= mine)
            part = float(hit.sum()) / float(cells.sum())
            if part > share:
                best, culprit, share = hit, b, part
        if culprit is None or share < 0.55:
            continue
        bands = np.flatnonzero(best.sum(axis=0) >= best.sum(axis=0).max() * 0.5)
        frames = np.flatnonzero(best.any(axis=1))
        above = stack[next(j for j, t in enumerate(tracks) if t is culprit)][best] / np.maximum(mine[best], 1e-12)
        found.append(Mask(a, culprit, share, float(EDGES[bands[0]]), float(EDGES[bands[-1] + 1]),
                          frames[0] / 10, (frames[-1] + 1) / 10, float(10 * np.log10(np.median(above)))))
    return sorted(found, key=lambda m: (FRONT.index(m.target.role), -m.share))
