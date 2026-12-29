"""Cosa c'è dentro due brani, frase per frase: dove la voce respira, quali melodie si somigliano, quale base regge una voce.

Tutto si misura in battute del remix (la stessa griglia per tutti e due), sull'audio com'è negli originali.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import resample_poly

from plak.core.models import SAMPLE_RATE, Project
from plak.core.ops import DRUM_ROLES
from plak.music import listen_harmony, listen_timing, onsets

from .align import Pulse, Song, is_chorus

GROUPS = ("vocals", "drums", "bass", "music")
SLOTS = 8           # note: ottavi di battuta
FINE = 32           # volume: trentaduesimi, per tagliare nei respiri
HAIR = 256               # and of the voice alone, where it is cut
PHRASE = 4          # battute di una frase


def group(role: str) -> str | None:
    if role in ("mix", "fx"):
        return None
    return "drums" if role in DRUM_ROLES else role if role in ("vocals", "bass") else "music"


def stems(p: Project) -> Project:
    """Solo le tracce separate che servono, accese. Se suona il brano intero le separate sono mute: valgono tutte."""
    whole = any(t.role == "mix" and not t.mute and t.clips for t in p.tracks)
    out = []
    for g in GROUPS:
        own = [t for t in p.tracks if t.clips and group(t.role) == g]
        out += own if whole else [t for t in own if not t.mute] or own
    order = {t.id: i for i, t in enumerate(p.tracks)}
    return p.model_copy(update={"tracks": [t.model_copy(update={"mute": False, "solo": False}) for t in sorted(out, key=lambda t: order[t.id])]})


@dataclass(slots=True)
class Map:
    """Un brano ascoltato battuta per battuta. L'indice 0 di ogni vettore è la battuta `song.first`."""
    song: Song
    notes: dict[str, np.ndarray]                    # gruppo → (ottavi, 12), ogni riga lunga 1 o zero
    level: dict[str, np.ndarray]                    # gruppo → volume (trentaduesimi), 1 = forte per quel gruppo
    lufs: dict[str, float]
    used: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    words: list[tuple[float, float]] = field(default_factory=list)      # battute di ogni parola, se qualcuno le ha ascoltate

    lines: list[tuple[float, float]] = field(default_factory=list)      # battute di ogni verso
    voice: np.ndarray = field(default_factory=lambda: np.zeros(0, np.float32))      # the vocals' volume, HAIR per bar: where exactly to cut
    hits: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))              # of the drums: (bar, how hard), to 2 ms

    @property
    def bars(self) -> int:
        return self.song.last - self.song.first

    def has(self, g: str) -> bool:
        return g in self.lufs

    def loud(self, g: str, a: float, n: float) -> float:
        i = int(round((a - self.song.first) * FINE))
        piece = self.level[g][max(0, i):max(0, int(round(i + n * FINE)))] if self.has(g) else np.zeros(0)
        return float(np.sqrt(np.mean(piece ** 2))) if len(piece) else 0.0

    def sung(self, a: float, n: float) -> float:
        """Quanta parte del tratto è cantata."""
        i = int(round((a - self.song.first) * FINE))
        piece = self.level["vocals"][max(0, i):max(0, int(round(i + n * FINE)))] if self.has("vocals") else np.zeros(0)
        return float(np.mean(piece > 0.12)) if len(piece) else 0.0

    def lufs_at(self, g: str, a: float, n: float) -> float:
        """About how loud the group is there, in LUFS: its own loudness, moved by how far the stretch is from its usual level."""
        if not self.has(g):
            return -80.0
        size = max(1, round(0.4 / (self.song.bar / FINE)))
        blocks = np.convolve(self.level[g] ** 2, np.ones(size) / size, "same")      # as LUFS are taken: 400 ms at a time, without the quiet ones
        usual = float(np.mean(blocks[blocks > 0.1 * max(1e-9, float(blocks.mean()))]))
        return self.lufs[g] + 10 * float(np.log10(max(self.loud(g, a, n) ** 2, 1e-6) / max(1e-6, usual)))

    def front(self) -> float | None:
        """How many dB the voice is above everything else in this song, where they sing."""
        if not self.has("vocals"):
            return None
        bars = [k for k in range(self.song.first, self.song.last) if self.sung(k, 1) > 0.5]
        rest = [sum(10 ** (self.lufs_at(g, k, 1) / 10) for g in self.lufs if g != "vocals") for k in bars]
        return float(np.median([self.lufs_at("vocals", k, 1) - 10 * np.log10(r + 1e-9) for k, r in zip(bars, rest)])) if bars else None

    def word(self, k: float) -> float:
        """Just before the word nearest to `k`, without the tail of the one before."""
        near = min((a for a, b in self.words if (b - a) * self.song.bar > 0.08), key=lambda a: abs(a - k), default=None)     # shorter: a slip of the recognition
        if near is None or abs(near - k) > 0.12:
            return k
        last = max((b for a, b in self.words if a < near - 0.001), default=near - 1)
        return self.gap(last, near)[0] if near - last < 0.03 else max(near - 0.03, (last + near) / 2)

    def gap(self, last: float, then: float) -> tuple[float, float]:
        """The quietest instant between two words, and how loud it is there against what is around (0-1). Their times are right to a tenth of a second."""
        slack = 0.03 / self.song.bar
        i, j = (max(0, int(round((x - self.song.first) * HAIR))) for x in (min(last, then) - slack, max(last, then) + slack))
        near, around = self.voice[i:j + 1], self.voice[max(0, i - HAIR // 6):j + HAIR // 6]
        if not len(near) or around.max() <= 0:
            return (last + then) / 2, 0.0
        low = np.flatnonzero(near <= near.min() + 0.01 * around.max())
        return self.song.first + (i + float(low[len(low) // 2]) + 0.5) / HAIR, float(near.min() / around.max())

    def chroma(self, a: float, n: int, *groups: str) -> np.ndarray:
        """(n * SLOTS, 12), già spostato della tonalità del remix; zero dove il brano non c'è."""
        out = np.zeros((n * SLOTS, 12), np.float32)
        i = int(round((a - self.song.first) * SLOTS))
        for g in groups:
            if g in self.notes:
                lo, hi = max(0, i), min(len(self.notes[g]), i + len(out))
                if hi > lo:
                    out[lo - i:hi - i] += self.notes[g][lo:hi]
        return np.roll(out, self.song.semitones, axis=1)

    def breath(self, k: float, before: float, after: float) -> tuple[float, bool]:
        """Il punto più silenzioso della voce attorno alla battuta `k`, e se è davvero un respiro."""
        if not self.has("vocals"):
            return k, True
        soft = self.level["vocals"]
        lo, hi = (int(round((k + d - self.song.first) * FINE)) for d in (-before, after))
        at = np.arange(max(0, lo), min(len(soft) - 1, hi) + 1)
        if not len(at):
            return k, True
        around = gaussian_filter1d(soft[max(0, at[0] - 4):at[-1] + 5], 1.0)[at[0] - max(0, at[0] - 4):][:len(at)]
        spot = at / FINE + self.song.first
        far = np.abs(spot - k)
        for a, b in self.words:         # mai a metà di una parola
            if b > spot[0] and a < spot[-1]:
                around = around + 0.6 * ((spot > a + 0.01) & (spot < b - 0.01))
        best = int(np.argmin(around + 0.12 * far))
        return float(at[best] / FINE + self.song.first), bool(around[best] < 0.12)

    def edge(self, k: float, before: float, after: float, *, end: bool) -> tuple[float, float] | None:
        """The best place near `k` for a voice to start (or `end`): where a line does, with air on the other side. At the end air counts more: the recognition
        sometimes gives a line the first word of the next one, and then it stops on a word that means nothing. With it, how poor a place it is (0 = a line, on time)."""
        if not self.words:
            return None
        found, (line, pause) = [], (0.4, 1.0) if end else (0.8, 0.5)
        borders = {round(b if end else a, 4) for a, b in self.lines}
        for i in range(-1, len(self.words)):
            last, then = self.words[i][1] if i >= 0 else self.words[0][0] - 1, self.words[i + 1][0] if i + 1 < len(self.words) else self.words[-1][1] + 1
            at = last if end else then
            silent = end and last <= k <= then + 0.05       # nobody is singing there: not a word of what follows
            if silent or k - before <= at <= k + after:
                air = min(1.0, max(0.0, then - last) * self.song.bar / 0.3)
                live = min(1.0, self.gap(last, then)[1] / 0.12)      # words run together, whatever their times say: a cut there is heard
                found.append((0.6 * abs(at - k) * (not silent) + line * (round(at, 4) not in borders) + pause * (1 - air) + 0.5 * live, last, then))
        if not found:
            return None
        cost, last, then = min(found)
        if (then - last) * self.song.bar < 0.12:
            return self.gap(last, then)[0], cost
        middle = (last + then) / 2
        return min(last + 0.08, middle) if end else max(then - 0.08, middle), cost

    def opens(self, k: float, before: float, after: float) -> tuple[float, bool]:
        """Da dove far partire la voce attorno a `k`: dall'inizio di un verso se si sanno le parole, se no da un respiro."""
        at = self.edge(k, before, after, end=False)
        return (at[0], at[1] < 0.9) if at else self.breath(k, before, after)

    def closes(self, k: float, before: float, after: float) -> tuple[float, bool]:
        """Dove fermarla attorno a `k`: alla fine di un verso, se no in un respiro."""
        at = self.edge(k, before, after, end=True)
        return (at[0], at[1] < 0.9) if at else self.breath(k, before, after)

    def whole(self, k: float, n: float) -> float:
        """How much `n` bars from `k` are lines sung from start to end (0-2), cut as `Weaver.say` does."""
        if not self.words:
            return float(self.opens(k, 0.35, 0.3)[1]) + self.closes(k + n, 0.6, 0.2)[1]
        return sum(max(0.0, 1 - at[1] / 2) if at else 0.5 for at in (self.edge(k, 0.35, min(1.0, n / 4), end=False), self.edge(k + n, min(1.2, n / 3), 0.05, end=True)))

    def holes(self, g: str, a: float, n: float) -> float:
        """Quante battute del tratto sono vuote (0-1), se di solito quel gruppo suona."""
        if not self.has(g):
            return 0.0
        return sum(self.loud(g, a + i, 1) < 0.15 for i in range(int(n))) / max(1, int(n))

    def label(self, k: float) -> str:
        t = (k + 0.5) * self.song.bar
        return next((s["label"] for s in self.song.sections if s["start"] <= t < s["end"]), "")

    def chorus(self, k: float, n: float) -> float:
        a, b = k * self.song.bar, (k + n) * self.song.bar
        inside = sum(max(0.0, min(b, s["end"]) - max(a, s["start"])) for s in self.song.sections
                     if is_chorus(s["label"]))
        return inside / (b - a)

    def starts(self) -> list[int]:
        """Le battute da cui si può ripartire senza spezzare il discorso: ogni quattro, contate da ogni sezione."""
        out: set[int] = set()
        edges = sorted({max(self.song.first, round(s["start"] / self.song.bar)) for s in self.song.sections} | {max(0, self.song.first)})
        for a, b in zip(edges, [*edges[1:], self.song.last]):
            out.update(range(a, b, PHRASE))
        return sorted(k for k in out if k >= self.song.first)

    def fresh(self, g: str, a: float, n: float) -> float:
        """1 se il tratto non si è ancora sentito nel remix."""
        heard = sum(max(0.0, min(a + n, y) - max(a, x)) for x, y in self.used.get(g, []))
        return max(0.0, 1 - heard / n)

    def spend(self, g: str, a: float, n: float) -> None:
        self.used.setdefault(g, []).append((a, a + n))


def listen(p: Project, beat: Pulse, song: Song, check=lambda: None) -> Map:
    """`p` è l'originale con le sole tracce che servono (`stems`)."""
    from plak.core import mixdown, paths
    from plak.core.assets import loudness

    notes, level, lufs, voice, hits = {}, {}, {}, np.zeros(0, np.float32), np.zeros((0, 2))
    scale = song.bar / song.ratio / beat.bar        # battute dell'originale per battuta del remix
    edges = np.array([beat.seconds((song.first + i / FINE) * scale) for i in range((song.last - song.first) * FINE + 1)])

    def volume(total: np.ndarray, edges: np.ndarray) -> np.ndarray:
        at = np.clip((edges * SAMPLE_RATE).astype(int), 0, len(total) - 1)
        return np.sqrt(np.maximum(0, total[at[1:]] - total[at[:-1]]) / np.maximum(1, np.diff(at)))

    def one(g: str) -> None:
        nonlocal voice, hits
        ids = [t.id for t in p.tracks if group(t.role) == g]
        if not ids:
            return
        check()
        audio = mixdown.render(p, track_ids=ids, apply_master=False)
        loud = loudness(audio)
        if loud is None or loud < -60:
            return
        lufs[g] = loud
        mono = audio.mean(1)
        total = np.r_[0.0, np.cumsum(mono.astype(np.float64) ** 2)]
        rms = volume(total, edges)
        if g == "vocals":
            voice = volume(total, np.interp(np.arange((len(edges) - 1) * HAIR // FINE + 1) * FINE / HAIR, np.arange(len(edges)), edges)).astype(np.float32)
        level[g] = (rms / max(1e-9, float(np.percentile(rms, 95)))).astype(np.float32)
        if g == "drums":
            times, peak = listen_timing.attack_times(onsets.mono(audio)), np.abs(audio).max(1)
            hits = np.array([(beat.bars(t) / scale, peak[int(t * SAMPLE_RATE):int((t + 0.04) * SAMPLE_RATE)].max(initial=0)) for t in times]).reshape(-1, 2)
            return
        c = np.sqrt(listen_harmony.chroma(resample_poly(mono, 1, SAMPLE_RATE // listen_harmony.RATE).astype(np.float32)))
        centre = (np.arange(c.shape[1]) * listen_harmony.HOP + listen_harmony.SIZE / 2) / listen_harmony.RATE
        slots = np.searchsorted(edges[::FINE // SLOTS], centre) - 1
        rows = np.zeros(((song.last - song.first) * SLOTS, 12), np.float32)
        ok = (slots >= 0) & (slots < len(rows))
        np.add.at(rows, slots[ok], c.T[ok])
        size = np.linalg.norm(rows, axis=1, keepdims=True)
        quiet = size < np.percentile(size, 90) * 0.03
        notes[g] = np.where(quiet, 0, rows / np.maximum(size, 1e-9))

    with ThreadPoolExecutor(max(1, min(3, paths.threads() - 1))) as pool:
        list(pool.map(one, GROUPS))
    return Map(song, notes, level, lufs, voice=voice, hits=hits)


def alike(x: np.ndarray, y: np.ndarray) -> float:
    """Quanto due pezzi lunghi uguale dicono la stessa cosa (0-1): metà le note in comune, metà come si muovono."""
    return float(_pairs(x[None], y[None])[0, 0])


def _pairs(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    def unit(a: np.ndarray) -> np.ndarray:
        a = a.reshape(len(a), -1)
        return a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-9)
    same = unit(x) @ unit(y).T
    moving = unit(x - x.mean(1, keepdims=True)) @ unit(y - y.mean(1, keepdims=True)).T
    return np.clip(0.5 * same + 0.5 * moving, 0, 1)


def twins(a: Map, b: Map, shift: int = 0, g: str = "music") -> list[tuple[float, int, int]]:
    """Le frasi dei due brani che si somigliano di più: (somiglianza, battuta nel primo, battuta nel secondo)."""
    if not (g in a.notes and g in b.notes):
        return []
    one, two = ([k for k in m.starts() if k + PHRASE <= m.song.last and m.loud(g, k, PHRASE) > 0.25] for m in (a, b))
    if not one or not two:
        return []
    x = np.stack([a.chroma(k, PHRASE, g) for k in one])
    y = np.roll(np.stack([b.chroma(k, PHRASE, g) for k in two]), shift, axis=2)
    s = _pairs(x, y)
    order = np.dstack(np.unravel_index(np.argsort(-s, axis=None), s.shape))[0]
    return [(float(s[i, j]), one[i], two[j]) for i, j in order]


def lands(one: np.ndarray, two: np.ndarray, bar: float, beats: int) -> bool:
    """Whether two rows of hits (bar, how hard) can be heard together: compared with each other, four bars at a time. A pair 25-90 ms apart is one hit heard twice."""
    reach = min(0.09, bar / beats / 8)
    for a in np.arange(np.floor(one[:, 0].min(initial=np.inf)), one[:, 0].max(initial=-np.inf), PHRASE / 2) if len(one) and len(two) else []:
        x, y = (np.sort(z[z[:, 1] > 0.25 * np.percentile(z[:, 1], 90), 0]) if len(z) else z[:, 0] for z in (h[(h[:, 0] >= a) & (h[:, 0] < a + PHRASE)] for h in (one, two)))
        if len(x) and len(y):
            apart = np.abs(x[:, None] - y[None]).min(1) * bar
            pairs, flams = apart <= reach, (apart > 0.02) & (apart <= reach)
            if flams.sum() > 1 and flams.sum() > 0.25 * pairs.sum():
                return False
    return True


def sits(voice: np.ndarray, bed: np.ndarray) -> float:
    """Quanto una melodia sta sopra una base: a ogni mezza battuta, quante delle sue note sono anche sotto."""
    half = SLOTS // 2
    size = min(len(voice), len(bed)) // half * half         # a song shorter than the scene comes round again: what counts is the first time
    voice, bed = voice[:size], bed[:size]
    v, b = (z.reshape(-1, half, 12).sum(1) for z in (voice, bed))
    v = v / np.maximum(v.sum(1, keepdims=True), 1e-9)
    b = np.sqrt(b / np.maximum(b.max(1, keepdims=True), 1e-9))
    weight = voice.reshape(-1, half * 12).sum(1)
    live = (weight > 0) & (b.sum(1) > 0)
    return float(np.average((v * b).sum(1)[live], weights=weight[live])) if live.any() else 0.5
