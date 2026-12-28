"""YourMT3+ (YPTF.MoE, 13 channels) in MLX: a mix of instruments becomes notes.

Rewritten from the YourMT3 code (github.com/mimbres/YourMT3, Apache 2.0) in its mt3-infer edition (MIT): same weights,
same arithmetic, no PyTorch. The network writes tokens, `rows` turns them into notes.
"""
from __future__ import annotations

from bisect import insort
from collections.abc import Callable
from itertools import groupby

import mlx.core as mx
import numpy as np

RATE, SIZE = 16_000, 32_767                     # one segment = 2 s
CHANNELS, LATENTS, HEADS = 13, 26, 8
LAYERS, VOICES = 8, 6                           # the part that writes: layers and attention heads
PAD, EOS, TIE = 0, 1, 339
SHIFT, PITCH, VELOCITY, PROGRAM, DRUM, END = 3, 209, 337, 340, 468, 596
FIRST = {1: 0, 3: 0, 6: 0, 7: 0, 4: 2, 5: 2}    # instruments the network does not tell apart: the family answers with one


class YourMT3:
    def __init__(self, w: dict[str, mx.array]):
        w = {k: v.astype(mx.float32) for k, v in w.items() if not k.endswith("num_batches_tracked")}
        for k in [k for k in w if ".experts.0." in k]:
            w[k.replace("experts.0.", "experts.")] = mx.stack([w.pop(k.replace("experts.0.", f"experts.{i}.")).T for i in range(8)])
        self.w = {k: v.transpose(0, 2, 3, 1) if v.ndim == 4 else v for k, v in w.items()}
        self.window = np.hanning(2049)[:-1]
        mx.eval(self.w)

    def _linear(self, x: mx.array, p: str) -> mx.array:
        y = x @ self.w[p + ".weight"].T
        return y + self.w[p + ".bias"] if p + ".bias" in self.w else y

    def _norm(self, x: mx.array, p: str) -> mx.array:
        return mx.fast.layer_norm(x, self.w[p + ".weight"], self.w[p + ".bias"], 1e-5)

    def _batch_norm(self, x: mx.array, p: str) -> mx.array:
        w = self.w
        return (x - w[p + ".running_mean"]) / mx.sqrt(w[p + ".running_var"] + 1e-5) * w[p + ".weight"] + w[p + ".bias"]

    def _spectrum(self, x: np.ndarray) -> mx.array:
        """(segments, samples) -> (segments, 110 times, 1024 frequencies), each segment between 0 and 1. In double precision on the
        CPU: near silence the logarithm blows up the rounding of a GPU, enough to change a few notes."""
        x = np.pad(x.astype(np.float64), ((0, 0), (1024, 1024)), mode="reflect")
        cut = np.lib.stride_tricks.sliding_window_view(x, 2048, 1)[:, ::300]
        s = np.log(np.abs(np.fft.rfft(cut * self.window))[..., 1:] + 1e-5)
        low, high = s.min((1, 2), keepdims=True), s.max((1, 2), keepdims=True)
        return mx.array(((s - low) / (high - low + 0.008)).astype(np.float32))

    def _attend(self, x: mx.array, turn: tuple[mx.array, mx.array], p: str, memory: mx.array | None = None) -> mx.array:
        y = self._norm(x, p + ".self.layernorm1")
        memory = y if memory is None else self._norm(memory, p + ".self.layernorm2")
        q, k, v = (self._linear(t, f"{p}.self.{n}") for t, n in ((y, "query"), (memory, "key"), (memory, "value")))
        q, k, v = (t.reshape(*t.shape[:2], HEADS, -1).swapaxes(1, 2) for t in (q, k, v))
        near, far = q[..., :4], q[..., 4:]              # the position turns only the first four numbers, and only in the questions
        crossed = mx.stack([-near[..., 1], near[..., 0], -near[..., 3], near[..., 2]], -1)
        q = mx.concatenate([near * turn[0] + crossed * turn[1], far], -1)
        y = mx.fast.scaled_dot_product_attention(q, k, v, scale=q.shape[-1] ** -0.5)
        return x + self._linear(y.swapaxes(1, 2).flatten(-2), p + ".output.dense")

    def _experts(self, x: mx.array, p: str) -> mx.array:
        """Every token goes to the two experts that suit it best. Sorted by expert, or the GPU does one tiny product at a time."""
        flat = x.reshape(-1, x.shape[-1])
        odds = mx.softmax(self._linear(flat, p + ".gate"), -1)
        chosen = mx.argpartition(-odds, 1, -1)[:, :2]
        share = mx.take_along_axis(odds, chosen, -1)
        share = share / share.sum(-1, keepdims=True)
        chosen = chosen.flatten()
        order = mx.argsort(chosen)
        who, t = chosen[order], flat[order // 2][:, None]

        def times(t: mx.array, n: str) -> mx.array:
            return mx.gather_mm(t, self.w[f"{p}.experts.{n}.weight"], rhs_indices=who, sorted_indices=True)

        done = times(mx.sigmoid(up := times(t, "w1")) * up * times(t, "gate"), "w2")[:, 0]
        back = mx.zeros_like(order)
        back[order] = mx.arange(len(order))
        return (done[back].reshape(-1, 2, x.shape[-1]) * share[..., None]).sum(1).reshape(x.shape)

    def _layer(self, x: mx.array, turn: tuple[mx.array, mx.array], p: str) -> mx.array:
        x = self._attend(x, turn, p + ".attention")
        return x + self._experts(self._norm(x, p + ".layernorm"), p + ".mlp")

    def listen(self, x: np.ndarray) -> mx.array:
        """(segments, samples) -> what the network understood of them: (segments, channels, times, 512)."""
        w = self.w
        h = self._spectrum(x)[..., None]
        for i in range(3):
            p = f"pre_encoder.0.blocks.{i}."
            y = mx.maximum(self._batch_norm(mx.conv2d(h, w[p + "conv1.weight"], padding=1), p + "bn1"), 0)
            y = self._batch_norm(mx.conv2d(y, w[p + "conv2.weight"], padding=1), p + "bn2")
            if i == 0:
                h = mx.conv2d(h, w[p + "shortcut.weight"]) + w[p + "shortcut.bias"]
            h = mx.maximum(y + h, 0)
            h = h.reshape(*h.shape[:2], -1, 2, h.shape[-1]).mean(3)
        n, times = h.shape[:2]
        heard = h.swapaxes(2, 3).reshape(n * times, h.shape[3], h.shape[2])

        def turn(at: mx.array, freqs: mx.array) -> tuple[mx.array, mx.array]:
            angle = mx.repeat(at[:, None] * freqs, 2, -1)
            return mx.cos(angle), mx.sin(angle)

        across = mx.linspace(-1, 1, LATENTS)
        moments = turn(mx.arange(times).astype(mx.float32), w["encoder.rotary_emb_temporal.freqs"])
        shape = (n, times, LATENTS, -1)
        h = mx.broadcast_to(w["encoder.latent_array.latents"], (n * times, LATENTS, 128))
        for b in range(3):
            p = f"encoder.blocks.{b}."
            h = self._attend(h, turn(across, w["encoder.rotary_emb_sca.freqs"]), p + "spectral_cross_attention", heard)
            for i in range(2):
                h = self._layer(h, turn(across, w["encoder.rotary_emb_latent.freqs"]), f"{p}local_transformer.{i}")
            h = h.reshape(shape).swapaxes(1, 2).reshape(n * LATENTS, times, -1)
            for i in range(2):
                h = self._layer(h, moments, f"{p}temporal_transformer.{i}")
            h = h.reshape(n, LATENTS, times, -1).swapaxes(1, 2).reshape(n * times, LATENTS, -1)
        h = h.reshape(n, times, CHANNELS, -1).swapaxes(1, 2)     # two latents per channel, side by side
        return self._linear(h, "pre_decoder.0.linear")

    def _split(self, x: mx.array, p: str) -> mx.array:
        return self._linear(x, p).reshape(*x.shape[:2], VOICES, -1).swapaxes(1, 2)

    def _step(self, now: mx.array, at: int, heard: list, past: list) -> tuple[mx.array, list]:
        w, kept = self.w, []
        h = w["embed_tokens.weight"][now] + w["decoder.decoder.additive_pe.weight"][at]
        for i in range(LAYERS):
            p = f"decoder.decoder.block.{i}.layer."
            y = mx.fast.rms_norm(h, w[p + "0.layer_norm.weight"], 1e-6)
            q, k, v = (self._split(y, f"{p}0.SelfAttention.{n}") for n in "qkv")
            if past:
                k, v = mx.concatenate([past[i][0], k], 2), mx.concatenate([past[i][1], v], 2)
            kept.append((k, v))
            y = mx.fast.scaled_dot_product_attention(q, k, v, scale=1.0)
            h = h + self._linear(y.swapaxes(1, 2).flatten(-2), p + "0.SelfAttention.o")
            q = self._split(mx.fast.rms_norm(h, w[p + "1.layer_norm.weight"], 1e-6), p + "1.EncDecAttention.q")
            y = mx.fast.scaled_dot_product_attention(q, *heard[i], scale=1.0)
            h = h + self._linear(y.swapaxes(1, 2).flatten(-2), p + "1.EncDecAttention.o")
            y, p = mx.fast.rms_norm(h, w[p + "2.layer_norm.weight"], 1e-6), p + "2.DenseReluDense."
            u = self._linear(y, p + "wi_0")
            u = 0.5 * u * (1 + mx.tanh(0.7978845608028654 * (u + 0.044715 * u ** 3)))
            h = h + self._linear(u * self._linear(y, p + "wi_1"), p + "wo")
        h = mx.fast.rms_norm(h, w["decoder.decoder.final_layer_norm.weight"], 1e-6) * 512 ** -0.5
        return mx.argmax(self._linear(h, "lm_head.lm_head"), -1), kept

    def write(self, hidden: mx.array, limit: int = 1024, every: int = 4) -> np.ndarray:
        """-> tokens (segments, channels, length). Every `every` steps the finished voices leave: 12 channels out of 13 are often
        silent, and hundreds of voices become a few dozen."""
        n = hidden.shape[0] * CHANNELS
        hidden = hidden.reshape(n, *hidden.shape[2:])
        heard = [tuple(self._split(hidden, f"decoder.decoder.block.{i}.layer.1.EncDecAttention.{c}") for c in "kv") for i in range(LAYERS)]
        now, past, live = mx.zeros((n, 1), mx.int32), [], np.arange(n)
        out, written, at = np.full((n, limit), PAD, np.int64), [], 0
        for step in range(limit):
            now, past = self._step(now, step, heard, past)
            written.append(now)
            mx.async_eval(now, past)
            if len(written) < (1 if step < 3 else every) and step < limit - 1:
                continue
            block = np.array(mx.concatenate(written, 1))
            for r, line in zip(live, block):
                stop = np.flatnonzero(line == EOS)
                line = line[:stop[0] + 1] if len(stop) else line
                out[r, at:at + len(line)] = line
            at, written = at + block.shape[1], []
            stay = np.flatnonzero(~(block == EOS).any(1))
            if not len(stay):
                break
            if len(stay) < len(live):
                live, stay = live[stay], mx.array(stay)
                now, heard, past = now[stay], [(k[stay], v[stay]) for k, v in heard], [(k[stay], v[stay]) for k, v in past]
                mx.eval(now, heard, past)
        return out[:, :max(1, at)].reshape(-1, CHANNELS, max(1, at))

    def __call__(self, x: np.ndarray, say: Callable[[float], None] = lambda _: None, batch: int = 32, group: int = 2) -> np.ndarray:
        """Mono at 16 kHz -> rows start, end, pitch. Silent segments cost nothing; the others are heard `group` at a time, which
        decides how much memory it takes, and written `batch` at a time."""
        count = max(1, -(-len(x) // SIZE))
        pieces = np.pad(x, (0, count * SIZE - len(x))).reshape(count, SIZE).astype(np.float32)
        loud = np.flatnonzero(np.abs(pieces).max(1) > 1e-4)
        tokens: list[np.ndarray] = [np.full((CHANNELS, 1), EOS)] * count
        for i in range(0, len(loud), batch):
            which, heard = loud[i:i + batch], []
            for k in range(0, len(which), group):
                heard.append(self.listen(pieces[which[k:k + group]]))
                mx.eval(heard)
                say((i + 0.75 * min(k + group, len(which))) / len(loud))
            for at, made in zip(which, self.write(mx.concatenate(heard))):
                tokens[at] = made
            say((i + len(which)) / len(loud))
        return rows(tokens)


# --- from tokens to notes. Events are (time, drum, program, on, pitch), notes (onset, drum, program, on, pitch, end): that is
# also the order they sort in.

def _events(line: list[int], start: float) -> tuple[list[tuple], set, list]:
    """What one channel wrote for one segment -> its events, the notes it says were already sounding, those still sounding at the end."""
    held, program, i = [], None, 0
    for i, t in enumerate(line):
        if t == TIE or SHIFT <= t < PITCH:
            break
        if PROGRAM <= t < DRUM:
            program = t - PROGRAM
        elif PITCH <= t < VELOCITY and program is not None:
            held.append((program, t - PITCH))
    if not line or line[i] != TIE:
        return [], set(), []
    tied, events, velocity = set(held), [], None
    first = tick = round(start * 100)
    for t in line[i + 1:]:
        if t == EOS:
            break
        if SHIFT < t < PITCH:
            tick = first + t - SHIFT
        elif DRUM <= t < END:
            events.append((tick / 100, True, 128, 1, t - DRUM))
        elif PROGRAM <= t < DRUM:
            program = t - PROGRAM
        elif VELOCITY <= t < TIE:
            velocity = t - VELOCITY
        elif PITCH <= t < VELOCITY and program is not None and velocity is not None:
            key = (program, t - PITCH)
            if velocity:
                held.append(key)
            elif key in held:
                held.remove(key)
            else:
                continue                                # an end without a beginning
            events.append((tick / 100, False, program, velocity, t - PITCH))
    return sorted(events), tied, held


def _trimmed(notes: list[tuple]) -> list[tuple]:
    """The same key of the same instrument sounds once at a time: a note ends where the next one starts."""
    if len(notes) < 2:
        return notes
    out = []
    for _, same in groupby(sorted(notes, key=lambda n: (n[4], n[2], n[1], n[0])), key=lambda n: (n[4], n[2], n[1])):
        same = list(same)
        for n, then in zip(same, [*same[1:], None]):
            end = min(n[5], then[0]) if then else n[5]
            if n[0] < end:
                out.append((*n[:5], end))
    return sorted(out, key=lambda n: n[:5])


def _at_least(notes: list[tuple]) -> list[tuple]:
    return [(*n[:5], n[0] + 0.01) if n[0] > n[5] or (not n[1] and n[5] - n[0] < 0.01) else n for n in notes]


def _notes(events: list[tuple]) -> list[tuple]:
    out, open_ = [], {}
    for time, drum, program, on, pitch in sorted(events, key=lambda e: (e[0], e[1], e[4], e[3], e[2])):
        if drum:
            out.append((time, True, 128, 1, pitch, time + 0.01))
            continue
        began = open_.pop((pitch, program), None)
        if began is not None:
            out.append((began, False, program, 1, pitch, time))
        if on:
            open_[pitch, program] = time
    out += [(began, False, program, 1, pitch, began + 0.01) for (pitch, program), began in open_.items()]
    out = [(*n[:5], n[0] + 0.01) if n[5] - n[0] > 10 else n for n in out]
    return _trimmed(_at_least(sorted(out, key=lambda n: n[:5])))


def rows(tokens: list[np.ndarray]) -> np.ndarray:
    """Tokens of every segment (channels, length) -> rows start, end, pitch, without drums."""
    notes = []
    for c in range(CHANNELS):
        events, before = [], []
        for i, made in enumerate(tokens):
            start = SIZE * i / RATE
            new, tied, held = _events(made[c].tolist(), start)
            events += [(start, False, program, 0, pitch) for program, pitch in before if (program, pitch) not in tied]
            events += new
            before = held
        notes += _notes(events)
    notes = _at_least(_trimmed(sorted(notes)))
    # YourMT3 goes through a MIDI file: 960 steps a second, a channel per instrument, and what shares a channel shares its keys
    changes = []
    for start, drum, program, _, pitch, end in notes:
        if not drum:
            program = FIRST.get(program, program if program < 8 else _family(program))
            changes += [(start, program, 1, pitch), (end, program, 0, pitch)]
    lanes = {p: min(i, 14) for i, p in enumerate(sorted({c[1] for c in changes}))}
    # a file merges its tracks by time, one after the other: within the same step the order is that of the tracks
    changes = sorted((round(t / (0.5 / 480)), program, t, on, pitch) for t, program, on, pitch in changes)
    out, sounding = [], {}
    for tick, program, _, on, pitch in changes:
        key, now = (lanes[program], pitch), tick / 960
        if key in sounding:
            began = sounding.pop(key)
            if now > began:
                insort(out, (began, now, pitch))
        if on:
            sounding[key] = now
    return np.array(out, float).reshape(-1, 3)


def _family(program: int) -> int:
    if program >= 96:
        return program
    if 24 <= program < 32:
        return 24 if program < 28 else 30
    if 32 <= program < 56:
        return 33 if program < 40 else 48
    return program // 8 * 8
