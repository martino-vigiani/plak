"""Many joints of a song checked together (`seam` looks at one). The words of all of them are read again in one go, since loading the model costs more than
listening, and a joint that has not changed is answered from memory."""
from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np

from plak.core import lang
from plak.core.models import SAMPLE_RATE, Project
from plak.music import lyrics

from . import seam

MOST = 16               # in one go: whoever asked is told which ones are left
AROUND = 6.0            # seconds before and after
NEAR = 0.4              # of the stretch looked at: a point written a little differently is the same joint
REACH = 10.0            # seconds past the stretch that a check looks at, for the bass and the pauses
_known: OrderedDict[tuple[str, float, bool, float], tuple[str, dict[str, Any]]] = OrderedDict()
_lock = threading.Lock()


def find(p: Project, around: float) -> list[float]:
    """Where something is joined: a voice cut or handed over, and the sections where the backing changes recording."""
    voices = [q for t in seam.audible(p) if t.kind == "audio" and t.role == "vocals" for q in seam._pieces(t)]
    first, last = min((q.start for q in voices), default=0.0), max((q.end for q in voices), default=0.0)
    marks = [t for q in voices for t in (q.start, q.end) if first + 0.5 < t < last - 0.5]
    edges = [t for k in seam.audible(p) if k.role not in ("vocals", "fx") for c in k.clips if not c.muted for t in (c.start, c.start + c.duration)]
    marks += [s.start for s in p.sections if 0.5 < s.start < p.duration - 0.5 and sum(abs(e - s.start) < 0.1 for e in edges) > 1]
    groups: list[list[float]] = []
    for t in sorted(marks):
        if groups and t - groups[-1][0] <= around:
            groups[-1].append(t)
        else:
            groups.append([t])
    return [round((g[0] + g[-1]) / 2, 2) for g in groups]


def _mark(p: Project, lo: float, hi: float) -> str:
    """The same as long as a check of that stretch would say the same: what is played there, by whom and how, the words, the sections and the beats it is held against."""
    a, b = lo - REACH, hi + REACH

    def curve(points: list[Any]) -> list[Any]:
        inside = [i for i, k in enumerate(points) if a <= k.time <= b]
        i, j = (inside[0], inside[-1] + 1) if inside else (next((i for i, k in enumerate(points) if k.time > b), len(points)),) * 2
        return [(k.time, k.value) for k in points[max(0, i - 1):j + 1]]
    rows = [(t.id, t.name, t.role, t.gain_db, t.pan, t.instrument, [e.json_dict() for e in t.effects], {k: curve(v) for k, v in t.automation.items()},
             [c.model_dump(exclude={"id", "name", "render_asset_id", "render_status"}) for c in t.clips if c.start < b and c.start + c.duration > a]) for t in seam.audible(p)]
    words = {c.asset_id: (lyrics.known(c.asset_id) or {}).get("words") for t in seam.audible(p) if t.role == "vocals" for c in t.clips if c.asset_id and c.start < b and c.start + c.duration > a}
    grid = [p.bpm, p.time_signature, min(p.duration, b), [x for x in p.beats if a <= x <= b], [(s.start, s.end) for s in p.sections if s.end >= a and s.start <= b]]
    return hashlib.sha1(json.dumps([lang.language(), grid, words, p.master.json_dict(), rows], sort_keys=True, default=str).encode()).hexdigest()


class _Table:
    """Whoever needs words read waits here until everybody else has asked or left: then all of it is one listen."""

    def __init__(self, seats: int, hear: Callable[[np.ndarray, str], dict[str, Any]]) -> None:
        self.seats, self.hear, self.asked, self.turn = seats, hear, [], threading.Condition()

    def recognise(self, audio: np.ndarray, language: str = "") -> dict[str, Any]:
        mine: dict[str, Any] = {"audio": audio, "language": language}
        with self.turn:
            self.asked.append(mine)
            self._go()
            while "words" not in mine and "error" not in mine:
                self.turn.wait()
        if "error" in mine:
            raise mine["error"]
        return {"language": language, "words": mine["words"]}

    def leave(self) -> None:
        with self.turn:
            self.seats -= 1
            self._go()

    def _go(self) -> None:
        if not self.asked or len(self.asked) < self.seats:
            return
        now, self.asked = self.asked, []
        try:
            for language in dict.fromkeys(x["language"] for x in now):
                group, parts, at = [x for x in now if x["language"] == language], [], 0.0
                for x in group:
                    x["from"] = at
                    peak = float(np.abs(x["audio"]).max(initial=0))
                    parts += [x["audio"] / max(peak, 1e-3), np.zeros((2 * SAMPLE_RATE, 2), np.float32)]
                    at += len(x["audio"]) / SAMPLE_RATE + 2
                said = self.hear(np.concatenate(parts[:-1]).astype(np.float32), language)["words"]
                for x in group:
                    a, b = x["from"], x["from"] + len(x["audio"]) / SAMPLE_RATE
                    x["words"] = [{**w, "start": w["start"] - a, "end": w["end"] - a} for w in said if a - 1 <= (w["start"] + w["end"]) / 2 < b + 1]
        except BaseException as e:  # noqa: BLE001 (each one that waits has to know)
            for x in now:
                x["error"] = e
        self.turn.notify_all()


def check(p: Project, points: list[float], around: float, render: Callable[..., np.ndarray], hear: Callable[[np.ndarray, str], dict[str, Any]] | None) -> list[dict[str, Any]]:
    """The report of `seam.inspect` for each point, in order. Two points on the same joint are one."""
    out: dict[float, dict[str, Any] | None] = {}
    read = hear is not None
    with _lock:
        for at in points:
            old = [(abs(k[3] - at), k) for k in _known if k[0] == p.id and k[2] == read and k[1] >= 0.7 * around and abs(k[3] - at) <= NEAR * around]
            found = next((r for _, k in sorted(old) if (r := _known[k][1]) and _known[k][0] == _mark(p, r["start"], r["end"])), None)
            if found:
                out[found["at"]] = {**found, "again": True}
            elif not any(abs(at - x) <= NEAR * around for x in out):
                out[at] = None
    todo = [at for at, r in out.items() if r is None]
    if not todo:
        return [r for _, r in sorted(out.items()) if r]
    table, three = _Table(len(todo), hear) if hear else None, threading.Semaphore(3)

    def quiet(*args: Any, **more: Any) -> np.ndarray:
        with three:
            return render(*args, **more)

    def one(at: float) -> dict[str, Any]:
        try:
            return seam.inspect(p, at, around, quiet, table.recognise if table else None)
        finally:
            if table:
                table.leave()
    with ThreadPoolExecutor(len(todo), thread_name_prefix="joint") as pool:
        made = list(pool.map(one, todo))
    with _lock:
        for at, r in zip(todo, made):
            out[at] = r
            _known[(p.id, around, read, at)] = (_mark(p, r["start"], r["end"]), r)
        while len(_known) > 200:
            _known.popitem(last=False)
    return [r for _, r in sorted(out.items()) if r]
