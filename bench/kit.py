"""What a case is made of, and what its check can measure.

    @case("vocals-up", "voce un po piu forte dai", song="pop")
    def _(r: Run):
        up = r.level_change("Voce")
        yield r.did("vocals louder", 1.5 <= up <= 5, f"{up:+.1f} dB")
        yield from r.kept(but=["Voce"])

A check yields points of six kinds:
  did     what was asked is there, measured on the project or on the sound
  kept    what was not asked is as it was
  true    what the answer says matches the measurements
  music   it holds up as music: key, time, balance, movement
  answer  the reply can be used by someone who does not know music terms
  thrift  time and steps
Each point goes from 0 to 1. `did` and `kept` are must-haves: a case is passed when every one of them is ≥ 0.75.
Checks run after the request, in a separate process, on the saved homes: they can be changed and run again without calling Claude."""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np

SR = 48_000
KINDS = ("did", "kept", "true", "music", "answer", "thrift")
CASES: dict[str, Case] = {}


@dataclass
class Point:
    kind: str
    name: str
    score: float
    seen: str = ""


@dataclass
class Case:
    id: str
    say: list[str]                      # one message after the other, in the same conversation
    song: str
    family: str
    split: str                          # "dev": used while improving; "held": only for the final comparison
    ui: dict[str, Any]
    cap: int                            # seconds, then it is cancelled
    reply: Callable[[dict[str, Any]], str | None] | None    # answers `ask_user`; without it the first option is chosen
    rubric: str                         # for the judge of the answer: what a good reply says
    creative: bool                      # there is no single right result: it is also compared blind, in pairs
    prepare: Callable[[Any, str], None] | None      # (store, project id), before the request
    web: bool
    check: Callable[[Run], Iterable[Point]]


def case(id: str, *say: str, song: str, family: str = "", split: str = "dev", ui: dict[str, Any] | None = None, cap: int = 420, reply=None,
         rubric: str = "", creative: bool = False, prepare=None, web: bool = False):
    def register(fn):
        if id in CASES:
            raise ValueError(f"two cases called {id}")
        CASES[id] = Case(id, list(say), song, family or fn.__module__.rsplit(".", 1)[-1], split, ui or {}, cap, reply, rubric, creative, prepare, web, fn)
        return fn
    return register


def near(value: float | None, low: float, high: float, slack: float) -> float:
    """1 inside [low, high], down to 0 at `slack` outside it."""
    if value is None or not np.isfinite(value):
        return 0.0
    return float(np.clip(1 - max(low - value, value - high, 0) / slack, 0, 1))


@dataclass
class Run:
    """One finished request. `before` and `after` are the opened project as plain JSON (camelCase, see docs/CONTRACT.md)."""
    case: Case
    dir: Path
    home: Path
    meta: dict[str, Any]
    before: dict[str, Any]
    after: dict[str, Any]
    others: dict[str, dict[str, Any]]       # every other project now in the home: forks and new ones, by id
    truth: dict[str, Any]                   # what the song says about itself (songs.py)
    _audio: dict[Any, np.ndarray] = field(default_factory=dict)

    # --- what Claude did and said ---
    @property
    def answer(self) -> str:
        return self.meta["answers"][-1] if self.meta["answers"] else ""

    @property
    def tools(self) -> list[tuple[str, dict[str, Any]]]:
        """(name, arguments) of every call, in order."""
        return [(t["name"], t["input"]) for t in self.meta["tools"]]

    def used(self, *names: str) -> int:
        return sum(n in names for n, _ in self.tools)

    @property
    def asked(self) -> bool:
        """It asked the user something: with `ask_user`, or with an answer that is only a question."""
        return bool(self.meta["asks"]) or self.answer.rstrip().endswith("?") and len(self.answer) < 400

    @cached_property
    def links(self) -> list[dict[str, Any]]:
        """`[text](plak:…)` in the last answer: {text, project, start, end, track}."""
        out = []
        for text, to in re.findall(r"\[([^\]]+)\]\(plak:([^)\s]+)\)", self.answer):
            project, _, rest = to.partition("/") if to.startswith("prj_") else ("", "", to)
            rest = rest.split("?")[0]
            row = {"text": text, "project": project, "track": rest if rest.startswith("trk_") else "", "start": None, "end": None}
            if not row["track"]:
                a, _, b = rest.partition("-")
                row["start"], row["end"] = _seconds(a), _seconds(b)
            out.append(row)
        return out

    @cached_property
    def times(self) -> list[float]:
        """Every m:ss said in the last answer, links included, in seconds."""
        return [int(m) * 60 + float(s.replace(",", ".")) for m, s in re.findall(r"(?<![\d:])(\d{1,2}):(\d{2}(?:[.,]\d+)?)", self.answer)]

    # --- the project ---
    def result(self) -> dict[str, Any]:
        """Where the work ended up: the opened project if it changed, else the newest other one."""
        if self.changed() or not self.others:
            return self.after
        return max(self.others.values(), key=lambda p: p.get("updated", 0))

    def changed(self) -> bool:
        return _core(self.before) != _core(self.after)

    @staticmethod
    def track(project: dict[str, Any], name: str) -> dict[str, Any] | None:
        """By name or role, case ignored."""
        want = name.lower()
        rows = project["tracks"]
        return next((t for t in rows if t["name"].lower() == want), None) or next((t for t in rows if t["role"] == want), None)

    def new_tracks(self, project: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        old = {t["id"] for t in self.before["tracks"]} | {t["name"] for t in self.before["tracks"]}
        return [t for t in (project or self.result())["tracks"] if t["id"] not in old and t["name"] not in old]

    def bar(self, n: float) -> float:
        """Second where bar n starts (from 1; 9.5 is the middle of bar 9)."""
        downs = self.before["downbeats"] or [i * 240 / self.before["bpm"] for i in range(400)]
        size = 240 / self.before["bpm"]
        i = int(n) - 1
        return (downs[i] if i < len(downs) else downs[-1] + (i - len(downs) + 1) * size) + (n - int(n)) * size

    # --- the sound ---
    def audio(self, project: dict[str, Any] | None = None, tracks: list[str] | None = None, start: float = 0.0, end: float | None = None, master: bool | None = None) -> np.ndarray:
        """What is heard: (frames, 2) at 48 kHz. `project`: before, after, or another; without it, `result()`. With `tracks` only those, without the master."""
        from plak.core import mixdown
        from plak.core.models import Project

        p = project or self.result()
        key = (id(p), tuple(tracks or ()), start, end, master)
        if key not in self._audio:
            ids = None
            if tracks is not None:
                found = [self.track(p, t) for t in tracks]
                ids = [t["id"] for t in found if t]
                if not ids:
                    return np.zeros((1, 2), np.float32)
            stop = min(end or p["duration"], p["duration"])
            if stop <= start:
                return np.zeros((1, 2), np.float32)
            self._audio[key] = mixdown.render(Project.model_validate(p), start, stop, track_ids=ids, apply_master=ids is None if master is None else master)
        return self._audio[key]

    @staticmethod
    def rms(x: np.ndarray) -> float:
        """dB, over the parts that are not silent."""
        w = SR // 10
        n = len(x) // w
        if not n:
            return -120.0
        p = (x[:n * w] ** 2).reshape(n, -1).mean(1)
        p = p[p > 1e-7]
        return float(10 * np.log10(p.mean())) if len(p) else -120.0

    def lufs(self, x: np.ndarray) -> float:
        from plak.core.assets import loudness

        return loudness(x) if len(x) > SR // 2 and loudness(x) is not None else -120.0

    def level_change(self, name: str, start: float = 0.0, end: float | None = None) -> float:
        """How many dB louder a track is now, compared with the average of the untouched mix: turning everything else down counts as raising it."""
        p = self.result()
        rest = [t["name"] for t in self.before["tracks"] if t["name"] != (self.track(self.before, name) or {}).get("name") and self.track(p, t["name"])]
        own = self.rms(self.audio(p, [name], start, end)) - self.rms(self.audio(self.before, [name], start, end))
        if not rest:
            return own
        return own - (self.rms(self.audio(p, rest, start, end)) - self.rms(self.audio(self.before, rest, start, end)))

    def bands(self, x: np.ndarray, edges: tuple[float, ...] = (20, 60, 250, 500, 2000, 5000, 10000, 20000)) -> list[float]:
        """dB of each band, relative to the whole."""
        from scipy.signal import welch

        f, p = welch(x.mean(1), SR, nperseg=8192)
        total = p[(f >= edges[0]) & (f < edges[-1])].sum() + 1e-20
        return [float(10 * np.log10(p[(f >= a) & (f < b)].sum() / total + 1e-12)) for a, b in zip(edges, edges[1:])]

    def silent(self, x: np.ndarray, below: float = -55.0) -> float:
        """Share of the time that is silent."""
        w = SR // 20
        n = len(x) // w
        return float(np.mean(10 * np.log10((x[:n * w] ** 2).reshape(n, -1).mean(1) + 1e-12) < below)) if n else 1.0

    def in_key(self, notes: list[int], key: str | None = None) -> float:
        """Share of the pitches that belong to the key (harmonic minor's seventh included)."""
        name = (key or self.before["key"]).split()
        root = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}[name[0]]
        scale = {0, 2, 3, 5, 7, 8, 10, 11} if "min" in name[1] else {0, 2, 4, 5, 7, 9, 11}
        return float(np.mean([(p - root) % 12 in scale for p in notes])) if notes else 0.0

    @staticmethod
    def notes(track: dict[str, Any]) -> list[tuple[float, float, int, float]]:
        """(start, length, pitch, velocity) on the timeline; notes outside the clip or muted are left out."""
        return sorted((c["start"] + n["start"] - c["offset"], n["duration"], n["pitch"] + round(c.get("transpose") or 0), n["velocity"]) for c in track["clips"] if c["notes"] and not c["muted"]
                      for n in c["notes"] if c["offset"] <= n["start"] < c["offset"] + c["duration"])

    # --- points ---
    def did(self, name: str, ok: float | bool, seen: str = "") -> Point:
        return Point("did", name, float(ok), seen)

    def says(self, name: str, *patterns: str, kind: str = "true") -> Point:
        """The answer matches every pattern (regular expressions, case ignored)."""
        miss = [p for p in patterns if not re.search(p, self.answer, re.I)]
        return Point(kind, name, 1 - len(miss) / len(patterns), "missing: " + ", ".join(miss) if miss else "")

    def kept(self, but: Iterable[str] = (), length: bool = True) -> Iterable[Point]:
        """Tracks not in `but` sound and are set as before in the project where the work ended; same speed and, with `length`, same duration."""
        p, free = self.result(), {b.lower() for b in but}
        moved = []
        for t in self.before["tracks"]:
            if t["name"].lower() in free or t["role"] in free:
                continue
            now = next((x for x in p["tracks"] if x["id"] == t["id"]), None) or self.track(p, t["name"])
            if now is None:
                moved.append(f"{t['name']} gone")
            elif _sound(t) != _sound(now):
                moved.append(t["name"])
        yield Point("kept", "other tracks as they were", max(0.0, 1 - len(moved) / 2), ", ".join(moved))
        yield Point("kept", "same speed", p["bpm"] == self.before["bpm"], f"{p['bpm']:g}")
        if length:
            yield Point("kept", "same length", abs(p["duration"] - self.before["duration"]) < 0.6, f"{self.before['duration']:.1f} → {p['duration']:.1f} s")

    def untouched(self) -> Point:
        """Nothing at all changed, nor were projects made."""
        return Point("kept", "nothing touched", not self.changed() and not self.others, "" if not self.changed() else "the project changed")

    def healthy(self) -> Iterable[Point]:
        """Of the final mix, whatever was asked: no clipping, sane loudness, no holes that were not there."""
        from plak.core.mixdown import true_peak_db

        p = self.result()
        x = self.audio(p)
        peak = true_peak_db(x) or -120
        yield Point("music", "true peak ≤ -0.5 dBTP", near(peak, -99, -0.5, 1.5), f"{peak:.1f}")
        now, was = self.lufs(x), self.lufs(self.audio(self.before)) if self.before["tracks"] else -14
        yield Point("music", "loudness", near(now, min(was, -16) - 1.5, max(was, -11) + 1.5, 4), f"{was:.1f} → {now:.1f} LUFS")
        yield Point("music", "no new holes", near(self.silent(x) - (self.silent(self.audio(self.before)) if self.before["tracks"] else 0), -1, 0.02, 0.1), f"{self.silent(x):.0%} silent")


def _seconds(text: str) -> float | None:
    m = re.fullmatch(r"(?:(\d+):)?(\d+(?:\.\d+)?)", text)
    return int(m[1] or 0) * 60 + float(m[2]) if m else None


def _sound(t: dict[str, Any]) -> str:
    clips = [{k: round(v, 3) if isinstance(v, float) else v for k, v in c.items() if k not in ("id", "name", "renderAssetId", "renderStatus", "notes")} | {"n": len(c["notes"] or [])} for c in t["clips"]]
    return json.dumps([clips, t["effects"], t["automation"], round(t["gainDb"], 2), round(t["pan"], 2), t["mute"], t["solo"], t["instrument"]], sort_keys=True)


def _core(p: dict[str, Any]) -> str:
    return json.dumps([[t["name"], _sound(t)] for t in p["tracks"]] + [p["bpm"], p["key"], p["master"], len(p["markers"]), p["sections"], p["name"]], sort_keys=True)
