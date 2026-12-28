"""Lavorazione dei campioni: lettura, intonazione misurata, taglio, ricerca del ciclo, scrittura dei pacchi.

Un pacco è `packs/<nome>.flacs` (campioni a 16 bit, ognuno portato al massimo, senza perdita: vedi `packfile`) più `packs/<nome>.json` (indice).
"""
from __future__ import annotations

import json
import os
import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf

from . import packfile

FFMPEG = "/opt/homebrew/bin/ffmpeg"


# ───── lettura ─────

def _chunk_riff(b: bytes) -> dict[bytes, bytes]:
    """I chunk di coda/testa di un RIFF, fidandosi solo delle dimensioni che stanno dentro il buffer."""
    out, p = {}, 0
    if b[:4] == b"RIFF" and b[8:12] == b"WAVE":
        p = 12
    while p + 8 <= len(b):
        n = struct.unpack("<I", b[p + 4:p + 8])[0]
        out.setdefault(b[p:p + 4], b[p + 8:p + 8 + n])
        p += 8 + n + (n & 1)
    return out


def _cicli(ch: dict[bytes, bytes]) -> tuple[list[tuple[int, int]], list[int], int | None]:
    cicli, cue, unita = [], [], None
    s = ch.get(b"smpl", b"")
    if len(s) >= 36:
        unita = struct.unpack("<I", s[12:16])[0]
        for i in range(min(struct.unpack("<I", s[28:32])[0], 64)):
            q = s[36 + 24 * i:60 + 24 * i]
            if len(q) == 24:
                a, b = struct.unpack("<II", q[8:16])
                if b > a:
                    cicli.append((a, b + 1))
    c = ch.get(b"cue ", b"")
    if len(c) >= 4:
        for i in range(min(struct.unpack("<I", c[:4])[0], 64)):
            q = c[4 + 24 * i:28 + 24 * i]
            if len(q) == 24:
                cue.append(struct.unpack("<I", q[20:24])[0])
    return cicli, cue, unita


def _meta_wavpack(b: bytes) -> dict[bytes, bytes]:
    testa = coda = b""
    p = 0
    while p + 32 <= len(b) and b[p:p + 4] == b"wvpk":
        dim = struct.unpack("<I", b[p + 4:p + 8])[0] + 8
        fine, q = min(p + dim, len(b)), p + 32
        while q + 2 <= fine:
            i, n = b[q], b[q + 1]
            q += 2
            if i & 0x80:
                n |= struct.unpack("<H", b[q:q + 2])[0] << 8
                q += 2
            n *= 2
            dati = b[q:q + n - (1 if i & 0x40 else 0)]
            if i & 0x3F == 0x21:
                testa += dati
            elif i & 0x3F == 0x22:
                coda += dati
            q += n
        p += dim
    return {**_chunk_riff(testa), **_chunk_riff(coda)}


def _riff_dal_file(p: Path) -> dict[bytes, bytes]:
    out: dict[bytes, bytes] = {}
    with p.open("rb") as f:
        t = f.read(12)
        if t[:4] == b"RIFF":
            while len(h := f.read(8)) == 8:
                n = struct.unpack("<I", h[4:])[0]
                if h[:4] in (b"smpl", b"cue "):
                    out[h[:4]] = f.read(min(n, 1 << 20))
                    f.seek(n & 1, 1)
                else:
                    f.seek(n + (n & 1), 1)
        elif t[:4] == b"fLaC":
            f.seek(4)
            while len(h := f.read(4)) == 4:
                n = int.from_bytes(h[1:], "big")
                d = f.read(n)
                if h[0] & 0x7F == 2 and d[:4] == b"riff":
                    out.update(_chunk_riff(d[4:]))
                if h[0] & 0x80:
                    break
    return out


def leggi(p: Path) -> tuple[np.ndarray, int, dict]:
    """(audio float32 (n, canali), frequenza, {cicli, cue})."""
    with p.open("rb") as f:
        magia = f.read(4)
    if magia == b"wvpk":
        b = p.read_bytes()
        sr = [6000, 8000, 9600, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 64000, 88200, 96000, 192000]
        fl = struct.unpack("<I", b[24:28])[0]
        sr_ = sr[min((fl >> 23) & 15, 14)]
        ch = 1 if fl & 4 else 2
        raw = subprocess.run([FFMPEG, "-v", "error", "-f", "wv", "-i", "pipe:0", "-f", "f32le", "-ac", str(ch), "pipe:1"],
                             input=b, capture_output=True, check=True).stdout
        x, meta = np.frombuffer(raw, np.float32).reshape(-1, ch).copy(), _meta_wavpack(b)
    else:
        x, sr_ = sf.read(p, dtype="float32", always_2d=True)
        meta = _riff_dal_file(p)
        if x.shape[1] > 2:
            x = x[:, :2]
    c, q, u = _cicli(meta)
    return x, sr_, {"cicli": c, "cue": q, "nota": u}  # it


# ───── misure ─────

def misura_cent(x: np.ndarray, sr: int, f: float, cerca: float = 70, da: float = 0.12, durata: float = 2.5) -> tuple[float, float]:
    """Scarto in cent dalla frequenza attesa f e fiducia 0..1. Usa i primi armonici, pesati sulla zona di dominanza."""
    m = x.mean(1) if x.ndim == 2 else x
    i0 = int(min(da * sr, len(m) * 0.2))
    m = m[i0:i0 + int(durata * sr)]
    if len(m) < 8 * sr / f or len(m) < 1024 or not np.any(m):
        return 0.0, 0.0
    n = 1 << int(np.ceil(np.log2(max(len(m) * 2, sr))))
    P = np.abs(np.fft.rfft(m * np.hanning(len(m)), n)) ** 2
    df = sr / n
    ris = sr / len(m) * 2  # larghezza del lobo
    num = den = 0.0
    tot = P[int(max(20, f * 0.45) / df):].sum() + 1e-20
    visto = 0.0
    scarti, pesi = [], []
    for h in range(1, 9):
        fh = f * h
        if fh > sr * 0.45:
            break
        semi = max(fh * (2 ** (cerca / 1200) - 1), ris)
        if semi > f * 0.45:
            semi = f * 0.45
        a, b = int((fh - semi) / df), int(np.ceil((fh + semi) / df)) + 1
        q = P[max(1, a):b]
        if len(q) < 3:
            continue
        k = int(q.argmax()) + max(1, a)
        # baricentro attorno al picco: con il vibrato dà la media, non un estremo
        lar = max(ris, fh * (2 ** (30 / 1200) - 1))
        a2, b2 = max(1, int((k * df - lar) / df)), int((k * df + lar) / df) + 1
        z = P[a2:b2].copy()
        z[z < z.max() * 10 ** -2.5] = 0
        fk = (np.arange(a2, a2 + len(z)) * z).sum() / z.sum() * df
        e = z.sum()
        fondo = np.median(P[max(1, a):b]) * len(z)
        if e < 4 * fondo and h > 1:
            continue
        w = np.sqrt(e) * np.exp(-0.5 * (np.log2(max(fh, 60) / 700) / 1.6) ** 2)
        scarti.append(1200 * np.log2(fk / fh))
        pesi.append(w)
        visto += e
    if not scarti:
        return 0.0, 0.0
    s, w = np.array(scarti), np.array(pesi)
    o = np.argsort(s)
    med = s[o][np.searchsorted(np.cumsum(w[o]), w.sum() / 2)]
    vic = np.abs(s - med) < 12
    c = float((s[vic] * w[vic]).sum() / w[vic].sum())
    del num, den
    return c, float(min(1.0, visto / tot) * w[vic].sum() / w.sum())


def trova_f0(x: np.ndarray, sr: int, f: float) -> float:
    """Se la nota dichiarata non torna, prova ottave e quinte: restituisce il rapporto più credibile (di solito 1)."""
    voti = {r: misura_cent(x, sr, f * r)[1] for r in (1, 2, 0.5)}
    return max(voti, key=lambda r: voti[r] * (1.5 if r == 1 else 1))


def trova_ciclo(x: np.ndarray, sr: int, f: float, minimo: float = 0.5) -> tuple[int, int, int] | None:
    """Un ciclo che non si sente: la finestra finale deve assomigliare a quella iniziale, in fase e in livello."""
    m = x.mean(1)
    n = len(m)
    if n < sr * 1.0:
        return None
    b = max(1, sr // 50)
    env = np.sqrt(np.convolve(m ** 2, np.ones(b * 5) / (b * 5), "same"))[::b]
    picco = env.max()
    buoni = np.flatnonzero(env > picco * 0.25)
    if len(buoni) < 20:
        return None
    a0, z0 = int(buoni[0] * b + 0.25 * sr), int(buoni[-1] * b - 0.12 * sr)
    if z0 - a0 < 0.6 * sr:
        a0 = int(buoni[0] * b + 0.1 * sr)
    if z0 - a0 < 0.35 * sr:
        return None
    W = int(min(0.12 * sr, (z0 - a0) / 5))
    per = sr / f
    meglio = None
    fini = np.linspace(a0 + 0.55 * (z0 - a0), z0, 14).astype(int)
    for le in fini:
        rif = m[le - W:le]
        er = np.sqrt((rif ** 2).sum()) + 1e-9
        cima = le - int(max(min(minimo * sr, 0.45 * (z0 - a0)), 4 * per))
        if cima - a0 < W:
            continue
        zona = m[a0 - W if a0 >= W else 0:cima]
        L = len(zona) - W
        if L < 8:
            continue
        nf = 1 << int(np.ceil(np.log2(len(zona) + W)))
        cc = np.fft.irfft(np.fft.rfft(zona, nf) * np.conj(np.fft.rfft(rif, nf)), nf)[:L]
        ee = np.sqrt(np.maximum(np.convolve(zona ** 2, np.ones(W), "valid")[:L], 1e-12))
        c = cc / (ee * er)
        lv = np.abs(np.log(ee / er))
        k = int((c - 0.35 * lv).argmax())
        ls = (a0 - W if a0 >= W else 0) + k + W
        voto = c[k] - 0.35 * lv[k] + 0.02 * min(1.5, (le - ls) / sr)
        if meglio is None or voto > meglio[0]:
            meglio = (voto, ls, int(le), W)
    if meglio is None or meglio[0] < 0.55:
        return None
    _, ls, le, W = meglio
    return ls, le, min(W, ls, le - ls)


def attacco(x: np.ndarray, sr: int, db: float = -46) -> int:
    """Primo frame udibile (meno 1 ms), per togliere il silenzio in testa."""
    m = np.abs(x).max(1)
    k = np.flatnonzero(m > m.max() * 10 ** (db / 20))
    return max(0, int(k[0] - 0.001 * sr)) if len(k) else 0


def coda(x: np.ndarray, sr: int, db: float) -> int:
    m = np.abs(x).max(1)
    k = np.flatnonzero(m > m.max() * 10 ** (db / 20))
    return min(len(x), int(k[-1] + 0.02 * sr)) if len(k) else len(x)


# ───── pacchi ─────

class Pacco:
    """Scrive un pacco. I campioni sono condivisi tra regioni tramite una chiave."""

    def __init__(self, dir_: Path, nome: str):
        dir_.mkdir(parents=True, exist_ok=True)
        self.dir, self.nome = dir_, nome
        self.file = packfile.Writer(dir_ / f"{nome}.flacs", dir_ / f".{nome}.flacs.tmp")
        self.pos = 0
        self.campioni: list[dict] = []
        self.chiavi: dict = {}
        self.strumenti: dict[str, dict] = {}

    def campione(self, x: np.ndarray, sr: int, *, ciclo=None, periodo: float = 0.0, chiave=None) -> int:
        if chiave is not None and chiave in self.chiavi:
            return self.chiavi[chiave]
        x = np.asarray(x, np.float32)
        if x.shape[1] == 2 and np.abs(x[:, 0] - x[:, 1]).max() < 1e-5:
            x = x[:, :1]
        p = float(np.abs(x).max()) or 1.0
        q = np.round(x / p * 32600).astype("<i2")
        self.file.add(q)
        ls, le, xf = ciclo or (0, 0, 0)
        i = len(self.campioni)
        self.campioni.append({"pos": self.pos, "n": len(q), "ch": q.shape[1], "sr": sr, "g": round(p * 32768 / 32600, 7),
                              "ls": int(ls), "le": int(le), "xf": int(xf), "per": round(periodo, 3)})
        self.pos += q.size
        if chiave is not None:
            self.chiavi[chiave] = i
        return i

    def chiudi(self, **note) -> int:
        """`note`: what the installer wants to remember of this pack. Between the two new names the old PCM, if any, still answers."""
        indice = json.dumps({"versione": 1, **note, "campioni": self.campioni, "strumenti": self.strumenti}, separators=(",", ":")).encode()  # it
        t = self.dir / f".{self.nome}.json.tmp"
        t.write_bytes(indice)
        n = self.file.close(indice)
        os.replace(t, self.dir / f"{self.nome}.json")
        for vecchio in (self.dir / f"{self.nome}.i16", *self.dir.glob(f".{self.nome}.*.flacs.tmp")):    # also a conversion left halfway
            vecchio.unlink(missing_ok=True)
        return n


def in_parallelo(f, cose):
    with ThreadPoolExecutor(max(1, int(os.environ.get("PLAK_THREADS") or 4))) as ex:
        yield from ex.map(f, cose)
