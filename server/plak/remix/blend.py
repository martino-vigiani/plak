"""Dissolvenza fra due basi già nel progetto: una se ne va mentre l'altra entra, e si sente succedere. Le voci non si toccano.

I volumi seguono una curva di pari potenza, quindi a metà strada si sentono tutte e due e il totale non cala. I bassi no: due bassi
insieme si impastano, e si scambiano di colpo su un inizio di battuta. Fuori dal tratto ogni traccia resta com'era."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np

from plak.attrezzi.banco import innesta
from plak.core import lang
from plak.core.errors import PlakError
from plak.core.models import SAMPLE_RATE, Project, Track, new_id

from .seam import audible, song

SILENCE = -90.0
DARK, OPEN = 350.0, 18_000.0        # il filtro di chi entra: si apre dal cupo al pieno


class BlendError(PlakError):
    """La dissolvenza chiesta non si può fare: il messaggio dice perché."""


def songs(p: Project) -> list[str]:
    return list(dict.fromkeys(song(t) for t in p.tracks if song(t)))


def group(p: Project, ref: str) -> list[Track]:
    """Una base: il nome di un brano del remix («Old Fashion»), o tracce separate da virgole. Solo ciò che si sente, mai le voci."""
    from plak.mcp import tracks
    from plak.mcp.timeline import fold

    name = fold(ref.strip().removeprefix("base di ").removeprefix("base ").removeprefix("backing of ").removeprefix("backing ").strip("«»“”\" "))  # it
    own = [n for n in songs(p) if fold(n) == name] or [n for n in songs(p) if name and (name in fold(n) or fold(n) in name)]
    on = {t.id for t in audible(p)}
    if own and fold(own[0]) != name and any(fold(t.name) == name for t in p.tracks):
        own = []        # «Basso · Pablo» è quella traccia, non tutta la base di Pablo
    if own:
        found = [t for t in p.tracks if song(t) == own[0]]
    else:
        data = p.json_dict()
        try:
            ids = [tracks.find(data, r.strip())["id"] for r in ref.split(",") if r.strip()]
        except Exception as exc:
            raise BlendError(lang.t("There is no backing called “{name}”. Songs in this remix: {songs}", name=ref[:60], songs=", ".join(songs(p))) if songs(p) else str(exc)) from None
        found = [t for t in p.tracks if t.id in ids]
    found = [t for t in found if t.id in on and t.role != "vocals"]
    if not found:
        raise BlendError(lang.t("“{name}” has no backing you can hear. Songs in this remix: {songs}", name=ref[:60], songs=", ".join(songs(p))) if songs(p) else
                         lang.t("“{name}” has no backing you can hear. Name the tracks, separated by commas", name=ref[:60]))
    return found


def runs(tracks: list[Track], gap: float) -> list[tuple[float, float]]:
    """Dove queste tracce hanno clip, unendo ciò che è separato da meno di `gap`."""
    spans = sorted((c.start, c.start + c.duration) for t in tracks for c in t.clips if not c.muted)
    out: list[list[float]] = []
    for a, b in spans:
        if out and a - out[-1][1] <= gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def cover(p: Project, tracks: list[Track], lo: float, hi: float, entering: bool, length: Callable[[str], float]) -> tuple[Project, list[dict[str, Any]]]:
    """Se in [lo, hi] a queste tracce manca un pezzo ma la registrazione ce l'ha, allunga la clip vicina: chi entra comincia prima, chi esce finisce
    dopo. Le clip restano dove sono, quindi il tempo non cambia. Torna il progetto com'è diventato e le operazioni."""
    near = 2 * 60 / p.bpm * p.time_signature[0]
    ops: list[dict[str, Any]] = []
    fresh = []
    for t in p.tracks:
        if t.id not in {x.id for x in tracks} or t.kind != "audio":
            fresh.append(t)
            continue
        clips = sorted(t.clips, key=lambda c: c.start)
        for i, c in enumerate(clips):
            end = c.start + c.duration
            before = clips[i - 1].start + clips[i - 1].duration if i else 0.0
            after = clips[i + 1].start if i + 1 < len(clips) else p.duration
            patch: dict[str, float] = {}
            if entering and lo < c.start <= hi + near:
                start = max(lo, before, c.start - c.offset)
                if c.start - start > 0.05:
                    patch = {"start": round(start, 4), "offset": round(c.offset - (c.start - start), 4), "duration": round(end - start, 4)}
            elif not entering and lo - near <= end < hi and c.asset_id:
                stop = min(hi, after, c.start + length(c.asset_id) * c.stretch - c.offset)
                if stop - end > 0.05:
                    patch = {"duration": round(stop - c.start, 4)}
            if patch and not c.muted:
                ops.append({"op": "clip.update", "trackId": t.id, "clipId": c.id, "patch": patch})
                clips[i] = c.model_copy(update=patch)
        fresh.append(t.model_copy(update={"clips": clips}))
    return p.model_copy(update={"tracks": fresh}), ops


def reach(p: Project, a: list[Track], b: list[Track], start: float, full: float, back: float | None, end: float | None, length: Callable[[str], float]) -> tuple[Project, list[dict[str, Any]], list[str]]:
    """Le due basi arrivano dove serve alla dissolvenza: B da `start`, A fino a `full`, e al ritorno il contrario."""
    ops, notes = [], []
    spans = [(b, start, full, True, lang.mark("the incoming backing was cut in that stretch: extended with its recording")),
             (a, start, full, False, lang.mark("the outgoing backing was cut in that stretch: extended with its recording"))]
    if back is not None and end is not None:
        spans += [(a, back, end, True, lang.mark("the returning backing was cut in that stretch: extended with its recording")),
                  (b, back, end, False, lang.mark("the leaving backing was cut in that stretch: extended with its recording"))]
    for tracks, lo, hi, entering, note in spans:
        p, more = cover(p, tracks, lo, hi, entering, length)
        ops += more
        if more:
            notes.append(lang.t(note))
    return p, ops, notes


def quiet(p: Project, tracks: list[Track], lo: float, hi: float, render: Callable[..., np.ndarray]) -> float:
    """Per quanti secondi di [lo, hi] queste tracce tacciono già da sole: lì una dissolvenza non si può sentire."""
    audio = render(p, lo, hi, track_ids=[t.id for t in tracks], apply_master=False)
    step = SAMPLE_RATE // 2
    parts = [float(np.sqrt(np.mean(np.square(audio[i:i + step], dtype=np.float64)))) for i in range(0, max(1, len(audio) - step // 2), step)]
    return 0.5 * sum(x < 3e-3 for x in parts)


def _lane(t: Track, at: np.ndarray, param: str = "gainDb", base: float | None = None) -> np.ndarray:
    points = t.automation.get(param)
    if not points:
        return np.full(len(at), t.gain_db if base is None else base)
    return np.interp(at, [x.time for x in points], [x.value for x in points])


def level(t: Track, lo: float, hi: float) -> tuple[Callable[[np.ndarray], np.ndarray], float, float]:
    """Il volume che la traccia ha quando suona, senza le dissolvenze di prima che toccano [lo, hi]: rifarne una sopra l'altra le moltiplica e una base
    sparisce. Torna la curva e fin dove, prima e dopo, va riscritta."""
    points = t.automation.get("gainDb")
    spans = [(c.start, c.start + c.duration) for c in t.clips if not c.muted]
    if not points or not spans:
        return (lambda at: _lane(t, at)), lo, hi
    grid = np.arange(min(a for a, _ in spans), max(b for _, b in spans), 0.05)
    lane = _lane(t, grid)
    heard = lane[lane > -40]
    if not len(heard):
        return (lambda at: _lane(t, at)), lo, hi
    usual = float(np.percentile(heard, 75))
    low = np.flatnonzero(np.diff(np.concatenate([[0], (lane < usual - 1).astype(np.int8), [0]])))
    old = [(grid[i], grid[j - 1]) for i, j in zip(low[::2], low[1::2]) if lane[i:j].min() < usual - 9 and grid[i] < hi and grid[j - 1] > lo]

    def curve(at: np.ndarray) -> np.ndarray:
        out = _lane(t, at)
        for a, b in old:
            out = np.where((at >= a - 0.06) & (at <= b + 0.06), np.maximum(out, usual), out)
        return out

    return curve, min([lo, *(float(a) for a, _ in old)]), max([hi, *(float(b) for _, b in old)])


def _db(amp: np.ndarray) -> np.ndarray:
    return np.maximum(SILENCE, 20 * np.log10(np.maximum(amp, 1e-6)))


def _downbeat(p: Project, t: float) -> float:
    bar = 60 / p.bpm * p.time_signature[0]
    lines = p.downbeats or [i * bar for i in range(int(p.duration / bar) + 2)]
    return min(lines, key=lambda d: abs(d - t))


def plan(p: Project, a: list[Track], b: list[Track], start: float, full: float, back: float | None = None, end: float | None = None, *,
         keep_a: float | None = None, keep_b: float | None = None, curve: str = "dolce", sweep: bool = True, swap: float | None = None, together: float = 0.0) -> tuple[list[dict[str, Any]], list[str]]:
    """Le operazioni e ciò che c'è da sapere. Da `start` a `full` si passa da A a B; se c'è `back`, da lì a `end` si torna ad A.

    `keep_a`: di quanti dB resta sotto A quando B è piena (se no tace); `keep_b`: quanto B si sente già prima e dopo. `swap`: dove si scambiano i bassi.
    `together`: per quanti secondi le due basi devono restare insieme alla pari, prima che la prima se ne vada."""
    beat, notes = 60 / p.bpm, []
    bar = beat * p.time_signature[0]
    if not 0 <= start < full <= p.duration + 0.05:
        raise BlendError(lang.t("The crossfade has to end after it starts, inside the song"))
    if (back is None) != (end is None) or (back is not None and not full <= back < end <= p.duration + 0.05):
        raise BlendError(lang.t("Going back needs both points, after the second backing is full: where the return starts and where it ends"))
    if common := {t.id for t in a} & {t.id for t in b}:
        raise BlendError(lang.t("“{name}” is in both backings", name=next(t.name for t in a if t.id in common)))
    last = end if end is not None else full
    where = {"a": runs(a, bar), "b": runs(b, bar)}
    for side, who, lo, hi in (("a", a, start, full), ("b", b, start, last)):
        inside = sum(max(0.0, min(y, hi) - max(x, lo)) for x, y in where[side])
        if inside < 0.5 * (hi - lo):
            spans = ", ".join(f"{x:.1f}-{y:.1f} s" for x, y in where[side][:8])
            said = {"tracks": ", ".join(t.name for t in who[:4]), "spans": spans}
            raise BlendError(lang.t("The outgoing backing ({tracks}) has little or no audio in that stretch: it plays at {spans}. Put its clips there first (`edit_clips` duplicates or moves, or `run_code`)", **said)
                             if side == "a" else
                             lang.t("The incoming backing ({tracks}) has little or no audio in that stretch: it plays at {spans}. Put its clips there first (`edit_clips` duplicates or moves, or `run_code`)", **said))

    def around(side: str, t: float) -> tuple[float, float]:
        return next(((x, y) for x, y in where[side] if x - bar <= t <= y + bar), (t, t))

    a_to = max(around("a", full)[1], full) if back is None else end
    b_from = min(around("b", start)[0], start)
    b_to = max(around("b", last)[1], last) if back is not None else full
    if keep_b is None and start - b_from > 2 * bar:
        notes.append(lang.t("the incoming backing was already playing from {since} s: now it is silent until {start} s", since=f"{b_from:.1f}", start=f"{start:.1f}"))
    marks = [(start, full, 1)] + ([(back, end, -1)] if back is not None else [])
    ease = (lambda x: x * x * (3 - 2 * x)) if curve == "dolce" else (lambda x: x)
    if together > 0.8 * min(y - x for x, y, _ in marks):
        raise BlendError(lang.t("To hear them together for {seconds} s, the stretch from start to full has to last at least {least} s: widen it", seconds=f"{together:.0f}", least=f"{together / 0.8:.0f}"))

    def shape(x: np.ndarray, length: float) -> np.ndarray:
        """Da 0 a 1, con una sosta a metà strada lunga `together`."""
        ramp = (1 - together / length) / 2
        return ease(x) if not together else 0.5 * ease(np.clip(x / ramp, 0, 1)) + 0.5 * ease(np.clip((x - 1 + ramp) / ramp, 0, 1))

    def share(t: np.ndarray) -> np.ndarray:
        """Quanto si è passati a B: 0 solo A, 1 solo B."""
        x = shape(np.clip((t - start) / (full - start), 0, 1), full - start)
        return x if back is None else np.minimum(x, 1 - shape(np.clip((t - back) / (end - back), 0, 1), end - back))

    basses = any(t.role == "bass" for t in a) and any(t.role == "bass" for t in b)
    points = [_downbeat(p, (x + y) / 2) for x, y, _ in marks]
    if swap is not None:
        points[0] = swap
    points = [min(max(m, x + beat / 2), y) for m, (x, y, _) in zip(points, marks)]

    def switch(t: np.ndarray) -> np.ndarray:
        x = np.clip((t - points[0]) / (beat / 4) + 1, 0, 1)
        return x if back is None else np.minimum(x, 1 - np.clip((t - points[1]) / (beat / 4) + 1, 0, 1))

    ops: list[dict[str, Any]] = []
    redone = False
    for side, tracks, lo_, hi_, floor in (("a", a, start, a_to, keep_a), ("b", b, b_from, b_to, keep_b)):
        low = 0.0 if floor is None else 10 ** (min(0.0, floor) / 20)
        for t in tracks:
            usual, lo, hi = level(t, start, last)
            redone |= (lo, hi) != (start, last)
            lo, hi = round(min(lo, lo_), 4), round(max(hi, hi_), 4)
            deep = basses and t.role == "bass"
            keys = [lo, hi, *(x for m in marks for x in m[:2])] + ([k for s in points for k in (s - beat / 4, s)] if deep else [])
            at = np.unique(np.round(np.concatenate([keys, *(np.arange(x, y, beat / 2) for x, y, _ in marks), [q.time for q in t.automation.get("gainDb", []) if lo < q.time < hi]]), 4))
            at = at[(at >= lo) & (at <= hi)]
            if len(at) < 2:
                continue
            x = switch(at) if deep else share(at)
            amp = np.sin(x * np.pi / 2) if side == "b" else np.cos(x * np.pi / 2)
            amp = np.where(amp < 1e-6, 0, amp)
            amp = amp if deep else low + (1 - low) * amp
            values = np.maximum(-100.0, usual(at) + _db(amp))
            old = [{"time": q.time, "value": q.value} for q in t.automation.get("gainDb", [])]
            ops.append({"op": "automation.set", "trackId": t.id, "param": "gainDb",
                        "points": innesta(old, [{"time": float(s), "value": float(v)} for s, v in zip(at, values)], t.gain_db)})
            if side == "b" and sweep and not deep and t.role != "bass":
                fx = next((e for e in t.effects if e.type == "filter" and e.params.get("mode") == "lp" and f"{e.id}.freq" in t.automation), None)
                key = fx.id if fx else new_id("fx")
                if not fx:
                    ops.append({"op": "effect.add", "target": t.id, "effect": {"id": key, "type": "filter", "params": {"mode": "lp", "freq": OPEN, "q": 0.7}}})
                opened = DARK * (OPEN / DARK) ** (share(at) ** 0.6)
                had = [{"time": q.time, "value": q.value} for q in t.automation.get(f"{key}.freq", [])]
                ops.append({"op": "automation.set", "trackId": t.id, "param": f"{key}.freq", "points": innesta(had, [{"time": float(s), "value": float(v)} for s, v in zip(at, opened)], OPEN)})
    if redone:
        notes.append(lang.t("there was already a crossfade there: this one replaces it"))
    if basses:
        notes.append(lang.t("the basses swap at {first} s", first=f"{points[0]:.2f}") if len(points) == 1 else
                     lang.t("the basses swap at {first} s and at {second} s", first=f"{points[0]:.2f}", second=f"{points[1]:.2f}"))
    return ops, notes


def measure(p: Project, a: list[str], b: list[str], start: float, end: float, render: Callable[..., np.ndarray]) -> dict[str, Any]:
    """Battuta per battuta quanto si sentono le due basi (dB) e il tutto, e per quanto tempo si sentono insieme."""
    bar = 60 / p.bpm * p.time_signature[0]
    lo, hi = _downbeat(p, max(0.0, start - bar)), min(p.duration, end + bar)
    edges = [d for d in (p.downbeats or [i * bar for i in range(int(p.duration / bar) + 2)]) if lo - 0.01 <= d < hi - bar / 4] + [hi]

    def levels(ids: list[str] | None) -> np.ndarray:
        audio = render(p, lo, hi, track_ids=ids, apply_master=ids is None)
        return np.sqrt(np.mean(np.square(audio, dtype=np.float64), axis=1))

    x, y, all_ = levels(a), levels(b), levels(None)

    def db(v: np.ndarray, s: float, e: float) -> float:
        part = v[round((s - lo) * SAMPLE_RATE):round((e - lo) * SAMPLE_RATE)]
        return round(float(20 * np.log10(max(1e-5, np.sqrt(np.mean(part ** 2))))) if len(part) else -100.0, 1)

    rows = [{"start": round(s, 3), "a": db(x, s, e), "b": db(y, s, e), "mix": db(all_, s, e)} for s, e in zip(edges, edges[1:])]
    half = [(s, min(s + bar / 4, hi)) for s in np.arange(max(lo, start), min(hi, end), bar / 4)]
    both = [abs(db(x, s, e) - db(y, s, e)) < 12 and max(db(x, s, e), db(y, s, e)) > -50 for s, e in half]
    mix = [r["mix"] for r in rows]
    return {"rows": rows, "together": round(sum(both) * bar / 4, 2), "swing": round(max(mix) - min(mix), 1) if mix else 0.0}
