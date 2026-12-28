"""Transkun V2 in MLX: a performance becomes notes with onset, end and force.

Rewritten from Yujia Yan's PyTorch code (github.com/Yujia-Yan/Transkun, MIT): same weights, same arithmetic, no PyTorch.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import mlx.core as mx
import numpy as np

from .rfft import rfft

RATE, HOP, WINDOW = 44_100, 1024, 4096
STEP, SEGMENT = 8, 16                           # seconds: every segment overlaps the previous one by half
PITCHES = (-64, -67, *range(21, 109))           # two pedals, then the 88 keys
WIDTH, HEADS, LAYERS = 256, 8, 6


@dataclass
class Event:
    start: float
    end: float
    pitch: int
    velocity: int
    onset: bool
    offset: bool


def _gelu(x: mx.array) -> mx.array:
    return x * (0.5 * (1 + mx.erf(x * 0.7071067811865476)))


class Transkun:
    def __init__(self, w: dict[str, mx.array]):
        self.w = {k: v.astype(mx.float32) for k, v in w.items()}
        for k, v in self.w.items():
            if v.ndim == 4:                     # (out, in, time, frequency) -> MLX's (out, time, frequency, in)
                self.w[k] = v.transpose(0, 2, 3, 1)
        g = "framewiseFeatureExtractor.spectrogramExtractor."
        at = mx.arange(WINDOW)[:, None]
        spread, center = (mx.sigmoid(self.w[f"{g}winGen.{n}"]) for n in ("sigma", "center"))
        wins = mx.exp(-0.5 * ((at - WINDOW * center) / (spread * WINDOW / 2)) ** 2)
        self.windows = mx.concatenate([self.w[g + "win"][None], wins.T])
        self.mel = self.w["framewiseFeatureExtractor.freq2mels"]
        mx.eval(self.w, self.windows)

    def _linear(self, x: mx.array, p: str) -> mx.array:
        return mx.addmm(self.w[p + ".bias"], x, self.w[p + ".weight"].T)

    def _mlp(self, x: mx.array, p: str, last: int) -> mx.array:
        return self._linear(_gelu(self._linear(x, p + ".0")), f"{p}.{last}")

    def _place(self, coords: mx.array, p: str) -> mx.array:
        phase = self._linear(coords.astype(mx.float32), p + ".proj")
        return self._mlp(mx.cos(phase) / math.sqrt(phase.shape[-1] / 2), p + ".mlp", 3)

    def _spectrum(self, frames: mx.array) -> mx.array:
        """(channels, frames, samples) -> (frames, mel bands, windows). A few frames at a time, or the GPU holds 2 GB."""
        out = []
        for i in range(0, frames.shape[1], 128):
            s = mx.square(mx.abs(rfft(frames[:, i:i + 128, None] * self.windows))) / WINDOW
            mel = mx.mean(s, 0) @ self.mel
            out.append(((mx.log(mel + 1e-5) - math.log(1e-5)) / -math.log(1e-5)).swapaxes(-1, -2))
            mx.eval(out[-1])
        return mx.concatenate(out)

    def _group_norm(self, x: mx.array, p: str, groups: int = 4) -> mx.array:
        g = x.reshape(-1, groups, x.shape[-1] // groups)
        mean = mx.mean(g, (0, 2), keepdims=True)
        g = (g - mean) / mx.sqrt(mx.mean((g - mean) ** 2, (0, 2), keepdims=True) + 1e-5)
        return g.reshape(x.shape) * self.w[p + ".weight"] + self.w[p + ".bias"]

    def _attend(self, x: mx.array, memory: mx.array, p: str) -> mx.array:
        w = self.w
        q = mx.fast.rms_norm(x, None, 1e-6)
        q, k, v = (t @ w[f"{p}.module.{n}_proj_weight"] for t, n in ((q, "q"), (memory, "k"), (memory, "v")))
        q, k, v = (t.reshape(*t.shape[:2], HEADS, -1).swapaxes(1, 2) for t in (q, k, v))
        y = mx.fast.scaled_dot_product_attention(q, k, v, scale=q.shape[-1] ** -0.5)
        return x + self._linear(y.swapaxes(1, 2).flatten(-2), p + ".module.out_proj") * w[p + ".scale"]

    def _forward(self, x: mx.array, p: str) -> mx.array:
        return x + self._mlp(mx.fast.rms_norm(x, None, 1e-6), p + ".module", 3) * self.w[p + ".scale"]

    def _context(self, x: mx.array) -> mx.array:
        """Spectrum (frames, bands, windows) -> what is known of every key at every frame: (keys, frames, 256)."""
        w, frames = self.w, x.shape[0]
        b = "backbone."
        place = self._place(mx.arange(x.shape[1])[:, None], b + "posEmbedBuilder")
        h = mx.conv2d(x[None], w[b + "inputConv.weight"], padding=1) + w[b + "inputConv.bias"] + place
        h = mx.pad(h, [(0, 0), (4, 3), (2, 1), (0, 0)])
        for i, stride in ((1, (2, 1)), (5, (2, 2)), (9, (2, 2)), (13, 1)):
            h = mx.conv2d(h, w[f"{b}downConv.{i}.weight"], stride=stride, padding=1) + w[f"{b}downConv.{i}.bias"]
            h = self._group_norm(h, f"{b}downConv.{i + 1}")
            h = _gelu(h) if i < 13 else h
        h = mx.pad(h[0], [(1, 0), (1, 0), (0, 0)])          # one extra time and one extra frequency, where the network gathers a summary
        times, bands = h.shape[:2]

        def grid(columns: mx.array) -> mx.array:
            return mx.stack(mx.meshgrid(mx.arange(times).astype(mx.float32), columns.astype(mx.float32), indexing="ij"), -1)

        h = h + self._place(grid(mx.arange(bands)), b + "posEmbedBuilderAttnTF")
        h = mx.concatenate([h, self._place(grid(mx.array(PITCHES)), b + "posEmbedBuilderAttnTE")], 1)
        for i in range(LAYERS):
            p, memory = f"{b}encoderLayers.{i}.", h
            h = self._forward(self._attend(h, memory, p + "mhaBlockF"), p + "fnnBlockF").swapaxes(0, 1)
            h = self._forward(self._attend(h, memory.swapaxes(0, 1), p + "mhaBlockT"), p + "fnnBlockT").swapaxes(0, 1)
        keys = h[1:, bands:].swapaxes(0, 1)
        up = w[b + "upConv1dSkip.weight"]                   # (in, out, 8), stride 8: every time becomes eight
        out = mx.tensordot(keys, up, [[2], [0]]).swapaxes(-1, -2) + w[b + "upConv1dSkip.bias"]
        return out.reshape(len(PITCHES), -1, WIDTH)[:, :frames]

    def _scores(self, ctx: mx.array) -> mx.array:
        """How much each key wants a note from frame b to frame e: (b, key, e)."""
        q, k, diagonal = mx.split(self._linear(ctx, "scorer.map.0"), (WIDTH, 2 * WIDTH), -1)
        at = mx.arange(ctx.shape[1])
        s = (q / math.sqrt(WIDTH)) @ k.swapaxes(-1, -2) * mx.abs(at[:, None] - at[None])
        return (s + diagonal * mx.eye(ctx.shape[1])).transpose(2, 0, 1)

    def _segment(self, x: np.ndarray, starts: list[int], last: int) -> tuple[list[Event], list[int]]:
        """One segment of (channels, samples) -> its notes, and where the last closed note of each key ends."""
        frames = math.ceil(x.shape[1] / HOP) + 1
        x = np.pad(x, ((0, 0), (WINDOW // 2, (frames - 1) * HOP + WINDOW // 2 - x.shape[1])))
        cut = np.lib.stride_tricks.sliding_window_view(x, WINDOW, 1)[:, ::HOP]
        mean, spread = float(cut.mean(dtype=np.float64)), float(cut.std(dtype=np.float64, ddof=1))
        audio = mx.contiguous(mx.as_strided(mx.array(((x - mean) / (spread + 1e-8)).astype(np.float32)), (len(x), frames, WINDOW), (x.shape[1], HOP, 1)))
        ctx = self._context(self._spectrum(audio))
        scores = mx.contiguous(self._scores(ctx))
        mx.eval(ctx, scores)
        path = best_path(np.array(scores), starts)
        found = [(k, a, b) for k, spans in enumerate(path) for a, b in spans]
        if not found:
            return [], [0] * len(PITCHES)
        k, a, b = (mx.array(c) for c in zip(*found))
        one, two = ctx[k, a], ctx[k, b]
        both = mx.concatenate([one, two, one * two], -1)
        velocity = np.array(mx.argmax(self._mlp(both, "velocityPredictor", 3), -1))
        fine = np.array(self._mlp(both, "refinedOFPredictor", 3))
        shift, present = np.clip((_bernoulli_mean(fine[:, :2]) - 0.5) / 0.99, -0.5, 0.5).astype(np.float64), fine[:, 2:] > 0
        notes, ends, lane, before = [], [0] * len(PITCHES), -1, 0.0
        for (key, first, final), v, move, here in zip(found, velocity.tolist(), shift, present):
            if key != lane:
                lane, before = key, 0.0
            start = max((first + float(move[0])) * (HOP / RATE), before)
            before = max((final + float(move[1])) * (HOP / RATE), start + 1e-8)
            closed = final < last or bool(here[1])
            notes.append(Event(start, before, PITCHES[key], v, first > 0 or bool(here[0]), closed))
            if closed:
                ends[key] = final
        return sorted(notes, key=lambda n: (n.start, n.end, n.pitch)), ends

    def __call__(self, x: np.ndarray, say: Callable[[float], None] = lambda _: None) -> np.ndarray:
        """(samples, channels) at 44.1 kHz -> rows start, end, pitch, force (0..1)."""
        lead = (SEGMENT - STEP) * RATE
        x = np.pad(x.T, ((0, 0), (lead, lead)))
        step, size = math.ceil(STEP * RATE / HOP) * HOP, SEGMENT * RATE
        starts = [lead // HOP] * len(PITCHES)
        lanes: dict[int, list[Event]] = {}
        at = range(0, x.shape[1], step)
        for i, a in enumerate(at):
            part = x[:, a:a + size]
            notes, ends = self._segment(np.pad(part, ((0, 0), (0, size - part.shape[1]))), starts, round(size / HOP))
            starts = [max(e - step // HOP, 0) for e in ends]
            for n in notes:
                n.start = max(n.start + a / RATE - (SEGMENT - STEP), 0)
                n.end = max(n.end + a / RATE - (SEGMENT - STEP), n.start)
                lane = lanes.setdefault(n.pitch, [])
                if lane and n.start < lane[-1].end:         # the same note seen by both segments, or its other half
                    if n.onset:
                        lane[-1] = n
                    else:
                        lane[-1].offset, lane[-1].end = n.offset, max(n.end, lane[-1].end)
                elif n.onset:
                    lane.append(n)
            say((i + 1) / len(at))
        rows = []
        for pitch, lane in lanes.items():
            if not lane:
                continue
            lane[-1].offset = True
            lane = sorted((n for n in lane if n.offset), key=lambda n: (n.start, n.end))
            for n, then in zip(lane, [*lane[1:], None]):
                end = min(n.end, then.start) if then else n.end
                if pitch > 0 and n.start < end:
                    rows.append((n.start, end, pitch, n.velocity / 127))
        return np.array(sorted(rows, key=lambda r: r[:3]), float).reshape(-1, 4)


def best_path(s: np.ndarray, starts: list[int] | None = None) -> list[list[tuple[int, int]]]:
    """The best set of notes that do not overlap, key by key. `s`: (start, key, end), a note's score; silence is worth 0."""
    frames, lanes = s.shape[:2]
    single = np.einsum("iji->ij", s)            # notes one frame long
    keep = single > 0
    best = np.zeros((lanes, frames), np.float32)        # what the rest of the segment is worth, from here to the end
    choice = np.zeros((frames, lanes), np.int32)        # -1 = silence, otherwise distance to the end - 1
    best[:, -1] = single[-1] * keep[-1]
    lane = np.arange(lanes)
    for i in range(frames - 2, -1, -1):
        held = best[:, i + 1:] + s[i, :, i + 1:]
        at = held.argmax(1)
        value, skip = held[lane, at], best[:, i + 1]
        choice[i] = np.where(skip >= value, -1, at)
        best[:, i] = np.maximum(skip, value) + single[i] * keep[i]
    out = []
    for k in range(lanes):
        j, found = starts[k] if starts is not None else 0, []
        while j < frames - 1:
            if keep[j, k]:
                found.append((j, j))
            if choice[j, k] < 0:
                j += 1
            else:
                end = j + 1 + int(choice[j, k])
                found.append((j, end))
                j = end
        if keep[-1, k]:
            found.append((frames - 1, frames - 1))
        out.append(found)
    return out


def _bernoulli_mean(logits: np.ndarray) -> np.ndarray:
    """Mean of the continuous Bernoulli distribution: how far into the frame an onset or an end falls."""
    eps = np.finfo(np.float32).eps
    p = np.clip(1 / (1 + np.exp(-logits.astype(np.float32))), eps, 1 - eps)
    flat = np.abs(p - 0.5) <= 0.001             # around one half the formula divides by zero: a series instead
    q, d = np.where(flat, 0.499, p), p - 0.5
    return np.where(flat, 0.5 + (1 / 3 + 16 / 45 * d ** 2) * d, q / (2 * q - 1) + 1 / (np.log1p(-q) - np.log(q)))
