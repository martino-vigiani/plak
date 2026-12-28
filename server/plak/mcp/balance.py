"""Il volume giusto da subito: si ascolta il brano, si correggono le tracce fuori bersaglio e si porta il master a segno.

Il limiter non deve fare il lavoro: se per arrivare al volume chiesto dovesse togliere più di `EATEN` dB ci si ferma prima.
"""
from __future__ import annotations

import math
import re
from typing import Any

from plak.core.lang import catalog, mark, t

from . import fmt
from .studio import studio

GOAL = -14.0
CALM = {"jazz": -16.0, "bossanova": -16.0, "ambient": -16.0}   # generi che vivono di dinamica
EATEN = 1.0      # dB di volume che il limiter può mangiarsi prima di dire basta
LOUD = mark("Song volume")
START, BEAT, EQUAL = mark("Starting levels"), mark("Beat levels"), mark("Matched volume")
FOLLOWS = (START, BEAT, EQUAL)   # passi scritti in coda a un altro comando: `undo_changes` li toglie insieme a quello
_ROW = re.compile(r"^(-?\d+(?:\.\d+)?) LUFS")


def written(*labels: str) -> set[str]:
    """Come quelle voci possono stare nello storico: la lingua di quando sono state scritte può non essere quella di adesso."""
    return {text for label in labels for text in (label, catalog("it").get(label, label))}


def _listen(pid: str) -> dict[str, Any]:
    return studio.demone.post(f"/api/projects/{pid}/listen", {}, timeout=320.0)


def _levels(report: dict[str, Any]) -> dict[str, float]:
    rows = (report.get("metrics") or {}).get("tracks") or {}
    return {name: float(m[1]) for name, text in rows.items() if (m := _ROW.match(str(text)))}


def levels(pid: str) -> dict[str, float]:
    return _levels(_listen(pid))


def match(pid: str, track_id: str, name: str, goal: float | None) -> str:
    """Un suono nuovo entra al volume di quello che sostituisce."""
    now = levels(pid).get(name)
    if goal is None or now is None or abs(goal - now) < 1:
        return ""
    move = round(2 * max(-12.0, min(12.0, goal - now))) / 2
    gain = float(next(t for t in studio.project(pid)["tracks"] if t["id"] == track_id).get("gainDb") or 0)
    studio.apply(pid, [{"op": "track.update", "trackId": track_id, "patch": {"gainDb": round(gain + move, 1)}}], t(EQUAL))
    return f", volume matched ({fmt.db(move)})"


def _sum(values: list[float]) -> float:
    return 10 * math.log10(sum(10 ** (v / 10) for v in values)) if values else -70.0


def _master(pid: str) -> float:
    return float(studio.project(pid)["master"].get("gainDb") or 0)


def _set_master(pid: str, gain: float, label: str) -> None:
    studio.apply(pid, [{"op": "master.update", "patch": {"gainDb": round(max(-24.0, min(24.0, gain)), 1)}}], label)


def reach(pid: str, goal: float, report: dict[str, Any] | None = None, label: str = LOUD) -> tuple[str, dict[str, Any]]:
    """Porta il brano a `goal` LUFS col master e verifica riascoltando. Torna (come è andata, ultimo ascolto)."""
    report = report or _listen(pid)
    now = (report.get("metrics") or {}).get("lufs")
    if now is None:
        return "The song is silent: nothing to measure.", report
    expected, pushed = now, 0.0      # quanto dovrebbe suonare senza limiter
    for _ in range(3):
        step = goal - now
        if abs(step) <= 0.4:
            break
        room = EATEN - max(0.0, expected - now)
        if step > 0 and pushed and room <= 0.2:
            break
        _set_master(pid, _master(pid) + step, t(label))
        pushed += step
        expected += step
        report = _listen(pid)
        now = report["metrics"]["lufs"]
    eaten = max(0.0, expected - now)
    text = f"Song at {fmt.num(now)} LUFS, peak {fmt.num(report['metrics'].get('truePeakDb') or 0)} dBTP (master {fmt.db(_master(pid))})."
    if goal - now > 0.4 or eaten > EATEN + 0.3:
        text += (f" The limiter eats {fmt.num(eaten)} dB: to go louder, round off the peaks (usually the drums: "
                 "`saturation` drive 0.5, or `compressor` with makeupDb) instead of raising the master.")
    return text, report


def beat(pid: str, parts: dict[str, str], genre: str, new: bool) -> tuple[str, list[str]]:
    """Dopo `create_beat`. `parts`: nome della traccia → parte. Torna (cosa è stato fatto, segnalazioni dell'ascolto)."""
    from plak.music.patterns_levels import TARGETS

    report = _listen(pid)
    heard = _levels(report)
    if not set(parts) & set(heard):      # niente misure per traccia: si lascia tutto com'è
        return "", []
    targets = dict(TARGETS)
    if "kick" in parts.values():
        targets["drums"] = -26.0
    shift = 0.0
    if not new:      # dentro un brano che c'è già il beat si accoda al suo volume
        others = [v for name, v in heard.items() if name not in parts]
        shift = max(-8.0, min(8.0, _sum(others) + 16)) if others else 0.0
    if genre in CALM:
        targets["drums"] -= 6 if genre == "jazz" else 3
    rows = report["metrics"]["tracks"]
    if any(p == "bass" and re.search(r"(?:mostly|soprattutto) (?:30|45) Hz", str(rows.get(n))) for n, p in parts.items()):     # it
        targets["bass"] -= 2.5      # un basso tutto sub pesa più di quanto dicano i LUFS
    tracks = {t["name"]: t for t in studio.project(pid)["tracks"]}
    ops, after = [], dict(heard)
    for name, part in parts.items():
        if name not in heard or name not in tracks:
            continue
        share = 10 * math.log10(list(parts.values()).count(part))      # due chitarre valgono come una
        move = max(-9.0, min(9.0, round(2 * (targets[part] - share + shift - heard[name])) / 2))
        if abs(move) >= 1:
            after[name] += move
            ops.append({"op": "track.update", "trackId": tracks[name]["id"],
                        "patch": {"gainDb": round(float(tracks[name].get("gainDb") or 0) + move, 1)}})
    if not new:
        if ops:
            studio.apply(pid, ops, t(BEAT))
        return "Levels set against the rest of the song.", []
    goal = CALM.get(genre, GOAL)
    guess = (report["metrics"].get("lufs") or -18) + _sum(list(after.values())) - _sum(list(heard.values()))
    ops.append({"op": "master.update", "patch": {"gainDb": round(max(-24.0, min(24.0, _master(pid) + goal - guess)), 1)}})
    studio.apply(pid, ops, t(START))
    text, report = reach(pid, goal, label=START)
    return text, [fmt.finding(f) for f in report.get("findings") or []]
