"""Motore audio: binding nativo, stem, e parità con il wasm che gira nel browser."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from plak.core import engine_native as en
from plak.core.models import AutomationPoint, Clip, Effect, Master, Project, Track

SR = 48_000
RENDER_JS = en.ENGINE_DIR / "tests/wasm.mjs"
WASM = en.ENGINE_DIR.parent / "web/public/engine/plak-engine.wasm"


def fx(kind, **params):
    return Effect(id=f"fx_{kind}", type=kind, params=params)


CHAINS = [
    [fx("eq", lowGain=4, midGain=-3, highGain=3), fx("compressor", threshold=-24)],
    [fx("saturation", drive=0.6, mix=0.7), fx("reverb", space="cathedral", mix=0.4, decay=6.5)],
    [fx("filter", mode="hp", freq=180), fx("delay", timeMs=310, pingpong=1)],
    [fx("chorus"), fx("reverb", space="plate")],
    [fx("tremolo", rate=4.5), fx("width", width=1.6)],
    [fx("crush", bits=10), fx("reverb", space="room")],
    [fx("compressor", ratio=6), fx("duck", source="t0", amountDb=9)],
    [fx("eq", highGain=-6), fx("reverb", space="hall", mix=0.3)],
    [fx("saturation", drive=0.3), fx("delay", timeMs=125)],
    [fx("eq", midGain=5), fx("compressor")],
]


def material(seconds: float, count: int) -> dict[str, np.ndarray]:
    """Colpi di rumore e accordi: transitori e note tenute."""
    rng = np.random.default_rng(1)
    t = np.arange(int(seconds * SR)) / SR
    out = {}
    for k in range(count):
        f = 55 * 2 ** (k * 5 / 12)
        env = np.exp(-((t * (1 + k % 3)) % 1) * 6)
        mono = 0.12 * np.sin(2 * np.pi * f * t) + 0.08 * env * rng.standard_normal(len(t))
        out[f"a{k}"] = np.stack([mono, np.roll(mono, 31 * k)], 1).astype(np.float32)
    return out


def song(seconds: float, count: int = 10, effects: bool = True) -> Project:
    tracks = [
        Track(id=f"t{k}", name=f"T{k}", kind="audio", gain_db=-2.0 - k % 4, pan=(k % 5 - 2) / 3,
              clips=[Clip(id=f"c{k}", duration=seconds, asset_id=f"a{k}", fade_in=0.05 * (k % 2))],
              effects=CHAINS[k % len(CHAINS)] if effects else [])
        for k in range(count)
    ]
    if count > 1:
        tracks[1].automation = {"gainDb": [AutomationPoint(time=0, value=-12), AutomationPoint(time=seconds, value=0)],
                                "fx_reverb.mix": [AutomationPoint(time=0, value=0.1), AutomationPoint(time=seconds, value=0.6)]}
    return Project(id="p", name="prova «è»", duration=seconds, tracks=tracks, master=Master(gain_db=3, effects=[fx("eq", lowGain=1.5)]))


def reader(assets):
    return lambda a, s, n: assets[a][s : s + n]


def db(x):
    return 20 * np.log10(max(float(x), 1e-30))


def test_render_semplice_e_intervallo():
    a = material(2, 1)
    p = song(2, 1, effects=False)
    p.tracks[0].gain_db = 0
    p.tracks[0].clips[0].fade_in = 0
    p.tracks[0].pan = 0
    full = en.render(p, reader(a), apply_master=False)
    assert full.shape == (2 * SR, 2) and full.dtype == np.float32
    body = 2 * SR - 96  # gli ultimi 2 ms sono la micro-dissolvenza di fine clip
    np.testing.assert_array_equal(full[:body], a["a0"][:body])
    part = en.render(p, reader(a), start=0.51, end=1.27, apply_master=False)
    np.testing.assert_array_equal(part, a["a0"][round(0.51 * SR) : round(1.27 * SR)])


def test_scelta_tracce_ignora_muto_e_solo():
    a = material(1, 2)
    p = song(1, 2, effects=False)
    p.tracks[0].mute = True
    p.tracks[1].solo = True
    assert np.abs(en.render(p, reader(a), track_ids=["t0"])).max() > 0.05
    p.tracks[1].solo = False
    p.tracks[1].mute = True
    assert np.abs(en.render(p, reader(a))).max() == 0


def test_stem_sommati_uguali_al_mix():
    a = material(3, 7)
    p = song(3, 7)
    mix = en.render(p, reader(a), apply_master=False, tail=1).astype(np.float64)
    stems = sum(en.render(p, reader(a), track_ids=[t.id], apply_master=False, tail=1).astype(np.float64) for t in p.tracks)
    assert db(np.abs(mix - stems).max()) < -130
    assert np.abs(mix[3 * SR + 4800 :]).max() > 1e-3  # la coda c'è


def test_code_degli_strumenti_nel_mixdown():
    a = material(3, 2)
    p = song(1, 2, effects=False)
    for t in p.tracks:
        t.kind = "midi"
        t.clips = [Clip(id=f"m{t.id}", duration=1, notes=[], render_asset_id=t.clips[0].asset_id)]
    out = en.render(p, reader(a), tail=3)
    level = lambda x, y: db(np.abs(out[int(x * SR) : int(y * SR)]).max())  # noqa: E731
    assert level(1.2, 2.9) > -25 and level(3.2, 3.9) < -100, (level(1.2, 2.9), level(3.2, 3.9))
    p.tracks[0].clips[0].fade_out = p.tracks[1].clips[0].fade_out = 0.1
    out = en.render(p, reader(a), tail=3)
    assert level(1.2, 3.9) < -100, level(1.2, 3.9)


def test_errori_chiari():
    p = song(1, 1)
    with pytest.raises(KeyError):
        en.render(p, reader({}))
    assert en.render(p, reader({}), start=1, end=1).shape == (0, 2)


def write_case(folder: Path, p: Project, assets) -> None:
    (folder / "project.json").write_bytes(en.project_json(p))
    for k, v in assets.items():
        v.tofile(folder / f"{k}.f32")


@pytest.mark.skipif(not shutil.which("node"), reason="serve node")
def test_parita_nativo_wasm(tmp_path):
    seconds = 8
    a = material(seconds, 10)
    p = song(seconds)
    native = en.render(p, reader(a)).astype(np.float64)
    write_case(tmp_path, p, a)
    r = subprocess.run(["node", str(RENDER_JS), str(tmp_path), "0", str(seconds * SR)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    wasm = np.fromfile(tmp_path / "wasm.f32", dtype=np.float32).reshape(-1, 2).astype(np.float64)
    diff = db(np.abs(native - wasm).max())
    print(f"livello {db(np.abs(native).max()):.1f} dBFS, differenza {diff:.1f} dBFS, {json.loads(r.stdout)}")
    assert np.abs(native).max() > 0.2
    assert diff < -100
