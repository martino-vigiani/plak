"""The critic of written parts: quiet on good ones, precise on real slips. And the accents of notes written without any."""
import copy

import pytest

from plak.core.models import Note
from plak.music import accents, critic, patterns

SONG = {"bpm": 120, "key": "A minor", "timeSignature": [4, 4], "tracks": [],
        "chords": [{"name": c, "start": i * 2.0, "end": i * 2.0 + 2.0} for i, c in enumerate(["Am", "F", "C", "G"] * 2)]}
PIANO, FLUTE = {"id": "p", "name": "Piano", "role": "piano", "instrument": "piano.grand"}, {"id": "f", "name": "Flute", "role": "winds", "instrument": "winds.flute"}
TUNE = [(69, 1), (71, 1), (72, 2), (72, 1), (69, 1), (65, 2), (67, 1), (69, 1), (67, 2), (71, 1), (69, 1), (67, 2),
        (69, 1), (71, 1), (72, 2), (72, 1), (74, 1), (77, 2), (76, 1), (74, 1), (72, 2), (71, 1), (69, 1), (71, 2)]


def notes(*rows, bpm=120):
    """(start, length) in beats."""
    return [{"pitch": p, "start": a * 60 / bpm, "duration": d * 60 / bpm, "velocity": .8} for p, a, d in rows]


def line(tune):
    at, out = 0, []
    for p, d in tune:
        out.append((p, at, d))
        at += d
    return notes(*out)


def chords(*shapes):
    return notes(*((p, i * 4, 4) for i, shape in enumerate(shapes) for p in shape))


def test_a_good_tune_and_good_chords_get_no_remark():
    assert critic.review(SONG, FLUTE, line(TUNE), low=60, high=96) == []
    led = chords((57, 60, 64), (57, 60, 65), (55, 60, 64), (55, 59, 62), (57, 60, 64), (57, 60, 65), (55, 60, 64), (55, 59, 62))
    assert critic.review(SONG, PIANO, led) == []


@pytest.mark.parametrize("genre", ["pop", "rock", "funk", "trap", "drill", "techno", "house", "jazz", "boombap"])
def test_quiet_on_what_plak_composes(genre):
    said = parts = 0
    for seed in range(4):
        beat = patterns.make(genre, bars=16, seed=seed)
        song = {"bpm": beat.bpm, "key": beat.key, "timeSignature": [4, 4], "chords": [c.json_dict() for c in beat.chords], "tracks": [{"instrument": x.instrument} for x in beat.tracks]}
        made = [({"id": x.id, "name": x.name, "role": x.role, "instrument": x.instrument}, [n.json_dict() for n in x.notes()]) for x in beat.tracks if x.role != "fx"]
        for track, own in made:
            parts += 1
            said += bool(critic.review(song, track, sorted(own, key=lambda n: n["start"]), [(t, n) for t, n in made if t is not track and critic.kind(t, n) != "drums"]))
    assert said <= 0.08 * parts


def test_wrong_note_says_which_and_where():
    bad = line(TUNE)
    bad[5]["pitch"] = 66        # F# held over F, in A minor… and a raised sixth is allowed there: the chord says no
    bad[10]["pitch"], bad[11]["pitch"] = 69, 68
    bad[2]["pitch"] = 73
    (first, *_) = critic.review(SONG, FLUTE, bad)
    assert "Off the key (A minor)" in first and "C#5 at bar 1.3" in first


def test_semitone_against_another_part():
    pad = ({"id": "o", "name": "Organ", "role": "keys", "instrument": "organ.church.principals"}, notes((71, 0, 4), (71, 16, 4)))
    said = critic.review(SONG, PIANO, notes((60, 0, 4), (64, 0, 4), (72, 0, 4), (60, 16, 4), (64, 16, 4), (72, 16, 4)), [pad])
    assert "“Organ” for 2.0 s" in said[0] and "C5 against B4 at bar 1" in said[0]


def test_chords_that_slide_as_a_block():
    block = chords(*[(57, 60, 64), (53, 57, 60), (60, 64, 67), (55, 59, 62)] * 2)
    assert any("slide the whole hand" in x for x in critic.review(SONG, PIANO, block))
    assert not critic.review(SONG, {**PIANO, "instrument": "guitar.electric.distortion"}, block)            # how a guitar plays
    assert not critic.review({**SONG, "tracks": [{"instrument": "drums.trap"}]}, PIANO, block)              # and trap keys too


def test_low_thirds_range_holes_and_leaps():
    assert any("mud" in x for x in critic.review(SONG, PIANO, chords((33, 36, 40), (41, 45, 48), (36, 40, 43), (31, 35, 38))))
    assert "outside the instrument" in critic.review(SONG, FLUTE, line([(p - 12, d) for p, d in TUNE]), low=60, high=96)[0]
    gap = notes(*((p, a, 4) for a in (0, 4, 8, 16, 20, 24) for p in (57, 60, 64)))
    assert any("silent for 4 beats from bar 4" in x for x in critic.review({**SONG, "key": ""}, PIANO, gap))
    jumpy = line([(p, 1) for p in (69, 81, 72, 84, 65, 77, 67, 79, 64, 76, 71, 83, 62, 74, 69, 81)])
    assert any("leaps" in x for x in critic.review(SONG, FLUTE, jumpy))


def test_copied_bars_only_where_they_are_a_weakness():
    bar = [(36, 0, .5), (42, 0, .5), (42, 1, .5), (38, 1, .5), (36, 2, .5), (42, 2, .5), (42, 3, .5), (38, 3, .5)]
    beat = notes(*((p, a + 4 * i, d) for i in range(8) for p, a, d in bar))
    kit = {"id": "d", "name": "Drums", "role": "drums", "instrument": "drums.standard"}
    assert "copied 8 times" in critic.review(SONG, kit, beat)[0]
    assert not critic.review(SONG, {**kit, "instrument": "drums.house"}, beat)
    varied = copy.deepcopy(beat)
    for i in (3, 7):
        varied += notes((45, 4 * i + 3.5, .5))
    assert not critic.review(SONG, kit, sorted(varied, key=lambda n: n["start"]))


def test_never_more_than_three():
    awful = line([(p + (i % 3 == 0), 1) for i, p in enumerate((45, 81, 52, 90, 41, 77, 43, 79, 40, 76, 47, 83, 38, 74, 45, 82))])
    assert len(critic.review(SONG, FLUTE, awful, low=60, high=96)) <= critic.MOST


def flat(*rows):
    return [Note(pitch=p, start=a, duration=.4, velocity=.8) for p, a in rows]


def test_accents_only_where_nobody_wrote_any():
    hats = accents.drums(flat(*((42, i / 4) for i in range(16)), (36, 0)), lambda s: s)
    row = [n.velocity for n in hats if n.pitch == 42]
    assert min(row[::4]) > max(row[1::4]) and sum(row) / 16 == pytest.approx(.8, abs=.03)
    assert next(n for n in hats if n.pitch == 36).velocity == .8
    tune = flat(*((60 + i % 5, i / 2) for i in range(16)))
    shaped = accents.pitched(tune, lambda s: s, 4, "piano.grand")
    assert shaped[0].velocity > shaped[1].velocity and [n.start for n in shaped] == [n.start for n in tune]
    assert accents.pitched(tune, lambda s: s, 4, "organ.church.plenum") == tune
    written = [n.model_copy(update={"velocity": .5 + .02 * i}) for i, n in enumerate(tune)]
    assert accents.pitched(written, lambda s: s, 4, "piano.grand") == written


def test_a_marimba_tune_is_not_the_drums():
    """Tuned percussion was filed as drums, and set as low as a shaker."""
    from plak.mcp import instruments, levels

    notes = [{"start": i * 0.5, "duration": 0.4, "pitch": 72 + i % 5, "velocity": 0.7} for i in range(8)]
    for ident, role, seat in (("perc.marimba", "keys", "line"), ("perc.woodblock", "drums", "small"), ("drums.percussion", "drums", "small")):
        assert instruments.role({"id": ident}) == role
        assert levels._seat({"kind": "midi", "instrument": ident, "role": "drums"}, notes) == seat
