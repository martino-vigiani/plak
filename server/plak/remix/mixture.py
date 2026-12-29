"""Is it a remix, or one song after the other? How much the two backings play together, who sings over whose, how often the voice changes.

Read from the clips and from the levels every recording already has beside it (`.peaks`): no rendering, so it can be said as soon as a remix is made."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from plak.core.assets import read_peaks
from plak.core.models import SAMPLE_RATE, Project, Track

from .phrases import group
from .seam import audible, song

LEVEL = 1024                # frames of a step of `.peaks`
SLOTS = 4                   # steps in a bar
HEARD = 10 ** (-24 / 10)    # of the group's own loud moments: below this it is not playing
CLOSE = 10 ** (-14 / 10)    # of the other backing: below this it is there but not heard
VERSE = 6.0                 # bars from the first word to the last: a verse of 8 in lines of 2 ends its last one during the seventh


def sides(p: Project, second: set[str] | None = None) -> tuple[list[str], list[list[Track]]]:
    """The tracks of each of the two songs: by their name («Vocals · Song»), or `second`: ids of those of the second."""
    on = [t for t in audible(p) if group(t.role)]
    if second:
        return ["", ""], [[t for t in on if (t.id in second) == b] for b in (False, True)]
    names = list(dict.fromkeys(s for t in on if (s := song(t))))
    return names[:2], [[t for t in on if song(t) == n] for n in names[:2]]


def level(p: Project, folder: Path, tracks: list[Track], step: float, n: int) -> np.ndarray:
    """Power of these tracks together, step by step."""
    out, middle = np.zeros(n), (np.arange(n) + 0.5) * step
    for t in tracks:
        lane = t.automation.get("gainDb") or []
        gain = np.interp(middle, [x.time for x in lane], [x.value for x in lane]) if lane else np.full(n, t.gain_db)
        for c in t.clips:
            at = np.flatnonzero((middle >= c.start) & (middle < c.start + c.duration))
            if c.muted or not len(at):
                continue
            x = middle[at] - c.start
            if c.notes is not None:
                live = np.array([any(k.start - c.offset <= v < k.start - c.offset + k.duration for k in c.notes) for v in x])
                power = np.where(live, 0.01, 0.0)
            elif c.asset_id and (file := folder / f"{c.asset_id}.peaks").exists():
                rms = (read_peaks(file, LEVEL)["rms"] / 255.0) ** 2
                total, half = np.r_[0.0, np.cumsum(rms)], step / 2
                i, j = (np.clip(((c.offset + x + d) / (c.stretch or 1) * SAMPLE_RATE / LEVEL).astype(int), 0, len(rms)) for d in (-half, half))
                power = (total[j] - total[i]) / np.maximum(1, j - i)
            else:
                continue
            fade = np.minimum(1, np.minimum(x / max(c.fade_in, 1e-6), (c.duration - x) / max(c.fade_out, 1e-6)))
            out[at] += power * fade ** 2 * 10 ** ((gain[at] + c.gain_db) / 10)
    return out


def fronts(p: Project, render: Callable[..., np.ndarray]) -> list[dict[str, Any]]:
    """For each section, heard and not estimated: how far the voice is above everything else, and the melody of the second song against the first one's (dB)."""
    from plak.core.assets import _channel_power
    from plak.music import listen_voice

    def power(tracks: list[Track]) -> np.ndarray | None:
        if not tracks:
            return None
        audio = render(p, track_ids=[t.id for t in tracks], apply_master=False)
        return sum(_channel_power(audio[:, c], SAMPLE_RATE // 10) for c in (0, 1))
    on, (_, own) = audible(p), sides(p)
    voice, rest = power([t for t in on if t.role == "vocals"]), power([t for t in on if t.role != "vocals"])
    tunes = [power([t for t in ts if group(t.role) == "music"]) for ts in own]
    sung = {} if voice is None or rest is None else {
        r["start"]: r for r in listen_voice.by_section(listen_voice.balance(voice, rest), None, [s.json_dict() for s in p.sections], p.duration)}
    out = []
    for s in p.sections:
        a, b, row = int(s.start * 10), int(s.end * 10), sung.get(s.start)
        both = [10 * np.log10(float(t[a:b].mean()) + 1e-9) for t in tunes if t is not None and len(t[a:b])]
        out.append({"start": s.start, **({"voice": round(row["db"], 1), "worst": round(row["worst"], 1), "worstAt": round(row["at"], 1)} if row else {}),
                    **({"tunes": round(both[1] - both[0], 1)} if len(both) == 2 and min(both) > -50 else {})})
    return out


def _turns(who: np.ndarray) -> list[tuple[int, float]]:
    """(voice, bars) one after the other: breaths and asides of less than a bar do not count."""
    runs: list[list[float]] = []
    gap = 0
    for w in who:
        if w < 0:
            gap += 1
        elif runs and runs[-1][0] == w and gap <= 4 * SLOTS:
            runs[-1][1] += gap + 1
            gap = 0
        else:
            runs.append([w, 1])
            gap = 0
    out: list[list[float]] = []
    for w, n in runs:
        if n < SLOTS:
            continue
        if out and out[-1][0] == w:
            out[-1][1] += n
        else:
            out.append([w, n])
    return [(int(w), n / SLOTS) for w, n in out]


def measure(p: Project, folder: Path, second: set[str] | None = None) -> dict[str, Any] | None:
    """None if two songs can't be told apart here. Shares are 0-1: `together` of the time some backing plays, `over` of the time that song's voice sings."""
    names, own = sides(p, second)
    if len(own) < 2 or not all(own):
        return None
    step = 60 / p.bpm * p.time_signature[0] / SLOTS
    n = max(1, int(p.duration / step))
    voice, base = ([level(p, folder, [t for t in ts if (t.role == "vocals") == sung], step, n) for ts in own] for sung in (True, False))

    def on(x: np.ndarray) -> np.ndarray:
        return x > max(np.percentile(x[x > 0], 90) * HEARD, 1e-8) if (x > 0).any() else np.zeros(n, bool)

    # what covers a melody is the rest of the band, not an 808 under it
    over_bass = [level(p, folder, [t for t in ts if t.role not in ("vocals", "bass")], step, n) for ts in own]
    sings, plays = [on(x) for x in voice], [on(x) & (x > CLOSE * y) for x, y in zip(base, over_bass[::-1])]
    some = plays[0] | plays[1]
    turns = _turns(np.where(sings[0] & (voice[0] >= voice[1]), 0, np.where(sings[1], 1, -1)))
    share = lambda x, of: round(float((x & of).sum() / of.sum()), 3) if of.any() else 0.0  # noqa: E731
    over = [share(plays[1 - i], sings[i]) for i in (0, 1)]
    crossed = share((sings[0] & plays[1]) | (sings[1] & plays[0]), sings[0] | sings[1])
    changes, long = max(0, len(turns) - 1), sum(b >= VERSE for _, b in turns)
    typical = float(np.median([b for _, b in turns])) if turns else 0.0
    together = share(plays[0] & plays[1], some)
    kind = "ping-pong" if changes >= 5 and typical < VERSE else "queue" if crossed < 0.12 and together < 0.15 else "remix"
    return {"songs": names, "together": together, "over": over, "sung": [bool(s.any()) for s in sings], "changes": changes, "turns": len(turns), "whole": long,
            "bars": round(typical, 1), "kind": kind}
