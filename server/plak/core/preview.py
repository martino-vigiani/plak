"""Anteprima di uno strumento: una nota o una frase breve. Gira nel processo di lavoro."""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np

from . import assets
from .files import temp_name
from .models import SAMPLE_RATE


def write_preview(instrument: str, pitch: int, phrase: bool, path: str) -> None:
    import soundfile as sf

    from plak.instruments.preview import preview

    audio = np.array(assets.as_stereo(preview(instrument, pitch, phrase)))
    # tutti gli strumenti a volume simile, senza mai saturare
    loud, peak = assets.loudness(audio), float(np.abs(audio).max()) if len(audio) else 0.0
    if loud is not None and peak > 0:
        audio *= min(10 ** ((-18 - loud) / 20), 0.89 / peak)
    target = Path(path)
    tmp = temp_name(target)
    sf.write(tmp, audio, SAMPLE_RATE, "PCM_16", format="WAV")
    os.replace(tmp, target)
