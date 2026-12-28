"""Le due reti di separazione, in MLX: BS-RoFormer (6 tracce) e MDX23C TFC-TDF (batteria).

Riscritte dalle architetture MIT di lucidrains/BS-RoFormer e ZFTurbo/Music-Source-Separation-Training.
Ingresso e uscita di ogni rete: audio a 44,1 kHz, (canali, campioni) -> (tracce, canali, campioni), float32.
"""
from __future__ import annotations

import mlx.core as mx
import numpy as np

SR = 44_100
N_FFT = 2048
HOP = 512


def _hann() -> mx.array:
    return mx.array(0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT), dtype=mx.float32)


def stft(x: mx.array, n: int = N_FFT, hop: int = HOP, finestra: mx.array | None = None) -> mx.array:
    """(canali, campioni) -> (canali, frame, 1 + n/2) complesso, centrata con bordi riflessi come torch.stft."""
    p = n // 2
    x = mx.contiguous(mx.concatenate([x[:, p:0:-1], x, x[:, -2:-p - 2:-1]], axis=1))
    frames = 1 + (x.shape[1] - n) // hop
    f = mx.as_strided(x, (x.shape[0], frames, n), (x.shape[1], hop, 1))
    return mx.fft.rfft(f * (_hann() if finestra is None else finestra), axis=-1)


def istft(s: mx.array, length: int) -> mx.array:
    """(..., frame, 1025) -> (..., length). Il passo divide la finestra: somma per gruppi, senza scatter."""
    lead, frames = s.shape[:-2], s.shape[-2]
    w = _hann()
    f = (mx.fft.irfft(s, n=N_FFT, axis=-1) * w).reshape(-1, frames, N_FFT)
    r = N_FFT // HOP
    pezzi = f.reshape(-1, frames, r, HOP)
    w2 = mx.broadcast_to((w * w).reshape(1, r, HOP), (frames, r, HOP))
    out = sum(mx.pad(pezzi[:, :, k], [(0, 0), (k, r - 1 - k), (0, 0)]) for k in range(r))
    env = sum(mx.pad(w2[:, k], [(k, r - 1 - k), (0, 0)]) for k in range(r))
    out = out.reshape(out.shape[0], -1) / mx.maximum(env.reshape(-1), 1e-11)
    return out[:, N_FFT // 2: N_FFT // 2 + length].reshape(*lead, length)


# --- BS-RoFormer ---------------------------------------------------------------------------------

BANDE = (2,) * 24 + (4,) * 12 + (12,) * 8 + (24,) * 8 + (48,) * 8 + (128, 129)


class RoFormer:
    """BS-RoFormer SW: 12 strati, ognuno attenzione nel tempo e poi tra le bande."""

    stems = ("bass", "drums", "other", "vocals", "guitar", "piano")
    chunk = 588_800
    heads, dim_head, depth = 8, 64, 12

    def __init__(self, w: dict[str, mx.array], dtype=mx.float16):
        self.dtype = dtype
        self.w = {k: v.astype(dtype) for k, v in w.items() if k.startswith(("layers.", "final_norm"))}
        # Domande, chiavi, valori e porte escono da una sola moltiplicazione: un terzo di tempo in meno che da due.
        for p in [k.removesuffix("to_qkv.weight") for k in self.w if k.endswith("to_qkv.weight")]:
            self.w[p + "tutto.weight"] = mx.concatenate([self.w.pop(p + "to_qkv.weight"), self.w.pop(p + "to_gates.weight")])  # it
            self.w[p + "tutto.bias"] = mx.concatenate([mx.zeros((3 * self.heads * self.dim_head,), dtype), self.w.pop(p + "to_gates.bias")])  # it
        # Bande della stessa larghezza in un colpo solo: matmul a gruppi invece di 62 strati separati.
        self.gruppi = []
        b = 0
        while b < len(BANDE):
            n = BANDE[b:].count(BANDE[b])
            idx = range(b, b + n)
            st = lambda fmt: mx.stack([w[fmt.format(i)] for i in idx])
            mt = lambda fmt: mx.stack([mx.stack([w[fmt.format(s, i)] for i in idx]) for s in range(len(self.stems))])
            self.gruppi.append({
                "n": n, "dim": BANDE[b] * 4,
                "gamma": st("band_split.to_features.{}.0.gamma"),
                "in_w": st("band_split.to_features.{}.1.weight").swapaxes(-1, -2),
                "in_b": st("band_split.to_features.{}.1.bias"),
                "m0_w": mt("mask_estimators.{}.to_freqs.{}.0.0.weight").swapaxes(-1, -2).astype(dtype),
                "m0_b": mt("mask_estimators.{}.to_freqs.{}.0.0.bias").astype(dtype),
                "m2_w": mt("mask_estimators.{}.to_freqs.{}.0.2.weight").swapaxes(-1, -2).astype(dtype),
                "m2_b": mt("mask_estimators.{}.to_freqs.{}.0.2.bias").astype(dtype),
            })
            b += n
        mx.eval(self.w, [{k: v for k, v in g.items() if isinstance(v, mx.array)} for g in self.gruppi])
        self._tronco = mx.compile(self._corpo)

    def _attenzione(self, x: mx.array, p: str) -> mx.array:
        w, (b, n, _) = self.w, x.shape
        h = mx.fast.rms_norm(x, w[p + "norm.gamma"], 1e-12)
        *qkv, porte = mx.split(mx.addmm(w[p + "tutto.bias"], h, w[p + "tutto.weight"].T), (512, 1024, 1536), -1)  # it
        q, k, v = (t.reshape(b, n, self.heads, self.dim_head).swapaxes(1, 2) for t in qkv)
        q, k = (mx.fast.rope(t, self.dim_head, traditional=True, base=10_000.0, scale=1.0, offset=0) for t in (q, k))
        y = mx.fast.scaled_dot_product_attention(q, k, v, scale=self.dim_head ** -0.5) * mx.sigmoid(porte).swapaxes(1, 2)[..., None]
        return mx.addmm(x, y.swapaxes(1, 2).reshape(b, n, -1), w[p + "to_out.0.weight"].T)

    def _ff(self, x: mx.array, p: str) -> mx.array:
        w = self.w
        h = mx.fast.rms_norm(x, w[p + "0.gamma"], 1e-12)
        h = _gelu(h @ w[p + "1.weight"].T + w[p + "1.bias"])
        return x + h @ w[p + "4.weight"].T + w[p + "4.bias"]

    def _corpo(self, x: mx.array) -> mx.array:
        """x: (frame, bande, dim)"""
        for i in range(self.depth):
            x = x.swapaxes(0, 1)
            x = self._ff(self._attenzione(x, f"layers.{i}.0.layers.0.0."), f"layers.{i}.0.layers.0.1.net.")
            x = x.swapaxes(0, 1)
            x = self._ff(self._attenzione(x, f"layers.{i}.1.layers.0.0."), f"layers.{i}.1.layers.0.1.net.")
        return mx.fast.rms_norm(x, self.w["final_norm.gamma"], 1e-12)

    def __call__(self, audio: mx.array) -> mx.array:
        spec = stft(audio)                                           # (2, T, F)
        t = spec.shape[1]
        ri = mx.stack([spec.real, spec.imag], -1).transpose(1, 2, 0, 3).reshape(t, -1)  # (T, F*2*2): f, canale, re/im
        entra, o = [], 0
        for g in self.gruppi:
            tot = g["n"] * g["dim"]
            h = ri[:, o:o + tot].reshape(t, g["n"], g["dim"]).swapaxes(0, 1)
            h = h * mx.rsqrt(mx.mean(h * h, -1, keepdims=True) + 1e-20) * g["gamma"][:, None]
            entra.append(h @ g["in_w"] + g["in_b"][:, None])
            o += tot
        x = mx.concatenate(entra, 0).swapaxes(0, 1).astype(self.dtype)
        x = self._tronco(x).swapaxes(0, 1)                           # (bande, T, dim)
        esce, b = [], 0
        for g in self.gruppi:
            h = x[b:b + g["n"]][None]
            h = mx.tanh(h @ g["m0_w"] + g["m0_b"][:, :, None])
            h = h @ g["m2_w"] + g["m2_b"][:, :, None]
            a, c = mx.split(h, 2, -1)
            esce.append((a * mx.sigmoid(c)).astype(mx.float32).transpose(0, 2, 1, 3).reshape(len(self.stems), t, -1))
            b += g["n"]
        m = mx.concatenate(esce, -1).reshape(len(self.stems), t, -1, 2, 2).transpose(0, 3, 1, 2, 4)
        y = spec[None] * (m[..., 0] + 1j * m[..., 1])
        y = mx.concatenate([mx.zeros_like(y[..., :1]), y[..., 1:]], -1)  # niente continua, come in addestramento
        return istft(y, audio.shape[1])


# I 53 strumenti di MVSep Mega, nell'ordine delle sue teste.
MEGA_53 = ("accordion acoustic-guitar back-vocal banjo bass bassoon bells bowed_strings brass cello clarinet congas digital-piano dobro double-bass drums "
           "electric-guitar flute french-horn glockenspiel guitar harmonica harp harpsichord hh keys kick lead-vocal mandolin marimba oboe organ percussion piano "
           "saxophone sitar snare strings synth tambourine timpani toms triangle trombone trumpet tuba ukulele viola violin vocal wind wind-chimes woodwind").split()


class Mega(RoFormer):
    """La stessa rete con altre teste: solo le famiglie che possono stare fra gli strumenti melodici. Le altre non si caricano."""

    stems = ("piano", "digital-piano", "organ", "synth", "guitar", "bowed_strings", "brass", "woodwind", "wind", "harp", "bells", "glockenspiel", "marimba")

    @classmethod
    def solo_queste(cls, stato: dict) -> dict:
        """Dai pesi interi quelli che servono, con le teste rinumerate."""
        posto = {str(MEGA_53.index(s)): str(i) for i, s in enumerate(cls.stems)}
        out = {}
        for k, v in stato.items():
            a = k.split(".", 2)
            if a[0] != "mask_estimators":
                out[k] = v
            elif a[1] in posto:
                out[f"mask_estimators.{posto[a[1]]}.{a[2]}"] = v
        return out


def _gelu(x: mx.array) -> mx.array:
    return x * (0.5 * (1 + mx.erf(x * 0.7071067811865476)))


# --- MDX23C (batteria) ---------------------------------------------------------------------------

# Somma e somma dei quadrati di ogni canale, riga per riga, in un solo passaggio e in float32: quattro volte più svelto di mean e var.
_somme = mx.fast.metal_kernel(name="plak_somme", input_names=["x"], output_names=["out"], source="""
    uint c = thread_position_in_grid.x, t = thread_position_in_grid.y;
    const device T* p = x + size_t(t) * F * C + c * DA_C;
    float s = 0, q = 0;
    for (uint f = 0; f < F; f++) { float v = p[size_t(f) * DA_F]; s += v; q += v * v; }
    out[(size_t(t) * C + c) * 2] = s;
    out[(size_t(t) * C + c) * 2 + 1] = q;
""")


class DrumSep:
    """U-Net TFC-TDF v3. Tensori (batch, tempo, frequenza, canali): il formato nativo delle convoluzioni MLX."""

    stems = ("kick", "snare", "toms", "hihat", "cymbals")
    chunk = 523_776
    dim_f, sub = 1024, 4

    def __init__(self, w: dict[str, mx.array], dtype=mx.float16):
        self.dtype = dtype
        self.w = {}
        for k, v in w.items():
            if v.ndim == 4:  # conv: (out, in, t, f) -> (out, t, f, in); trasposta: (in, out, t, f) -> (out, t, f, in)
                v = v.transpose(1, 2, 3, 0) if ".upscale." in k else v.transpose(0, 2, 3, 1)
            self.w[k] = v.astype(dtype)
        mx.eval(self.w)
        self._rete = mx.compile(self._corpo)

    def _norm(self, x: mx.array, p: str, canali: int = -1) -> mx.array:
        """InstanceNorm e GELU. x: (1, tempo, frequenza, canali), o (1, tempo, canali, frequenza) con `canali` -2."""
        righe, c = x.shape[1], x.shape[canali]
        f = x.shape[2] * x.shape[3] // c
        s = _somme(inputs=[x], template=[("T", x.dtype), ("F", f), ("C", c), ("DA_F", c if canali == -1 else 1), ("DA_C", 1 if canali == -1 else f)],
                   grid=(c, righe, 1), threadgroup=(min(c, 32), 8, 1), output_shapes=[(righe, c, 2)], output_dtypes=[mx.float32])[0]
        m, q = mx.split(mx.sum(s, 0) / (righe * f), 2, -1)
        scala = self.w[p + "weight"] * mx.rsqrt(mx.maximum(q - m * m, 0) + 1e-5)[:, 0]
        sposta = self.w[p + "bias"] - m[:, 0] * scala
        if canali == -2:
            scala, sposta = scala[:, None], sposta[:, None]
        return _gelu((x * scala + sposta).astype(self.dtype))

    def _punto(self, x: mx.array, nome: str) -> mx.array:
        """Convoluzione 1x1: è una moltiplicazione, e così costa la metà."""
        k = self.w[nome]
        return x @ k.reshape(k.shape[0], -1).T

    def _blocco(self, x: mx.array, p: str) -> mx.array:
        w = self.w
        for i in range(2):
            q = f"{p}blocks.{i}."
            s = self._punto(x, q + "shortcut.weight")
            x = mx.conv2d(self._norm(x, q + "tfc1.0."), w[q + "tfc1.2.weight"], padding=1)
            h = self._norm(x, q + "tdf.0.").swapaxes(-1, -2) @ w[q + "tdf.2.weight"].T
            h = self._norm(h, q + "tdf.3.", -2) @ w[q + "tdf.5.weight"].T
            x = x + h.swapaxes(-1, -2)
            x = mx.conv2d(self._norm(x, q + "tfc2.0."), w[q + "tfc2.2.weight"], padding=1) + s
        return x

    def _corpo(self, mix: mx.array) -> mx.array:
        w = self.w
        primo = x = self._punto(mix, "first_conv.weight")
        salti = []
        for i in range(5):
            p = f"encoder_blocks.{i}."
            x = self._blocco(x, p + "tfc_tdf.")
            salti.append(x)
            x = mx.conv2d(self._norm(x, p + "downscale.conv.0."), w[p + "downscale.conv.2.weight"], stride=2)
        x = self._blocco(x, "bottleneck_block.")
        for i in range(5):
            p = f"decoder_blocks.{i}."
            x = mx.conv_transpose2d(self._norm(x, p + "upscale.conv.0."), w[p + "upscale.conv.2.weight"], stride=2)
            x = self._blocco(mx.concatenate([x, salti.pop()], -1), p + "tfc_tdf.")
        return self._punto(_gelu(self._punto(mx.concatenate([mix, x * primo], -1), "final_conv.0.weight")), "final_conv.2.weight")

    def __call__(self, audio: mx.array) -> mx.array:
        spec = stft(audio)[:, :, :self.dim_f]                        # (2, T, 1024)
        t, k, fb = spec.shape[1], self.sub, self.dim_f // self.sub
        x = mx.stack([spec.real, spec.imag], 1).reshape(4, t, k, fb)  # canale*re/im, T, sottobanda, f
        x = x.transpose(1, 3, 0, 2).reshape(1, t, fb, 4 * k)
        y = self._rete(x.astype(self.dtype)).astype(mx.float32)      # (1, T, fb, tracce*4*k)
        y = y.reshape(t, fb, len(self.stems), 2, 2, k).transpose(2, 3, 4, 0, 5, 1).reshape(len(self.stems), 2, 2, t, -1)
        s = y[:, :, 0] + 1j * y[:, :, 1]
        s = mx.pad(s, [(0, 0), (0, 0), (0, 0), (0, N_FFT // 2 + 1 - self.dim_f)])
        return istft(s, audio.shape[1])
