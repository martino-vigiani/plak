"""“It stays as it was”: what is written differently but plays the same is no change, and every real change is caught and named."""
import numpy as np
import pytest

from plak.core import mixdown
from plak.core.models import SAMPLE_RATE as SR
from plak.core.models import Clip, Effect, Note, Project, Track
from plak.remix import kept
from test_core_support import home, store  # noqa: F401


def notes(*rows):
    return [Note(pitch=p, start=s, duration=d) for p, s, d in rows]


TUNE = [(60 + i % 5, i * 0.5, 0.45) for i in range(32)]        # 16 s, a note every half second


def song(clips=None, **more):
    track = {"id": "trk_a", "name": "Keys", "kind": "midi", "instrument": "x", **more}
    return Project(id="prj_x", name="X", duration=16, tracks=[Track(**track, clips=clips or [Clip(id="c", duration=16, notes=notes(*TUNE))]),
                                                               Track(id="trk_b", name="Bass", kind="midi", instrument="x", clips=[Clip(duration=16, notes=notes((40, 0, 16)))])])


def played(p, a, b, track_ids=None, apply_master=False):
    """Every render sounds a little different, as sampled hits do."""
    rng = np.random.default_rng()
    out = np.zeros((round((b - a) * SR), 2), np.float32)
    for t in p.tracks:
        for n in kept._notes(t) if t.id in track_ids else ():
            i, j = (max(0, min(len(out), round((x - a) * SR))) for x in (n.start, n.end))
            level = 10 ** ((float(kept._lane(t, "gainDb")[1][0]) + n.gain) / 20) * n.velocity * 0.1 * rng.uniform(0.9, 1.1)
            out[i:j] += (level * np.sin(2 * np.pi * 440 * 2 ** ((n.pitch - 69) / 12) * np.arange(j - i) / SR + rng.uniform(0, 0.3))).astype(np.float32)[:, None]
    return out


def test_written_differently_is_no_change():
    split = [Clip(id="d", duration=8.2, notes=notes(*(x for x in TUNE if x[1] < 8.2))), Clip(id="e", start=8.2, duration=9, notes=notes((61, -0.2, 0.45), *((p, s - 8.2, d) for p, s, d in TUNE if s >= 8.2)))]
    again = Track(id="trk_new", name="Keys", kind="midi", instrument="x", clips=[Clip(duration=20, notes=notes(*TUNE))])
    for new in (song(split), song([Clip(duration=30, notes=notes(*TUNE))]), song([Clip(offset=2, duration=16, notes=notes(*((p, s + 2, d) for p, s, d in TUNE)))]),
                song(effects=[Effect(type="reverb", enabled=False)])):
        assert kept.changes(song(), new, 0, 16, played) == []
    new = song()
    assert kept.changes(song(), new.model_copy(update={"tracks": [again, new.tracks[1]]}), 0, 16, played) == []


@pytest.mark.parametrize(("new", "said"), [
    (song([Clip(duration=16, notes=notes(*TUNE), muted=True)]), "non suona più"),
    (song(gain_db=1), "volume +1.0 dB"),
    (song([Clip(duration=16, gain_db=1, notes=notes(*TUNE))]), "note"),
    (song([Clip(duration=16, notes=notes(*TUNE[:20], (60, 10.08, 0.45), *TUNE[21:]))]), "note, la prima a 0:10.00"),
    (song([Clip(duration=16, notes=notes(*TUNE[:20], *TUNE[21:]))]), "note, la prima a 0:10.00"),
    (song(mute=True), "non suona più"),
    (song(automation={"gainDb": [{"time": 0, "value": 0}, {"time": 12, "value": 0}, {"time": 12.1, "value": -6}]}), "volume -6.0 dB"),
])
def test_a_real_change_is_named(new, said):
    rows = kept.changes(song(), new, 0, 16, lambda p, a, b, **k: played(p, a, b, **k) * (0.5 if new.tracks[0].automation and p is new else 1))
    assert len(rows) == 1 and rows[0].startswith("Keys: ") and said in rows[0], rows
    assert kept.changes(song(), new, 0, 16, played, ["trk_b"]) == []


def test_what_happens_next_door_does_not_count():
    new = song([Clip(duration=16, notes=notes(*TUNE[:15], (72, 7.5, 0.6), *TUNE[16:]))])       # its end hangs over into 8-16
    assert kept.changes(song(), new, 8, 16, played) == [] and kept.changes(song(), new, 4, 8, played) != []


def test_a_new_part_that_starts_a_hair_early_is_next_door():
    new = song()
    early = Track(name="Hits", kind="midi", instrument="x", clips=[Clip(start=7.97, duration=4, notes=notes((36, 0, 0.3)))])
    new = new.model_copy(update={"tracks": [*new.tracks, early]})
    assert kept.changes(song(), new, 0, 8, played) == [] and kept.changes(song(), new, 0, 9, played) != []


def test_recordings_effects_and_new_tracks(store):  # noqa: F811
    p = store.create("X", bpm=120)
    t = np.arange(8 * SR) / SR
    tone = store.add_asset(p.id, np.repeat((0.2 * np.sin(2 * np.pi * 220 * t) * (1 + np.sin(2 * np.pi * 0.7 * t)) / 2).astype(np.float32)[:, None], 2, 1)).id
    old = store.apply(p.id, [{"op": "track.add", "track": {"name": "Voice", "kind": "audio", "clips": [{"assetId": tone, "duration": 8}]}}])
    voice = old.tracks[0]

    def tried(*ops, a=0, b=8):
        new = store.apply(p.id, list(ops))
        rows = kept.changes(old, new, a, b, mixdown.render)
        store.undo(p.id)
        return rows

    cut = {"op": "clip.update", "trackId": voice.id, "clipId": voice.clips[0].id}
    assert tried({**cut, "patch": {"duration": 3}}, {"op": "clip.add", "trackId": voice.id, "clip": {"assetId": tone, "start": 3, "offset": 3, "duration": 5}}) == []
    assert "clip, da 0:03.00" in tried({**cut, "patch": {"duration": 3}}, {"op": "clip.add", "trackId": voice.id, "clip": {"assetId": tone, "start": 3, "offset": 3.2, "duration": 4.8}})[0]
    fx = {"op": "effect.add", "target": voice.id, "effect": {"type": "reverb", "params": {"mix": 0.4}}}
    assert "effetti: reverb" in tried(fx)[0]
    assert "sfumature" in tried({**cut, "patch": {"fadeOut": 3}})[0] and tried({**cut, "patch": {"fadeOut": 3}}, a=0, b=4) == []
    more = {"op": "track.add", "track": {"name": "New", "kind": "audio", "clips": [{"assetId": tone, "start": 4, "duration": 4}]}}
    assert tried(more, a=0, b=4) == [] and tried(more)[0].startswith("New: adesso lì suona")
    assert tried({"op": "master.update", "patch": {"gainDb": -3}}) == ["master: volume -3.0 dB"]


def test_a_doubled_part_is_a_change():
    pasted = [Clip(duration=16, notes=notes(*TUNE)), Clip(duration=16, notes=notes(*TUNE))]
    for new in (song([Clip(duration=16, notes=notes(*TUNE, *TUNE))]), song(pasted), song([Clip(duration=16, notes=notes(*TUNE, TUNE[20]))])):
        for one, two in ((song(), new), (new, song())):
            rows = kept.changes(one, two, 0, 16, played)
            assert len(rows) == 1 and "note, la prima a" in rows[0], rows
        assert kept.changes(new, new.model_copy(deep=True), 0, 16, played) == []


def split(old, cut, **more):
    """The notes of the first track from `cut` on go to a new one."""
    first, bass = old.tracks
    there = first.model_copy(update={"id": "trk_new", "name": "Keys 2", "clips": [Clip(duration=16, notes=notes(*(x for x in TUNE if cut(x))))], **more})
    here = first.model_copy(update={"clips": [Clip(duration=16, notes=notes(*(x for x in TUNE if not cut(x))))]})
    return old.model_copy(update={"tracks": [here, bass, there]})


def test_notes_moved_to_a_new_track_are_no_change():
    for cut in (lambda x: x[1] >= 8, lambda x: x[0] == 62, lambda x: True):
        for ids in (None, ["trk_a"], ["trk_a", "trk_new"], ["trk_new"]):
            assert kept.changes(song(), split(song(), cut), 0, 16, played, ids) == []
    # but not if they sound otherwise there, if some get lost, or if another track changes too
    assert len(kept.changes(song(), split(song(), lambda x: x[1] >= 8, gain_db=3), 0, 16, played)) == 2
    assert len(kept.changes(song(), split(song(), lambda x: x[1] >= 8, clips=[Clip(duration=16, notes=notes(*TUNE[17:]))]), 0, 16, played)) == 2
    new = split(song(), lambda x: x[1] >= 8)
    new.tracks[1] = new.tracks[1].model_copy(update={"gain_db": -3})
    rows = kept.changes(song(), new, 0, 16, played)
    assert len(rows) == 1 and rows[0].startswith("Bass: volume -3.0 dB")
