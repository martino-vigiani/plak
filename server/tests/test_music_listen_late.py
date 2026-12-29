"""A part out of time for a stretch is found, with the right sign and the move that mends it; every healthy way of playing is left alone."""
from __future__ import annotations

import re

import numpy as np
import pytest
from test_music_listen import SR, codes, heard, one, place, stereo, tone

from plak.core.models import Clip, Note, Project, Track
from plak.mcp import slicing
from plak.music import listen_late as late
from plak.music import listen_project

BPM, BARS = 92.0, 24
BEAT = 60 / BPM
CHORDS = [(50, 57, 62, 65), (46, 53, 58, 62), (53, 57, 60, 65), (48, 55, 60, 64)]
STRUM = (0, 1, 1.5, 2.5, 3, 3.5)


def at(bar: int) -> float:
    """Where a bar begins, counted from 1."""
    return (bar - 1) * 4 * BEAT


def pluck(pitch: float, length: float = 0.5) -> np.ndarray:
    return tone(440 * 2 ** ((pitch - 69) / 12), length, 5, 0.004) * np.exp(-np.arange(int(length * SR)) / SR / 0.18)


def drum(low: float, length: float, seed: int, noise: float) -> np.ndarray:
    t = np.arange(int(length * SR)) / SR
    return (np.sin(2 * np.pi * low * t) + noise * np.random.default_rng(seed).standard_normal(len(t))) * np.exp(-t / length * 4) * np.minimum(1, t / 0.001)


def off(beats: list[float], first: int, last: int, by: float) -> list[float]:
    """Seconds of these beats, those from bar `first` to `last` `by` seconds later."""
    return [b * BEAT + (by if at(first) - 0.03 <= b * BEAT < at(last + 1) - 0.03 else 0.0) for b in beats]


def band(first: int = 0, last: int = 0, by: float = 0.0, who: str = "Chitarra") -> list[dict]:
    seconds, rng = BARS * 4 * BEAT, np.random.default_rng(2)
    beats = lambda pattern: [bar * 4 + k for bar in range(BARS) for k in pattern]

    def play(name: str, role: str, pattern, sound, level: float) -> dict:
        times = off(beats(pattern), first, last, by) if name == who else [b * BEAT for b in beats(pattern)]
        out = np.zeros(int(seconds * SR))
        for b, t in zip(beats(pattern), times):
            out += place(seconds, [max(0.0, t + rng.normal(0, 0.003))], sound(int(b // 4), b % 4))
        return {"id": f"trk_{name}", "name": name, "role": role, "audio": stereo(level * out), "notes": None, "clips": [{"id": f"c_{name}", "start": 0.0, "end": seconds, "offset": 0.0, "transpose": 0.0}]}
    return [play("Batteria", "drums", [k / 2 for k in range(8)], lambda bar, k: drum(55, 0.2, 1, 0.02) if k in (0, 2) else drum(190, 0.15, 2, 0.8) if k in (1, 3) else drum(6000, 0.05, 3, 0.4), 0.3),
            play("Basso", "bass", (0, 1.5, 2, 3), lambda bar, k: pluck(CHORDS[bar % 4][0] - 12, 0.4), 0.3),
            play("Chitarra", "guitar", STRUM, lambda bar, k: sum(pluck(p) for p in CHORDS[bar % 4]), 0.08)]


def listened(tracks: list[dict], start: float = 0.0, **kw) -> dict:
    return heard(sum(t["audio"] for t in tracks).astype(np.float32), tracks, bpm=BPM, start=start, **kw)


def moves(remedy: str) -> list[tuple[float, float, float]]:
    return [tuple(float(x) for x in m) for m in re.findall(r"start=([\d.]+) end=([\d.]+) to=([\d.]+)", remedy)]


@pytest.mark.parametrize("who,first,last,by", [("Chitarra", 9, 16, 0.12), ("Chitarra", 13, 16, -0.1), ("Basso", 9, 16, 0.14)])
def test_a_part_out_of_time_for_a_stretch_is_told_with_its_sign(who, first, last, by):
    f = one(listened(band(first, last, by, who)), "timing")
    assert who in f["message"] and ("ritardo" if by > 0 else "anticipo") in f["message"] and f"battute {first}–{last}" in f["message"]
    assert f["severity"] == "alto" and f"trk_{who}" in f["remedy"] and abs(float(f["remedy"].split()[0]) - abs(1000 * by)) < 12
    (a, b, to), = moves(f["remedy"])
    assert abs(a - to - by) < 0.012 and abs(a - at(first)) < 0.2 and abs(b - at(last + 1)) < 0.2


def test_a_band_in_time_is_left_alone():
    assert "timing" not in codes(listened(band()))


def test_late_from_beginning_to_end_is_told_without_choosing_a_side():
    out = listened(band(1, BARS, 0.12))
    f = one(out, "timing")      # 120 ms late is also 43 ms before the next sixteenth: it used to be “a bit early”
    assert "Chitarra" in f["message"] and "anticipo" not in f["message"] and not f["ops"]
    assert re.search(r"\+1[12]\d ms", f["remedy"]) and re.search(r"-2[01]\d ms", f["remedy"])


def test_a_stretch_out_of_time_that_goes_on_outside_says_so():
    tracks = band(9, 24, 0.12)
    f = one(listened(tracks, section=True), "timing")
    assert "fuori da questo tratto" in f["remedy"]
    assert "fuori da questo tratto" not in one(listened(tracks), "timing")["remedy"]


# --- ways of playing, made of attacks alone -----------------------------------

def attacks(beats, beat: float, by: float = 0.0, seed: int = 0, waver: float = 0.007) -> np.ndarray:
    b = np.array(sorted(x for x in beats if x >= 0), float)
    return np.stack([b * beat + np.random.default_rng(seed).normal(0, waver, len(b)) + by, np.full(len(b), 0.9)], 1)


def rows(pattern, bars, per_bar: int = 4) -> list[float]:
    return [bar * per_bar + k for bar in bars for k in pattern]


VERSE, CHORUS, ALL = [*range(8), *range(16, 24)], [*range(8, 16), *range(24, 32)], range(32)
EIGHTHS, FOUR = [k / 2 for k in range(8)], [0, 1, 2, 3]
WAYS = {
    "a push of a sixteenth": {"keys": rows([0, 2], VERSE) + rows([-0.25, 1.75], CHORUS)},
    "a push of an eighth": {"keys": rows([0, 2], VERSE) + rows([-0.5, 1.5], CHORUS)},
    "after the beat by a sixteenth": {"keys": rows(FOUR, VERSE) + rows([k + 0.25 for k in FOUR], CHORUS)},
    "reggae": {"guitar": rows([k + 0.5 for k in FOUR], ALL)},
    "off the beat in the chorus": {"guitar": rows(FOUR, VERSE) + rows([k + 0.5 for k in FOUR], CHORUS)},
    "swing": {"drums": rows([0, 1, 5 / 3, 2, 3, 11 / 3], ALL), "guitar": rows(FOUR, VERSE) + rows([k + 2 / 3 for k in FOUR], CHORUS), "keys": rows([0, 2], VERSE) + rows([-1 / 3, 5 / 3], CHORUS)},
    "swung sixteenths": {"guitar": rows([0, 0.5, 5 / 6, 1.5, 2, 2.5, 17 / 6, 3.5], ALL), "keys": rows([0, 2], VERSE) + rows([-1 / 6, 11 / 6], CHORUS)},
    "triplets": {"guitar": rows(FOUR, VERSE) + rows([k / 3 for k in range(12)], CHORUS)},
    "clave": {"guitar": rows(FOUR, VERSE) + rows([0, 0.75, 1.5, 2.5, 3], CHORUS)},
    "three against four": {"keys": [k * 0.75 for k in range(168)]},
    "long chords": {"keys": rows([0], range(0, 32, 2))},
    # nobody else plays the swung notes: they are the way the part is played all the same
    **{f"swung chords off the beat, {s:.0%}": {"drums": rows(FOUR, ALL), "bass": rows([0, 2], ALL), "guitar": rows(FOUR, VERSE) + rows([k + s for k in FOUR], CHORUS)} for s in (0.54, 0.6, 0.66)},
    **{f"a push of a swung sixteenth, {s:.0%}": {"keys": rows([0, 2], VERSE) + rows([k + s / 2 for k in (-0.5, 1.5)], CHORUS)} for s in (0.56, 0.6, 0.66)},
    "a push of a triplet": {"keys": rows([0, 2], VERSE) + rows([-1 / 3, 5 / 3], CHORUS)},
}


def song(bpm: float, **other) -> dict[str, np.ndarray]:
    parts = {"drums": rows(EIGHTHS, ALL), "bass": rows([0, 1.5, 2, 3], ALL), "guitar": rows(STRUM, ALL), "keys": rows([0, 2], ALL), **other}
    return {k: attacks(v, 60 / bpm, seed=i) for i, (k, v) in enumerate(parts.items())}


def found(parts: dict[str, np.ndarray], bpm: float, per_bar: int = 4) -> list[late.Late]:
    beat = 60 / bpm
    return late.find([late.Part(k, k, v[np.argsort(v[:, 0])]) for k, v in parts.items()], np.arange(-8, 32 * per_bar + 9) * beat, 0.0, per_bar, 32 * per_bar * beat)


@pytest.mark.parametrize("way", WAYS)
def test_ways_of_playing_are_not_faults(way):
    for bpm in (72, 92, 104, 120, 140, 168):
        assert not found(song(bpm, **WAYS[way]), bpm), bpm


def test_a_waltz_a_laid_back_player_and_a_solo_that_wanders_are_not_faults():
    waltz = {"drums": rows([0, 1, 2], ALL, 3), "bass": rows([0], ALL, 3), "guitar": rows([k / 2 for k in range(6)], ALL, 3), "keys": rows([1, 2], ALL, 3)}
    assert not found({k: attacks(v, 0.5, seed=i) for i, (k, v) in enumerate(waltz.items())}, 120, 3)
    parts = song(96)
    parts["guitar"][:, 0] += 0.04
    parts["bass"][:, 0] += 0.025
    assert not found(parts, 96)
    parts = song(96)
    away = np.random.default_rng(5).normal(0, 0.05, len(parts["guitar"]))
    for i in range(1, len(away)):
        away[i] += 0.8 * away[i - 1]
    parts["guitar"][60:, 0] += away[60:]
    assert not found(parts, 96)


def test_a_few_notes_of_a_flute_are_enough():
    parts = song(108, winds=[8, 9, 11.5, 12, 26, 26.5, 27, 42, 42.5, 43, 58, 58.5, 59, 74, 74.5, 75, 90, 90.5, 91, 106, 106.5, 107, 114, 114.5, 115])
    x = parts["winds"]
    x[(x[:, 0] > 73 * 60 / 108) & (x[:, 0] < 110 * 60 / 108), 0] += 0.17
    f, = found(parts, 108)
    assert f.id == "winds" and abs(f.ms - 170) < 15 and f.other is None


def test_a_whole_rhythm_as_late_as_a_swung_note_is_still_a_fault():
    parts = song(104)
    x = parts["guitar"]
    x[(x[:, 0] > 31.9 * 60 / 104) & (x[:, 0] < 63.9 * 60 / 104), 0] -= 0.115
    f, = found(parts, 104)
    assert f.id == "guitar" and abs(f.ms + 115) < 12


@pytest.mark.parametrize("first,last,by", [(8, 16, 0.12), (8, 32, -0.09), (0, 24, 0.09)])
def test_a_stem_is_late_where_its_clips_are_not_where_it_was_recorded(first, last, by):
    """A bass that attacks 65 ms after the others was recorded so. Out of time for most of the song, the healthy bars are not the ones at fault."""
    beat = 60 / 92
    parts = song(92)
    x = parts["bass"]
    x[:, 0] += 0.065
    marks, whole = np.arange(-8, 137) * beat, [(0.0, 128 * beat, 0.0)]
    stems = lambda clips: [late.Part(k, k, v, apart=clips if k == "bass" else whole) for k, v in parts.items()]
    assert not late.find(stems(whole), marks, 0.0, 4, 128 * beat)
    a, b = first * 4 * beat, last * 4 * beat
    x[(x[:, 0] > a) & (x[:, 0] < b), 0] += by
    middle = (a + b) / 2 + by      # cut in two: it is still one piece to move
    f, = late.find(stems([(0.0, a + by, 0.0), (a + by, middle, by), (middle, b + by, by), (b + by, 128 * beat, 0.0)]), marks, 0.0, 4, 128 * beat)
    assert f.id == "bass" and abs(f.ms - 1000 * by) < 1 and f.spans == [pytest.approx((max(0, a + by), min(128 * beat, b + by)))]
    assert not late.find(stems(whole), marks, 0.0, 4, 128 * beat)      # the clips have the last word


# --- the way it is mended -----------------------------------------------------

def test_the_move_it_proposes_mends_that_stretch_and_nothing_else():
    """The same slicing as `edit_clips` “move”, on a part played from notes."""
    notes = lambda times: [Note(id=f"n{i}", pitch=62, start=t, duration=0.2, velocity=0.7) for i, t in enumerate(times)]
    beats = lambda pattern: [bar * 4 + k for bar in range(BARS) for k in pattern]
    seconds, right = BARS * 4 * BEAT, [b * BEAT for b in beats(STRUM)]
    for by in (0.12, -0.1):
        wrong = off(beats(STRUM), 9, 16, by)
        project = Project(name="Prova", bpm=BPM, duration=seconds, tracks=[
            Track(id="trk_g", name="Chitarra", kind="midi", role="guitar", instrument="guitar.acoustic", clips=[Clip(id="c1", duration=seconds, notes=notes(wrong))]),
            Track(id="trk_d", name="Batteria", kind="midi", role="drums", instrument="drums.standard", clips=[Clip(id="c2", duration=seconds, notes=notes([b * BEAT for b in beats(EIGHTHS)]))])])
        played = [late.Part(t.id, t.role, np.array(listen_project._played(t, 0.0, seconds)), exact=True) for t in project.tracks]
        f, = late.find(played, np.arange(-8, BARS * 4 + 9) * BEAT, 0.0, 4, seconds)
        assert f.id == "trk_g" and abs(f.ms - 1000 * by) < 3
        clips = [c.json_dict() for c in project.tracks[0].clips]
        for a, b in f.spans:
            to = a - f.ms / 1000
            clips = slicing.move(clips, a, b, to)
        now = sorted(c["start"] + n["start"] - c["offset"] for c in clips for n in c["notes"])
        assert len(now) == len(right) and np.abs(np.array(now) - right).max() < 0.005


def test_a_part_late_from_the_first_beat_goes_back_all_the_way():
    f = one(listened(band(1, 8, 0.12)), "timing")
    (a, b, to), = moves(f["remedy"])
    assert to == 0 and abs(a - 0.12) < 0.012 and abs(b - at(9)) < 0.2


def test_notes_are_attacks_as_they_are_written():
    clip = Clip(id="c", start=2.0, offset=1.0, duration=4.0, notes=[Note(id=f"n{i}", pitch=60 + i, start=s, duration=0.5, velocity=0.35) for i, s in enumerate((0.5, 1.0, 1.01, 2.0, 5.5))])
    track = Track(id="t", name="Piano", kind="midi", role="drums", clips=[clip])
    assert listen_project._played(track, 1.0, 9.0) == [(1.0, 0.5), (2.0, 0.5)]
    assert listen_project._played(track.model_copy(update={"kind": "audio"}), 0.0, 9.0) is None
