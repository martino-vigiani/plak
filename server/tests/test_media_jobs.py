"""I lavori import/separate/analyze sul progetto vero, con modelli finti. In fondo, una prova coi modelli veri se ci sono."""
import os
import time
from pathlib import Path

import numpy as np
import pytest

from plak.core.jobs import JobManager
from plak.media import analysis, handlers, importer, separation, weights  # noqa: F401  (handlers registra i lavori)
from test_core_support import *  # noqa: F403
from test_core_support import sine, track

ANALISI = {"bpm": 98.0, "beats": [0.0, 0.6, 1.2, 1.8], "downbeats": [0.0], "time_signature": (3, 4), "key": "A minor",
           "chords": [{"start": 0.0, "end": 2.0, "name": "Am7"}], "sections": [{"start": 0.0, "end": 2.0, "label": "Intro"}]}


@pytest.fixture
def manager(store):
    m = JobManager(store)
    yield m
    m.shutdown()


@pytest.fixture
def finti(monkeypatch):
    """Voce e batteria presenti, il resto muto."""
    stato = {"analisi": None, "separa": None, "attesa": 0, "strumenti": lambda voci: (voci, {})}

    def analyze(audio, stems=None, progress=None, cancelled=None):
        if stato["analisi"]:
            raise stato["analisi"]
        return ANALISI

    def dividi(nomi):
        def separa(audio, *a):
            cancelled = a[-1]
            fine = time.monotonic() + stato["attesa"]
            while time.monotonic() < fine:
                if cancelled():
                    raise weights.Annullato
                time.sleep(0.01)
            if stato["separa"]:
                raise stato["separa"]
            muto = np.zeros_like(audio)
            return {n: audio * 0.5 if i < 2 else muto for i, n in enumerate(nomi)}
        return separa

    monkeypatch.setattr(analysis, "analyze", analyze)
    monkeypatch.setattr(analysis, "da_scaricare", lambda: 0)
    monkeypatch.setattr(separation, "separate", dividi(separation.STEMS))
    monkeypatch.setattr(separation, "separate_drums", dividi(separation.DRUM_STEMS))
    monkeypatch.setattr(separation, "riconosci", lambda voci, *a, **k: stato["strumenti"](voci))
    return stato


@pytest.fixture
def brano(tmp_path):
    import soundfile as sf

    f = tmp_path / "Il mio_brano.wav"
    sf.write(f, sine(220, 2), 48_000, "FLOAT")
    return f


def test_import_file(manager, store, finti, brano):
    r = manager.wait(manager.submit("import.file", {"path": str(brano)}).id)
    assert r.status == "done", r.error
    p = store.get(r.result["projectId"])
    assert p.name == "Il mio brano" and r.project_id == p.id
    assert [(t.name, t.role, t.mute) for t in p.tracks] == [("Voce", "vocals", False), ("Batteria", "drums", False), ("Brano originale", "mix", True)]
    assert (p.bpm, tuple(p.time_signature), p.key, p.chords[0].name, p.sections[0].label) == (98.0, (3, 4), "A minor", "Am7", "Intro")
    # La somma delle tracce ridà il brano.
    somma = sum(np.array(store.read_asset(p.id, t.clips[0].asset_id)) for t in p.tracks[:2])
    np.testing.assert_allclose(somma, store.read_asset(p.id, p.tracks[2].clips[0].asset_id), atol=1e-6)
    # L'importazione non entra nell'annullamento: un ⌘Z appena dopo non smonta il progetto.
    assert store.history(p.id) == []


def test_import_without_separation(manager, store, finti, brano):
    r = manager.wait(manager.submit("import.file", {"path": str(brano), "separate": False, "name": "Demo"}).id)
    p = store.get(r.result["projectId"])
    assert p.name == "Demo" and len(p.tracks) == 1 and not p.tracks[0].mute and p.key == "A minor"


def test_plain_import_never_downloads_models(manager, store, brano, monkeypatch):
    """Con una casa nuova, importare un file senza separarlo non scarica niente e lo dice."""
    def vietato(*a, **k):
        raise AssertionError("scaricamento non richiesto")

    monkeypatch.delenv("PLAK_MODELS", raising=False)
    monkeypatch.setattr(weights, "scarica", vietato)
    r = manager.wait(manager.submit("import.file", {"path": str(brano), "separate": False}).id)
    assert r.status == "done" and "1,7 GB" in r.result["warning"] and "analisi" in r.result["warning"]
    assert len(store.get(r.result["projectId"]).tracks) == 1


def test_import_url(manager, store, finti, brano, monkeypatch):
    def fetch(url, dest, progress=None, cancelled=None):
        progress(0.5, "Scarico")
        Path(dest).mkdir(parents=True)
        return {"path": brano, "title": "Tizio - La canzone (Official Video)", "artist": "Tizio", "url": url, "thumbnail": "https://i.ytimg.com/vi/x/hqdefault.jpg", "duration": 2}

    monkeypatch.setattr(importer, "fetch", fetch)
    r = manager.wait(manager.submit("import.url", {"url": "https://youtu.be/x"}).id)
    p = store.get(r.result["projectId"])
    assert handlers.pulisci_titolo("La canzone - Tizio", "Tizio") == "La canzone" and handlers.pulisci_titolo("Uno-due", "due") == "Uno-due"
    assert handlers.pulisci_titolo("Tizio x Caio - Pablo (Official Video)", "Tizio") == "Tizio x Caio - Pablo"
    assert [handlers._web(u) for u in ("javascript:alert(1)", "file:///x", "data:image/png,x", None, "http://a.it/x")] == [None] * 4 + ["http://a.it/x"]
    assert p.name == "La canzone" and p.source.artist == "Tizio" and p.source.thumbnail == "https://i.ytimg.com/vi/x/hqdefault.jpg"


def test_failures_leave_a_usable_project(manager, store, finti, brano):
    finti["analisi"] = weights.ErroreModello("niente rete")
    finti["separa"] = weights.ErroreModello("Memoria insufficiente")
    r = manager.wait(manager.submit("import.file", {"path": str(brano)}).id)
    assert r.status == "error" and "importato ma non separato" in r.error and "Memoria insufficiente" in r.error
    p = store.get(r.project_id)
    assert [(t.role, t.mute) for t in p.tracks] == [("mix", False)] and p.duration == pytest.approx(2)
    finti["separa"] = None
    r = manager.wait(manager.submit("separate", {"trackId": p.tracks[0].id}, p.id).id)
    assert r.status == "done" and len(store.get(p.id).tracks) == 3


def test_cancel_while_separating(manager, store, finti, brano):
    finti["attesa"] = 30
    j = manager.submit("import.file", {"path": str(brano)})
    while not (manager.get(j.id).project_id and store.get(manager.get(j.id).project_id).tracks):
        time.sleep(0.02)
    time.sleep(0.2)  # la separazione finta è in corso
    t = time.monotonic()
    manager.cancel(j.id)
    r = manager.wait(j.id)
    assert r.status == "cancelled" and time.monotonic() - t < 2
    assert len(store.get(r.project_id).tracks) == 1


def test_separation_keeps_the_edits(manager, store, finti):
    """Tagli, spostamenti e volume della traccia di partenza valgono anche per i pezzi."""
    p = store.create("X")
    a = store.add_asset(p.id, sine(100, 4))
    p = store.apply(p.id, [{"op": "track.add", "track": {"id": "b", "name": "Batteria", "kind": "audio", "role": "drums", "gainDb": -3, "clips": [
        {"id": "c1", "assetId": a.id, "start": 1, "offset": 0.5, "duration": 1}, {"id": "c2", "assetId": a.id, "start": 5, "offset": 2, "duration": 2, "gainDb": -6}]}}])
    r = manager.wait(manager.submit("separate.drums", {"trackId": "b"}, p.id).id)
    assert r.status == "done", r.error
    p = store.get(p.id)
    assert [t.name for t in p.tracks] == ["Cassa", "Rullante", "Batteria"] and track(p, "b").mute
    for t in p.tracks[:2]:
        assert t.gain_db == -3 and [(c.start, c.offset, c.duration, c.gain_db) for c in t.clips] == [(1, 0.5, 1, 0), (5, 2, 2, -6)]
        assert len({c.asset_id for c in t.clips}) == 1


def _altro(store, nome="Altro"):
    p = store.create("X")
    a = store.add_asset(p.id, sine(100, 3))
    return store.apply(p.id, [{"op": "track.add", "track": {"id": "o", "name": nome, "kind": "audio", "role": "other", "gainDb": -2, "clips": [
        {"id": "c", "assetId": a.id, "start": 1, "offset": 0.5, "duration": 2}]}}])


def test_other_is_split_into_what_is_inside(manager, store, finti):
    """«Altro» diventa gli strumenti che ha dentro, con i loro nomi; in un remix restano del loro brano."""
    p = _altro(store, "Altro · Pablo")
    finti["strumenti"] = lambda voci: ({"brass": voci["other"] * 0.7, "other": voci["other"] * 0.3}, {"brass": "Tromba"})
    r = manager.wait(manager.submit("separate", {"trackId": "o"}, p.id).id)
    assert r.status == "done", r.error
    p = store.get(p.id)
    assert [(t.name, t.role, t.mute, t.gain_db) for t in p.tracks] == [("Tromba · Pablo", "brass", False, -2), ("Altro · Pablo", "other", False, -2), ("Altro · Pablo", "other", True, -2)]
    assert all((c.start, c.offset, c.duration) == (1, 0.5, 2) for t in p.tracks for c in t.clips)


def test_one_instrument_only_changes_the_name(manager, store, finti):
    p = _altro(store)
    finti["strumenti"] = lambda voci: ({"synth": voci["other"]}, {"synth": "Synth"})
    assert manager.wait(manager.submit("separate", {"trackId": "o"}, p.id).id).status == "done"
    t, = store.get(p.id).tracks
    assert (t.id, t.name, t.role, t.mute, t.clips[0].asset_id) == ("o", "Synth", "synth", False, p.tracks[0].clips[0].asset_id)
    # e se non si riconosce niente, non cambia niente e lo dice
    p = _altro(store)
    finti["strumenti"] = lambda voci: (voci, {})
    r = manager.wait(manager.submit("separate", {"trackId": "o"}, p.id).id)
    assert r.status == "error" and "resta com'è" in r.error and len(store.get(p.id).tracks) == 1


def test_without_the_second_model_the_six_tracks_stay(manager, store, finti, brano):
    def manca(voci):
        raise weights.ErroreModello("Niente rete")
    finti["strumenti"] = manca
    r = manager.wait(manager.submit("import.file", {"path": str(brano)}).id)
    assert r.status == "done" and [t.name for t in store.get(r.result["projectId"]).tracks] == ["Voce", "Batteria", "Brano originale"]


def test_clear_errors(manager, store, finti, tmp_path):
    p = store.create("X")
    assert "non esiste" in manager.wait(manager.submit("separate", {"trackId": "boh"}, p.id).id).error
    assert "vuoto" in manager.wait(manager.submit("analyze", {}, p.id).id).error
    assert "non esiste" in manager.wait(manager.submit("import.file", {"path": str(tmp_path / "no.wav")}).id).error
    assert "link non è valido" in manager.wait(manager.submit("import.url", {"url": "ciao"}).id).error


VERI = Path(os.environ.get("PLAK_MODELS") or Path.home() / "Library/Application Support/Plak/models")


@pytest.mark.skipif(not (os.environ.get("PLAK_PROVA_MODELLI") and list(VERI.glob("media/bs-roformer-sw/*-f16.safetensors"))),
                    reason="prova coi modelli veri: PLAK_PROVA_MODELLI=1, dopo il primo uso")
def test_real_models(home, monkeypatch):
    monkeypatch.setenv("PLAK_MODELS", str(VERI))
    t = np.arange(48_000 * 12) / 48_000
    basso = 0.3 * np.sign(np.sin(2 * np.pi * 55 * t)) * np.exp(-6 * (t % 0.5))
    cassa = 0.8 * np.sin(2 * np.pi * 50 * (t % 0.5) + 8 * np.exp(-60 * (t % 0.5))) * np.exp(-18 * (t % 0.5))
    mix = np.repeat((basso * 0.5 + cassa * 0.6).astype(np.float32)[:, None], 2, 1)
    try:
        y = separation.separate(mix)
        assert set(y) == set(separation.STEMS) and all(v.shape == mix.shape for v in y.values())
        np.testing.assert_allclose(sum(y.values()), mix, atol=1e-5)
        forza = {n: float(np.sqrt((v**2).mean())) for n, v in y.items()}
        assert forza["vocals"] < 0.05 * max(forza["bass"], forza["drums"])
        r = analysis.analyze(mix)
        assert r["bpm"] == pytest.approx(120, abs=0.5)
    finally:
        separation.chiudi(), analysis.chiudi()
