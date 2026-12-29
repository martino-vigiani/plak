"""L'udito di Claude: non sente l'audio, legge numeri, segnalazioni e immagini.

`report(audio, ...)` torna `{"metrics": {...}, "findings": [...], "images": {nome: PNG in base64}}`.
Con il solo mix misura volume, dinamica, timbro, stereo e difetti. Le analisi tra tracce (chi copre chi,
tempo, tonalità) vogliono gli argomenti di `listen_project.context`.
"""
from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from threading import Lock
from typing import Any

import numpy as np
import soxr

from plak.core import lang, paths
from plak.core.assets import as_stereo
from plak.core.models import SAMPLE_RATE

from . import listen_bands as bands
from . import listen_faults as faults
from . import listen_harmony as harmony
from . import listen_images as images
from . import listen_late as late
from . import listen_meter as meter
from . import listen_timing as timing
from . import listen_tracks as per_track
from . import listen_tuning as tuning
from . import listen_voice as voice
from . import theory
from .listen_findings import Clock, Findings


def _r(x: float | None, digits: int = 1) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), digits) + 0.0


def _english(by_band: dict[str, float]) -> dict[str, float]:
    return {bands.ENGLISH[name]: value for name, value in by_band.items()}


def report(
    audio: np.ndarray, bpm: float | None = None, beats: list[float] | None = None, key: str | None = None,
    reference: np.ndarray | None = None, *,
    tracks: list[dict[str, Any]] | None = None, start: float | None = None, downbeats: list[float] | None = None,
    sections: list[dict[str, Any]] | None = None, chords: list[dict[str, Any]] | None = None,
    genre: str | None = None, master: dict[str, Any] | None = None, partial: bool = False, section: bool = False,
    original: dict[str, Any] | None = None, dry: Callable[[], np.ndarray] | None = None, loose: float | None = None,
    released: bool = False, lead: Callable[[], tuple[float, dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Ascolta `audio` (float32, 48 kHz, stereo). `beats` e ogni altro tempo partono dall'inizio di `audio`.

    `start`: dove comincia `audio` nel brano (per dire il momento giusto). `tracks`: elenco di
    `{id,name,role,audio,notes?,clips?}`, con `audio` array o funzione. `partial`: si ascoltano solo
    alcune tracce, quindi niente giudizi sul mix. `genre`: curva del timbro (vedi `listen_bands`).
    `original`: `hear` renders the imported recording over the same stretch and its vocals alone; what was already so there is no fault. The rest is in `listen_project._original`.
    `lead`: the seconds before the stretch and each track over them.
    `dry`: renders the mix without the limiter; `loose`: the master volume, if it is enough to add up the tracks instead.
    `released`: made of pieces of records.
    """
    a = as_stereo(audio)
    length = len(a) / SAMPLE_RATE
    key = key if key and theory.parse_key(key) else None
    if downbeats is None and beats is None and bpm and start is not None:
        bar = 240.0 / bpm
        downbeats = [i * bar - start for i in range(int((start + length) / bar) + 2)]
    clock = Clock(start or 0.0, length, list(downbeats or []))
    found = Findings(clock, master)
    if length < 0.5 or float(np.abs(a).max()) < 1e-3:
        found.add("alto", "empty", lang.t("Nothing can be heard: this part is empty or muted."),  # it
                  lang.t("Check mute, solo and volumes (track.update), and that there are clips there"))
        return {"metrics": {"lufs": None, "truePeakDb": None, "durationS": _r(length)}, "findings": found.done(), "images": {}}

    workers = max(3, paths.threads())      # in Plak's worker `threads` is 1, and rendering twenty tracks one by one took minutes
    mono = meter.mono(a)
    with ThreadPoolExecutor(workers, thread_name_prefix="listen") as pool:
        level = pool.submit(meter.loudness, a)
        peak = pool.submit(meter.true_peak, a)
        wide = pool.submit(meter.stereo, a)
        spec = pool.submit(bands.spectrum, mono)
        clipped = pool.submit(faults.clipping, a)
        ticks = pool.submit(faults.clicks, a)
        gaps = pool.submit(faults.silences, a)
        small = pool.submit(soxr.resample, mono, SAMPLE_RATE, 24_000, "HQ")
        ref = None
        if reference is not None and len(reference) >= SAMPLE_RATE:
            b = as_stereo(reference)
            ref = (pool.submit(meter.loudness, b), pool.submit(meter.true_peak, b), pool.submit(bands.spectrum, meter.mono(b)))

        before = pool.submit(_before, original) if original and not partial else None

        level, (tp, tp_at), wide, spec = level.result(), peak.result(), wide.result(), spec.result()
        (clip_count, clip_first), click_times, gaps = clipped.result(), ticks.result(), gaps.result()
        mono24 = small.result()

        # the limiter leaves no trace in the mix but a peak that stops at the ceiling: how much it takes away is heard without it
        ceiling = (master or {}).get("ceilingDb", -1.0)
        limited = dry is not None and not partial and tp is not None and tp > ceiling - 0.4

        # per ogni scatto, la traccia che salta di più proprio lì
        jumps: dict[float, float] = {}
        owners: dict[float, str] = {}

        lock = Lock()

        def probe(source: dict[str, Any], x: np.ndarray) -> None:
            for t in click_times[:20]:
                at = int(t * SAMPLE_RATE)
                near = x[max(0, at - 4):at + 4]
                value = float(np.abs(np.diff(near, 2, axis=0)).max()) if len(near) > 2 else 0.0
                with lock:
                    if value > max(0.04, jumps.get(t, 0.0)):
                        jumps[t], owners[t] = value, str(source.get("id") or source.get("name"))

        parts = per_track.analyse_all(tracks or [], pool, probe if click_times else None)
        lines = timing.grid(beats, bpm, start, length)
        mix_attacks = pool.submit(timing.attack_times, mono24)
        pitched = [t.chroma for t in parts if t.chroma is not None]
        chroma = sum(c[:, :min(x.shape[1] for x in pitched)] for c in pitched) if pitched else harmony.chroma(mono24)
        mix_time = timing.measure(mix_attacks.result(), lines) if lines is not None else None
        untouched = before is not None and before.result() is SAME
        before = None if before is None or untouched else before.result()
        eaten = None
        if limited:      # rendering it all again costs as much as the mix: only if the tracks add up to more than what comes out
            rough = _eaten(meter.from_steps(voice.total(parts, max(len(t.steps) for t in parts))), level, loose) if loose is not None and parts else None
            eaten = rough if rough and rough[0] < 1 else _eaten(meter.loudness(as_stereo(dry())), level)

    levels, full = bands.shape(spec)
    if untouched and level.integrated is not None:
        n = max((len(t.steps) for t in parts), default=0)
        before = Before(level.integrated, bands.third_octaves(spec), full, voice.total([t for t in parts if t.role == "vocals"], n), voice.total([t for t in parts if t.role != "vocals"], n))

    # il crepitio del vinile e la pioggia sono fatti di scatti: non sono difetti
    noise = {str(t.get("id") or t.get("name")) for t in tracks or [] if t.get("role") == "fx"}
    if noise and click_times:
        wanted = [t for t in click_times[:20] if owners.get(t) in noise]
        click_times = [t for t in click_times if t not in wanted] if len(wanted) < 0.8 * min(20, len(click_times)) else []

    solo = partial or len(parts) == 1
    chosen = bands.genre_of(genre)
    off = bands.deviations(levels, bands.curve(chosen))
    rms = float(np.sqrt(np.mean(np.square(a, dtype=np.float64))))
    sample_peak = float(np.abs(a).max())
    crest = 20 * np.log10(sample_peak / rms) if rms > 0 else None
    plr = tp - level.integrated if tp is not None and level.integrated is not None else None
    dc = faults.dc_offset(a)

    # lufs e truePeakDb per primi: la dashboard prende il primo numero che ha quel nome
    metrics: dict[str, Any] = {
        "lufs": _r(level.integrated, 2), "truePeakDb": _r(tp, 2), "lufsShortMax": _r(level.short_max),
        "lra": _r(level.lra), "crestDb": _r(crest), "plr": _r(plr), "durationS": _r(length),
        "correlation": _r(wide.correlation, 2), "bassMonoLossDb": _r(wide.bass_mono_loss_db),
        "clippedSamples": clip_count, "clicks": len(click_times), "dc": _r(dc, 4),
        "silences": [[_r(x + clock.start), _r(y + clock.start)] for x, y in gaps],
        "curve": bands.ENGLISH.get(chosen, chosen), "bandsVsCurveDb": _english(off),
    }

    found.clipping(clip_count, clip_first)
    found.true_peak(tp, tp_at)
    if not solo:
        found.loudness(level.integrated, plr, section, eaten, before.lufs if before else None, released)
    found.dc(dc)
    by_id = {t.id: t for t in parts}
    found.clicks(click_times, beats, {t: by_id[i] for t, i in owners.items() if i in by_id})
    for track, times, size in _hidden(parts, click_times):
        found.ticks(track, times, size)
    if not solo:
        found.silences(gaps)
    found.stereo(wide.correlation, wide.bass_mono_loss_db, wide.bass_share_db, wide.bass_worst, parts)

    comparable = False
    if ref:
        other_level, (other_peak, _), other_spec = ref[0].result(), ref[1].result(), ref[2].result()
        other_levels, other_full = bands.shape(other_spec)
        delta = bands.deviations(levels, other_levels)
        # uno strumento da solo non fa da modello a un mix: differenze enormi vogliono dire materiale diverso
        comparable = other_full and max(abs(v) for k, v in delta.items() if k != "sub") <= 18
        d_lufs = (level.integrated - other_level.integrated
                  if level.integrated is not None and other_level.integrated is not None else None)
        metrics["reference"] = {"lufs": _r(other_level.integrated, 2), "deltaLufs": _r(d_lufs),
                                "truePeakDb": _r(other_peak, 2), "lra": _r(other_level.lra), "bandsDeltaDb": _english(delta),
                                "comparable": comparable}
        if comparable and not partial:
            found.against(d_lufs, delta)
    if not comparable and full and not solo and length >= 8:
        found.balance(off, chosen, not parts or any(t.role in ("mix", "vocals", *per_track.DRUMS) for t in parts),
                      bands.deviations(before.levels, bands.curve(chosen)) if before and before.full else None, released,
                      bands.rise(bands.third_octaves(spec), before.levels, ((master or {}).get("gainDb") or 0.0) - (eaten[0] if eaten else 0.0)) if before else None, bool((original or {}).get("lacking")))

    if mix_time:
        metrics["grid"] = {"onsetsOnGridPct": round(mix_time.on_grid * 100), "offsetMs": _r(mix_time.offset_ms)}
    if key:
        prof = harmony.profile(chroma)
        if prof is not None:
            metrics["inKeyPct"] = round(harmony.in_scale(prof, key) * 100)

    if parts:
        names: dict[str, int] = {}
        rows = {}
        for t in parts:
            names[t.name] = names.get(t.name, 0) + 1
            label = t.name if names[t.name] == 1 else f"{t.name} {names[t.name]}"
            volume = "silent" if t.lufs is None else f"{t.lufs:.1f} LUFS"
            rows[label] = f"{volume}, peak {t.peak_db:.1f} dB, mostly {per_track.dominant(t)}"
        metrics["tracks"] = rows
        masks = per_track.masking(parts)
        metrics["masking"] = [f"{m.by.name} covers {m.target.name} {per_track.band_name(m.low, m.high)} {m.share:.0%}"
                              for m in masks[:4]]
        found.sibilance(parts)
        found.masking(masks)
        if not solo:
            _voices(found, metrics, parts, before, sections or [], section, untouched, original or {}, lead)
        if lines is not None:
            out, likely = _out_of_time(parts, lines, clock)
            found.late(out, by_id, section)
            found.timing([(t, ms) for t, ms in _late(parts, lines) if t.id not in {f.id for f in out} and (t.place is not None or likely(t, ms))])
        away = _disagree(found, parts, length, key, chords or [], 60 / bpm if bpm else 0.0)
        if key:
            alone = [replace(t, notes=[n for n in t.notes if not any(a - 0.05 <= n["start"] < b for o in away if o.track is t for a, b in o.spans)]) if t.notes else t for t in parts]
            found.wrong_key([t for t in alone if t.id not in {o.track.id for o in away if t.notes is None}], key, chords or [], chosen)
            found.clashes(harmony.clashes([t.info() for t in alone], key, chords or []))

    lanes = [("Mix", "" if level.integrated is None else f"{level.integrated:.1f} LUFS", per_track.wave(a))]
    lanes += [(t.name, "silent" if t.lufs is None else f"{t.lufs:.1f} LUFS", t.wave) for t in parts]
    marks = [*click_times[:20], *([clip_first] if clip_count else [])]
    pictures = images.render(mono, lanes, chroma, clock, sections or [], chords or [], key, marks)
    findings = found.done()
    if found.left:
        metrics["notListed"] = found.left
    return {"metrics": metrics, "findings": findings, "images": pictures}


def _hidden(parts: list[per_track.Track], heard: list[float]) -> list[tuple[per_track.Track, list[float], float]]:
    """Clicks of the single tracks that the mix does not give away. A stem has those of its recording; a singer has consonants, so there only the edges of the clips count."""
    out = []
    for track in parts:
        times = [float(x) for x in track.ticks[:, 0] if not any(abs(x - y) < 0.01 for y in heard)]
        if track.role == "vocals":
            times = [x for x in times if any(abs(x - c[edge]) < 0.02 for c in track.clips for edge in ("start", "end"))]
        # so many are the sound itself: vinyl, a glitch
        if times and not track.settled and len(times) <= max(3, len(track.steps) / 100):
            out.append((track, times, float(track.ticks[:, 1].max())))
    return out


def _disagree(found: Findings, parts: list[per_track.Track], length: float, key: str | None, chords: list[dict[str, Any]], beat: float) -> list[tuning.Off]:
    """Who is out of tune, then who plays wrong notes for a while. Returns the latter."""
    song = tuning.gather(parts, found.clock.downbeats, length)
    if song is None:
        return []
    found.untuned(tuning.untuned(song))
    # two parts written as notes: `clashes` says which note against which
    wrong = [] if key and len(song.tracks) == 2 and all(t.notes for t in song.tracks) else tuning.wrong_notes(song, key, chords, beat)
    # out of key from beginning to end: a stretch of it would be half a fix
    wrong = [o for o in wrong if o.always or not key or o.track.notes or not found.elsewhere(o.track, key)]
    found.wrong_notes(wrong)
    return wrong


@dataclass
class Before:
    """The recording the song was imported from, over the same stretch."""
    lufs: float | None
    levels: np.ndarray            # third octaves, dB
    full: bool
    voice: np.ndarray | None      # K-weighted energy every 100 ms: the vocals, and all the rest
    rest: np.ndarray | None
    bed: np.ndarray | None = None     # the rest again, following the backing of now and not the vocals; NaN where nobody knows. None: `rest`


SAME = "same"


def _before(original: dict[str, Any]) -> Before | str | None:
    if known := per_track.recall(original.get("kept")):
        return Before(**{f: known.get(f) for f in ("lufs", "levels", "full", "voice", "rest", "bed")})
    if (heard := original["hear"]()) is None:
        return SAME
    sung, rest = _split(*heard, warped := bool(original.get("warped")))
    other = original["bed"]() if original.get("bed") else heard
    whole = as_stereo(original["tone"]() if original.get("tone") else other[0])
    if original.get("at") and not original.get("tone"):      # the silence where nobody knows would lower the average
        whole = np.concatenate([whole[max(0, round(a * SAMPLE_RATE)):max(0, round(b * SAMPLE_RATE))] for a, b in original["at"]])
    level = meter.loudness(whole)
    if level.integrated is None:
        return None
    spec = bands.spectrum(meter.mono(whole))
    found = Before(level.integrated, bands.third_octaves(spec), bands.shape(spec)[1], sung, rest,
                   None if rest is None else _only(_split(*other, warped)[1] if other is not heard else rest, original.get("at")))
    per_track.keep(original.get("kept"), vars(found))
    return found


def _split(whole: np.ndarray, voice: np.ndarray | None, warped: bool = False) -> tuple[np.ndarray | None, np.ndarray | None]:
    """K-weighted energy of the vocals and of all the rest. `warped`: stretched or transposed apart, the two waveforms no longer subtract."""
    if voice is None:
        return None, None
    whole, voice = as_stereo(whole), as_stereo(voice)
    sung = meter.loudness(voice).steps
    return sung, np.maximum(meter.loudness(whole).steps - sung, 0) if warped else meter.loudness(whole - voice).steps


def _only(steps: np.ndarray, at: list[tuple[float, float]] | None) -> np.ndarray:
    """`steps` in the stretches `at` (None: everywhere), NaN elsewhere."""
    out = steps if at is None else np.full(len(steps), np.nan)
    for a, b in at or []:
        i, j = max(0, round(a * 10)), max(0, round(b * 10))
        out[i:j] = steps[i:j]
    return out


def _eaten(free: meter.Loudness, now: meter.Loudness, gain: float = 0.0) -> tuple[float, float]:
    """(dB the limiter takes from the song, dB in the 3 s where it takes the most). `gain`: what `free` still lacks."""
    if free.integrated is None or now.integrated is None:
        return 0.0, 0.0
    n = min(len(free.short_term), len(now.short_term))
    worst = float((free.short_term[:n] + gain - now.short_term[:n])[now.short_term[:n] > now.integrated - 10].max(initial=0.0)) if n else 0.0
    all_in_all = free.integrated + gain - now.integrated
    return all_in_all, max(worst, all_in_all)


def _voices(found: Findings, metrics: dict[str, Any], parts: list[per_track.Track], before: Before | None,
            sections: list[dict[str, Any]], section: bool, untouched: bool, original: dict[str, Any], lead: Callable[[], tuple[float, dict[str, Any]]] | None) -> None:
    sung = [t for t in parts if t.role == "vocals" and t.lufs is not None]
    rest = [t for t in parts if t.role != "vocals" and t.lufs is not None]
    n = max(len(t.steps) for t in parts)
    if sung and rest:
        now = voice.balance(voice.total(sung, n), voice.total(rest, n))
        then = voice.balance(before.voice, before.rest) if before and before.voice is not None else None
        if then is not None and "known" in original:
            then = voice.comparable(then, sung, original["known"], n)
        rows = voice.by_section(now, then, sections, n / 10)
        metrics["vocals"] = [{"section": r["label"], "start": _r(r["start"] + found.clock.start), "db": _r(r["db"]), "worstDb": _r(r["worst"]),
                              "worstAt": _r(r["at"] + found.clock.start), "originalDb": None if untouched else _r(r["original"])} for r in rows]
        found.covered(voice.covered(now, then, rest))
    if rest:
        beats = np.diff(found.clock.downbeats)
        bar = float(np.median(beats)) if len(beats) else 2.0
        then, early = (before.rest if before.bed is None else before.bed) if before else None, 0
        if lead and voice.opens_low(rest, n):
            seconds, heard = lead()
            early = int(seconds * 10)
            longer = lambda t: replace(t, steps=np.concatenate([_steps(heard.get(t.id), early), t.steps]))
            parts, n = [longer(t) for t in parts], n + early
            sung, rest = [t for t in parts if t.role == "vocals"], [t for t in parts if t.role != "vocals"]
            if untouched:
                then = voice.total(rest, n)
            elif then is not None:
                whole, alone, at = original["before"](found.clock.start - seconds) if "before" in original else (None, None, [])
                bed = _split(whole, alone, bool(original.get("warped")))[1]
                then = np.concatenate([_only(_steps(None, early) if bed is None else _fit(bed, early), at), then])
        holes = voice.holes(rest, sung, n, bar, then, not section)
        found.holes([replace(h, start=h.start - early / 10, end=h.end - early / 10) for h in holes if h.end > early / 10 + 1], bar)


def _fit(steps: np.ndarray, n: int) -> np.ndarray:
    return np.concatenate([np.zeros(max(0, n - len(steps))), steps[len(steps) - min(n, len(steps)):]])


def _steps(audio: np.ndarray | None, n: int) -> np.ndarray:
    return np.zeros(n) if audio is None else _fit(meter.loudness(as_stereo(audio)).steps, n)


def _out_of_time(parts: list[per_track.Track], lines: np.ndarray, clock: Clock) -> tuple[list[late.Late], Callable[[per_track.Track, float], bool]]:
    """The parts out of time by what the ear notices, and whether a part may be off by so many ms."""
    beats, bars = lines[::4], np.asarray(clock.downbeats, float)
    if len(beats) < 8:
        return [], lambda track, ms: True
    beat = float(np.median(np.diff(beats)))
    per_bar = max(1, round(float(np.median(np.diff(bars))) / beat)) if len(bars) > 1 else 4
    first = float(bars[0]) if len(bars) else 0.0
    heard = {t.id: late.Part(t.id, t.role, t.hits, t.played, t.apart, t.chroma, t.energy) for t in parts if t.lufs is not None and t.role not in per_track.UNTIMED}
    return late.find(heard.values(), beats, first, per_bar, clock.length), lambda track, ms: track.id not in heard or late.likely(heard[track.id], [*heard.values()], beats, first, ms)


def _off(place: float, step: float) -> float:
    """How far from its recording a stem is by mistake, ms: a shift by whole sixteenths is a choice."""
    beside = (place + step / 2) % step - step / 2
    if abs(beside) < 25:
        return 0.0
    return place if abs(place) <= 90 else beside if abs(beside) < 0.38 * step else 0.0


def _late(parts: list[per_track.Track], lines: np.ndarray) -> list[tuple[per_track.Track, float]]:
    """Tracce spostate in modo costante, dalla griglia e anche dalle altre (sennò è la griglia a essere spostata)."""
    step = float(np.median(np.diff(lines))) * 1000
    # a stem and its recording: the clips say how far apart they are, and a bass that attacks slowly was already like that
    measured = [(t, m) for t in parts if len(t.attacks) and (m := timing.measure(t.attacks, lines))]
    # unless it was moved to bring its attacks onto the grid
    fine = {t.id for t, m in measured if m.consistent >= 0.5 and abs(m.offset_ms) < 25}
    out = [(t, ms) for t in parts if t.place is not None and t.lufs is not None and t.id not in fine and (ms := _off(t.place, step))]
    for track, m in measured:
        if track.place is not None:
            continue
        peers = [(t, o) for t, o in measured if t is not track and o.consistent >= 0.6]
        # il basso non fa da metro se c'è di meglio: il suo attacco si legge in ritardo di una decina di ms
        others = [o.offset_ms for t, o in peers if t.role != "bass"] or [o.offset_ms for _, o in peers]
        relative = m.offset_ms - float(np.median(others)) if others else m.offset_ms
        limit = (30 if others else 40) + (15 if track.role == "bass" else 0)     # le note basse attaccano più piano
        if m.count >= 16 and m.consistent >= 0.7 and limit <= abs(relative) and limit <= abs(m.offset_ms) < 0.38 * m.step_ms:
            out.append((track, relative))
    return sorted(out, key=lambda x: -abs(x[1]))
