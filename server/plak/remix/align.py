"""Porta un brano su una griglia perfetta: ogni battuta lunga uguale, alla velocità voluta.

I brani fatti al computer hanno già un tempo costante: basta una retta sui beat e tutto l'audio si stira di un solo
fattore. Quelli suonati a mano respirano: lì l'audio si raddrizza battuta per battuta (`warp`).
"""
from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy.ndimage import median_filter

from plak.core import lang
from plak.core.errors import PlakError
from plak.core.models import Project, new_id
from plak.core.names import fold, section_kind
from plak.core.ops import apply_ops
from plak.mcp.slicing import copies

STEADY = 0.025      # secondi di deriva oltre i quali il brano va raddrizzato
EDGE = 0.008        # dissolvenza ai bordi di un pezzo tagliato: niente scatti


class RemixError(PlakError):
    pass


def is_chorus(label: str) -> bool:
    """A chorus or a drop, in whatever language the section is named."""
    return section_kind(label) == "chorus" or fold(label).startswith(("ritornello", "chorus", "drop"))  # it


@dataclass(slots=True)
class Pulse:
    """Il battito di un brano: battuta k = first + k * bar."""
    first: float
    bar: float
    drift: float                    # secondi: quanto si allontana dalla retta, tolti i pochi battiti che l'analisi sbaglia (finali, pause)
    marks: list[tuple[float, float]]  # (secondi, battute) lungo il brano, per raddrizzarlo
    beats: int = 4                  # movimenti per battuta

    @property
    def bpm(self) -> float:
        return 60.0 * self.beats / self.bar

    def _curve(self) -> tuple[np.ndarray, np.ndarray]:
        if self.drift > STEADY and len(self.marks) > 1:
            return np.array([t for t, _ in self.marks]), np.array([k for _, k in self.marks])
        return np.array([self.first, self.first + self.bar]), np.array([0.0, 1.0])

    def bars(self, t: float) -> float:
        """A che battuta cade il secondo `t`, seguendo il respiro del brano se non è a tempo costante."""
        return _follow(t, *self._curve(), 1 / self.bar)

    def seconds(self, bar: float) -> float:
        times, bars = self._curve()
        return _follow(bar, bars, times, self.bar)


def _follow(x: float, xs: np.ndarray, ys: np.ndarray, slope: float) -> float:
    if x <= xs[0]:
        return float(ys[0] + (x - xs[0]) * slope)
    if x >= xs[-1]:
        return float(ys[-1] + (x - xs[-1]) * slope)
    return float(np.interp(x, xs, ys))


def pulse(p: Project) -> Pulse:
    per_bar = max(1, p.time_signature[0])
    beats = np.unique(np.asarray(p.beats, float))
    if len(beats) < 8:
        if p.source.url or any(t.role == "mix" for t in p.tracks):
            raise RemixError(lang.t("The tempo of “{name}” is unknown: analyze it first", name=p.name))
        return Pulse(0.0, per_bar * 60 / p.bpm, 0.0, [], per_bar)
    step = float(np.median(np.diff(beats)))
    # The analysis may count twice as fast for a while, or miss a beat: half beats are counted as such, or that stretch would be played at double speed.
    index = np.r_[0, np.cumsum(np.maximum(0.5, np.round(np.diff(beats) / step * 2) / 2))]
    good = np.ones(len(beats), bool)
    for _ in range(5):
        slope, start = np.polyfit(index[good], beats[good], 1)
        off = beats - (slope * index + start)
        good = np.abs(off) < max(0.02, 3 * float(np.median(np.abs(off[good]))))
        if good.sum() < 8:
            good[:] = True
            break
    half = float(np.mean(index % 1 > 0.25) > 0.5) / 2       # most of the song is counted from there: the others are the ones in between
    keep = np.abs(index % 1 - half) < 0.25
    index, beats, off, start = (index[keep] - half).round(), beats[keep], off[keep], start + half * slope
    slow = median_filter(off, min(17, len(off)), mode="nearest")
    phase = 0
    if p.downbeats:
        near = [int(index[np.abs(beats - d).argmin()]) % per_bar for d in p.downbeats]
        phase = int(np.bincount(near, minlength=per_bar).argmax())
    # un punto ogni battuta, ripulito dal tremolio dell'analisi
    marks = [(float(slope * i + start + s), float((i - phase) / per_bar)) for i, s in zip(index, slow) if (i - phase) % per_bar == 0]
    return Pulse(float(start + phase * slope), float(per_bar * slope), float(np.percentile(np.abs(slow), 95)), marks, per_bar)


@dataclass(slots=True)
class Song:
    """Un brano già sulla griglia del remix. I tempi delle tracce sono in secondi, con la battuta 0 a zero."""
    name: str
    bar: float
    tracks: list[dict[str, Any]]
    chords: list[dict[str, Any]]
    sections: list[dict[str, Any]]
    key: str
    first: int                      # prima e ultima battuta (esclusa) con qualcosa dentro
    last: int
    semitones: int = 0
    ratio: float = 1.0
    guest: bool = False             # il secondo brano
    beats: int = 4                  # movimenti per battuta del remix
    notes: list[str] = field(default_factory=list)

    def section(self, *labels: str) -> dict[str, Any] | None:
        return next((s for s in self.sections if s["label"].lower().split(" ")[0] in labels), None)


def short(name: str, limit: int = 20) -> str:
    """«Tesla feat. Sfera Ebbasta (Prod. …)» → «Tesla»."""
    text = re.split(r"\s*(?:\(|\[|\bfeat\b|\bft\b|\bprod\b)", name, maxsplit=1, flags=re.I)[0].strip(" -–—·|") or name
    if len(text) > limit and 1 < len(title := re.split(r"\s[-–—]\s", text)[-1].strip()) <= limit:
        return title        # «Rvssian x Sfera Ebbasta - Pablo» → «Pablo»
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def tempo_ratio(own: float, target: float) -> float:
    """Quanto si stira un brano: 80 bpm su 160 si legge come 160, senza raddoppiare la velocità."""
    return min((own * k / target for k in (0.5, 1.0, 2.0)), key=lambda r: abs(math.log(r)))


def fresh_ids(tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Id nuovi per tracce, clip, effetti e note, coerenti fra loro (duck e automazioni li citano)."""
    out = copy.deepcopy(tracks)
    known: dict[str, str] = {}

    def fresh(item: dict[str, Any], prefix: str) -> None:
        if old := item.get("id"):
            item["id"] = known.setdefault(old, new_id(prefix))
    for t in out:
        fresh(t, "trk")
        for e in t["effects"]:
            fresh(e, "fx")
        for c in t["clips"]:
            fresh(c, "clip")
            for n in c.get("notes") or []:
                n["id"] = new_id("n")
    for t in out:
        for e in t["effects"]:
            if e["type"] == "duck" and (source := e["params"].get("source")):
                e["params"]["source"] = known.get(source, source)
        t["automation"] = {".".join([known.get(head, head), *rest]): v for k, v in t["automation"].items() for head, *rest in [k.split(".")]}
    return out


def align(p: Project, bar: float, semitones: int, asset_duration, beat: Pulse, flat: Project | None = None, guest: bool = False,
          beats: int = 4) -> Song:
    """`flat`: il progetto già raddrizzato (tempo costante, battuta 0 a zero) quando `beat` deriva troppo.
    `beats`: movimenti per battuta del remix. Si pareggia il movimento, non la battuta: un 3/4 su un 4/4 non si stira."""
    goal = 60 * beats / bar
    ratio = tempo_ratio(beat.bpm, goal)
    if flat is not None:
        q, first = flat, 0.0
    else:
        base = 100.0                 # al motore interessa solo il rapporto fra i due bpm
        q = p.model_copy(deep=True, update={"bpm": base})
        if abs(ratio - 1) > 1e-6:
            q = apply_ops(q, [{"op": "project.setTempo", "bpm": base / ratio}], asset_duration)
        first = beat.first * ratio
    if semitones:
        q = apply_ops(q, [{"op": "project.transpose", "semitones": semitones}], asset_duration)
    data = q.json_dict()
    tracks = [{**new, "src": old["id"]} for old, new in zip(data["tracks"], fresh_ids(data["tracks"]))]
    for t in tracks:
        for c in t["clips"]:
            c["start"] -= first
        for points in t["automation"].values():
            for pt in points:
                pt["time"] -= first
    for item in (*data["chords"], *data["sections"]):
        item["start"] -= first
        item["end"] -= first
    # se si legge a tempo doppio o dimezzato, una battuta del remix ne vale mezza o due del brano
    double = round(beat.bpm and goal * ratio / beat.bpm, 3)
    ends = [c["start"] + c["duration"] for t in tracks for c in t["clips"]]
    starts = [c["start"] for t in tracks for c in t["clips"]]
    if not ends:
        raise RemixError(lang.t("“{name}” is empty", name=p.name))
    song = Song(p.name, bar, tracks, data["chords"], data["sections"], q.key, math.floor(min(starts) / bar + 0.02),
                math.ceil(max(ends) / bar - 0.02), semitones, ratio, guest, beats)
    if beat.beats != beats:
        song.notes.append(lang.t("“{name}” has {own} beats per bar and the remix {other}: the bars do not line up", name=short(p.name), own=beat.beats, other=beats))
    if double != 1:
        song.notes.append(lang.t("“{name}” is read at half time", name=short(p.name)) if double > 1 else lang.t("“{name}” is read at double time", name=short(p.name)))
    if abs(ratio - 1) > 0.12:
        said = {"name": short(p.name), "percent": f"{abs(1 / ratio - 1) * 100:.0f}", "bpm": f"{goal * ratio ** 0.5:.0f}"}
        song.notes.append(lang.t("“{name}” is slowed down by {percent}%: it may be audible; a `bpm` halfway ({bpm}) splits it between the two", **said) if ratio > 1 else
                          lang.t("“{name}” is sped up by {percent}%: it may be audible; a `bpm` halfway ({bpm}) splits it between the two", **said))
    return song


def window(song: Song, track: dict[str, Any], a: float, b: float, at: float, *, fade_in: float = 0.0, fade_out: float = 0.0) -> dict[str, Any]:
    """La traccia da battuta `a` a `b`, messa alla battuta `at`. Dissolvenze in battute."""
    bar = song.bar
    t0, t1, dest = a * bar, b * bar, at * bar
    if dest < 0:                    # prima dell'inizio del remix non c'è niente
        t0, dest = t0 - dest, 0.0
    out = {k: copy.deepcopy(v) for k, v in track.items() if k not in ("clips", "automation")}
    clips = copies(track["clips"], t0, t1, dest) if t1 > t0 else []
    end = dest + (t1 - t0)
    for c in clips:
        whole = c.get("notes") is None
        if whole:
            c["fadeIn"], c["fadeOut"] = max(c["fadeIn"], EDGE), max(c["fadeOut"], EDGE)
        if fade_in and c["start"] < dest + fade_in * bar:
            c["fadeIn"] = max(c["fadeIn"], dest + fade_in * bar - c["start"])
        if fade_out and c["start"] + c["duration"] > end - fade_out * bar:
            c["fadeOut"] = max(c["fadeOut"], c["start"] + c["duration"] - (end - fade_out * bar))
        for k in ("fadeIn", "fadeOut"):
            c[k] = round(min(c[k], c["duration"]), 6)
        c["renderAssetId"] = None
    out["clips"] = clips
    out["automation"] = {k: _points(pts, t0, t1, dest) for k, pts in track["automation"].items() if pts}
    return out


def _points(points: list[dict[str, float]], t0: float, t1: float, dest: float) -> list[dict[str, float]]:
    times, values = [p["time"] for p in points], [p["value"] for p in points]
    inside = [{"time": round(p["time"] - t0 + dest, 6), "value": p["value"]} for p in points if t0 < p["time"] < t1]
    return [{"time": round(dest, 6), "value": float(np.interp(t0, times, values))}, *inside,
            {"time": round(dest + t1 - t0, 6), "value": float(np.interp(t1, times, values))}]


def slide(items: list[dict[str, Any]], bar: float, a: float, b: float, at: float) -> list[dict[str, Any]]:
    """Accordi o sezioni fra le battute `a` e `b`, spostati alla battuta `at`."""
    out = []
    for item in items:
        start, end = max(item["start"], a * bar), min(item["end"], b * bar)
        move = (at - a) * bar
        if end + move > 0.05 and end - start > 0.05:
            out.append({**item, "start": round(max(0.0, start + move), 6), "end": round(end + move, 6)})
    return out
