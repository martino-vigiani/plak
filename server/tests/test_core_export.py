import json
import subprocess
import sys
import types
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from plak.core import assets, mixdown, paths
from plak.core.jobs import JobManager
from plak.core.store import renders_dir
from plak.core.store import store as the_store
from test_core_support import *  # noqa: F403
from test_core_support import SR, FakeRender, clip, sine, song


def simple_engine(project, read_pcm, start, end, track_ids=None, apply_master=True, tail=0.0, progress=None):
    """Mixer minimo: somma le clip non mute, guadagno del master, limiter a taglio."""
    n = round((end - start + tail) * SR)
    out = np.zeros((n, 2), np.float32)
    for t in project.tracks:
        if t.mute or (track_ids and t.id not in track_ids):
            continue
        for c in t.clips:
            asset = c.render_asset_id or c.asset_id
            if not asset:
                continue
            pcm = read_pcm(asset, round(c.offset * SR), round(c.duration * SR))
            at = round((c.start - start) * SR)
            a, b = max(0, at), min(n, at + len(pcm))
            if b > a:
                out[a:b] += pcm[a - at:b - at]
    if apply_master:
        out *= 10 ** (project.master.gain_db / 20)
        ceiling = 10 ** (project.master.ceiling_db / 20)
        np.clip(out, -ceiling, ceiling, out=out)
    return out


@pytest.fixture
def engine(home, monkeypatch):
    from plak import core
    module = types.ModuleType("plak.core.engine_native")
    module.render = simple_engine
    monkeypatch.setitem(sys.modules, "plak.core.engine_native", module)
    monkeypatch.setattr(core, "engine_native", module, raising=False)
    the_store._entries.clear()
    yield
    the_store._entries.clear()


def export(p, tmp_path, **kw):
    args = {"format": "wav24", "start": None, "end": None, "stems": False, "target_lufs": None, **kw}
    return mixdown.export_files(p.json_dict(), str(tmp_path / "lavoro"), **args)


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path], capture_output=True, text=True)
    return json.loads(out.stdout)


@pytest.fixture
def tune(engine, tmp_path):
    p = song(the_store)
    cover = the_store.asset_folder(p.id).parent / "c.png"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=321x181", "-frames:v", "1", str(cover)], check=True)
    return the_store.apply(p.id, [{"op": "project.update", "patch": {"name": "Il mare / d'inverno: \"live\"",
                                   "source": {"title": "Il mare d'inverno", "artist": "Le Maree", "thumbnail": "c.png"}}}])


@pytest.mark.parametrize("fmt,codec,bits", [("wav24", "pcm_s24le", 24), ("wav32", "pcm_f32le", 32), ("flac", "flac", 24), ("mp3", "mp3", None), ("m4a", "aac", None)])
def test_formats_sound_the_same(tune, tmp_path, fmt, codec, bits):
    r = export(tune, tmp_path, format=fmt)
    path = Path(r["path"])
    assert path.parent == paths.exports_dir() and r["file"].startswith("Il mare d'inverno live.")
    info = probe(path)
    audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert audio["codec_name"] == codec and audio["sample_rate"] == "48000" and audio["channels"] == 2
    if bits:
        assert int(audio.get("bits_per_raw_sample") or audio["bits_per_sample"]) == bits
    else:
        assert int(audio["bit_rate"]) > {"mp3": 310_000, "m4a": 120_000}[fmt]  # il sinusoide puro costa poco in AAC
    tags = {k.lower(): v for k, v in info["format"]["tags"].items()}
    assert tags["title"] == "Il mare d'inverno" and tags["artist"] == "Le Maree"
    assert any(s["codec_type"] == "video" for s in info["streams"]) == (fmt in ("flac", "mp3", "m4a"))

    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-map", "0:a", "-f", "f32le", "-"], capture_output=True).stdout
    got = np.frombuffer(raw, np.float32).reshape(-1, 2)
    want = simple_engine(tune, lambda a, s, n: the_store.read_asset(tune.id, a, s, n), 0, 4)
    n = min(len(got), len(want))
    assert abs(n - 4 * SR) < 0.1 * SR
    error = got[2000:n - 2000] - want[2000:n - 2000]
    snr = 10 * np.log10(np.mean(want ** 2) / np.mean(error ** 2)) if error.any() else 999
    assert snr > {"wav24": 125, "wav32": 140, "flac": 125, "mp3": 25, "m4a": 25}[fmt], snr
    assert not list((tmp_path / "lavoro").glob("*.tmp.wav"))


def test_dither_removes_distortion():
    # un segnale sotto un LSB sparirebbe; col dither resta, e l'errore non dipende dal segnale
    lsb = 2.0 ** -23
    x = sine(1000, 1.0, 0.4 * lsb)
    q = np.concatenate(list(mixdown.blocks24(x, seed=1))) / 2.0 ** 31
    t = np.arange(SR) / SR
    level = 2 * np.mean(q[:, 0] * np.sin(2 * np.pi * 1000 * t))
    assert level == pytest.approx(0.4 * lsb, rel=0.1)
    assert np.std(q[:, 0] - x[:, 0]) == pytest.approx(0.5 * lsb, rel=0.1)  # TPDF: sqrt(3/12) LSB
    assert np.abs(next(mixdown.blocks24(np.full((10, 2), 1.5, np.float32)))).max() <= 2 ** 31 - 1


def test_target_lufs_and_ranges(tune, tmp_path):
    r = export(tune, tmp_path, target_lufs=-20, start=1, end=3)
    assert r["lufs"] == pytest.approx(-20, abs=0.3) and r["duration"] == 2.0
    again = export(tune, tmp_path, target_lufs=-20, start=1, end=3)
    assert again["file"] == r["file"].replace(".wav", " (2).wav")
    assert r["peakDb"] < 0


def test_stems_add_up_to_the_mix(tune, tmp_path):
    r = export(tune, tmp_path, format="wav32", stems=True)
    assert [Path(s).name for s in r["stems"]] == ["01 Voce.wav", "02 Batteria.wav", "03 Piano.wav"]
    total = sum(sf.read(paths.exports_dir() / s, dtype="float32")[0] for s in r["stems"])
    ids = [clip(tune, "voce").asset_id, clip(tune, "batt").asset_id]
    want = sum(np.array(the_store.read_asset(tune.id, i)) for i in ids)
    assert np.abs(total[:len(want)] - want).max() < 1e-6


def test_tail_is_kept_then_trimmed():
    audio = np.zeros((5 * SR, 2), np.float32)
    audio[: 2 * SR] = 0.5
    audio[2 * SR:3 * SR] = 0.01
    out = mixdown.trim_tail(audio, 2 * SR)
    assert abs(len(out) - 3 * SR) <= 1 and abs(out[-1, 0]) < 1e-3 and out[SR, 0] == 0.5
    assert len(mixdown.trim_tail(audio[: 2 * SR], 2 * SR)) == 2 * SR


def test_clean_names():
    assert mixdown.clean_name("  ../..\x00/etc:passwd. ") == "etc passwd"
    assert mixdown.clean_name("???") == "Senza titolo"
    assert len(mixdown.clean_name("è" * 400).encode()) <= 160


def native_ready():
    try:
        from plak.core import engine_native
        ready = getattr(engine_native, "available", lambda: True)
        return bool(ready())
    except Exception:
        return False


@pytest.mark.skipif(not native_ready(), reason="motore nativo non compilato")
def test_real_export_job(home):
    """Il giro completo: lavoro, processo a parte, motore vero, file."""
    from plak.core.renderer import Renderer
    import plak.core.handlers  # noqa: F401
    the_store._entries.clear()
    the_store.renderer = Renderer(the_store, run=FakeRender())
    p = song(the_store)
    m = JobManager(the_store)
    try:
        j = m.wait(m.submit("export", {"format": "flac", "stems": True, "targetLufs": -16}, p.id).id, 120)
        assert j.status == "done", j.error
        assert j.result["lufs"] == pytest.approx(-16, abs=0.5) and j.result["peakDb"] <= -0.8
        assert len(j.result["stems"]) == 3 and Path(j.result["path"]).exists()
        assert not list(paths.cache_dir().glob("export-*"))
        audio = sf.read(j.result["path"], dtype="float32")[0]
        spectrum = np.abs(np.fft.rfft(audio[SR:2 * SR, 0]))
        assert {80, 440} == set(np.argsort(spectrum)[-2:].tolist())  # si sentono le due sinusoidi vere
        bad = m.wait(m.submit("export", {"start": 99}, p.id).id)
        assert bad.status == "error" and "0 a 4.0" in bad.error
    finally:
        m.shutdown()
        the_store.renderer.close()
        the_store.renderer = None
        the_store._entries.clear()


@pytest.mark.skipif(not native_ready(), reason="motore nativo non compilato")
def test_last_note_rings_out(home, tmp_path):
    """La clip finisce con le note, il suono no: l'export intero tiene la coda, un tratto scelto la taglia."""
    from plak.core.renderer import Renderer

    def ringing(spec, source, low):
        audio = sine(300, 6.0) * np.exp(-np.arange(6 * SR) / (0.6 * SR), dtype=np.float32)[:, None]
        assets.write_asset(renders_dir(), spec.asset_id, audio)

    the_store._entries.clear()
    the_store.renderer = Renderer(the_store, run=ringing)
    try:
        p = the_store.create("Coda")
        the_store.apply(p.id, [{"op": "track.add", "track": {"name": "P", "kind": "midi", "instrument": "x", "clips": [
            {"notes": [{"pitch": 60, "start": 0, "duration": 1}]}]}}])
        assert the_store.renderer.wait(p.id, 10)
        p = the_store.get(p.id)
        assert p.duration == 1.0  # resta sulle note
        whole = export(p, tmp_path)
        assert 4.0 < whole["duration"] < 6.0  # -70 dBFS dopo circa 4,4 s
        audio = sf.read(whole["path"], dtype="float32")[0]
        level = lambda t: np.sqrt(np.mean(audio[int(t * SR):int((t + 0.1) * SR)] ** 2))
        assert level(2) == pytest.approx(level(0.5) * np.exp(-1.5 / 0.6), rel=0.05)  # si spegne da sola
        assert export(p, tmp_path, start=0, end=0.5)["duration"] == 0.5
    finally:
        the_store.renderer.close()
        the_store.renderer = None
        the_store._entries.clear()


def test_flac_from_audio_that_is_not_contiguous(tmp_path):
    import soundfile as sf
    audio = np.random.default_rng(1).uniform(-0.5, 0.5, (30_000, 2)).astype(np.float32)
    mixdown.write_file(tmp_path / "a.flac", np.asfortranarray(audio), "flac", {})
    assert np.abs(sf.read(tmp_path / "a.flac")[0] - audio).max() < 2 ** -21
