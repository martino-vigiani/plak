"""Runs a small ONNX network with MLX: only the operations our two networks use (SwiftF0 and basic-pitch), instead of an 80 MB library.

The convolutions and what follows live on the GPU; the spectrum before them, shapes, indices and double precision stay in numpy. The spectrum
goes through a logarithm, which near silence blows up the last digit: numpy multiplies matrices with the same rounding as ONNX Runtime, the
library these networks were measured with, and MLX does not.
"""
from __future__ import annotations

import struct
from collections.abc import Callable, Iterator

import mlx.core as mx
import numpy as np

_TYPES = {1: "<f4", 6: "<i4", 7: "<i8", 9: "?", 11: "<f8"}


# --- the file: a protobuf, read for the few fields that matter

def _fields(b: bytes) -> Iterator[tuple[int, int | bytes]]:
    i = 0
    while i < len(b):
        key, i = _number(b, i)
        kind = key & 7
        if kind == 0:
            value, i = _number(b, i)
        elif kind in (1, 5):
            size = 8 if kind == 1 else 4
            value, i = b[i:i + size], i + size
        else:
            size, i = _number(b, i)
            value, i = b[i:i + size], i + size
        yield key >> 3, value


def _number(b: bytes, i: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        value |= (b[i] & 127) << shift
        shift, i = shift + 7, i + 1
        if b[i - 1] < 128:
            return value - (1 << 64) if value >> 63 else value, i


def _numbers(x: int | bytes) -> list[int]:
    if isinstance(x, int):
        return [x]
    out, i = [], 0
    while i < len(x):
        value, i = _number(x, i)
        out.append(value)
    return out


def _tensor(b: bytes) -> tuple[str, np.ndarray]:
    shape, kind, name, raw, whole = [], 1, "", b"", []
    for field, x in _fields(b):
        if field == 1:
            shape += _numbers(x)
        elif field == 2:
            kind = x
        elif field in (4, 9):                   # 4: floats one after the other, 9: raw bytes
            raw += x
        elif field in (5, 7):
            whole += _numbers(x)
        elif field == 8:
            name = x.decode()
    flat = np.array(whole, _TYPES[kind]) if whole else np.frombuffer(raw, _TYPES[kind])
    return name, flat.reshape(shape)


def _attribute(b: bytes) -> tuple[str, object]:
    name, value = "", None
    for field, x in _fields(b):
        if field == 1:
            name = x.decode()
        elif field == 2:
            value = struct.unpack("<f", x)[0]
        elif field == 3:
            value = x
        elif field == 4:
            value = x.decode()
        elif field == 5:
            value = _tensor(x)[1]
        elif field == 8:
            value = [*(value or []), *_numbers(x)]
    return name, value


class Net:
    def __init__(self, data: bytes):
        graph = next(x for field, x in _fields(data) if field == 7)
        self.nodes, self.fixed, self.outputs, self.inputs = [], {}, [], []
        for field, x in _fields(graph):
            if field == 1:
                parts: dict[int, list] = {1: [], 2: [], 4: [], 5: []}
                for f, y in _fields(x):
                    if f in parts:
                        parts[f].append(_attribute(y) if f == 5 else y.decode())
                self.nodes.append((parts[4][0], parts[1], parts[2], dict(parts[5])))
            elif field == 5:
                name, value = _tensor(x)
                self.fixed[name] = value
            elif field in (11, 12):
                name = next(y for f, y in _fields(x) if f == 1).decode()
                (self.inputs if field == 11 else self.outputs).append(name)
        self.inputs = [n for n in self.inputs if n not in self.fixed]
        last = {n: i for i, (_, takes, _, _) in enumerate(self.nodes) for n in takes}
        self.done = [[n for n in {*takes} if last[n] == i and n not in self.fixed and n not in self.outputs]
                     for i, (_, takes, _, _) in enumerate(self.nodes)]

    def __call__(self, **given: np.ndarray) -> dict[str, np.ndarray]:
        have: dict = dict(given)
        for (op, takes, gives, options), done in zip(self.nodes, self.done):
            values = [None if not n else have[n] if n in have else self.fixed[n] for n in takes]
            on_gpu = any(isinstance(v, mx.array) for v in values) and not any(isinstance(v, np.ndarray) and v.dtype == np.float64 for v in values)
            if not on_gpu:
                values = [np.array(v) if isinstance(v, mx.array) else v for v in values]
            have[gives[0]] = _OPS[op](mx if on_gpu else np, *values, **options)
            for n in done:
                del have[n]
        mx.eval([v for v in have.values() if isinstance(v, mx.array)])
        return {n: np.array(have[n]) for n in self.outputs}


# --- the operations. `m` is mlx.core or numpy

def _ints(v) -> list[int]:
    return [int(n) for n in np.array(v).reshape(-1)]


def _pair(f: str) -> Callable:
    def run(m, a, b):
        if m is mx:                             # a number beside an array takes the array's type
            a, b = (v.item() if isinstance(v, np.ndarray) and v.size == 1 and v.ndim == 0 else mx.array(v) if isinstance(v, np.ndarray) else v for v in (a, b))
        return getattr(m, f)(a, b)
    return run


def _one(f: str) -> Callable:
    return lambda m, a: getattr(m, f)(a)


def _fma(a, b, c) -> np.ndarray:
    """a * b + c, rounded once."""
    a, b, c = (np.asarray(v, np.float32).astype(np.float64) for v in (a, b, c))
    return (a * b + c).astype(np.float32)


def _wave(x: np.ndarray, quarter: int) -> np.ndarray:
    """Sine, or cosine a quarter turn later, with the steps of Eigen (MPL 2.0), which ONNX Runtime uses: a few values differ from numpy's in the last digit."""
    a = np.abs(x)
    turns = np.rint(a * np.float32(0.636619746685028076171875))
    for part in (-1.57079601287841796875, -3.1391647326017846353352069854736328125e-07, -5.390302529957764765544681040410068817436695098876953125e-15):
        a = _fma(turns, part, a)
    step, b = turns.astype(np.int32) + quarter, a * a
    c, s = np.float32(2.4372266125283204019069671630859375e-05), np.float32(-0.0001959234114083702898469196984621021442770957946777344)
    for n in (-0.00138865201734006404876708984375, 0.041666619479656219482421875, -0.5, 1):
        c = _fma(c, b, n)
    for n in (0.0083326873655616851693794799871284340042620897293090820, -0.1666666203982298255503735617821803316473960876464843750):
        s = _fma(s, b, n)
    out = np.where(step & 1, c, _fma(s * b, a, a))
    return np.where((step & 2 != 0) ^ (np.signbit(x) & (quarter == 0)), -out, out)


def _div(m, a, b):
    whole = all(isinstance(v, np.ndarray | np.generic) and v.dtype.kind == "i" for v in (a, b)) or (
        isinstance(a, mx.array) and mx.issubdtype(a.dtype, mx.integer))
    return _pair("floor_divide" if whole else "divide")(m, a, b)    # shapes and indices are never negative here


def _reduce(f: str) -> Callable:
    def run(m, a, axes=None, keepdims=1, noop_with_empty_axes=0, **o):
        axes = _ints(axes) if axes is not None else o.get("axes")
        if axes is None and noop_with_empty_axes:
            return a
        return getattr(m, f)(a, tuple(axes) if axes is not None else None, keepdims=bool(keepdims))
    return run


def _pad(m, a, pads, value=None, mode="constant"):
    p = _ints(pads)
    p = list(zip(p[:len(p) // 2], p[len(p) // 2:]))
    if mode == "constant":
        return m.pad(a, p, constant_values=0 if value is None else np.array(value).item())
    return mx.array(np.pad(np.array(a), p, mode="reflect"))


def _slice(m, a, starts, ends, axes=None, steps=None):
    axes = _ints(axes) if axes is not None else range(len(_ints(starts)))
    cut = [slice(None)] * a.ndim
    for axis, first, last, step in zip(axes, _ints(starts), _ints(ends), _ints(steps) if steps is not None else [1] * 9):
        last = None if last < -a.shape[axis] else min(last, a.shape[axis])
        cut[axis] = slice(first, last, step)
    return a[tuple(cut)]


def _conv(m, x, w, bias=None, strides=(1,), pads=None, dilations=(1,), group=1, **_):
    x, w = mx.array(x), mx.array(w)
    n = x.ndim - 2
    pads = pads or [0] * (2 * n)
    y = mx.conv_general(mx.moveaxis(x, 1, -1), mx.moveaxis(w, 1, -1), list(strides), (pads[:n], pads[n:]), list(dilations), groups=group)
    return mx.moveaxis(y if bias is None else y + mx.array(bias), -1, 1)


def _reshape(m, a, shape, allowzero=0):
    return a.reshape([a.shape[i] if n == 0 else n for i, n in enumerate(_ints(shape))])


def _unsqueeze(m, a, axes=None, **o):
    axes = _ints(axes) if axes is not None else _ints(o["axes"])
    return m.expand_dims(a, tuple(axes))


def _scatter(m, a, at, value, axis=0):
    out = np.array(a)
    np.put_along_axis(out, np.array(at), np.array(value), axis)
    return mx.array(out) if m is mx else out


def _cast(m, a, to):
    a = np.array(a).astype(_TYPES[to])
    return mx.array(a) if m is mx and to == 1 else a


def _softmax(m, a, axis=-1):
    e = m.exp(a - m.max(a, axis, keepdims=True))
    return e / m.sum(e, axis, keepdims=True)


def _argmax(m, a, axis=0, keepdims=1, select_last_index=0):
    return np.argmax(np.array(a), axis, keepdims=bool(keepdims)).astype(np.int64)


def _sigmoid(m, a):
    return mx.sigmoid(a) if m is mx else 1 / (1 + np.exp(-a))


def _where(m, test, a, b):
    if m is mx:
        test, a, b = (mx.array(v) if isinstance(v, np.ndarray) else v for v in (test, a, b))
    return m.where(test, a, b)


_OPS: dict[str, Callable] = {
    **{o: _pair(f) for o, f in {"Add": "add", "Sub": "subtract", "Mul": "multiply", "MatMul": "matmul", "Max": "maximum", "Equal": "equal",
                                "GreaterOrEqual": "greater_equal", "LessOrEqual": "less_equal", "And": "logical_and"}.items()},
    **{o: _one(f) for o, f in {"Sqrt": "sqrt", "Exp": "exp", "Log": "log", "Neg": "negative"}.items()},
    "Sin": lambda m, a: _wave(np.array(a), 0), "Cos": lambda m, a: _wave(np.array(a), 1),
    **{o: _reduce(f) for o, f in {"ReduceSum": "sum", "ReduceMean": "mean", "ReduceMax": "max", "ReduceMin": "min"}.items()},
    "Div": _div, "Pad": _pad, "Slice": _slice, "Conv": _conv, "Reshape": _reshape, "Unsqueeze": _unsqueeze, "ScatterElements": _scatter,
    "Cast": _cast, "Softmax": _softmax, "ArgMax": _argmax, "Sigmoid": _sigmoid, "Where": _where,
    "Relu": lambda m, a: m.maximum(a, 0),
    "Clip": lambda m, a, low=None, high=None: m.clip(a, low if low is None else np.array(low).item(), high if high is None else np.array(high).item()),
    "Shape": lambda m, a: np.array(a.shape, np.int64),
    "Concat": lambda m, *a, axis: m.concatenate([mx.array(v) if m is mx else v for v in a], axis),
    "Transpose": lambda m, a, perm: a.transpose(perm),
    "Squeeze": lambda m, a, axes=None: a.squeeze(None if axes is None else tuple(_ints(axes))),
    "Gather": lambda m, a, at, axis=0: m.take(a, mx.array(at) if m is mx else at, axis),
    "GatherElements": lambda m, a, at, axis=0: m.take_along_axis(a, mx.array(at) if m is mx else at, axis),
    "ConstantOfShape": lambda m, shape, value=np.zeros(1, np.float32): np.full(_ints(shape), value.item(), value.dtype),
}
