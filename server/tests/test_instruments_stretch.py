from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from plak.instruments import stretch
from plak.instruments.campioni import misura_cent
from plak.instruments.stretch import process

SR = 48_000
pytestmark = pytest.mark.skipif(stretch._lib() is None and not Path("/opt/homebrew/bin/rubberband").exists(), reason="Rubber Band non è installato (brew install rubberband)")


def tono(s=2.0, f=440.0):
    t = np.arange(int(s * SR)) / SR
    return np.stack([.4 * np.sin(2 * np.pi * f * t), .2 * np.sin(2 * np.pi * f * t)], 1).astype(np.float32)


@pytest.mark.parametrize("semi,ratio", [(3, 1.0), (-7, 1.0), (0, 1.37), (0, .61), (5, 1.111)])
def test_durata_altezza_stereo(semi, ratio):
    x = tono()
    y = process(x, semi, ratio)
    assert y.dtype == np.float32 and y.shape == (round(len(x) * ratio), 2)
    m = y[SR // 4: -SR // 4]
    dev, _ = misura_cent(m, SR, 440 * 2 ** (semi / 12))
    assert abs(dev) < 1.5
    assert np.std(m[:, 0]) / np.std(m[:, 1]) == pytest.approx(2, rel=.01) and np.corrcoef(m.T)[0, 1] > .999
    assert .35 < np.abs(m[:, 0]).max() < .45


def test_identita_e_limiti():
    x = tono(.3)
    assert np.array_equal(process(x), x)
    assert process(np.zeros((1000, 2), np.float32), 3, 1.5).shape == (1500, 2)
    assert process(x[:100], 2, 1.5).shape == (150, 2)
    for k in ({"ratio": 0}, {"ratio": float("nan")}, {"semitones": 99}):
        with pytest.raises(ValueError):
            process(x, **k)


def colpi(passo: float, quanti: int = 12) -> np.ndarray:
    r = np.random.default_rng(3)
    x = np.zeros((int(passo * quanti * SR), 2), np.float32)
    n = int(.08 * SR)
    for i in range(quanti):
        c = (r.standard_normal((n, 2)) * np.exp(-np.arange(n) / SR / .012)[:, None] * .5).astype(np.float32)
        a = int(i * passo * SR)
        x[a: a + n] += c
    return x


@pytest.mark.parametrize("ratio", [.8, 1.3])
def test_i_colpi_restano_netti_e_a_tempo(ratio):
    x = colpi(.3)
    assert stretch.percussivo(x) and not stretch.percussivo(tono())
    y = process(x, 0, ratio)
    trovati = stretch.attacchi(y)
    attesi = np.arange(1, 12) * .3 * ratio * SR
    assert all(np.abs(trovati - a).min() < .003 * SR for a in attesi)
    n = int(.004 * SR)
    a, b = int(.3 * 3 * SR), int(round(.3 * 3 * SR * ratio))
    assert np.sqrt((y[b: b + n] ** 2).mean()) > .8 * np.sqrt((x[a: a + n] ** 2).mean())
