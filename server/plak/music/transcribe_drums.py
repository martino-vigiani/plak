"""ADTOF (Frame_RNN) without PyTorch: how much kick, snare, toms, hi-hat and cymbals are hitting, a hundred times a second.

Rewritten from ADTOF-pytorch (github.com/xavriley/ADTOF-pytorch, from Mickael Zehren's ADTOF): same weights, same arithmetic.
This file keeps the license of ADTOF, CC BY-NC-SA 4.0: not for commercial use. See THIRD_PARTY.md.
"""
from __future__ import annotations

from collections.abc import Callable

import mlx.core as mx
import numpy as np

RATE, HOP, WINDOW = 44_100, 441, 2048
PIECE, MARGIN = 2048, 4                         # frames convolved at a time, and how far four 3x3 filters see


def _bands() -> np.ndarray:
    """Triangles twelve to the octave, from 20 Hz to 20 kHz: (bands, frequencies)."""
    freqs, target, f = np.fft.fftfreq(WINDOW, 1 / RATE)[:WINDOW // 2], [], 20.0
    while f <= 20_000 * (1 + 1e-12):
        target.append(f)
        f *= 2.0 ** (1 / 12)
    bins = np.unique([int(np.argmin(np.abs(freqs - f))) for f in target])
    out = np.zeros((len(bins) - 2, len(freqs)), np.float32)
    for row, left, center, right in zip(out, bins, bins[1:], bins[2:]):
        row[left:center] = (np.arange(left, center) - left) / float(center - left)
        row[center:right] = (right - np.arange(center, right)) / float(right - center)
    return out / out.sum(1, keepdims=True)


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-x))


class Adtof:
    def __init__(self, w: dict[str, mx.array]):
        w = {k: v.astype(mx.float32) for k, v in w.items()}
        self.w = {k: v.transpose(0, 2, 3, 1) if v.ndim == 4 else v for k, v in w.items()}
        self.bands = _bands()

    def _spectrum(self, x: np.ndarray) -> np.ndarray:
        x = np.pad(x, WINDOW // 2)
        cut, window = np.lib.stride_tricks.sliding_window_view(x, WINDOW)[::HOP], np.hanning(WINDOW).astype(np.float32)
        parts = [np.abs(np.fft.rfft(cut[i:i + 1024] * window))[:, :-1].astype(np.float32) @ self.bands.T for i in range(0, len(cut), 1024)]
        return np.log10(1 + np.concatenate(parts)).astype(np.float32)

    def _look(self, s: np.ndarray) -> np.ndarray:
        """The filters, a piece at a time with the margin they need: on a whole song at once they held 3 GB."""
        out = []
        for at in range(0, len(s), PIECE):
            first = max(0, at - MARGIN)
            h = mx.array(s[first:at + PIECE + MARGIN])[None, :, :, None]
            for block in range(2):
                for i in (0, 3):
                    p, n = f"cnn_blocks.{block}.{i}", f"cnn_blocks.{block}.{i + 2}"
                    h = mx.maximum(mx.conv2d(h, self.w[p + ".weight"], padding=1) + self.w[p + ".bias"], 0)
                    h = (h - self.w[n + ".running_mean"]) / mx.sqrt(self.w[n + ".running_var"] + 1e-3) * self.w[n + ".weight"] + self.w[n + ".bias"]
                spare = -h.shape[2] % 3
                h = mx.pad(h, [(0, 0), (0, 0), (spare // 2, spare - spare // 2), (0, 0)])      # with zeros, as the original does
                h = h.reshape(*h.shape[:2], -1, 3, h.shape[-1]).max(3)
            out.append(np.array(h[0, at - first:at - first + PIECE].flatten(1)))
        return np.concatenate(out)

    def _remember(self, x: np.ndarray, layer: int) -> np.ndarray:
        """A two-way GRU. One step waits for the one before: on the CPU, both directions together."""
        def both(name: str) -> np.ndarray:
            return np.stack([np.array(self.w[f"gru_layers.{layer}.{name}_l0{way}"]) for way in ("", "_reverse")])

        size = 60
        heard = np.stack([x, x[::-1]]) @ both("weight_ih").swapaxes(1, 2) + both("bias_ih")[:, None]
        heard = heard.swapaxes(0, 1)[:, :, None]                                    # (times, directions, 1, 3 * 60)
        back, still = both("weight_hh").swapaxes(1, 2), both("bias_hh")[:, None]
        h, out = np.zeros((2, 1, size), np.float32), np.empty((len(x), 2, size), np.float32)
        for t, now in enumerate(heard):
            held = h @ back + still
            gate = _sigmoid(now[..., :2 * size] + held[..., :2 * size])
            keep = gate[..., size:]
            h = (1 - keep) * np.tanh(now[..., 2 * size:] + gate[..., :size] * held[..., 2 * size:]) + keep * h
            out[t] = h[:, 0]
        return np.concatenate([out[:, 0], out[::-1, 1]], 1)

    def __call__(self, x: np.ndarray, say: Callable[[float], None] = lambda _: None) -> np.ndarray:
        """Mono at 44.1 kHz -> (times, 5)."""
        h = self._look(self._spectrum(x))
        for layer in range(3):
            say((layer + 1) / 4)
            h = self._remember(h, layer)
        return _sigmoid(h @ np.array(self.w["output_layer.weight"]).T + np.array(self.w["output_layer.bias"]))
