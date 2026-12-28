"""Generazione neurale senza modello: griglia, rifinitura, lavoro e processo."""
from __future__ import annotations

import shutil
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from plak.core.jobs import JobCancelled, JobContext, JobError
from plak.core.models import Clip, Job, Track
from plak.neural import align, client as client_module, handlers, modes
from plak.neural.client import NeuralCancelled, NeuralClient, NeuralError
from test_core_support import SR, home, sine, store  # noqa: F401 (fixture)

BPM = 96.0


def beat(seconds: float, bpm: float = BPM, first: float = 0.0, amp: float = 0.6) -> np.ndarray:
    """Un colpo secco per battito su un accordo fermo: ritmo e intonazione misurabili."""
    n = round(seconds * SR)
    t = np.arange(n) / SR
    out = 0.05 * sum(np.sin(2 * np.pi * f * t) for f in (220, 261.63, 329.63))
    hit = np.random.default_rng(1).normal(size=2400) * np.exp(-np.arange(2400) / 400)
    for at in np.arange(first, seconds, 60 / bpm):
        i = round(at * SR)
        part = hit[: n - i]
        out[i: i + len(part)] += amp * part / np.abs(hit).max()
    return np.repeat(out.astype(np.float32)[:, None], 2, axis=1)


# --- griglia -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("bpm,late", [(BPM * 1.008, 0.0), (BPM * 0.985, 0.03), (BPM, 0.04), (BPM, -0.03)])
def test_conform_puts_beats_back_on_the_grid(bpm, late):
    audio = beat(16, bpm, first=0.2 + late)
    fixed, _ = align.conform(audio, BPM, 0.2)
    found, first, sharp = align.fit(align.onsets(fixed), BPM, 0.002)
    assert sharp > align.SHARP
    assert abs(found - BPM) * 16 / BPM < 0.02  # meno di 20 ms di deriva in tutto
    assert abs((first - 0.2 + 0.3) % (60 / BPM) - 0.3) < 0.008


def test_conform_leaves_alone_what_is_right_or_unmeasurable():
    good = beat(12, BPM, first=0.2)
    assert align.conform(good, BPM, 0.2)[1]["stretch"] == 1.0
    pad = sine(220, 12)
    out, info = align.conform(pad, BPM, 0.0)
    assert out is pad and info["bpm"] is None


def test_conform_follows_the_song_not_the_nominal_tempo():
    song = beat(16, 97.2, first=0.1)
    out, info = align.conform(beat(16, 97.2, first=0.1), BPM, source=song)
    assert info == {"bpm": pytest.approx(97.2, abs=0.05), "stretch": 1.0, "shift": 0.0} and len(out) == len(song)
    drifting, info = align.conform(beat(16, 98.0, first=0.1), BPM, source=song)
    assert align.fit(align.onsets(drifting), BPM)[0] == pytest.approx(97.2, abs=0.06) and info["stretch"] > 1

    early, info = align.conform(beat(16, 97.2, first=0.1)[round(0.025 * SR):], BPM, source=song)
    assert info["shift"] == pytest.approx(0.025, abs=0.004)
    assert align.fit(align.onsets(early), BPM)[1] == pytest.approx(align.fit(align.onsets(song), BPM)[1], abs=0.004)


def test_guide_marks_the_bar_of_the_project():
    grid = modes.Grid(BPM, 4, [0.1 + k * 60 / BPM for k in range(8)], [0.1 + 2 * 60 / BPM])
    places = grid.counted(-2.5, 7.5)
    assert len(places) == 16 and all(p == 0 for t, p in places if abs((t - 0.1 - 1.25) % 2.5) < 1e-6)
    _, first, sharp = align.fit(align.onsets(modes.guide(10 * SR, -2.5, grid)), BPM, 0.002)
    assert sharp > align.SHARP and (first + 0.01) % (30 / BPM) == pytest.approx((places[0][0] + 2.5 + 0.01) % (30 / BPM), abs=0.012)


def test_first_beat_skips_the_silent_opening():
    assert align.first_beat(beat(12, first=0.33) * (np.arange(12 * SR) > 0.33 * SR)[:, None], BPM) == pytest.approx(0.33, abs=0.01)


# --- modalità ----------------------------------------------------------------------------------------

def test_family_from_the_words():
    for text, name in {
        "Church pipe organ over a deep bass": "melodic", "punchy drums": "drums", "warm sub-bass": "bass",
        "bass clarinet": "melodic", "ethereal choir": "vocals", "batteria jazz": "drums", "qualcosa di bello": None,
        "bassoon": None,
    }.items():
        assert modes.family(text) == name, text


def test_surround_uses_the_song_and_wraps_where_it_ends():
    ramp = np.repeat(np.linspace(0.2, 0.9, 20 * SR, dtype=np.float32)[:, None], 2, axis=1)
    render = lambda a, b: ramp[round(a * SR): round(b * SR)]  # noqa: E731
    inside, begin = modes.surround(render, 5, 10, 20, 2)
    assert begin == pytest.approx(3) and np.array_equal(inside, render(3, 14))
    edge, begin = modes.surround(render, 0, 20, 20, 2)
    assert begin == pytest.approx(-2)
    assert np.array_equal(edge[: 2 * SR], ramp[-2 * SR:]) and np.array_equal(edge[-4 * SR:], ramp[: 4 * SR])
    with pytest.raises(modes.ModeError, match="non si sente niente"):
        modes.surround(lambda a, b: np.zeros((round((b - a) * SR), 2), np.float32), 0, 5, 20, 2)


# --- lavoro ------------------------------------------------------------------------------------------

class FakeModel:
    """Al posto del modello: suona a tempo, più forte, e aggiunge un La acuto riconoscibile."""

    def __init__(self):
        self.runs: list[dict] = []
        self.fail: Exception | None = None

    def generate(self, runs, progress, cancelled):
        if self.fail:
            raise self.fail
        self.runs += runs
        progress(0.5, "Compongo")
        out = []
        for r in runs:
            if r["task"] == "text2music":
                music = beat(r["duration"], first=0.25)
                music[: SR // 4] = 0  # apre in silenzio, come fa davvero
                out.append(music)
            else:
                src = r["source"]
                out.append(2 * src + sine(1760, len(src) / SR, 0.05))
        return out


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(client_module, "client", fake)
    monkeypatch.setattr(client_module, "missing", lambda: None)

    def separate(audio, progress=None, cancelled=None, **_):
        empty = np.zeros_like(audio)
        return {n: audio * 0.5 if n in ("other", "drums") else empty for n in ("vocals", "drums", "bass", "guitar", "piano", "other")}

    from plak.media import separation
    monkeypatch.setattr(separation, "separate", separate)
    return fake


@pytest.fixture
def song(store, monkeypatch):  # noqa: F811
    from plak.core import mixdown
    monkeypatch.setattr(mixdown, "store", store)
    p = store.create("Prova", bpm=BPM, key="A minor")
    a = store.add_asset(p.id, beat(20))
    tracks = [
        Track(id="keys", name="Tastiere", kind="audio", role="keys", clips=[Clip(id="c1", duration=20, asset_id=a.id)]),
        Track(id="drums", name="Batteria", kind="audio", role="drums", clips=[Clip(id="c2", duration=20, asset_id=a.id)]),
    ]
    store.apply(p.id, [{"op": "track.add", "track": t.json_dict()} for t in tracks], author="sistema")
    return p.id


def run(store, pid, **params):  # noqa: F811
    ctx = JobContext(Job(type="generate.neural", project_id=pid), store)
    return handlers.generate(ctx, **params), ctx


def heard(store, pid, track_id) -> np.ndarray:  # noqa: F811
    clip = next(t for t in store.get(pid).tracks if t.id == track_id).clips[0]
    return store.read_asset(pid, clip.asset_id)


def test_text_creates_a_project_on_the_grid(store, model):  # noqa: F811
    out, ctx = run(store, None, prompt="Lo-fi beat, warm Rhodes", bpm=BPM, key="A minor", duration=9, variations=2, seed=5)
    p = store.get(ctx.project_id)
    assert (p.bpm, p.key, p.name) == (BPM, "A minor", "Lo-fi beat") and out["seeds"] == [5, 6]
    assert [t.mute for t in p.tracks] == [False, True] and "neurale" in p.tracks[0].origin
    assert p.tracks[0].clips[0].duration == pytest.approx(10, abs=0.01)  # 4 battute intere
    _, first, _ = align.fit(align.onsets(heard(store, p.id, out["trackIds"][0])), BPM, 0.002)
    assert min(first, 60 / BPM - first) < 0.01
    assert model.runs[0]["bpm"] == BPM and model.runs[0]["lyrics"] == "[Instrumental]"


def test_nothing_is_created_when_the_model_fails(store, model):  # noqa: F811
    model.fail = NeuralError("Il modello non riesce")
    with pytest.raises(JobError, match="non riesce"):
        run(store, None, prompt="beat")
    model.fail = NeuralCancelled()
    with pytest.raises(JobCancelled):
        run(store, None, prompt="beat")
    assert store.list_projects() == []


def test_layer_adds_only_the_instrument_and_keeps_the_rest(store, song, model):  # noqa: F811
    out, _ = run(store, song, mode="layer", prompt="Church pipe organ", start=5.0, end=15.0)
    p = store.get(song)
    assert [t.mute for t in p.tracks] == [False, False, False]
    new = p.tracks[-1].clips[0]
    assert (new.start, new.duration) == (5.0, pytest.approx(10, abs=0.001))
    # niente batteria in ingresso: una voce sola delle due, portata a volume normale
    keys = beat(20)[round(2.5 * SR): 20 * SR]
    source = model.runs[0]["source"]
    assert len(source) == len(keys) and np.corrcoef(source[:, 0], keys[:, 0])[0, 1] > 0.999
    assert modes.lufs(heard(store, song, out["trackIds"][0])) == pytest.approx(modes.lufs(beat(20)[5 * SR: 15 * SR]) - 7, abs=0.6)


def test_layer_says_so_when_the_instrument_is_not_there(store, song, model, monkeypatch):  # noqa: F811
    monkeypatch.setattr(modes, "STEMS", modes.STEMS | {"melodic": ("vocals",)})
    with pytest.raises(JobError, match="non è emerso"):
        run(store, song, mode="layer", prompt="Church pipe organ")
    assert len(store.get(song).tracks) == 2


def test_similar_replaces_and_one_undo_brings_everything_back(store, song, model):  # noqa: F811
    run(store, song, mode="similar", track_id="drums", variations=2)
    assert [t.mute for t in store.get(song).tracks] == [False, True, False, True]
    assert model.runs[0]["reference"] is model.runs[0]["source"]
    store.undo(song)
    assert [t.mute for t in store.get(song).tracks] == [False, False]


def test_repaint_silences_only_the_zone_and_matches_the_level(store, song, model):  # noqa: F811
    from plak.core import mixdown
    before = mixdown.render(store.get(song), 0, 20, track_ids=["keys"], apply_master=False)
    out, _ = run(store, song, mode="repaint", prompt="trumpet solo", track_id="keys", start=8.0, end=12.0)
    p = store.get(song)
    keys = p.tracks[0]
    assert [(round(c.start, 3), round(c.start + c.duration, 3), c.muted) for c in sorted(keys.clips, key=lambda c: c.start)] == [
        (0, 8, False), (8, 12, True), (12, 20, False)]
    after = mixdown.render(p, 0, 20, track_ids=["keys", out["trackIds"][0]], apply_master=False)
    for a, b in ((0, 7.9), (12.1, 20)):
        i, j = round(a * SR), round(b * SR)
        assert np.abs(after[i:j] - before[i:j]).max() < 1e-4
    joint = after[round(7.95 * SR): round(8.05 * SR)]
    assert modes.db(joint) == pytest.approx(modes.db(before[round(7.95 * SR): round(8.05 * SR)]), abs=2.5)
    # il modello suonava 6 dB più forte: nel tratto nuovo il volume è quello del brano
    zone = slice(round(8.1 * SR), round(11.9 * SR))
    assert modes.db(after[zone]) == pytest.approx(modes.db(before[zone]), abs=1.0)


def test_repaint_from_the_very_start(store, song, model):  # noqa: F811
    out, _ = run(store, song, mode="repaint", prompt="new intro", track_id="keys", start=0.0, end=4.0)
    clip = store.get(song).tracks[-1].clips[0]
    assert clip.start == 0 and clip.duration == pytest.approx(4.02, abs=0.001)
    assert np.abs(heard(store, song, out["trackIds"][0])[:2000]).max() > 0.05  # nessun buco all'inizio


def test_extend_continues_where_the_music_stops(store, song, model):  # noqa: F811
    out, _ = run(store, song, mode="extend", prompt="beat", duration=5)
    assert (out["start"], out["end"]) == (20, 25)
    r = model.runs[0]
    assert r["end"] - r["start"] > 5 + 7 and not r["source"][round(r["start"] * SR):].any()
    assert [t.mute for t in store.get(song).tracks] == [False] * 3


def test_silence_cuts_midi_notes_too():
    notes = [{"pitch": 60, "start": s, "duration": 1.0} for s in range(4)]
    track = Track(name="Piano", kind="midi", clips=[Clip(id="m", start=1, duration=4, notes=notes)])
    added = [o["clip"] for o in handlers._silence([track], 2.5, 3.5, 0.02) if o["op"] == "clip.add"]
    assert [[n["start"] for n in c["notes"]] for c in added] == [[0, 1], [0.5], [0.5]]
    assert [c["muted"] for c in added] == [False, True, False]
    assert added[0]["notes"][1]["duration"] == pytest.approx(0.5)


@pytest.mark.parametrize("params,message", [
    ({"mode": "magia", "prompt": "x"}, "sconosciuta"), ({"mode": "text"}, "prompt"), ({"prompt": "x", "strength": 2}, "strength"),
    ({"prompt": "x", "variations": 9}, "variations"), ({"prompt": "x", "instrumental": False}, "lyrics"),
    ({"mode": "layer", "prompt": "organ", "trackIds": 1, "track_id": "boh"}, "non esiste"),
    ({"mode": "repaint", "prompt": "x", "start": 19.5}, "corto"), ({"prompt": "x", "bpm": 140}, "stesso tempo"),
])
def test_errors_say_what_to_do(store, song, model, params, message):  # noqa: F811
    params.pop("trackIds", None)
    with pytest.raises(JobError, match=message):
        run(store, song, **params)
    assert len(store.get(song).tracks) == 2


# --- processo ----------------------------------------------------------------------------------------

ENGINE = '''
import os, time
import numpy as np
class Cancelled(BaseException): pass
class Engine:
    def __init__(self, models): print("rumore su stdout"); self.loads = 1
    def free_cache(self): pass
    def run(self, seeds, on_step, on_decode, task="", source=None, **_):
        if task == "crash": os._exit(9)
        if task == "error": raise RuntimeError("non va")
        for i in range(200 if task == "slow" else 2):
            on_step(i, 200 if task == "slow" else 2); time.sleep(0.02)
        on_decode()
        return [np.full((10, 2), os.getpid(), "f8") if source is None else source * seeds[0]]
'''


@pytest.fixture
def worker(home, tmp_path, monkeypatch):  # noqa: F811
    """Il worker vero con un motore finto."""
    here = tmp_path / "neural"
    here.mkdir()
    shutil.copy(Path(client_module.__file__).with_name("worker.py"), here)
    (here / "engine.py").write_text(ENGINE)
    monkeypatch.setattr(client_module, "HERE", here)
    monkeypatch.setenv("PLAK_MODELS", str(tmp_path / "models"))
    base = tmp_path / "models/neural"
    for d in ("venv/bin", "src/acestep", "ace/xl-turbo"):
        (base / d).mkdir(parents=True)
    (base / "ace/xl-turbo/ok").touch()
    python = base / "venv/bin/python"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    c = NeuralClient()
    yield c
    c.close()


def test_worker_gives_results_progress_and_stays_warm(worker):
    seen = []
    source = np.ones((8, 2), np.float32)
    first = worker.generate([{"seeds": [3], "source": source}, {"seeds": [4], "source": source}], lambda v, m: seen.append((v, m)))
    assert [a[0, 0] for a in first] == [3, 4]
    assert [v for v, _ in seen] == sorted(v for v, _ in seen) and len({m for _, m in seen}) >= 4
    a, b = worker.generate([{"seeds": [1]}])[0][0, 0], worker.generate([{"seeds": [1]}])[0][0, 0]
    assert a == b == worker._process.pid


def test_worker_cancel_is_quick_and_keeps_the_process(worker):
    stop = threading.Event()
    threading.Timer(0.8, stop.set).start()
    began = time.monotonic()
    with pytest.raises(NeuralCancelled):
        worker.generate([{"seeds": [1], "task": "slow"}], cancelled=stop.is_set)
    assert time.monotonic() - began < 3
    pid = worker._process.pid
    assert worker.generate([{"seeds": [1]}])[0][0, 0] == pid


def test_worker_errors_and_crash_are_explained_then_it_recovers(worker):
    with pytest.raises(NeuralError, match="non va"):
        worker.generate([{"seeds": [1], "task": "error"}])
    with pytest.raises(NeuralError, match="poca memoria"):
        worker.generate([{"seeds": [1], "task": "crash"}])
    assert len(worker.generate([{"seeds": [1]}])) == 1


def test_worker_leaves_when_idle_and_when_orphaned(worker, monkeypatch):
    monkeypatch.setenv("PLAK_NEURAL_IDLE", "0.3")
    worker.generate([{"seeds": [1]}])
    worker._process.wait(5)
    assert len(worker.generate([{"seeds": [1]}])) == 1  # riparte da solo
    monkeypatch.setenv("PLAK_NEURAL_IDLE", "60")
    worker.close()
    worker.generate([{"seeds": [1]}])
    worker._process.stdin.close()
    worker._process.wait(5)


def test_a_request_to_a_worker_just_leaving_is_sent_again(worker, tmp_path):
    """Si spegne dopo un minuto a riposo: la richiesta che entra nel tubo proprio allora non la legge nessuno."""
    python = tmp_path / "models/neural/venv/bin/python"
    python.write_text(python.read_text().replace("exec", f'[ -e "{tmp_path}/via" ] || {{ touch "{tmp_path}/via"; read x; exit 0; }}\nexec'))
    assert len(worker.generate([{"seeds": [1]}])) == 1 and (tmp_path / "via").exists()


def test_not_installed_is_said_clearly(home, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PLAK_MODELS", str(home / "vuoto"))
    assert not client_module.available()
    with pytest.raises(JobError, match="Spazio su disco"):
        handlers.generate(JobContext(Job(type="generate.neural"), None), prompt="beat")
