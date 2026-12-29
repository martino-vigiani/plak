"""Taglia, silenzia, sposta e ripeti un pezzo di timeline: calcola le clip nuove e le op per ottenerle.

Stesse regole di `clip.split` nel core: nell'audio il pezzo di destra avanza `offset`, nelle clip
midi le note si ribasano e `offset` torna a zero.
"""
from __future__ import annotations

import copy
from typing import Any

EPS = 0.005
EDGE = 0.01         # raccordo ai bordi di un tratto più piano o muto
SILENT = -80.0
_FIELDS = ("name", "start", "offset", "duration", "gainDb", "fadeIn", "fadeOut", "muted", "transpose",
           "stretch", "assetId")


def piece(clip: dict[str, Any], start: float, end: float, at: float | None = None) -> dict[str, Any]:
    """La porzione [start, end] della clip (tempi della timeline), eventualmente spostata in `at`."""
    out = copy.deepcopy(clip)
    head = start - clip["start"]
    out["start"] = round(start if at is None else at, 6)
    out["duration"] = round(end - start, 6)
    if head > EPS:
        out["fadeIn"] = 0.0
    if clip["start"] + clip["duration"] - end > EPS:
        out["fadeOut"] = 0.0
    out["fadeIn"] = min(out.get("fadeIn") or 0, out["duration"])
    out["fadeOut"] = min(out.get("fadeOut") or 0, out["duration"])
    if clip.get("notes") is None:
        out["offset"] = round((clip.get("offset") or 0) + head, 6)
        return out
    cut = (clip.get("offset") or 0) + head
    stop = cut + (end - start)
    out["offset"] = 0.0
    out["notes"] = [
        {**n, "start": round(max(0.0, n["start"] - cut), 6),
         "duration": round(min(n["duration"], stop - n["start"]), 6)}
        for n in clip["notes"] if cut - 1e-6 <= n["start"] < stop - 1e-6
    ]
    return out


def split(clips: list[dict[str, Any]], points: list[float]) -> list[dict[str, Any]]:
    """Divide le clip ai tempi dati. Il primo pezzo tiene l'id, gli altri sono nuovi (senza id)."""
    out: list[dict[str, Any]] = []
    for clip in clips:
        start, end = clip["start"], clip["start"] + clip["duration"]
        inside = sorted({p for p in points if start + EPS < p < end - EPS})
        if not inside:
            out.append(clip)
            continue
        edges = [start, *inside, end]
        for index, (a, b) in enumerate(zip(edges, edges[1:])):
            part = piece(clip, a, b)
            if index:
                part.pop("id", None)
            out.append(part)
    return out


def within(clip: dict[str, Any], a: float, b: float) -> bool:
    return clip["start"] >= a - EPS and clip["start"] + clip["duration"] <= b + EPS


def erase(clips: list[dict[str, Any]], a: float, b: float) -> list[dict[str, Any]]:
    return [c for c in split(clips, [a, b]) if not within(c, a, b)]


def copies(clips: list[dict[str, Any]], a: float, b: float, at: float, times: int = 1) -> list[dict[str, Any]]:
    """Copie del pezzo [a, b] a partire da `at`, una dopo l'altra."""
    out = []
    for k in range(times):
        for clip in clips:
            start, end = max(a, clip["start"]), min(b, clip["start"] + clip["duration"])
            if end - start <= EPS:
                continue
            part = piece(clip, start, end, at=at + k * (b - a) + (start - a))
            part.pop("id", None)
            out.append(part)
    return out


def move(clips: list[dict[str, Any]], a: float, b: float, to: float, *, overlap: bool = False) -> list[dict[str, Any]]:
    """[a, b] taken to `to`; what was there is replaced, unless `overlap`. A small shift of a part played from notes moves the notes that begin there
    and leaves the clip whole: a note held across the edge goes on."""
    by, inside, rest = to - a, [], []
    for clip in clips:
        whole = clip.get("notes") is not None and abs(by) < b - a and clip["start"] <= min(a, to) + EPS and clip["start"] + clip["duration"] >= max(b, b + by) - EPS
        (inside if whole else rest).append(clip)
    out = []
    for clip in inside:
        zero = clip["start"] - (clip.get("offset") or 0)
        first, last = a - zero - 1e-6, b - zero - 1e-6
        taken = lambda n: first <= n["start"] < last
        notes = [{**n, "start": round(max(0.0, n["start"] + by), 6)} if taken(n) else n for n in clip["notes"]
                 if taken(n) or overlap or not first + by <= n["start"] < last + by]
        out.append({**clip, "notes": sorted(notes, key=lambda n: n["start"])})
    new, left = copies(rest, a, b, to), erase(rest, a, b)
    return out + (left if overlap or not new else erase(left, to, to + b - a)) + new


def lane(points: list[dict[str, float]], base: float, a: float, b: float, *, change: float = 0.0, level: float | None = None,
         mute: bool | None = None) -> list[dict[str, float]]:
    """L'automazione di volume (dB assoluti) col tratto [a, b] cambiato di `change`, portato a `level`, zittito o riacceso.

    Sulle parti a note si fa così invece di tagliare la clip: una nota tenuta attraversa il tratto e continua."""
    points = sorted(points, key=lambda p: p["time"])

    def at(t: float) -> float:
        after = next((i for i, p in enumerate(points) if p["time"] >= t), len(points))
        if not points or after == 0 or after == len(points):
            return points[min(after, len(points) - 1)]["value"] if points else base
        p, q = points[after - 1], points[after]
        return p["value"] + (q["value"] - p["value"]) * (t - p["time"]) / max(1e-9, q["time"] - p["time"])

    before, after = max(0.0, a - EDGE), b + EDGE
    around = [v for v in (at(before), at(after)) if v > SILENT] or [base]

    def new(v: float) -> float:
        if mute:
            return -100.0
        if mute is False and v <= SILENT:
            v = max(around)
        return min(24.0, level if level is not None else v + change)

    inside = [(a, at(a)), *((p["time"], p["value"]) for p in points if a < p["time"] < b), (b, at(b))]
    out = [(p["time"], p["value"]) for p in points if p["time"] < before or p["time"] > after]
    out += [(before, at(before))] if before < a else []
    out += [(after, at(after)), *((t, new(v)) for t, v in inside)]
    return [{"time": round(t, 6), "value": round(v, 3)} for t, v in sorted(out)]


def _payload(clip: dict[str, Any]) -> dict[str, Any]:
    out = {k: clip[k] for k in _FIELDS if clip.get(k) is not None}
    if clip.get("notes") is not None:
        out.pop("assetId", None)
        out.pop("stretch", None)
        out["notes"] = [{k: v for k, v in n.items() if k != "id"} for n in clip["notes"]]
    elif clip.get("renderAssetId"):
        out["renderAssetId"] = clip["renderAssetId"]
    return out


def ops(track_id: str, before: list[dict[str, Any]], after: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Le operazioni che portano le clip di una traccia da `before` ad `after`."""
    kept = {c["id"]: c for c in after if c.get("id")}
    result: list[dict[str, Any]] = []
    for old in before:
        new = kept.get(old["id"])
        if new is None:
            result.append({"op": "clip.remove", "trackId": track_id, "clipId": old["id"]})
            continue
        patch = {k: new[k] for k in (*_FIELDS, "notes") if new.get(k) != old.get(k)}
        if patch:
            result.append({"op": "clip.update", "trackId": track_id, "clipId": old["id"], "patch": patch})
    result += [{"op": "clip.add", "trackId": track_id, "clip": _payload(c)} for c in after if not c.get("id")]
    return result


def ripple(project: dict[str, Any], a: float, b: float) -> list[dict[str, Any]]:
    """Le operazioni che tolgono [a, b] da tutto il brano e avvicinano ciò che viene dopo: clip, automazioni, griglia, accordi, sezioni, segnaposti."""
    gone = b - a

    def to(t: float) -> float:
        return round(t if t <= a else max(a, t - gone), 6)

    def spans(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for x in items:
            start, end = to(x["start"]), to(x["end"])
            if end - start < 0.05 < x["end"] - x["start"]:
                continue        # stava tutta nel tratto tolto
            same = {**x, "start": start, "end": end}
            if out and out[-1]["end"] > start:
                same["start"] = out[-1]["end"]
            if same["end"] > same["start"]:
                out.append(same)
        return out

    changes: list[dict[str, Any]] = []
    for track in project["tracks"]:
        before, after = track.get("clips") or [], []
        for clip in erase(before, a, b):
            if clip["start"] >= b - EPS:
                clip = {**clip, "start": to(clip["start"])}
            if clip.get("notes") is None and abs(clip["start"] - a) < EPS and a > EPS:
                clip = {**clip, "fadeIn": max(clip.get("fadeIn") or 0, EDGE / 2)}
            if clip.get("notes") is None and abs(clip["start"] + clip["duration"] - a) < EPS:
                clip = {**clip, "fadeOut": max(clip.get("fadeOut") or 0, EDGE / 2)}
            after.append(clip)
        changes += ops(track["id"], before, after)
        for param, points in (track.get("automation") or {}).items():
            if not any(p["time"] > a for p in points):
                continue
            times, values = [p["time"] for p in points], [p["value"] for p in points]
            joint = [(t, _value(t, times, values)) for t in ((a, b) if a > EPS else (b,))]
            kept = [(p["time"], p["value"]) for p in points if p["time"] < a or p["time"] > b]
            moved = sorted([*((t if t <= a else t - gone, v) for t, v in kept if t < a), *((a if t == a else a + (0.0 if a <= EPS else EPS / 5), v) for t, v in joint),
                            *((t - gone, v) for t, v in kept if t > b)])
            changes.append({"op": "automation.set", "trackId": track["id"], "param": param, "points": [{"time": round(t, 6), "value": round(v, 3)} for t, v in moved]})
    for m in project.get("markers") or []:
        start, end = m["start"], m.get("end")
        if a - EPS <= start < b - EPS and (end is None or end <= b + EPS):
            changes.append({"op": "marker.remove", "markerId": m["id"]})
        elif start >= b - EPS or (end or 0) > a:
            changes.append({"op": "marker.update", "markerId": m["id"], "patch": {"start": to(start), **({"end": to(end)} if end is not None else {})}})
    patch: dict[str, Any] = {}
    for key in ("beats", "downbeats"):
        if project.get(key):
            # un battito che cade a un soffio dalla giuntura è quello della giuntura: non se ne tengono due
            left = [t for t in project[key] if t < a - 0.08]
            patch[key] = [round(t, 6) for t in left] + [round(max(a, t - gone), 6) for t in project[key] if t >= b - 0.08]
    for key in ("sections", "chords"):
        if project.get(key):
            patch[key] = spans(project[key])
    return changes + ([{"op": "project.update", "patch": patch}] if patch else [])


def insert(project: dict[str, Any], a: float, b: float, at: float, times: int = 1) -> list[dict[str, Any]]:
    """The opposite of `ripple`: [a, b] is heard again at `at`, `times` times, in the whole song, and what came after moves back with grid, chords, sections, markers and automations."""
    size, room = b - a, (b - a) * times
    shifts = [at + k * size - a for k in range(times)]

    def to(t: float) -> float:
        return round(t + room if t >= at - EPS else t, 6)

    def spans(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for x in items:
            start, end = x["start"], x["end"]
            whole = [(start, min(end, at))] if start < at else []
            whole += [(max(start, at) + room, end + room)] if end > at else []
            low, high = max(a, start), min(b, end)
            whole += [(low + s, high + s) for s in shifts]
            out += [{**x, "start": round(i, 6), "end": round(z, 6)} for i, z in whole if z - i >= 0.05]
        return sorted(out, key=lambda x: x["start"])

    def joined(clip: dict[str, Any], *, head: bool, tail: bool) -> dict[str, Any]:
        if clip.get("notes") is not None:
            return clip
        return {**clip, **({"fadeIn": max(clip.get("fadeIn") or 0, EDGE / 2)} if head else {}), **({"fadeOut": max(clip.get("fadeOut") or 0, EDGE / 2)} if tail else {})}

    changes: list[dict[str, Any]] = []
    for track in project["tracks"]:
        before, after = track.get("clips") or [], []
        for clip in split(before, [at]):
            end = clip["start"] + clip["duration"]
            if clip["start"] >= at - EPS:      # right after the stretch it comes from, the last copy runs into it as it always did
                after.append(joined({**clip, "start": to(clip["start"])}, head=abs(clip["start"] - at) < EPS and abs(at - b) > EPS, tail=False))
            else:
                after.append(joined(clip, head=False, tail=abs(end - at) < EPS))
        for k, s in enumerate(shifts):
            for clip in copies(before, a, b, a + s):
                end = clip["start"] + clip["duration"]
                last = k == times - 1 and abs(at - b) < EPS
                after.append(joined(clip, head=abs(clip["start"] - a - s) < EPS, tail=abs(end - b - s) < EPS and not last))
        changes += ops(track["id"], before, after)
        for param, points in (track.get("automation") or {}).items():
            if not points:
                continue
            times_, values = [p["time"] for p in points], [p["value"] for p in points]
            tiny = EPS / 5
            line = [(t, v) for t, v in zip(times_, values) if t < at] + [(at - tiny, _value(at, times_, values))] * (at > EPS)
            for s in shifts:
                line += [(a + s, _value(a, times_, values)), *((t + s, v) for t, v in zip(times_, values) if a < t < b - tiny), (b + s - tiny, _value(b, times_, values))]
            line += [(at + room, _value(at, times_, values)), *((t + room, v) for t, v in zip(times_, values) if t > at)]
            changes.append({"op": "automation.set", "trackId": track["id"], "param": param, "points": [{"time": round(t, 6), "value": round(v, 3)} for t, v in line]})
    for m in project.get("markers") or []:
        start, end = m["start"], m.get("end")
        if start >= at - EPS or (end or 0) > at + EPS:
            changes.append({"op": "marker.update", "markerId": m["id"], "patch": {"start": to(start), **({"end": round(end + room, 6)} if end is not None else {})}})
    patch: dict[str, Any] = {}
    for key in ("beats", "downbeats"):
        if project.get(key):
            kept = [t for t in project[key] if t < at - 0.08]
            again = [max(a, t) + s for s in shifts for t in project[key] if a - 0.08 <= t < b - 0.08]
            patch[key] = [round(t, 6) for t in [*kept, *again, *(max(at, t) + room for t in project[key] if t >= at - 0.08)]]
    for key in ("sections", "chords"):
        if project.get(key):
            patch[key] = spans(project[key])
    return changes + ([{"op": "project.update", "patch": patch}] if patch else [])


def _value(t: float, times: list[float], values: list[float]) -> float:
    i = next((k for k, x in enumerate(times) if x >= t), len(times))
    if i in (0, len(times)):
        return values[min(i, len(times) - 1)]
    return values[i - 1] + (values[i] - values[i - 1]) * (t - times[i - 1]) / max(1e-9, times[i] - times[i - 1])
