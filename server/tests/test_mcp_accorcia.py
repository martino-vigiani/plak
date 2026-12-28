"""«Togli l'intro»: il tratto sparisce da tutto il brano e ciò che viene dopo resta a tempo, audio e griglia insieme."""
import numpy as np
import pytest

from plak.core import mixdown
from plak.mcp.slicing import ripple
from test_core_support import home, store  # noqa: F401

SR = 48000


@pytest.fixture()
def song(store):
    """120 bpm, 8 battute da 2 s: un colpo a ogni battuta, più forte ogni volta, e una nota di basso per battuta."""
    x = np.zeros((16 * SR, 2), np.float32)
    for bar in range(8):
        x[bar * 2 * SR + 480:bar * 2 * SR + 4800] = 0.1 * (bar + 1)
    p = store.create("Brano", bpm=120, key="C major", beats=[i / 2 for i in range(32)], downbeats=[i * 2.0 for i in range(8)],
                     chords=[{"start": i * 2.0, "end": i * 2.0 + 2, "name": n} for i, n in enumerate(["C", "F", "G", "Am"] * 2)],
                     sections=[{"start": 0, "end": 4, "label": "Intro"}, {"start": 4, "end": 10, "label": "Strofa"}, {"start": 10, "end": 16, "label": "Ritornello"}])
    a = store.add_asset(p.id, x)
    return store.apply(p.id, [
        {"op": "track.add", "track": {"id": "trk_colpi", "name": "Colpi", "kind": "audio", "clips": [{"start": 0, "duration": 16, "assetId": a.id}],
                                      "automation": {"pan": [{"time": 4, "value": -1}, {"time": 12, "value": 1}]}}},
        {"op": "track.add", "track": {"id": "trk_basso", "name": "Basso", "kind": "midi", "instrument": "piano.grand", "clips": [
            {"start": 0, "duration": 16, "notes": [{"pitch": 40 + i, "start": i * 2.0, "duration": 1} for i in range(8)]}]}},
        {"op": "marker.add", "marker": {"id": "mrk_dentro", "start": 5}}, {"op": "marker.add", "marker": {"id": "mrk_dopo", "start": 11, "end": 13}}])


def levels(store, p):
    x = store.apply(p.id, [{"op": "automation.set", "trackId": "trk_colpi", "param": "pan", "points": []}])
    a = mixdown.render(x, track_ids=["trk_colpi"], apply_master=False)[:, 0]
    return [round(float(np.abs(a[int(t * SR) + 1000:int(t * SR) + 4000]).max()) * 10) for t in np.arange(0, x.duration - 0.1, 2)]


def test_via_l_intro(store, song):
    p = store.apply(song.id, ripple(song.json_dict(), 0, 4), label="Tolte")
    assert p.duration == pytest.approx(12) and p.beats[:3] == [0, 0.5, 1] and p.downbeats == [0, 2, 4, 6, 8, 10]
    assert [(s.label, s.start, s.end) for s in p.sections] == [("Strofa", 0, 6), ("Ritornello", 6, 12)] and [c.name for c in p.chords] == ["G", "Am", "C", "F", "G", "Am"]
    assert [(m.id, m.start, m.end) for m in p.markers] == [("mrk_dentro", 1, None), ("mrk_dopo", 7, 9)]
    assert [round(c.start + n.start, 3) for c in p.tracks[1].clips for n in c.notes] == [0, 2, 4, 6, 8, 10]
    assert [(q.time, q.value) for q in p.tracks[0].automation["pan"]][-1] == (8, 1)
    assert levels(store, p) == [3, 4, 5, 6, 7, 8]


def test_un_tratto_in_mezzo(store, song):
    p = store.apply(song.id, ripple(song.json_dict(), 4, 8), label="Tolte")
    assert p.downbeats == [0, 2, 4, 6, 8, 10] and [(s.label, s.start, s.end) for s in p.sections] == [("Intro", 0, 4), ("Strofa", 4, 6), ("Ritornello", 6, 12)]
    assert [m.id for m in p.markers] == ["mrk_dopo"] and [n.pitch for c in p.tracks[1].clips for n in c.notes] == [40, 41, 44, 45, 46, 47]
    pan = p.tracks[0].automation["pan"]
    assert [q.time for q in pan] == sorted(q.time for q in pan) and pan[-1].time == 8 and any(q.value == 0 for q in pan)     # alla giuntura vale quanto valeva lì
    assert levels(store, p) == [1, 2, 5, 6, 7, 8]
    store.undo(p.id)
