"""How Claude's own tools grow: corrected a few lines at a time, tried on a copy, remembering how it went, listed when a conversation starts."""
from types import SimpleNamespace

import numpy as np
import pytest

from plak.agent import context
from plak.attrezzi import finto, handlers, scaffale
from plak.core.errors import PlakError
from plak.core.jobs import JobError
from plak.music import frames
from test_core_support import home, store  # noqa: F401

CODE = '''"""Turns the bass down."""
PARAMETERS = {"by": (3.0, "dB", [0.0, 40.0])}


def run(o, by):
    if by > 30:
        raise ValueError("too much")
    bass = o.track("bass")
    o.apply([{"op": "track.update", "trackId": bass["id"], "patch": {"gainDb": bass["gainDb"] - by}}], "Bass down")
    return f"down by {by:g}"


def test(o):
    before = o.track("bass")["gainDb"]
    run(o, 3.0)
    assert o.track("bass")["gainDb"] == before - 3
'''


@pytest.fixture
def song(store):  # noqa: F811
    with finto.progetto(store) as pid:
        yield pid


def go(store, pid, job, **more):  # noqa: F811
    return job(SimpleNamespace(store=store, project_id=pid, progress=lambda *_: None, check=lambda: None, cancelled=lambda: False), **more)


def test_a_few_lines_are_corrected_without_the_rest(store):  # noqa: F811
    scaffale.salva("bass_down", CODE)
    assert go(store, None, handlers.prova_job, nome="bass_down")["ok"]
    a = scaffale.change("bass_down", {"down by": "lowered by", "by > 30": "by > 20"})
    assert a["codice"] == CODE.replace("down by", "lowered by").replace("by > 30", "by > 20")
    assert a["prova"] is None and a["prima"]        # to be tested again, and the one that worked is kept
    for wrong in ({}, {"not there": "x"}, {"bass": "x"}, {"lowered by": "x", "nowhere": "y"}, {"": "x"}):
        with pytest.raises(PlakError):
            scaffale.change("bass_down", wrong)
    assert scaffale.leggi("bass_down")["codice"] == a["codice"]
    with pytest.raises(PlakError):
        scaffale.change("level_vocals", {"import": "import"})


def test_tried_on_a_copy_and_remembered(store, song):  # noqa: F811
    scaffale.salva("bass_down", CODE)
    before = store.get_json(song)
    done = go(store, song, handlers.attrezzo_job, nome="bass_down", parametri={"by": 6}, copy=True)
    assert done["copy"] and done["passi"] == 1 and done["revisions"] == [] and store.get_json(song) == before
    assert scaffale.leggi("bass_down")["uses"] == 1

    with pytest.raises(JobError):
        go(store, song, handlers.attrezzo_job, nome="bass_down", parametri={"by": 35})
    a = scaffale.leggi("bass_down")
    assert a["uses"] == 1 and a["failed"]["params"] == {"by": 35} and "too much" in a["failed"]["error"]
    go(store, song, handlers.attrezzo_job, nome="bass_down", parametri={"by": 6})
    assert scaffale.leggi("bass_down")["failed"]        # other parameters working says nothing of those
    scaffale.change("bass_down", {"by > 30": "by > 38"})
    assert scaffale.leggi("bass_down")["failed"] is None and scaffale.leggi("bass_down")["uses"] == 2
    assert go(store, song, handlers.attrezzo_job, nome="bass_down", parametri={"by": 35})["passi"] == 1


def test_a_conversation_starts_knowing_the_tools(store):  # noqa: F811
    assert context.kit() == ""
    scaffale.salva("bass_down", CODE)
    assert context.kit() == ""      # not tested: not offered
    go(store, None, handlers.prova_job, nome="bass_down")
    assert "bass_down: Turns the bass down." in context.kit()


def test_the_third_program_almost_alike_should_be_a_tool():
    handlers._written.clear()
    long = "\n".join(f"level_{i} = o.level('vocals', {i}, {i + 1})" for i in range(20))
    assert [handlers._again(f"{long}\nresult = {n}") for n in (1, 2, 3)] == [0, 0, 3]
    assert handlers._again(f"{long}\nresult = 4") == 0      # said once
    handlers._written.clear()


def test_every_measure_on_the_same_steps(store, song):  # noqa: F811
    code = """T = o.timeline("beat")
kick = T["tracks"][o.track("drums")["name"]]
sing = T["tracks"][o.track("vocals")["name"]]
{"n": len(T["start"]), "bars": sorted(set(T["bar"].tolist())), "chords": sorted(set(T["chord"].tolist())), "words": sum(w != "" for w in T["words"]),
 "together": int(((sing["level"] > -50) & (kick["onset"] > 0.1)).sum()), "chroma": T["mix"]["chroma"].shape, "half": len(o.timeline("1/2 beat", 0, 4)["start"])}"""
    said = go(store, song, handlers.codice_job, codice=code)["testo"]
    assert '"n": 32' in said and '"bars": [1, 2, 3, 4, 5, 6, 7, 8]' in said and '"chords": ["Am", "C", "F", "G"]' in said
    assert '"chroma": [32, 12]' in said and '"half": 16' in said and '"together": 0' not in said and '"words": 0' not in said


def test_measures_are_true():
    rate, n = 48_000, np.arange(48_000) / 48_000
    for midi in (28, 31, 43, 69, 84):
        f = 440 * 2 ** ((midi - 69) / 12)
        wave = sum(np.sin(2 * np.pi * f * k * n + k) / k for k in range(1, 6)) * 0.2
        m = frames.measure(np.stack([wave, wave], 1).astype(np.float32), np.array([0, 0.5, 1.0]))
        assert set(m[:, frames.MEASURES.index("pitch")]) == {midi}
        assert m[:, frames.MEASURES.index("width")].max() < 1e-6
    sound = np.zeros((2 * rate, 2), np.float32)
    sound[rate + 12_000:rate + 12_200] = 0.8
    m = frames.measure(sound, np.array([0.0, 1.0, 2.0]))
    assert m[0, 0] == frames.SILENT and abs(m[1, frames.MEASURES.index("onset_at")] - 1.25) < 0.03 and m[1, frames.MEASURES.index("onset")] > 0.3


@pytest.mark.parametrize("every", ["", "weekly", "0/2 beat", "1/99 beat", 0.001, float("nan")])
def test_a_wrong_step_is_explained(store, song, every):  # noqa: F811
    with pytest.raises(PlakError):
        frames.edges(store.get(song), 0, 16, every)


def test_a_very_long_stretch_is_refused(store, song):  # noqa: F811
    from plak.music import frames

    with pytest.raises(PlakError, match="20"):
        frames.read(song if hasattr(song, "duration") else store.get(song), 0, 3 * 3600, "bar")
