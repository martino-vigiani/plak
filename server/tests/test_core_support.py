"""Attrezzi comuni ai test del core: casa temporanea, resa finta, segnali di prova."""
from __future__ import annotations

import threading

import numpy as np
import pytest

from plak.core import assets
from plak.core.errors import PlakError
from plak.core.renderer import Renderer
from plak.core.store import Store, renders_dir

SR = 48_000


def sine(freq: float = 440, seconds: float = 1.0, amp: float = 0.5) -> np.ndarray:
    t = np.arange(round(seconds * SR)) / SR
    return np.repeat((amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)[:, None], 2, axis=1)


class FakeRender:
    """Resa finta ma vera nel comportamento: scrive un asset in cache, si può fermare e contare."""

    def __init__(self):
        self.calls: list = []
        self.low: list[bool] = []
        self.gate = threading.Event()
        self.gate.set()
        self.fail: str | None = None

    def __call__(self, spec, source, low):
        self.calls.append(spec)
        self.low.append(low)
        assert self.gate.wait(10)
        if self.fail:
            raise PlakError(self.fail)
        assets.write_asset(renders_dir(), spec.asset_id, sine(seconds=0.05))


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAK_HOME", str(tmp_path / "casa"))
    (tmp_path / "casa").mkdir()
    return tmp_path / "casa"


@pytest.fixture
def store(home):
    return Store()


@pytest.fixture
def fake(store):
    run = FakeRender()
    store.renderer = Renderer(store, run=run)
    yield run
    run.gate.set()
    store.renderer.close()


@pytest.fixture(autouse=True)
def any_instrument(monkeypatch):
    """I test del core non dipendono dal catalogo vero."""
    from plak.core import ops

    monkeypatch.setattr(ops, "_check_instrument", lambda instrument, where: None)


NOTES = [
    {"id": "n_a", "pitch": 60, "start": 0.0, "duration": 0.5, "velocity": 0.8},
    {"id": "n_b", "pitch": 64, "start": 0.5, "duration": 1.0, "velocity": 0.7},
    {"id": "n_c", "pitch": 67, "start": 2.0, "duration": 1.0, "velocity": 0.6},
]


def song(store: Store):
    """Voce e batteria audio da 4 s, più un piano midi. Id fissi, per leggere bene i test."""
    p = store.create("Prova", bpm=120, key="A minor")
    voice, drums = store.add_asset(p.id, sine(440, 4)), store.add_asset(p.id, sine(80, 4))
    return store.apply(p.id, [
        {"op": "track.add", "track": {"id": "voce", "name": "Voce", "kind": "audio", "role": "vocals",
                                      "clips": [{"id": "cv", "assetId": voice.id}]}},
        {"op": "track.add", "track": {"id": "batt", "name": "Batteria", "kind": "audio", "role": "drums",
                                      "clips": [{"id": "cb", "assetId": drums.id}]}},
        {"op": "track.add", "track": {"id": "piano", "name": "Piano", "kind": "midi", "role": "piano", "instrument": "piano.test",
                                      "clips": [{"id": "cp", "notes": NOTES, "start": 1.0}]}},
    ], label="Brano", author="sistema")


def track(p, tid):
    return next(t for t in p.tracks if t.id == tid)


def clip(p, tid, i=0):
    return track(p, tid).clips[i]


def core(p) -> dict:
    """Il progetto senza i campi derivati: quello che undo deve restituire identico."""
    d = p.json_dict()
    for k in ("revision", "updated"):
        d.pop(k)
    for t in d["tracks"]:
        for c in t["clips"]:
            c.pop("renderAssetId"), c.pop("renderStatus")
    return d
