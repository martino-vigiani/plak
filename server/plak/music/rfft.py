"""The transform of 2048 or 4096 real numbers, rounded exactly like PyTorch does on the GPU.

YourMT3 looks at the logarithm of a spectrum: near silence it blows up the last digit of the transform, enough to add or lose a note.
MLX has a transform of its own, which rounds differently: with this one the notes are the same as before, all of them.
The arithmetic, in this order, is that of FFT.metal in PyTorch 2.16 (BSD-3-Clause, Copyright (c) 2016- Facebook, Inc and contributors),
kept only for these lengths: half as many complex numbers, in three steps of 16, 16 and 4 or 8.
"""
from __future__ import annotations

from functools import lru_cache

import mlx.core as mx
import numpy as np

_HEAD = """
constant float A = 0.92387953251128676f, B = 0.38268343236508977f, H = 0.70710678118654752f;
constant float2 W16[] = {{1, 0}, {A, -B}, {H, -H}, {B, -A}, {0, -1}, {-B, -A}, {-H, -H}, {-A, -B}, {-1, 0}, {-A, B}};

inline float2 mul(float2 a, float2 b) { return float2(a.x * b.x - a.y * b.y, a.x * b.y + a.y * b.x); }
inline float2 turned(float2 a) { return float2(-a.y, a.x); }
inline float2 mirrored(float2 a) { return float2(a.x, -a.y); }

template <uint S> inline void four(thread float2* v) {
  const float2 a0 = v[0] + v[2 * S], a1 = v[0] - v[2 * S], a2 = v[S] + v[3 * S], a3 = -turned(v[S] - v[3 * S]);
  v[0] = a0 + a2;
  v[2 * S] = a0 - a2;
  v[S] = a1 + a3;
  v[3 * S] = a1 - a3;
}

inline void eight(thread float2* v) {
  for (uint i = 0; i < 2; i++) four<2>(v + i);
  for (uint k = 1; k < 4; k++) v[1 + 2 * k] = mul(v[1 + 2 * k], W16[2 * k]);
  for (uint k = 0; k < 8; k += 2) {
    const float2 a = v[k], b = v[k + 1];
    v[k] = a + b;
    v[k + 1] = a - b;
  }
}

inline void sixteen(thread float2* v) {
  for (uint i = 0; i < 4; i++) four<4>(v + i);
  for (uint i = 1; i < 4; i++)
    for (uint k = 1; k < 4; k++) v[i + 4 * k] = mul(v[i + 4 * k], W16[i * k]);
  for (uint k = 0; k < 4; k++) four<1>(v + 4 * k);
}

// One step of the transform, from `x` to `y`: groups of R points, already joined NS at a time.
template <uint R, uint NS, typename X, typename Y> inline void step(X x, Y y, device const float2* tw) {
  const uint far = HALF / R;
  for (uint j = 0; j < far; j++) {
    const uint k = j & (NS - 1), m = k * (far / NS * 2);
    float2 v[R];
    v[0] = x[j];
    const float2 w1 = tw[m];
    float2 wa = 0.0f, wb = 0.0f;
    for (uint r = 1; r < R; r++) {
      wb = r == 4 || r == 8 ? tw[r * m] : (r & 3) ? wb : mul(wb, tw[4 * m]);
      wa = (r & 3) == 0 ? float2(1.0f, 0.0f) : (r & 3) == 1 ? w1 : mul(wa, w1);
      v[r] = NS == 1 ? x[j + r * far] : mul(x[j + r * far], r < 4 ? wa : (r & 3) ? mul(wa, wb) : wb);
    }
    if (R == 16) sixteen(v); else if (R == 8) eight(v); else four<1>(v);
    for (uint r = 0; r < R; r++) y[(j - k) * R + k + r * NS] = v[R == 4 ? r : r % 4 * (R / 4) + r / 4];
  }
}
"""

_BODY = """
  // One array only, and shared: private ones cost 1 to 2 GB, for every thread the GPU could run. The output is the other one.
  threadgroup float2 b[HALF];
  const uint row = thread_position_in_grid.x;
  device float2* out = (device float2*)y + row * (HALF + 1);
  device const float2* w = (device const float2*)tw;
  step<16, 1>((device const float2*)x + row * HALF, b, w);
  step<16, 16>(b, out, w);
  step<HALF / 256, 256>(out, b, w);
  for (uint k = 0; k <= HALF / 2; k++) {
    const float2 p = b[k], q = mirrored(b[k ? HALF - k : 0]);
    const float2 e = 0.5f * (p + q), t = mul(w[k], -0.5f * turned(p - q));
    const float2 one = e + t, two = mirrored(e - t);
    out[k] = one;
    if (k != HALF / 2) out[HALF - k] = two;
  }
"""


@lru_cache(2)
def _kernel(size: int):
    angle = -2 * np.pi / size * np.arange(size)
    head = f"constant uint HALF = {size // 2};\n{_HEAD}"
    return (mx.fast.metal_kernel(name=f"rfft{size}", input_names=["x", "tw"], output_names=["y"], header=head, source=_BODY),
            mx.array(np.stack([np.cos(angle), np.sin(angle)], -1).astype(np.float32)))


def rfft(x: mx.array) -> mx.array:
    """(..., 2048 or 4096) in 32 bits -> (..., half + 1)."""
    size = x.shape[-1]
    assert size in (2048, 4096)
    run, turns = _kernel(size)
    rows = x.reshape(-1, size)
    out = run(inputs=[rows, turns], grid=(len(rows), 1, 1), threadgroup=(1, 1, 1), output_shapes=[(len(rows), size // 2 + 1)], output_dtypes=[mx.complex64])
    return out[0].reshape(*x.shape[:-1], size // 2 + 1)
