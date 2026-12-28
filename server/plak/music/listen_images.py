"""Le tre immagini dell'ascolto: spettro mel, forme d'onda per traccia, chroma con accordi. PNG piccole."""
from __future__ import annotations

import base64
import io
from functools import lru_cache
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.fft import rfft

from plak.core.models import SAMPLE_RATE

from . import theory
from .listen_findings import Clock

WIDTH, LEFT = 900, 46
BACK, TEXT, DIM, LINE, MARK, ALERT, WAVE = (
    (18, 18, 22), (235, 235, 238), (140, 140, 150), (58, 58, 66), (90, 215, 255), (255, 80, 80), (130, 205, 150))
_STOPS = np.array([(0, 0, 4), (28, 16, 68), (79, 18, 123), (129, 37, 129), (181, 54, 122), (229, 80, 100),
                   (251, 135, 97), (254, 194, 135), (252, 253, 191)], float)
LEVELS = 24
_HEAT = np.stack([np.interp(np.linspace(0, 8, LEVELS), np.arange(9), _STOPS[:, c]) for c in range(3)], 1).astype(np.uint8)


@lru_cache(8)
def _font(size: int = 12):
    try:      # il carattere di serie di Pillow non ha le lettere accentate
        return ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", size)
    except OSError:
        return ImageFont.load_default(size)


def _heat(values: np.ndarray) -> Image.Image:
    """Valori 0..1 → colori."""
    return Image.fromarray(_HEAT[np.clip(np.rint(values * (LEVELS - 1)), 0, LEVELS - 1).astype(int)])


def _png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.quantize(64, dither=Image.Dither.NONE).save(out, "PNG", optimize=True)
    return out.getvalue()


def _x(t: float, length: float, left: int) -> int:
    return left + int(round(np.clip(t / length, 0, 1) * (WIDTH - left - 1)))


def _time_axis(d: ImageDraw.ImageDraw, clock: Clock, y: int, left: int) -> None:
    step = next((s for s in (1, 2, 5, 10, 15, 30, 60, 120, 300) if clock.length / s <= 12), 600)
    first = int(np.ceil(clock.start / step)) * step
    for t in np.arange(first, clock.start + clock.length + 1e-6, step):
        x = _x(t - clock.start, clock.length, left)
        d.line([(x, y), (x, y + 3)], fill=DIM)
        d.text((min(x, WIDTH - 16), y + 4), f"{int(t) // 60}:{int(t) % 60:02d}", fill=DIM, font=_font(11), anchor="ma")


def _bars(d: ImageDraw.ImageDraw, clock: Clock, top: int, bottom: int, left: int, label_y: int | None) -> None:
    marks = [(i + 1, t) for i, t in enumerate(clock.downbeats) if 0 <= t <= clock.length]
    if not marks:
        return
    wide = (WIDTH - left) * (marks[1][1] - marks[0][1]) / clock.length if len(marks) > 1 else 999
    every = next((k for k in (1, 2, 4, 8, 16, 32, 64) if wide * k >= 30), 128)
    for number, t in marks:
        if (number - 1) % every:
            continue
        x = _x(t, clock.length, left)
        for y in range(top, bottom, 6):
            d.line([(x, y), (x, y + 1)], fill=DIM)
        if label_y is not None and x < WIDTH - 14:
            d.text((x + 2, label_y), str(number), fill=DIM, font=_font(11))


def mel_levels(mono: np.ndarray, rows: int = 96, columns: int = WIDTH - LEFT) -> tuple[np.ndarray, np.ndarray]:
    """(livelli in dB, frequenze centrali): mel da 30 Hz a 16 kHz, al massimo `columns` colonne."""
    size = 4096
    x = mono if len(mono) >= size else np.pad(mono, (0, size - len(mono)))
    hop = max(1024, len(x) // (columns * 3))
    count = 1 + (len(x) - size) // hop
    mel = lambda f: 2595 * np.log10(1 + f / 700)
    edges = 700 * (10 ** (np.linspace(mel(30), mel(16_000), rows + 2) / 2595) - 1)
    hz = np.arange(size // 2 + 1) * SAMPLE_RATE / size
    bank = np.zeros((rows, len(hz)), np.float32)
    for i, (a, b, c) in enumerate(zip(edges, edges[1:], edges[2:])):
        tri = np.maximum(0, np.minimum((hz - a) / (b - a), (c - hz) / (c - b)))
        if tri.sum() == 0:
            tri[int(np.argmin(np.abs(hz - b)))] = 1
        bank[i] = tri / tri.sum()
    window = np.hanning(size).astype(np.float32)
    out = np.empty((rows, count), np.float32)
    for at in range(0, count, 256):
        idx = np.arange(at, min(at + 256, count))[:, None] * hop + np.arange(size)
        spec = rfft(x[idx] * window, axis=1)
        out[:, at:at + 256] = bank @ (spec.real ** 2 + spec.imag ** 2).astype(np.float32).T
    if count > columns:
        at = np.linspace(0, count, columns, endpoint=False).astype(int)
        out = np.add.reduceat(out, at, axis=1) / np.diff(np.append(at, count))
    return 10 * np.log10(out + 1e-12), edges[1:-1]


def spectrum(levels: np.ndarray, centres: np.ndarray, clock: Clock, sections: list[dict[str, Any]], scale: float = 1.0) -> bytes:
    top, high = 32, int(216 * scale)
    image = Image.new("RGB", (WIDTH, top + high + 18), BACK)
    values = np.clip((levels - (levels.max() - 70)) / 70, 0, 1)[::-1]
    grey = Image.fromarray((values * 255).astype(np.uint8)).resize((WIDTH - LEFT, high), Image.Resampling.BILINEAR)
    image.paste(_heat(np.asarray(grey) / 255), (LEFT, top))
    d = ImageDraw.Draw(image)
    for f, label in ((60, "60"), (250, "250"), (500, "500"), (1000, "1k"), (2000, "2k"), (5000, "5k"), (10000, "10k")):
        y = top + high - int((np.interp(f, centres, np.arange(len(centres))) + 0.5) / len(centres) * high)
        d.line([(LEFT - 4, y), (LEFT - 1, y)], fill=DIM)
        d.text((LEFT - 6, y), label, fill=DIM, font=_font(11), anchor="rm")
    d.text((4, 2), "Hz", fill=TEXT, font=_font(12))
    _bars(d, clock, top, top + high, LEFT, top - 13)
    for s in sections:
        x = _x(s["start"], clock.length, LEFT)
        if s["end"] <= 0 or s["start"] >= clock.length:
            continue
        if s["start"] > 0:
            d.line([(x, 4), (x, top + high)], fill=MARK)
        room = _x(s["end"], clock.length, LEFT) - x - 6
        label = str(s["label"])
        while label and d.textlength(label, font=_font(12)) > room:
            label = label[:-1]
        d.text((x + 3, 3), label, fill=MARK, font=_font(12))
    _time_axis(d, clock, top + high, LEFT)
    return _png(image)


def waveforms(lanes: list[tuple[str, str, np.ndarray]], clock: Clock, marks: list[float]) -> bytes:
    """`lanes`: (nome, misura, forma (2, colonne)). La prima è il mix; `marks` sono i difetti, in rosso."""
    lanes = lanes[:13]
    left, top = 190, 16
    high = int(np.clip(330 / max(1, len(lanes)), 26, 56))
    image = Image.new("RGB", (WIDTH, top + high * len(lanes) + 18), BACK)
    d = ImageDraw.Draw(image)
    biggest = max((float(np.abs(w).max()) for _, _, w in lanes), default=1.0) or 1.0
    for i, (name, note, w) in enumerate(lanes):
        y0 = top + i * high
        middle, half = y0 + high // 2, high / 2 - 2
        d.line([(0, y0), (WIDTH, y0)], fill=LINE)
        while name and d.textlength(name, font=_font(13)) > 112:
            name = name[:-1]
        d.text((6, middle), name, fill=TEXT, font=_font(13), anchor="lm")
        d.text((left - 6, middle), note, fill=DIM, font=_font(11), anchor="rm")
        shaped = np.sign(w) * (np.abs(w) / biggest) ** 0.6      # compressa: si vedono anche le tracce piane
        columns = np.linspace(0, w.shape[1], WIDTH - left, endpoint=False).astype(int)
        for x, c in enumerate(columns):
            d.line([(left + x, middle - shaped[1, c] * half), (left + x, middle - shaped[0, c] * half)], fill=WAVE)
    _bars(d, clock, top, top + high * len(lanes), left, 1)
    for t in marks:
        x = _x(t, clock.length, left)
        d.line([(x, top), (x, top + high - 1)], fill=ALERT, width=2)
    _time_axis(d, clock, top + high * len(lanes), left)
    return _png(image)


def chroma(c: np.ndarray, clock: Clock, chords: list[dict[str, Any]], key: str | None) -> bytes:
    left, top, row = 34, 20, 13
    high = row * 12
    image = Image.new("RGB", (WIDTH, top + high + 18), BACK)
    columns = min(c.shape[1], (WIDTH - left) // 4)        # colonne larghe: si leggono le note, non il rumore
    at = np.linspace(0, c.shape[1], columns, endpoint=False).astype(int)
    small = np.add.reduceat(c, at, axis=1) / np.diff(np.append(at, c.shape[1]))
    small = np.sqrt(np.maximum(small, 0))
    loud = small.max(axis=0)
    small = small / np.maximum(loud, loud.max() * 0.15 + 1e-9)
    image.paste(_heat(small[::-1]).resize((WIDTH - left, high), Image.Resampling.NEAREST), (left, top))
    d = ImageDraw.Draw(image)
    scale = set(theory.scale_pcs(key or ""))
    names = theory.FLATS if theory.uses_flats(key or "") else theory.SHARPS
    for pc in range(12):
        y = top + (11 - pc) * row
        inside = not scale or pc in scale
        d.text((6, y + row / 2), names[pc], fill=TEXT if inside else (110, 80, 80), font=_font(11), anchor="lm")
        d.line([(0, y), (left - 3, y)], fill=LINE)
    last, line, previous = -99, -99, None
    for ch in chords:
        if ch["end"] <= 0 or ch["start"] >= clock.length or ch["name"] in ("N", previous):
            continue
        previous = ch["name"]
        x = _x(ch["start"], clock.length, left)
        if x - line >= 14:
            d.line([(x, top - 5), (x, top + high)], fill=DIM)
            line = x
        if x >= last and x < WIDTH - 20:
            d.text((x + 2, 3), ch["name"][:8], fill=MARK, font=_font(12))
            last = x + d.textlength(ch["name"][:8], font=_font(12)) + 6
    if not chords:
        d.text((left, 3), f"Note nel tempo · tonalità {key or 'ignota'}", fill=TEXT, font=_font(12))
    _time_axis(d, clock, top + high, left)
    return _png(image)


def render(mix_mono: np.ndarray, lanes, chroma_values: np.ndarray, clock: Clock, sections, chords, key, marks) -> dict[str, str]:
    levels, centres = mel_levels(mix_mono)
    out = {"spectrum": spectrum(levels, centres, clock, sections),
           "waveforms": waveforms(lanes, clock, marks),
           "chroma": chroma(chroma_values, clock, chords, key)}
    for scale in (0.75, 0.55):     # meno di 300 KB in tutto, anche col materiale più rumoroso
        if sum(map(len, out.values())) < 290_000:
            break
        out["spectrum"] = spectrum(levels, centres, clock, sections, scale)
    return {k: base64.b64encode(v).decode() for k, v in out.items()}
