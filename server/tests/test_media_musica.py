"""L'analisi senza i suoi pesi: ciò che si calcola un passo alla volta, le scelte, la preparazione dei modelli."""
import json

import numpy as np
import pytest

from plak.media import analysis, weights
from plak.media.musica import accordi, beat, nativo
from plak.media.musica.reti import FPS
from test_core_support import *  # noqa: F403


@pytest.mark.parametrize("backwards", [False, True])
def test_gru_matches_the_formula(backwards):
    rng = np.random.default_rng(1)
    t, n, h = 40, 7, 24
    x, wi, wh = rng.normal(size=(t, n)), rng.normal(size=(3 * h, n)) * 0.3, rng.normal(size=(3 * h, h)) * 0.3
    bi, bh = rng.normal(size=3 * h), rng.normal(size=3 * h)
    sig = lambda v: 1 / (1 + np.exp(-v))  # noqa: E731
    state, expected = np.zeros(h), np.zeros((t, h))
    for i in (reversed(range(t)) if backwards else range(t)):
        ri, zi, ni = np.split(wi @ x[i] + bi, 3)
        rh, zh, nh = np.split(wh @ state + bh, 3)
        r, z = sig(ri + rh), sig(zi + zh)
        state = (1 - z) * np.tanh(ni + r * nh) + z * state
        expected[i] = state
    out = nativo.gru(*(a.astype(np.float32) for a in (x, wi, wh, bi, bh)), backwards)
    np.testing.assert_allclose(out, expected, atol=2e-5)


def _heard(bpm: float, meter: int, seconds: float) -> dict:
    """Ciò che la rete direbbe di un metronomo."""
    n = int(seconds * FPS)
    at = (np.arange(n) + 0.5) / FPS * bpm / 60
    near = lambda every: np.exp(-0.5 * ((at - np.round(at / every) * every) * 60 / bpm / 0.03) ** 2)  # noqa: E731
    left = (meter - np.floor(at + 1e-6) % meter).astype(int)
    unit = np.zeros((n, 4), np.float32)
    unit[:, 1] = 1
    return {"beat": near(1) * 0.98, "downbeat": near(meter) * 0.98, "bar_beats": np.eye(16)[np.full(n, meter - 1)], "beats_left": np.eye(16)[left - 1],
            "bar_unit": unit, "beat_offset": (np.round(at) - at) * 60 / bpm * FPS}


@pytest.mark.parametrize("bpm,meter", [(120, 4), (92, 3), (75, 4)])
def test_beats_follow_a_metronome(bpm, meter):
    r = beat.segui(_heard(bpm, meter, 30))
    beats, bars = np.array(r["beats"]), np.array(r["downbeats"])
    assert 60 / np.median(np.diff(beats)) == pytest.approx(bpm, rel=0.02)
    assert np.median(np.diff(bars)) == pytest.approx(meter * 60 / bpm, rel=0.02)
    assert {b["beats"] for b in r["bars"][1:-1]} == {meter} and {b["unit"] for b in r["bars"][1:-1]} == {4}


def test_chords_change_where_they_are_heard():
    """Do, La minore, Fa, Sol: una battuta l'uno."""
    flat = {"offered": 29, "hits_bass": 29, "hits_chord": 29, "dur_chord": 12, "dur_bass": 12, "teacher": (241, 241), "labels": (241, 241)}
    tables = accordi.tabelle({k: np.ones(v) for k, v in flat.items()})
    major, minor = accordi.QUALITA.index(""), accordi.QUALITA.index("m")
    wanted = [(major, 0), (minor, 9), (major, 5), (major, 7)]
    beats = np.arange(0, 16.01, 0.5)
    n = int(16 * FPS)
    acc, bass, change = np.full((n, accordi.NESSUNO + 1), 1e-5, np.float32), np.full((n, 13), 0.01, np.float32), np.full(n, 0.02, np.float32)
    for i in range(8):
        q, root = wanted[i % 4]
        a, b = round(i * 2 * FPS), round((i + 1) * 2 * FPS)
        acc[a:b, 12 * q + root], bass[a:b, root], change[a] = 0.95, 0.9, 0.95
    grid = {"beats": beats.tolist(), "downbeats": beats[::4].tolist(), "keys": [{"start": 0.0, "end": 16.0, "key": "C:major"}]}
    r = accordi.scegli(acc, bass, change, grid, tables)
    assert [c["symbol"] for c in r] == ["C", "Am", "F", "G"] * 2
    np.testing.assert_allclose([c["start"] for c in r], np.arange(8) * 2, atol=1 / FPS)


def test_chords_are_spelled_in_their_key():
    assert accordi.simbolo(8, "", 8, "E:major") == "G#" and accordi.simbolo(8, "", 8, "F:minor") == "Ab"
    assert accordi.simbolo(9, "7", 1, "D:major") == "A7/C#"


def test_models_are_prepared_once_and_the_originals_go(tmp_path, monkeypatch):
    """Scarica, converte in un file solo e lascia sul disco soltanto quello."""
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))   # mai la cartella vera: qui si cancella
    monkeypatch.delenv("PLAK_MODELS")
    made = []

    def download(files, *_):
        for p in files:
            f = weights.cartella() / p.file
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x")

    def call(what, args, *_):
        made.append(what)
        f = analysis.convertito()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"pesi")

    monkeypatch.setattr(weights, "scarica_tutti", download)
    monkeypatch.setattr(analysis._processo, "chiama", call)
    assert analysis.da_scaricare() > 900
    analysis.prepara()
    analysis.prepara()
    assert made == ["converti"] and analysis.da_scaricare() == 0
    assert not [p for p in weights.ANALISI_16 if (weights.cartella() / p.file).exists()]


def test_the_two_halves_of_the_encoder_give_the_original(tmp_path):
    """Every tensor from the source that has it already rounded, or from the original: the same names, shapes and bits as converting the original."""
    import mlx.core as mx

    from plak.media.musica import reti

    rng = np.random.default_rng(3)
    shapes = {"attn.q.weight": (6, 6), "ffn1.fc1.weight": (8, 6), "final_norm.weight": (6,), "conv.pointwise_in.weight": (12, 6, 1), "conv.depthwise.weight": (6, 1, 5)}
    theirs = {"attn.q": "attn.query_proj", "ffn1.fc1": "ffn1.w_1", "final_norm": "final_layer_norm", "conv.pointwise_in": "conv_module.conv_block.1",
              "conv.depthwise": "conv_module.conv_block.3"}
    whole = {f"encoder.layers.0.{k}": mx.array(rng.normal(size=s).astype(np.float32)) for k, s in shapes.items()}
    whole |= {"encoder.stages.0.weight": mx.array(rng.normal(size=(4, 4)).astype(np.float32)), "encoder.mel": mx.array(rng.normal(size=9).astype(np.float32))}
    light = {"encoder.layers.0." + theirs[k.removesuffix(".weight")] + ".weight": whole[f"encoder.layers.0.{k}"].astype(mx.float16) for k in shapes}
    light["encoder.layers.0.attn.query_proj.weight"] += 1          # not the same there: it must come from the original

    def cut(name, tensors, wanted):
        mx.save_safetensors(str(tmp_path / f"{name}.safetensors"), tensors)
        data = (tmp_path / f"{name}.safetensors").read_bytes()
        n = 8 + int.from_bytes(data[:8], "little")
        spans = [(0, n), *sorted(tuple(n + x for x in t["data_offsets"]) for k, t in json.loads(data[8:n]).items() if wanted(k))]
        (tmp_path / name).write_bytes(b"".join(data[a:b] for a, b in spans))
        return reti.ritagliati(tmp_path / name, tuple(spans))

    halves = cut("a", light, lambda k: "layers" in k and "query" not in k) | cut("b", whole, lambda k: "layers" not in k and k != "__metadata__" or "attn" in k)
    out, expected = reti.converti(halves, {}), reti.converti(whole, {})
    assert out.keys() == expected.keys()
    assert all(out[k].dtype == v.dtype and np.array_equal(np.array(out[k]), np.array(v)) for k, v in expected.items())


def test_key_is_written_like_its_chords():
    from plak.media.analysis import _tonalita
    assert _tonalita([{"key": "D#:major", "start": 0, "end": 10}, {"key": "C:minor", "start": 10, "end": 12}]) == "Eb major"
    assert _tonalita([{"key": "F#:minor", "start": 0, "end": 10}]) == "F# minor"
