"""Importazione (ordine e annullamento), processi di calcolo, un modello alla volta, file rotti."""
import json
import os
import subprocess
import sys
import threading
import time

import numpy as np
import pytest

from plak.core import ram
from plak.core.errors import OpError
from plak.media import analysis, importer, separation
from plak.media.processo import Processo
from plak.media.weights import Annullato, ErroreModello
from plak.music import lyrics, transcribe_env
from plak.neural import client as neural
from test_core_support import *  # noqa: F403
from test_media_jobs import ANALISI, brano, finti, manager  # noqa: F401  (attrezzi dei lavori)


def test_import_leaves_nothing_to_undo(manager, store, finti, brano):
    r = manager.wait(manager.submit("import.file", {"path": str(brano)}).id)
    pid = r.result["projectId"]
    assert store.history(pid) == []
    with pytest.raises(OpError):
        store.undo(pid)
    assert len(store.get(pid).tracks) == 3


def test_tracks_arrive_before_the_analysis(manager, store, finti, brano, monkeypatch):
    seen = []

    def analyze(audio, stems=None, progress=None, cancelled=None):
        project = store.get(store.list_projects()[0]["id"])
        seen.append([t.name for t in project.tracks])
        return ANALISI

    monkeypatch.setattr(analysis, "analyze", analyze)
    assert manager.wait(manager.submit("import.file", {"path": str(brano)}).id).status == "done"
    assert seen == [["Voce", "Batteria", "Brano originale"]]


def test_analysis_does_not_overwrite_a_tempo_chosen_meanwhile(manager, store, finti, brano, monkeypatch):
    def analyze(audio, stems=None, progress=None, cancelled=None):
        store.apply(store.list_projects()[0]["id"], [{"op": "project.setTempo", "bpm": 100}])
        return ANALISI

    monkeypatch.setattr(analysis, "analyze", analyze)
    r = manager.wait(manager.submit("import.file", {"path": str(brano)}).id)
    p = store.get(r.result["projectId"])
    assert r.status == "done" and p.bpm == 100 and p.beats == [] and "nel frattempo" in r.result["warning"]


# --- processi di calcolo --------------------------------------------------------------

SERVICE = r"""
import subprocess, time
from plak.media.servizio import servi
def eco(ctx): return 1
def lento(ctx): subprocess.run(["/bin/sleep", "36.375"]); return 1
def pieno(ctx): raise OSError("96000 requested and 0 written")
servi({"eco": eco, "lento": lento, "pieno": pieno}, quiete=0.3)
"""


def ps(*args):
    return subprocess.run(["/bin/ps", *args], capture_output=True, text=True).stdout


def sleeping():
    return [l for l in ps("-axo", "stat=,command=").splitlines() if "sleep 36.375" in l and not l.strip().startswith("Z")]


def wait_until(check, timeout=10.0):
    end = time.monotonic() + timeout
    while not check() and time.monotonic() < end:
        time.sleep(0.05)
    return check()


@pytest.fixture
def service(home):
    p = Processo("prova", lambda: [sys.executable, "-c", SERVICE])
    yield p
    p.chiudi()


def test_idle_process_leaves_no_zombie(service):
    assert service.chiama("eco", {}) == 1
    pid = service.pid
    assert wait_until(lambda: not ps("-o", "stat=", "-p", str(pid)).strip(), 5)


def test_cancelling_also_stops_what_the_process_started(service):
    with pytest.raises(Annullato):
        service.chiama("lento", {}, cancelled=lambda: bool(sleeping()))
    assert wait_until(lambda: not sleeping(), 5)


def test_full_disk_in_a_process_is_said(service):
    with pytest.raises(ErroreModello, match="disco è pieno"):
        service.chiama("pieno", {})


# --- un modello grande alla volta -------------------------------------------------------

class Stop(Exception):
    pass


def stop(*args, **kwargs):
    raise Stop


@pytest.fixture
def closed(monkeypatch):
    """Registra chi viene chiuso, al posto dei processi veri."""
    log = []
    fakes = {name: (lambda n=name: log.append(n)) for name in ("separazione", "analisi", "neurale")}
    monkeypatch.setattr(ram, "_close", fakes)
    return log


def test_separation_closes_the_other_models(home, closed, monkeypatch):
    monkeypatch.setattr(separation, "prepara", stop)
    with pytest.raises(Stop):
        separation.separate(sine(seconds=0.1))
    assert sorted(closed) == ["analisi", "neurale"]


def test_analysis_closes_the_other_models(home, closed, monkeypatch):
    monkeypatch.setattr(analysis, "prepara", stop)
    with pytest.raises(Stop):
        analysis.analyze(sine(seconds=3))
    assert sorted(closed) == ["neurale", "separazione"]


def test_generation_closes_the_other_models(home, closed, monkeypatch):
    monkeypatch.setattr(neural, "missing", lambda: None)
    monkeypatch.setattr(neural.NeuralClient, "_send", stop)
    with pytest.raises(Stop):
        neural.NeuralClient().generate([{}])
    assert sorted(closed) == ["analisi", "separazione"]


def test_the_words_close_the_other_models(home, closed, monkeypatch):
    monkeypatch.setattr(lyrics, "ready", lambda: True)
    monkeypatch.setattr(lyrics.subprocess, "Popen", stop)
    with pytest.raises(Stop):
        lyrics.recognise(sine(seconds=1))
    assert sorted(closed) == ["analisi", "neurale", "separazione"] and not lyrics._listening.locked()


def test_a_model_at_work_is_neither_closed_nor_waited_for(service, monkeypatch):
    """Le parole si ascoltano anche da un lavoro leggero, mentre uno pesante calcola."""
    model = neural.NeuralClient()
    model._process = asleep = subprocess.Popen(["/bin/sleep", "30"])
    monkeypatch.setattr(ram, "_close", {"separazione": service.chiudi, "neurale": model.rest})
    busy, stop = threading.Event(), threading.Event()

    def work():
        with pytest.raises(Annullato):
            service.chiama("lento", {}, cancelled=lambda: (busy.set() if sleeping() else None) or stop.is_set())

    worker = threading.Thread(target=work)
    worker.start()
    try:
        assert busy.wait(10)
        with model._lock:
            began = time.monotonic()
            ram.only("parole")
            assert time.monotonic() - began < 1 and service.pid and asleep.poll() is None
    finally:
        stop.set()
        worker.join()
        ram.only("parole")
    assert not service.pid and asleep.poll() is not None


@pytest.mark.parametrize("module,ask", [(lyrics, lambda: lyrics.recognise(sine(seconds=1))), (transcribe_env, lambda: transcribe_env.run(sine(seconds=1), {"poly": {}}))])
def test_the_tests_write_nothing_beside_the_real_models(home, closed, monkeypatch, module, ask):
    seen = []
    monkeypatch.setattr(module, "ready", lambda: True)
    monkeypatch.setattr(module.subprocess, "Popen", lambda command, **how: seen.append((command[1], how["env"]["NUMBA_CACHE_DIR"])) or stop())
    with pytest.raises(Stop):
        ask()
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE")
    assert seen == [("-IB", os.environ["NUMBA_CACHE_DIR"])] and transcribe_env.alone() == "-I"


# --- avanzamento, PATH, file rotti ---------------------------------------------------------

def test_programs_installed_in_local_bin_are_found(tmp_path, monkeypatch):
    tool = tmp_path / ".local" / "bin" / "strumento-di-prova"
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert importer.programma("strumento-di-prova") == str(tool)


def test_noise_that_looks_like_audio_is_refused(tmp_path, monkeypatch):
    """ffprobe può «riconoscere» un formato senza canali in byte a caso: prima si divideva per zero."""
    f = tmp_path / "rumore.mp3"
    f.write_bytes(os.urandom(100))
    answer = {"streams": [{"sample_rate": "48000", "channels": 0}], "format": {"format_name": "mp3"}}
    monkeypatch.setattr(importer, "programma", lambda name: name)
    monkeypatch.setattr(importer.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(answer).encode(), b""))
    with pytest.raises(importer.ErroreImport, match="non contiene audio"):
        importer.decode(f)
