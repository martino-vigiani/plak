"""Who disagrees with the others for a bar or two: wrong notes, tuning, clicks of one track. Each fault next to a healthy song that must stay without."""
from __future__ import annotations

import numpy as np
import pytest

from plak.core.models import SAMPLE_RATE as SR
from plak.music import listen_tuning as tuning
from plak.music.listen_findings import MOST, Clock, Findings

from test_music_listen import BPM, codes, hat, heard, mix, one, stereo, tone, track

BAR, BARS = 4 * 60 / BPM, 16
CHORDS = [(57, 60, 64), (53, 57, 60), (48, 52, 55), (55, 59, 62)]      # Am F C G
SECONDS = BAR * BARS


def part(notes, level: float = 0.12, harmonics: int = 5) -> np.ndarray:
    """`notes`: (bar, length in bars, MIDI pitch, also between two semitones)."""
    out = np.zeros(int(SECONDS * SR))
    for at, length, pitch in notes:
        x = tone(440 * 2 ** ((pitch - 69) / 12), length * BAR * 0.96, harmonics)
        i = round(at * BAR * SR)
        out[i:i + len(x)] += x[:len(out) - i]
    return stereo(level * out)


def chords(shift: float = 0.0, up: int = 0, where=range(BARS)) -> np.ndarray:
    return part([(b, 1, p + up + (shift if b in where else 0)) for b in range(BARS) for p in CHORDS[b % 4]], 0.07)


def low(shift: float = 0.0, where=range(BARS)) -> np.ndarray:
    return part([(b + k / 2, 0.5, CHORDS[b % 4][0] - 12 + (shift if b in where else 0)) for b in range(BARS) for k in (0, 1)], 0.2)


def tune(where=()) -> np.ndarray:
    return part([(b + k / 4, 0.25, CHORDS[b % 4][(k * 2) % 3] + 12) for b in range(BARS) for k in range(4)], 0.12)


def song(**other) -> list[dict]:
    parts = {"Basso": ("bass", low()), "Piano": ("piano", chords()), "Archi": ("strings", chords(up=12)), "Flauto": ("winds", tune())}
    return [track(name, role, other.get(name, audio)) for name, (role, audio) in parts.items()]


def listened(tracks: list[dict], **kw) -> dict:
    return heard(mix(*tracks), tracks, key="A minor", **kw)


NEW = {"wrongNotes", "outOfTune", "click", "trackKey"}


def test_a_healthy_song_has_none_of_this():
    assert not NEW & set(codes(listened(song())))


@pytest.mark.parametrize("bars", [range(8, 10), range(9, 10)])
def test_a_part_a_semitone_off_for_a_bar_or_two(bars):
    out = listened(song(Basso=low(1, bars)))
    f = one(out, "wrongNotes")
    assert "«Basso»" in f["message"] and f["severity"] == "alto" and out["findings"][0] is f
    assert f["start"] == pytest.approx(bars[0] * BAR, abs=0.1) and f["end"] == pytest.approx((bars[-1] + 1) * BAR, abs=0.1)
    cuts = [o for o in f["ops"] if o["op"] == "clip.split"]
    assert [o["time"] for o in cuts] == pytest.approx([f["start"], f["end"]], abs=0.05)
    moved = [o for o in f["ops"] if "transpose" in o.get("patch", {})]
    assert len(moved) == 1 and moved[0]["clipId"] == cuts[0]["newId"] and moved[0]["patch"]["transpose"] == -1
    assert NEW & set(codes(out)) == {"wrongNotes"}      # nobody else is blamed


def test_a_stretch_in_another_key():
    f = one(listened(song(Archi=chords(3, 12, range(8, 13)))), "wrongNotes")
    assert "«Archi»" in f["message"] and f["start"] == pytest.approx(16, abs=0.1) and "-3" in f["remedy"]


def test_notes_are_moved_one_by_one():
    tracks = song(Piano=chords(1, 0, [6]))
    notes = [{"pitch": p + (b == 6), "start": b * BAR, "end": (b + 0.96) * BAR, "id": f"n{b}_{p}", "clipId": "c1", "shift": 0} for b in range(BARS) for p in CHORDS[b % 4]]
    tracks[1]["notes"] = notes
    f = one(listened(tracks), "wrongNotes")
    assert f["ops"] == [{"op": "notes.edit", "trackId": "trk_Piano", "clipId": "c1", "update": [{"id": f"n6_{p}", "pitch": p} for p in CHORDS[2]]}]


def test_passing_notes_and_tensions_are_not_wrong():
    walk = part([(b + k / 4, 0.25, CHORDS[b % 4][0] - 12 + (0, 4, 7, 11)[k]) for b in range(BARS) for k in range(4)], 0.2)      # the last one leads into the next bar
    sevenths = part([(b, 1, p) for b in range(BARS) for p in (CHORDS[b % 4][2] + 4, CHORDS[b % 4][1] + 14)], 0.06)
    assert not NEW & set(codes(listened(song(Basso=walk, Archi=sevenths))))


SEVENTHS = [(48, 52, 55), (53, 57, 60)]      # C F, and a part that holds only B and E over them


@pytest.mark.parametrize("key", ["C major", None])
@pytest.mark.parametrize("bars", [range(BARS), range(8, 16)])
def test_a_line_of_major_sevenths_is_not_a_semitone_low(key, bars):
    line = part([(b, 1, (71, 76)[b % 2] if b in bars else 72) for b in range(BARS)], 0.12)
    parts = {"Basso": ("bass", part([(b + k / 2, 0.5, (36, 41)[b % 2]) for b in range(BARS) for k in (0, 1)], 0.2)),
             "Piano": ("piano", part([(b, 1, p) for b in range(BARS) for p in SEVENTHS[b % 2]], 0.07)), "Archi": ("strings", line)}
    tracks = [track(n, r, a) for n, (r, a) in parts.items()]
    assert not NEW & set(codes(heard(mix(*tracks), tracks, key=key)))


def test_a_riff_that_comes_back_is_meant():
    riff = part([(b + k / 4, 0.25, 41 if b % 4 == 2 else 40) for b in range(BARS) for k in range(4)], 0.2)      # E E F E under E minor
    still = [(b, 1, p) for b in range(BARS) for p in (52, 55, 59)]
    tracks = [track("Basso", "bass", riff), track("Piano", "piano", part(still, 0.07)), track("Archi", "strings", part([(b, n, p + 12) for b, n, p in still], 0.07))]
    assert not NEW & set(codes(heard(mix(*tracks), tracks, key="E minor")))


def test_a_part_off_wherever_it_plays_is_one_fault_even_with_a_rest():
    pause = chords(1, 12)
    pause[round(6 * BAR * SR):round(9 * BAR * SR)] = 0
    f = one(listened(song(Archi=pause)), "wrongNotes")
    assert "ovunque" in f["message"] and [o["op"] for o in f["ops"]] == ["clip.update"] and f["ops"][0]["patch"]["transpose"] == -1


@pytest.mark.parametrize("cents", [-30, 45])
def test_a_part_out_of_tune(cents):
    out = listened(song(Archi=chords(cents / 100, 12)))
    f = one(out, "outOfTune")
    assert "«Archi»" in f["message"] and NEW & set(codes(out)) == {"outOfTune"}
    assert [o["op"] for o in f["ops"]] == ["clip.update"] and f["ops"][0]["patch"]["transpose"] == pytest.approx(-cents / 100, abs=0.05)


def test_out_of_tune_in_one_section_only():
    f = one(listened(song(Archi=chords(0.4, 12, range(8, 12)))), "outOfTune")
    assert f["start"] == pytest.approx(16, abs=0.1) and f["end"] == pytest.approx(24, abs=0.1)
    assert sum(o["op"] == "clip.split" for o in f["ops"]) == 2


def test_a_song_tuned_elsewhere_and_a_detuned_synth_are_in_tune():
    everywhere = [track(n, r, a) for n, r, a in (("Basso", "bass", low(-0.32)), ("Piano", "piano", chords(-0.32)), ("Archi", "strings", chords(-0.32, 12)))]
    assert not NEW & set(codes(listened(everywhere)))
    wide = (chords(0.2, 12) + chords(-0.2, 12)) / 2
    assert not NEW & set(codes(listened(song(Archi=wide))))


def test_only_what_was_heard_is_mended():
    """The bass is wrong for the whole stretch listened to: the rest of its clip is another matter."""
    tracks = [{**t, "clips": [{"id": "c1", "start": -20.0, "end": 60.0, "transpose": 0.0}]} for t in song(Basso=low(1))]
    f = one(listened(tracks, start=20.0), "wrongNotes")
    assert sum(o["op"] == "clip.split" for o in f["ops"]) == 2 and f["ops"][0]["time"] == pytest.approx(20, abs=0.05)


def test_a_click_the_drums_hide():
    broken = chords()
    at = 9.013
    broken[round(at * SR):round(at * SR) + 60] += np.linspace(0.3, -0.3, 60, dtype=np.float32)[:, None]
    kit = track("Piatti", "hihat", hat(SECONDS, level=0.6) + place_hat(at - 0.02))
    tracks = [*song(Piano=broken), kit]
    f = one(listened(tracks), "click")
    assert "«Piano»" in f["message"] and f["start"] == pytest.approx(at, abs=0.004)
    assert [o["op"] for o in f["ops"]] == ["clip.split", "clip.update", "clip.update"]
    assert "click" not in codes(listened([*song(), kit]))


def place_hat(at: float) -> np.ndarray:
    out = np.zeros(int(SECONDS * SR))
    x = np.random.default_rng(4).standard_normal(int(0.05 * SR)) * 0.5 * np.exp(-np.arange(int(0.05 * SR)) / SR / 0.02)
    out[round(at * SR):round(at * SR) + len(x)] = x
    return stereo(out)


def test_ticks_see_a_cut_note_and_not_an_attack():
    x = chords()
    assert not len(tuning.ticks(x))
    x[round(5.3 * SR):round(5.6 * SR)] = 0
    assert tuning.ticks(x)[0, 0] == pytest.approx(5.3, abs=0.003)


def test_what_does_not_fit_in_the_list_is_told():
    found = Findings(Clock(0.0, 60.0), None)
    for i in range(MOST + 3):
        found.add("medio" if i else "basso", "balance", f"n{i}", "x")  # it
    assert len(found.done()) == MOST and found.left == [f"n{MOST + 1}", f"n{MOST + 2}", "n0"]


def test_a_stretch_that_starts_in_the_middle_of_a_note_has_no_click():
    x = chords()[round(5.3 * SR):]
    x[0] = 0
    assert not len(tuning.ticks(x))


def test_two_fixes_of_the_same_clip_do_not_break_each_other():
    found = Findings(Clock(0.0, 60.0), None)
    cut = [{"op": "clip.split", "trackId": "t", "clipId": "c", "time": 5.0, "newId": "d"}, {"op": "clip.update", "trackId": "t", "clipId": "d", "patch": {"transpose": 1}}]
    found.add("alto", "wrongNotes", "a", "x", ops=cut)  # it
    found.add("medio", "timing", "b", "y", ops=[{"op": "clip.update", "trackId": "t", "clipId": "c", "patch": {"start": 1.0}}])
    found.add("medio", "timing", "c", "z", ops=[{"op": "clip.update", "trackId": "t", "clipId": "other", "patch": {"start": 1.0}}])
    first, second, third = found.done()
    assert first["ops"] == cut and not second["ops"] and "riascolta" in second["remedy"] and third["ops"]


def clicked(*at: float) -> np.ndarray:
    x = chords()
    for t in at:
        x[round(t * SR):round(t * SR) + 60] += np.linspace(0.3, -0.3, 60, dtype=np.float32)[:, None]
    return x


@pytest.mark.parametrize("name, planted, code, starts", [
    ("Basso", low(1, range(8, 10)), "wrongNotes", [0, 16, 20]),
    ("Basso", low(1, [2, 3, 12, 13]), "wrongNotes", [0, 4, 8, 24, 28]),
    ("Archi", chords(0.4, 12, [2, 3, 4, 10, 11, 12]), "outOfTune", [0, 4, 10, 20, 26]),
    ("Piano", clicked(9.013, 21.013), "click", [0, 9.013, 21.013]),
])
def test_one_fix_mends_every_place(name, planted, code, starts, tmp_path, monkeypatch):
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    from plak.core import mixdown
    from plak.core.store import Store
    from plak.music import listen, listen_project

    store = Store()
    monkeypatch.setattr(mixdown, "store", store)
    p = store.create("Prova", bpm=BPM, key="A minor")
    ops = []
    for t in song(**{name: planted}):
        asset = store.add_asset(p.id, t["audio"])
        ops.append({"op": "track.add", "track": {"id": t["id"], "name": t["name"], "kind": "audio", "role": t["role"], "clips": [{"assetId": asset.id, "start": 0, "duration": asset.duration}]}})
    p = store.apply(p.id, ops, label="x", author="sistema")
    out = listen.report(mixdown.render(p), bpm=BPM, key=p.key, **listen_project.context(p, 0, p.duration, None, mixdown.render))
    p = store.apply(p.id, one(out, code)["ops"], label="x", author="claude")
    clips = next(t for t in p.tracks if t.name == name).clips
    assert [c.start for c in clips] == pytest.approx(starts, abs=0.06) and all(c.offset == pytest.approx(c.start) for c in clips)
    if code == "click":
        assert all(c.fade_in and c.fade_out for c in clips[1:-1]) and not clips[-1].fade_out
    else:
        assert [round(c.transpose, 1) for c in clips] == [(0, -1.0 if code == "wrongNotes" else -0.4)[i % 2] for i in range(len(clips))]
