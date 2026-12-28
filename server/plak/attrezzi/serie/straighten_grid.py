"""Straightens the beat grid in a stretch: equal bars from one edge to the other."""
import numpy as np

from plak.core import lang

PARAMETERS = {
    "where": ("", "stretch where the bars are uneven", "stretch"),
    "bars": (0, "how many bars it really has (0 = as many as fit the tempo)", [0, 64]),
    "preview": (False, "only say what would change"),
}
SR = 48_000


def _attacks(o, a, b):
    """When something hits between two times, and how hard: the drums if there are any, or everything."""
    drums = o.tracks("drums", "kick", "snare")
    x = sum(o.audio(t["id"], a, b).mean(1) for t in drums) if drums else o.audio(None, a, b).mean(1)
    ms = SR // 1000
    level = np.abs(x[: len(x) // ms * ms]).reshape(-1, ms).max(1) if len(x) >= 50 * ms else np.zeros(50)
    before = np.lib.stride_tricks.sliding_window_view(np.r_[np.zeros(20), level], 20).max(1)[: len(level)]
    jump = np.maximum(0, level - before)
    times, i = [], 0
    while i < len(jump):
        if jump[i] > 0.15 * max(1e-3, jump.max()):
            times.append((a + i / 1000, float(jump[i: i + 30].max())))
            i += 80
        i += 1
    return times


def _off(attacks, beats):
    """How far the hits are from the eighths of these beats, in ms (the median, weighing the strong ones more)."""
    grid = np.sort(np.r_[beats, (beats[1:] + beats[:-1]) / 2])
    if len(attacks) < 4 or len(grid) < 3:
        return None
    gaps = sorted((float(np.abs(grid - t).min()) * 1000, w) for t, w in attacks if grid[0] - 0.02 <= t <= grid[-1] + 0.02)
    half, seen = sum(w for _, w in gaps) / 2, 0.0
    for gap, w in gaps:
        seen += w
        if seen >= half:
            return gap
    return None


def run(o, where, bars, preview):
    p = o.project
    downbeats, beats, meter = np.array(p["downbeats"]), np.array(p["beats"]), p["timeSignature"][0]
    if len(downbeats) < 3 or len(beats) < 6:
        raise ValueError(o.say("The grid is already regular: this song has no beats detected one by one"))
    a, b = o.span(where)
    first, last = (int(np.abs(downbeats - t).argmin()) for t in (a, b))
    a, b = float(downbeats[first]), float(downbeats[last])
    if last <= first:
        raise ValueError(o.say("The stretch must hold at least one whole bar"))
    outside = np.r_[np.diff(downbeats[: first + 1]), np.diff(downbeats[last:])]
    usual = float(np.median(outside)) if len(outside) > 1 else 60 / p["bpm"] * meter
    had = last - first
    n = int(bars) or max(1, round((b - a) / usual))
    length = (b - a) / n
    old = beats[(beats > a - 0.02) & (beats < b + 0.02)]
    new = np.linspace(a, b, n * meter + 1)
    attacks = _attacks(o, a, b)
    was, now = _off(attacks, old), _off(attacks, new)
    if len(old) == len(new) and had == n and max(np.abs(old - new).max(), np.abs(downbeats[first: last + 1] - new[::meter]).max()) < 0.005:
        return o.say("Bars {first} to {last} are already even: {length:.2f} s each.", first=o.bar(a), last=o.bar(b - 0.05).split(".")[0], length=length)
    heard = "" if was is None or now is None else " " + o.say("The hits were {was:.0f} ms from the grid, now {now:.0f}.", was=was, now=now)
    if now is not None and was is not None and now > was + 8 and not bars:
        raise ValueError(o.say("Equal bars would fit the hits worse there ({now:.0f} ms off instead of {was:.0f}): the tempo really moves, or the edges are wrong", now=now, was=was))
    said = o.say("From {start:.2f} to {end:.2f} s: {n} equal bars of {length:.2f} s ({bpm:.1f} bpm) in place of {had}.", start=a, end=b, n=n, length=length, bpm=60 * meter / length, had=had)
    if preview:
        return o.say("This is what I would do (nothing changed).") + " " + said + heard

    def onto(t):
        """The edges of chords and sections were on the old beats: they go to the nearest new one."""
        return float(new[np.abs(new - t).argmin()]) if a + 0.01 < t < b - 0.01 else t

    patch = {"beats": np.r_[beats[beats <= a - 0.02], new, beats[beats >= b + 0.02]].round(4).tolist(),
             "downbeats": np.r_[downbeats[:first], new[::meter], downbeats[last + 1:]].round(4).tolist()}
    for name in ("chords", "sections"):
        moved = [{**x, "start": onto(x["start"]), "end": onto(x["end"])} for x in p[name]]
        if moved:
            patch[name] = [x for x in moved if x["end"] - x["start"] > 0.01]
    name = lang.t("Even grid from bar {first} to {last}", first=o.bar(a), last=o.bar(b))
    o.apply([{"op": "project.update", "patch": patch}], name)
    later = "" if n == had else " " + o.say("The bars after it are renumbered by {shift:+d}.", shift=n - had)
    return said + heard + later


def test(o):
    # clicks at 120 bpm for 16 s: that is the truth. The grid “detected” has three crooked bars from 4 to 8 s, where there are two.
    x = np.zeros(16 * SR)
    for k in range(32):
        x[k * SR // 2: k * SR // 2 + 2400] += (0.8 if k % 4 == 0 else 0.4) * np.sin(2 * np.pi * 900 * np.arange(2400) / SR) * np.exp(-np.arange(2400) / 500)
    o.new_track("Clicks", np.stack([x, x], 1), role="drums")
    truth = np.arange(33) * 0.5
    crooked = [4.0, 4.31, 4.66, 4.97, 5.3, 5.62, 5.99, 6.33, 6.7, 7.0, 7.31, 7.69]
    beats = [*truth[:8], *crooked, *truth[16:32]]
    chords = [{"start": 0.0, "end": 5.3, "name": "Am"}, {"start": 5.3, "end": 16.0, "name": "F"}]
    o.apply([{"op": "project.update", "patch": {"beats": beats, "downbeats": beats[::4], "chords": chords}}], "crooked")
    assert len(o.bars()) == 9
    before = o.project
    assert "nothing changed" in run(o, "4-8", 0, True) and o.project == before
    text = run(o, "bars 3-5", 0, False)
    p = o.project
    assert np.abs(np.array(p["beats"]) - truth[:32]).max() < 1e-3 and np.abs(np.array(p["downbeats"]) - truth[:32:4]).max() < 1e-3, p["beats"]
    assert "2 equal bars" in text and "in place of 3" in text and "now 0" in text and "-1" in text, text
    assert o.bar(8.0) == "5" and len(o.bars()) == 8 and [c["start"] for c in p["chords"]] == [0.0, 5.5], p["chords"]      # what follows is counted right again
    assert "already even" in run(o, "4-8", 0, False)
    try:
        run(o, "0.1-0.4", 0, False)
    except ValueError:
        pass
    else:
        raise AssertionError("no whole bar in there")
    # beats already right, but a bar that starts in the wrong place
    o.apply([{"op": "project.update", "patch": {"beats": truth[:32].tolist(), "downbeats": [0.0, 2.0, 4.0, 5.0, 8.0, 10.0, 12.0, 14.0]}}], "one short bar")
    run(o, "4-8", 0, False)
    assert o.project["downbeats"] == [0, 2, 4, 6, 8, 10, 12, 14]
