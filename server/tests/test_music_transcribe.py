"""Trascrizione vera, dal processo dei modelli alle note. Si salta se i trascrittori non sono installati."""
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest

from plak.core.models import SAMPLE_RATE, Note
from plak.music import transcribe, transcribe_env

REAL = Path.home() / "Library/Application Support/Plak"


@pytest.fixture()
def models(monkeypatch, tmp_path):
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    monkeypatch.setenv("PLAK_MODELS", os.environ.get("PLAK_MODELS") or str(REAL / "models"))
    monkeypatch.setenv("PLAK_INSTRUMENTS", os.environ.get("PLAK_INSTRUMENTS") or str(REAL / "instruments"))
    if not transcribe_env.ready():
        pytest.skip("trascrittori non installati")


def f1(ref: list[Note], est: list[Note], tolerance: float = 0.05) -> float:
    free, hit = list(est), 0
    for r in ref:
        near = [e for e in free if e.pitch == r.pitch and abs(e.start - r.start) <= tolerance]
        if near:
            free.remove(min(near, key=lambda e: abs(e.start - r.start)))
            hit += 1
    return 2 * hit / max(1, len(ref) + len(est))


def play(instrument: str, notes: list[Note], seconds: float) -> np.ndarray:
    from plak.instruments import catalog
    from plak.instruments.render import render_notes

    if not catalog.installato(instrument):
        pytest.skip(f"{instrument} non installato")
    return render_notes(instrument, notes, seconds)[:int(seconds * SAMPLE_RATE)]


def test_basso(models):
    pitches = [28, 28, 35, 40, 33, 33, 45, 31, 38, 36, 36, 43]
    ref = [Note(pitch=p, start=0.3 + i * 0.5, duration=0.42, velocity=0.6 + 0.3 * (i % 2)) for i, p in enumerate(pitches)]
    audio = play("bass.electric.finger", ref, 7)
    got = transcribe.transcribe(audio, "bass")
    assert f1(ref, got) > 0.85
    assert f1([n.model_copy(update={"pitch": n.pitch + 1}) for n in ref], got) < 0.4


def test_batteria(models):
    ref = [Note(pitch=p, start=0.25 + s * 0.25, duration=0.1, velocity=0.9) for s in range(24) for p in ([36] if s % 4 == 0 else []) + ([38] if s % 4 == 2 else []) + [42]]
    got = transcribe.transcribe(play("drums.standard", ref, 7), "drums")
    assert f1([n for n in ref if n.pitch == 36], [n for n in got if n.pitch == 36]) > 0.85
    assert f1([n for n in ref if n.pitch == 38], [n for n in got if n.pitch == 38]) > 0.85
    assert {n.pitch for n in transcribe.transcribe(play("drums.standard", ref, 7), "kick")} == {36}


def test_pianoforte(models):
    ref = [Note(pitch=p, start=0.3 + b * 0.75, duration=0.7, velocity=0.7) for b in range(8) for p in ((48, 64, 67, 72), (45, 60, 64, 69))[b % 2]]
    assert f1(ref, transcribe.transcribe(play("piano.grand", ref, 7), "piano")) > 0.9


def test_silenzio(models):
    assert transcribe.transcribe(np.zeros((SAMPLE_RATE, 2), np.float32), "piano") == []


def test_errore_del_modello_arriva_in_chiaro(models):
    with pytest.raises(transcribe_env.TranscriptionError, match="non riuscita"):
        transcribe_env.run(np.ones((SAMPLE_RATE, 2), np.float32) * 0.1, {"piano": {"device": "boh"}})


def test_il_trascrittore_non_resta_orfano(models):
    """Se chi lo ha lanciato sparisce, il processo esce da solo."""
    import json
    import tempfile

    from plak.media.processo import scambio

    with tempfile.TemporaryDirectory() as box, scambio(60 * SAMPLE_RATE, 2) as (name, audio):
        audio[:] = np.random.default_rng(0).normal(0, 0.1, audio.shape)
        Path(f"{box}/job.json").write_text(json.dumps({"audio": name, "shape": audio.shape, "engines": {"piano": {"device": "cpu"}}, "out": f"{box}/out.npz"}))
        child = subprocess.Popen([str(transcribe_env._python()), "-IB", str(transcribe_env.WORKER), f"{box}/job.json"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        child.stdout.readline()
        child.stdin.close()
        assert child.wait(10) == 3


def test_percorso_veloce_uguale_a_quello_di_transkun(models, tmp_path):
    """La ricerca riscritta in numpy trova gli stessi intervalli dell'originale, anche con l'inizio forzato."""
    script = tmp_path / "prova.py"
    script.write_text(f"""
import sys; sys.path.insert(0, {str(transcribe_env.HERE)!r})
import torch
if not hasattr(torch.jit, "script"): torch.jit.script = lambda fn: fn
from importlib import import_module
import transcribe_fast
old = import_module("transkun.CRF.NeuralSemiCRFInterval").viterbiBackward
torch.manual_seed(0); found = 0
for start in (None, [5, 0, 30, 59, 12, 7]):
    score, rest = torch.randn(60, 60, 6) - 1.0, torch.randn(59, 6)
    a, b = old(score, rest, start), transcribe_fast.best_path(score, rest, start)
    assert a == b, (a, b)
    found += sum(map(len, a))
assert found > 50
""")
    done = subprocess.run([str(transcribe_env._python()), "-IB", str(script)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-600:]


def test_avanzamento_a_piccoli_passi(models):
    """Chitarra: la barra si muove durante l'ascolto di tutti e tre i modelli e non torna indietro."""
    ref = [Note(pitch=p, start=0.3 + i * 0.5, duration=0.45, velocity=0.8) for i, p in enumerate([52, 55, 59, 64, 60, 57] * 6)]
    seen: list[float] = []
    got = transcribe.transcribe(play("piano.grand", ref, 19), "guitar", progress=lambda value, message=None: seen.append(value))
    assert f1(ref, got) > 0.9
    assert seen == sorted(seen) and seen[-1] > 0.99
    assert max(b - a for a, b in zip(seen, seen[1:])) < 0.35
