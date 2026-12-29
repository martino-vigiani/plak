"""The songs the benchmark works on. They are written here, note by note, so the right answer is always known and nothing belongs to anyone.

`build(key, home)` puts a song in a Plak home. It looks like a song that Plak has separated: audio tracks, beats, chords, sections and the words already read."""
from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

SR = 48_000
SONGS: dict[str, Callable[[], dict[str, Any]]] = {}


def song(fn: Callable[[], dict[str, Any]]) -> Callable[[], dict[str, Any]]:
    SONGS[fn.__name__] = fn
    return fn


# --- small tools for writing songs --------------------------------------------------------

def play(instrument: str, notes: list[tuple[float, float, int, float]], seconds: float) -> np.ndarray:
    """notes: (start, length, MIDI pitch, velocity), in seconds. Exactly `seconds` long."""
    from plak.core.models import Note
    from plak.instruments.render import render_notes

    x = render_notes(instrument, [Note(start=s, duration=d, pitch=p, velocity=v) for s, d, p, v in notes], seconds)
    return fit(x, seconds)


def fit(x: np.ndarray, seconds: float) -> np.ndarray:
    n = round(seconds * SR)
    out = np.zeros((n, 2), np.float32)
    x = x[:n]
    out[:len(x)] = x
    return out


def level(x: np.ndarray, db: float) -> np.ndarray:
    """Brings the parts that are not silent to `db` RMS."""
    loud = np.abs(x).max(1) > 1e-3
    now = np.sqrt(np.mean(x[loud] ** 2)) if loud.any() else 1.0
    return np.clip(x * 10 ** (db / 20) / now, -0.98, 0.98).astype(np.float32)


def spoken(lines: list[tuple[float, str]], seconds: float, voice: str = "Alice", rate: int = 185, semitones: float = 0.0) -> tuple[np.ndarray, list[dict[str, Any]], list[list[int]]]:
    """A voice saying `lines` (start, text), written to a file by macOS without playing. Returns audio, words with their times, lines."""
    import soundfile as sf
    import soxr

    out, words, rows = np.zeros((round(seconds * SR), 2), np.float32), [], []
    with tempfile.TemporaryDirectory() as tmp:
        for i, (at, text) in enumerate(lines):
            f = Path(tmp) / f"{i}.wav"
            subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", str(f), "--data-format=LEF32@44100", text], check=True, timeout=120)
            x, sr = sf.read(f, dtype="float32")
            x = soxr.resample(x, sr * 2 ** (semitones / 12), SR)
            loud = np.flatnonzero(np.abs(x) > 0.01)
            x = x[loud[0]:loud[-1]]
            a = round(at * SR)
            x = x[:len(out) - a]
            out[a:a + len(x)] += x[:, None]
            parts, first = text.split(), len(words)
            size = np.cumsum([0] + [len(p) + 1 for p in parts]) / sum(len(p) + 1 for p in parts) * len(x) / SR
            words += [{"start": round(at + float(size[k]), 3), "end": round(at + float(size[k + 1]) - 0.03, 3), "text": p, "sure": 0.95} for k, p in enumerate(parts)]
            rows.append([first, len(words) - 1])
    return out, words, rows


def drums(bars: int, beat: float, pattern: dict[int, str], fills: dict[int, dict[int, str]] | None = None, silent: set[int] = frozenset()) -> list[tuple[float, float, int, float]]:
    """pattern: MIDI pitch -> 16 marks a bar, “x” loud, “o” soft, “.” nothing."""
    out = []
    for b in range(bars):
        if b in silent:
            continue
        for pitch, row in {**pattern, **((fills or {}).get(b) or {})}.items():
            out += [((b * 4 + k / 4) * beat, beat / 5, pitch, 0.95 if c == "x" else 0.5) for k, c in enumerate(row) if c in "xo"]
    return out


def track(name: str, role: str, audio: np.ndarray, **more: Any) -> dict[str, Any]:
    return {"name": name, "role": role, "audio": audio, **more}


def grid(bpm: float, bars: int, chords: list[str], sections: list[tuple[int, int, str]], **more: Any) -> dict[str, Any]:
    beat = 60 / bpm
    return {"bpm": bpm, "beats": [i * beat for i in range(bars * 4)], "downbeats": [i * beat * 4 for i in range(bars)],
            "chords": [{"start": b * 4 * beat, "end": (b + 1) * 4 * beat, "name": chords[b % len(chords)]} for b in range(bars)],
            "sections": [{"start": a * 4 * beat, "end": z * 4 * beat, "label": label} for a, z, label in sections], **more}


# --- the songs ------------------------------------------------------------------------------

@song
def pop() -> dict[str, Any]:
    """100 bpm, A minor, 32 bars (76.8 s): intro 0-4, verse 4-12, chorus 12-20, verse 20-24, chorus 24-32. Healthy mix, vocals with known words."""
    bpm, bars, beat = 100.0, 32, 0.6
    secs = bars * 4 * beat
    prog = [("Am", 45, (57, 60, 64)), ("F", 41, (57, 60, 65)), ("C", 48, (55, 60, 64)), ("G", 43, (55, 59, 62))]
    chorus = {*range(12, 20), *range(24, 32)}
    bass, piano, other = [], [], []
    for b in range(bars):
        t0, (_, root, triad) = b * 4 * beat, prog[b % 4]
        if b >= 4:
            bass += [(t0 + k * beat, beat * 0.9, root, 0.8) for k in ((0, 1, 2, 3) if b in chorus else (0, 2))]
        for k in ((0, 1.5, 2.5) if b in chorus else (0, 2)):
            piano += [(t0 + k * beat, beat * 1.3, p, 0.62) for p in triad]
        if b in chorus:
            other += [(t0, 4 * beat, p + 12, 0.6) for p in triad]
    kit = drums(bars, beat, {36: "x.......x.x.....", 38: "....x.......x...", 42: "x.o.x.o.x.o.x.o."}, silent={0, 1, 2, 3},
                fills={11: {38: "....x.......xxxx"}, 23: {38: "....x.......xxxx"}})
    bar = 4 * beat
    lines = [(4 * bar + 0.3, "cammino da solo per strada"), (6 * bar + 0.3, "la notte mi segue piano"), (8 * bar + 0.3, "ho perso le chiavi di casa"), (10 * bar + 0.3, "e tu sei lontana da me"),  # it
             (12 * bar + 0.2, "portami via da qui"), (14 * bar + 0.2, "dove brucia il mare"), (16 * bar + 0.2, "portami via da qui"), (18 * bar + 0.2, "non voglio tornare"),  # it
             (20 * bar + 0.3, "le luci si spengono tardi"), (22 * bar + 0.3, "la radio non smette mai"),  # it
             (24 * bar + 0.2, "portami via da qui"), (26 * bar + 0.2, "dove brucia il mare"), (28 * bar + 0.2, "portami via da qui"), (30 * bar + 0.2, "non voglio tornare")]  # it
    voice, words, rows = spoken(lines, secs)
    return {**grid(bpm, bars, [c[0] for c in prog], [(0, 4, "Intro"), (4, 12, "Strofa"), (12, 20, "Ritornello"), (20, 24, "Strofa"), (24, 32, "Ritornello")]),  # it
            "name": "Portami via", "key": "A minor", "words": words, "lines": rows,  # it
            "tracks": [track("Voce", "vocals", level(voice, -19)), track("Batteria", "drums", level(play("drums.rock", kit, secs), -20)),  # it
                       track("Basso", "bass", level(play("bass.electric.finger", bass, secs), -21)), track("Piano", "piano", level(play("piano.grand", piano, secs), -25)),  # it
                       track("Altro", "other", level(play("strings.ensemble", other, secs), -28))]}  # it


@song
def empty() -> dict[str, Any]:
    """Nothing in it: 120 bpm, no key."""
    return {"bpm": 120.0, "name": "Nuovo", "key": "", "tracks": []}  # it


# --- putting them in a home -------------------------------------------------------------------

def build(key: str, home: Path) -> str:
    """Runs with PLAK_HOME=home. The project id is always the same for a song: `prj_<key>`."""
    from plak.core.store import store
    from plak.music import lyrics

    data = SONGS[key]()
    for other in data.pop("friends", []):       # songs that live in the same home
        build(other, home)
    pid = f"prj_{key}"
    tracks, words, lines = data.pop("tracks"), data.pop("words", None), data.pop("lines", None)
    name, truth = data.pop("name"), data.pop("truth", {})
    markers = data.pop("markers", [])
    store.create(name, id=pid, markers=markers, **data)
    ops = []
    for tr in tracks:
        if "audio" in tr:
            audio = tr.pop("audio")
            asset = store.add_asset(pid, audio).id
            tr |= {"kind": "audio", "clips": [{"name": tr["name"], "start": 0.0, "duration": len(audio) / SR, "assetId": asset}]}
            if tr["role"] == "vocals" and words and tr.pop("sings", True):
                lyrics.remember(asset, {"version": lyrics.VERSION, "language": "it", "words": words, "lines": lines})  # it
        ops.append({"op": "track.add", "track": tr})
    if ops:
        if any(op["track"]["kind"] == "midi" for op in ops):    # played now, or the untouched song would be silent there
            from plak.core.renderer import Renderer

            store.renderer = Renderer(store)
        store.apply(pid, ops, label="Import", author="sistema", record=False)  # it
        if store.renderer:
            store.renderer.wait(pid)
            store.renderer.close()
            store.flush()       # the file on disk is written later on its own: without this it still says “pending”
    (home / f"{pid}.truth.json").write_text(json.dumps(truth))
    return pid


if __name__ == "__main__":
    import os
    import sys

    from bench.run import load
    from bench.songs import build as put

    load(None)          # the families of cases may bring songs of their own
    print(put(sys.argv[1], Path(os.environ["PLAK_HOME"])))
