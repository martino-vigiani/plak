"""Livello percepito, senza dipendere dall'asset già scritto."""
from __future__ import annotations

import numpy as np

from plak.core import assets


def lufs(audio: np.ndarray) -> float:
    """LUFS integrati; -inf se muto o più corto di un blocco da 400 ms."""
    value = assets.loudness(audio) if audio.any() else None
    return -np.inf if value is None else value
