"""Ascolto: ogni segnalazione con un difetto iniettato che la fa scattare e un segnale sano che non la fa scattare."""
from __future__ import annotations

import base64
import io
import json
import re
import shutil
import subprocess

import numpy as np
import pytest
import soundfile as sf
from scipy.signal import butter, sosfilt

from plak.core.models import SAMPLE_RATE as SR
from plak.music import listen
from plak.music import listen_bands as bands
from plak.music import listen_meter as meter

BPM, BEAT = 120.0, 0.5


# --- segnali ------------------------------------------------------------------

def stereo(x: np.ndarray) -> np.ndarray:
    return np.repeat(x.astype(np.float32)[:, None], 2, axis=1)


def at_lufs(x: np.ndarray, lufs: float) -> np.ndarray:
    return (x * 10 ** ((lufs - meter.loudness(x).integrated) / 20)).astype(np.float32)


def shaped(seconds: float = 12, seed: int = 1, extra=None, lufs: float = -14) -> np.ndarray:
    """Rumore con lo spettro della curva di riferimento: un «mix» senza difetti. `extra(hz)` aggiunge dB."""
    n = int(seconds * SR)
    rng = np.random.default_rng(seed)
    hz = np.fft.rfftfreq(n, 1 / SR)
    octs = np.log2(np.maximum(hz, 1) / 1000)
    target = np.interp(octs, np.log2(bands._THIRDS / 1000), bands.curve("generico"))
    target = np.where(hz < 30, -60, target)
    if extra is not None:
        target = target + extra(hz)
    gain = 10 ** (target / 20)

    def noise() -> np.ndarray:
        spec = np.exp(2j * np.pi * rng.random(len(hz))) * gain
        y = np.fft.irfft(spec, n)
        return y / np.sqrt(np.mean(y ** 2))

    mid, side = noise(), noise()
    side = sosfilt(butter(4, 300, "highpass", fs=SR, output="sos"), side)     # bassi al centro
    return at_lufs(np.stack([mid + 0.3 * side, mid - 0.3 * side], 1).astype(np.float32), lufs)


def place(seconds: float, times, sound: np.ndarray) -> np.ndarray:
    out = np.zeros(int(seconds * SR))
    for t in times:
        i = int(round(t * SR))
        part = sound[: max(0, len(out) - i)]
        out[i:i + len(part)] += part
    return out


def kick(seconds: float = 16, shift: float = 0.0, level: float = 0.5) -> np.ndarray:
    t = np.arange(int(0.25 * SR)) / SR
    hit = np.sin(2 * np.pi * (52 * t + 60 * 0.03 * (1 - np.exp(-t / 0.03)))) * np.exp(-t / 0.08) * np.minimum(1, t / 0.001)
    return stereo(level * place(seconds, np.arange(0.5, seconds - 0.3, BEAT) + shift, hit))


def hat(seconds: float = 16, shift: float = 0.0, level: float = 0.12) -> np.ndarray:
    t = np.arange(int(0.05 * SR)) / SR
    noise = sosfilt(butter(4, 7000, "highpass", fs=SR, output="sos"), np.random.default_rng(3).standard_normal(len(t)))
    return stereo(level * place(seconds, np.arange(0.25, seconds - 0.1, BEAT / 2) + shift, noise * np.exp(-t / 0.012)))


def tone(freq: float, length: float, harmonics: int = 6, fade: float = 0.01) -> np.ndarray:
    t = np.arange(int(length * SR)) / SR
    y = sum(np.sin(2 * np.pi * freq * k * t) / k ** 1.5 for k in range(1, harmonics + 1) if freq * k < 16000)
    edge = np.minimum(1, np.minimum(t / fade, (length - t) / fade))
    return y * edge


def melody(pitches, seconds: float = 16, level: float = 0.15, length: float = 0.5, shift: float = 0.0,
           harmonics: int = 6, start: float = 0.5) -> tuple[np.ndarray, list[dict]]:
    out, notes, t, i = np.zeros(int(seconds * SR)), [], start, 0
    while t + length <= seconds:
        p = pitches[i % len(pitches)]
        out += place(seconds, [t + shift], tone(440 * 2 ** ((p - 69) / 12), length * 0.95, harmonics))
        notes.append({"pitch": p, "start": t, "end": t + length * 0.95, "id": f"n{i}", "clipId": "c1", "shift": 0})
        t, i = t + length, i + 1
    return stereo(level * out), notes


def track(name: str, role: str, audio: np.ndarray, notes=None) -> dict:
    return {"id": f"trk_{name}", "name": name, "role": role, "audio": audio, "notes": notes,
            "clips": [{"id": "c1", "start": 0.0, "end": len(audio) / SR, "transpose": 0.0}]}


def mix(*tracks: dict) -> np.ndarray:
    return sum(t["audio"] for t in tracks).astype(np.float32)


def heard(audio, tracks=None, **kw) -> dict:
    kw.setdefault("bpm", BPM)
    kw.setdefault("start", 0.0)
    out = listen.report(audio, tracks=tracks, **kw)
    json.dumps(out, allow_nan=False)      # deve passare dall'API così com'è
    return out


def codes(out: dict) -> list[str]:
    return [f["code"] for f in out["findings"]]


def one(out: dict, code: str) -> dict:
    found = [f for f in out["findings"] if f["code"] == code]
    assert found, out["findings"]
    message = found[0]["message"]      # lo legge chi usa Plak: il fatto, senza sigle né operazioni
    assert found[0]["remedy"] and len(message) <= 200
    assert not re.search(r"Rimedio|LUFS|dBTP|\bdB\b|\bHz\b|\w+\.(update|add|edit)|\w=", message), message
    return found[0]


@pytest.fixture(scope="module")
def healthy() -> np.ndarray:
    return shaped()


# --- misure contro ffmpeg -----------------------------------------------------

def ffmpeg_r128(audio: np.ndarray, folder) -> tuple[float, float]:
    wav, meta = folder / "x.wav", folder / "meta.txt"
    sf.write(wav, audio, SR, subtype="FLOAT")
    subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-loglevel", "error", "-i", str(wav), "-af",
                    f"ebur128=peak=true:metadata=1,ametadata=mode=print:file={meta}", "-f", "null", "-"], check=True)
    values = dict(line.split("=", 1) for line in meta.read_text().splitlines() if line.startswith("lavfi."))
    return float(values["lavfi.r128.I"]), 20 * np.log10(float(values["lavfi.r128.true_peak"]))


def _signals():
    t = np.arange(SR * 8) / SR
    rng = np.random.default_rng(5)
    yield "rumore", shaped(8, 2, lufs=-18)
    yield "picco tra i campioni", stereo(0.7 * np.sin(2 * np.pi * SR / 4 * t + np.pi / 4) * np.minimum(1, t * 20))
    gated = stereo(0.3 * np.sin(2 * np.pi * 1000 * t) * np.where(t < 3, 1, np.where(t < 5, 0.001, 0.25)))
    yield "forte e piano", gated
    band = kick(8) + hat(8) + melody([57, 60, 64], 8)[0]
    yield "gruppo", band.astype(np.float32)
    yield "tosato", np.clip(rng.standard_normal((SR * 5, 2)) * 0.5, -1, 1).astype(np.float32)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="serve ffmpeg")
@pytest.mark.parametrize("name,audio", list(_signals()), ids=lambda v: v if isinstance(v, str) else "")
def test_lufs_and_true_peak_match_ffmpeg(name, audio, tmp_path):
    lufs, peak = ffmpeg_r128(audio, tmp_path)
    ours, ours_peak = meter.loudness(audio).integrated, meter.true_peak(audio)[0]
    print(f"{name}: LUFS {ours:.3f} / {lufs:.3f}, dBTP {ours_peak:.3f} / {peak:.3f}")
    assert abs(ours - lufs) < 0.1
    assert abs(ours_peak - peak) < 0.2


# --- forma del risultato ------------------------------------------------------

def test_healthy_mix_is_quiet_about_it(healthy):
    out = heard(healthy, key="A minor")
    assert codes(out) == []
    m = out["metrics"]
    assert list(m)[:2] == ["lufs", "truePeakDb"] and abs(m["lufs"] + 14) < 0.1
    assert max(abs(v) for v in m["bandsVsCurveDb"].values()) < 3, m["bandsVsCurveDb"]


def test_images_are_small_pngs(healthy):
    from PIL import Image

    out = heard(healthy, downbeats=[i * 2.0 for i in range(7)], key="A minor",
                sections=[{"label": "Ritornello", "start": 4, "end": 8}], chords=[{"name": "Am", "start": 0, "end": 4}])
    raw = {k: base64.b64decode(v) for k, v in out["images"].items()}
    assert set(raw) == {"spectrum", "waveforms", "chroma"}
    assert sum(map(len, raw.values())) < 300_000
    for data in raw.values():
        assert Image.open(io.BytesIO(data)).width == 900


def test_silence_and_very_short_audio():
    out = heard(np.zeros((SR * 2, 2), np.float32))
    assert codes(out) == ["empty"] and out["images"] == {}
    assert codes(heard(np.zeros((10, 2), np.float32))) == ["empty"]
    assert codes(heard(shaped(0.7))) in ([], ["truePeak"])


# --- difetti: iniettati e no ---------------------------------------------------

def test_clipping(healthy):
    hot = np.clip(healthy * 8, -1, 1)
    f = one(heard(hot), "clipping")
    assert f["severity"] == "alto" and f["ops"][-1]["op"] == "master.update"
    assert "clipping" not in codes(heard(healthy))


def test_true_peak(healthy):
    t = np.arange(SR * 12) / SR
    spike = healthy.copy()
    spike[SR * 6:SR * 6 + 480] += stereo(0.95 * np.sin(2 * np.pi * SR / 4 * np.arange(480) / SR + np.pi / 4) * np.hanning(480))
    f = one(heard(spike), "truePeak")
    assert abs(f["start"] - 6) < 0.05 and f["ops"][0]["patch"]["ceilingDb"] == -1.0
    fine = stereo(10 ** (-1.2 / 20) * np.sin(2 * np.pi * 997 * t))
    assert "truePeak" not in codes(heard(fine))
    lowered = heard(spike, master={"gainDb": 0, "ceilingDb": -1.0, "limiter": True})
    assert one(lowered, "truePeak")["ops"][0]["patch"]["ceilingDb"] == -1.5


def test_loud_and_quiet():
    loud = one(heard(np.clip(shaped(12, lufs=-6), -0.85, 0.85), master={"gainDb": 2.0}), "loud")
    assert loud["ops"][0]["patch"]["gainDb"] < -3
    soft = shaped(50, lufs=-27)
    assert one(heard(soft), "quiet")["severity"] == "medio"
    assert "quiet" not in codes(heard(soft, section=True))       # un'intro può essere piana
    assert "quiet" not in codes(heard(soft, partial=True))       # una traccia da sola anche


def test_dc(healthy):
    assert one(heard(healthy + 0.04), "dc")["ops"][0]["effect"]["type"] == "filter"
    assert "dc" not in codes(heard(healthy + 0.002))


def test_click_is_found_where_it_is(healthy):
    quiet, _ = melody([57, 60, 64, 67], harmonics=3)
    cut = quiet.copy()
    cut[int(5.003 * SR):int(5.003 * SR) + 3] += 0.5
    f = one(heard(cut), "click")
    assert abs(f["start"] - 5.003) < 0.005 and "0:05" in f["message"]


def test_drums_saws_and_squares_are_not_clicks():
    t = np.arange(SR * 8) / SR
    saw = stereo(0.3 * (2 * ((t * 27.5) % 1) - 1))              # la nota più bassa: fronti radi ma ripetuti
    square = stereo(0.3 * np.sign(np.sin(2 * np.pi * 110 * t)) * ((t % 1) < 0.5))
    drums = (kick(8) + hat(8, level=0.4)).astype(np.float32)
    snare_noise = np.random.default_rng(8).standard_normal(int(0.2 * SR)) * np.exp(-np.arange(int(0.2 * SR)) / SR / 0.04)
    snare = stereo(0.15 * place(8, np.arange(1, 7.5, 1.0), snare_noise))
    for audio in (saw, square, drums, snare):
        assert "click" not in codes(heard(audio, partial=True))


def test_click_names_the_track_and_the_clip_edge():
    lead, _ = melody([69, 72, 76], harmonics=3)
    broken = lead.copy()
    broken[SR * 8:SR * 8 + 2] += 0.6
    a = track("Synth", "lead", broken)
    a["clips"] = [{"id": "c1", "start": 0.0, "end": 8.0, "transpose": 0}, {"id": "c2", "start": 8.0, "end": 16.0, "transpose": 0}]
    b = track("Cassa", "kick", kick())
    f = one(heard(mix(a, b), [a, b]), "click")
    assert "«Synth»" in f["message"]
    assert f["ops"][0]["trackId"] == "trk_Synth" and f["ops"][0]["op"] == "clip.update"


def test_silence_gap(healthy):
    hole = healthy.copy()
    hole[SR * 4:SR * 8] = 0
    f = one(heard(hole), "silence")
    assert abs(f["start"] - 4) < 0.1 and abs(f["end"] - 8) < 0.1
    short = healthy.copy()
    short[SR * 4:SR * 5] = 0
    short[:SR * 4] = 0                                            # il silenzio in testa non conta
    assert "silence" not in codes(heard(short))


def test_bass_out_of_phase(healthy):
    t = np.arange(len(healthy)) / SR
    low = 0.2 * np.sin(2 * np.pi * 65 * t)
    wrong = healthy + np.stack([low, -low], 1).astype(np.float32)
    assert one(heard(wrong), "bassPhase")["ops"][0]["effect"]["type"] == "width"
    assert "bassPhase" not in codes(heard(healthy + stereo(low)))


@pytest.mark.parametrize("name,extra,param", [
    ("bass", lambda hz: np.where((hz > 55) & (hz < 160), 16.0, 0), "lowGain"),
    ("low-mids", lambda hz: np.where((hz > 160) & (hz < 500), 12.0, 0), "midGain"),
    ("presence", lambda hz: np.where((hz > 2000) & (hz < 5000), -15.0, 0), "midGain"),
    ("sibilance", lambda hz: np.where((hz > 5000) & (hz < 9000), 13.0, 0), "midGain"),
])
def test_tonal_balance(name, extra, param):
    out = heard(shaped(extra=extra))
    f = one(out, "balance")
    params = f["ops"][0]["effect"]["params"]
    assert param in params and np.sign(params[param]) == -np.sign(out["metrics"]["bandsVsCurveDb"][name])
    assert abs(out["metrics"]["bandsVsCurveDb"][name]) > 7


def test_tonal_balance_leaves_alone_small_tilts_and_single_instruments(healthy):
    warm = shaped(extra=lambda hz: np.where(hz < 160, 4.0, 0) + np.where(hz > 5000, -4.0, 0))
    assert "balance" not in codes(heard(warm))
    assert "balance" not in codes(heard(melody([45, 48, 52])[0]))          # non è un mix
    assert "balance" not in codes(heard(shaped(extra=lambda hz: np.where(hz < 160, 16.0, 0)), partial=True))
    # la stessa curva letta per genere: il jazz scende di più, l'elettronica meno
    assert heard(healthy, genre="jazz")["metrics"]["curve"] == "jazz"


def test_reference(healthy):
    bright = shaped(extra=lambda hz: np.where(hz > 4000, 9.0, 0), lufs=-10)
    out = heard(bright, reference=healthy)
    assert {"reference", "referenceLoud"} <= set(codes(out)) and "balance" not in codes(out)
    assert abs(out["metrics"]["reference"]["deltaLufs"] - 4) < 0.2
    assert not {"reference", "referenceLoud"} & set(codes(heard(shaped(seed=9), reference=healthy)))
    # uno strumento da solo non è un modello per il mix: niente paragoni di timbro
    alone = heard(healthy, reference=melody([57, 60, 64])[0])
    assert alone["metrics"]["reference"]["comparable"] is False
    assert not {"reference", "referenceLoud"} & set(codes(alone))


# --- tra tracce -----------------------------------------------------------------

def test_bass_covering_the_kick():
    k = track("Cassa", "kick", kick(level=0.25))
    low, _ = melody([33], length=1.0, level=0.5, harmonics=2, start=0.0)      # la1, 55 Hz tenuto
    b = track("Basso", "bass", low)
    f = one(heard(mix(k, b), [k, b]), "masking")
    assert "«Basso» copre «Cassa»" in f["message"]
    op = f["ops"][0]
    assert op["target"] == "trk_Basso" and op["effect"]["type"] == "duck" and op["effect"]["params"]["source"] == "trk_Cassa"
    higher, _ = melody([45, 48], length=1.0, level=0.06, start=0.0)
    ok = track("Basso", "bass", higher)
    k = track("Cassa", "kick", kick(level=0.6))
    assert "masking" not in codes(heard(mix(k, ok), [k, ok]))


def test_voice_covered_by_keys():
    voice, _ = melody([64, 67, 69], level=0.05)
    pad = sum(melody([pitch], level=0.3, length=2.0, start=0.0)[0] for pitch in (52, 55, 64, 66, 67, 69))
    v, p = track("Voce", "vocals", voice), track("Tappeto", "pad", pad.astype(np.float32))
    f = one(heard(mix(v, p), [v, p]), "masking")
    assert "«Tappeto» copre «Voce»" in f["message"] and f["ops"][0]["effect"]["params"]["source"] == "trk_Voce"
    v = track("Voce", "vocals", melody([64, 67, 69], level=0.3)[0])
    p = track("Tappeto", "pad", melody([52, 55], level=0.08, length=1.0, start=0.0)[0])
    assert "masking" not in codes(heard(mix(v, p), [v, p]))


def test_sharp_s_in_the_voice():
    vowel, _ = melody([57, 60], level=0.2, length=0.4)
    t = np.arange(int(0.1 * SR)) / SR
    noise = sosfilt(butter(4, [5500, 8500], "bandpass", fs=SR, output="sos"), np.random.default_rng(2).standard_normal(len(t)))
    ess = place(16, np.arange(0.9, 15, 0.8), noise * np.hanning(len(t)))
    harsh = track("Voce", "vocals", vowel + stereo(0.6 * ess))
    f = one(heard(harsh["audio"], [harsh]), "sibilance")
    assert f["ops"][0]["target"] == "trk_Voce"
    soft = track("Voce", "vocals", vowel + stereo(0.03 * ess))
    assert "sibilance" not in codes(heard(soft["audio"], [soft]))


def test_a_late_track():
    k, h = track("Cassa", "kick", kick()), track("Charleston", "hihat", hat(shift=0.042))
    bass = track("Basso", "bass", melody([33, 36], level=0.2, harmonics=4)[0])
    f = one(heard(mix(k, h, bass), [k, h, bass]), "timing")
    assert "«Charleston»" in f["message"] and "ritardo" in f["message"] and "ms" not in f["message"]
    patch = f["ops"][0]["patch"]                                  # parte da zero: si taglia l'attacco
    assert 0.03 < patch["offset"] < 0.055 and abs(patch["duration"] - (16 - patch["offset"])) < 1e-3
    assert 30 <= float(f["remedy"].split(" ms")[0].split()[-1]) <= 55
    h = track("Charleston", "hihat", hat(shift=0.004))
    assert "timing" not in codes(heard(mix(k, h, bass), [k, h, bass]))


def test_a_shifted_grid_blames_nobody():
    k, h = track("Cassa", "kick", kick(shift=0.045)), track("Charleston", "hihat", hat(shift=0.045))
    assert "timing" not in codes(heard(mix(k, h), [k, h]))


def test_unknown_grid_phase_is_not_judged():
    k = track("Cassa", "kick", kick(shift=0.07))
    out = listen.report(k["audio"], bpm=BPM, tracks=[k])          # né beat né inizio
    assert "grid" not in out["metrics"] and "timing" not in codes(out)


def test_notes_out_of_key():
    audio, notes = melody([69, 70, 72, 75], level=0.2)            # sib e re# in la minore
    t = track("Flauto", "winds", audio, notes)
    f = one(heard(audio, [t], key="A minor"), "outOfKey")
    assert "Bb4" in f["message"] or "A#4" in f["message"]
    op = f["ops"][0]
    assert op["op"] == "notes.edit" and all(u["pitch"] % 12 in {9, 11, 0, 2, 4, 5, 7, 6, 8} for u in op["update"])
    audio, notes = melody([69, 71, 72, 76, 68], level=0.2)        # sensibile (sol#): minore armonica
    assert "outOfKey" not in codes(heard(audio, [track("Flauto", "winds", audio, notes)], key="A minor"))


def test_clashing_tracks():
    a_audio, a_notes = melody([72], length=2.0)
    b_audio, b_notes = melody([71], length=2.0)
    a, b = track("Uno", "keys", a_audio, a_notes), track("Due", "strings", b_audio, b_notes)
    f = one(heard(mix(a, b), [a, b], key="C major"), "clash")
    assert "«Uno»" in f["message"] and "«Due»" in f["message"]
    c_audio, c_notes = melody([67], length=2.0)
    c = track("Due", "strings", c_audio, c_notes)
    assert "clash" not in codes(heard(mix(a, c), [a, c], key="C major"))
    # due note della scala che si sfiorano di passaggio non bastano (1 s in tutto, a coppie)
    d_audio, d_notes = melody([72, 67], length=0.6, seconds=3)
    e_audio, e_notes = melody([71, 67], length=0.6, seconds=3)
    d, e = track("Uno", "keys", d_audio, d_notes), track("Due", "strings", e_audio, e_notes)
    assert "clash" not in codes(heard(mix(d, e), [d, e], key="C major"))
    # in un accordo di do con settima maggiore si e do insieme sono voluti
    chords = [{"name": "Cmaj7", "start": 0, "end": 16}]
    assert "clash" not in codes(heard(mix(a, b), [a, b], key="C major", chords=chords))


def test_audio_track_in_the_wrong_key():
    scale = [57, 59, 60, 62, 64, 65, 67]
    good, _ = melody(scale, length=0.4)
    wrong, _ = melody([p + 1 for p in scale], length=0.4)
    t = track("Chitarra", "guitar", wrong)
    f = one(heard(wrong, [t], key="A minor"), "trackKey")
    assert f["ops"][0]["patch"]["transpose"] == -1
    assert "trackKey" not in codes(heard(good, [track("Chitarra", "guitar", good)], key="A minor"))


def test_times_are_those_of_the_song(healthy):
    hole = healthy.copy()
    hole[SR * 4:SR * 8] = 0
    bars = [i * 2.0 - 60 for i in range(80)]
    f = one(heard(hole, start=60.0, downbeats=bars), "silence")
    assert "1:04–1:08 (battute 33–34)" in f["message"] and abs(f["start"] - 64) < 0.1


# --- dal progetto ----------------------------------------------------------------

def test_context_from_a_real_project(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    from plak.core import mixdown
    from plak.core.store import Store
    from plak.music import listen_project

    store = Store()
    monkeypatch.setattr(mixdown, "store", store)
    p = store.create("Prova", bpm=BPM, key="A minor")
    ids = {}
    low, _ = melody([33], length=1.0, level=0.5, harmonics=2, start=0.0)
    ops = []
    for name, role, audio in (("Cassa", "kick", kick(level=0.25)), ("Basso", "bass", low)):
        asset = store.add_asset(p.id, audio)
        ids[name] = f"trk_{name}"
        ops.append({"op": "track.add", "track": {"id": ids[name], "name": name, "kind": "audio", "role": role,
                                                  "clips": [{"assetId": asset.id, "start": 0, "duration": asset.duration}]}})
    p = store.apply(p.id, ops, label="tracce", author="sistema")
    audio = mixdown.render(p, 4.0, 16.0)
    extra = listen_project.context(p, 4.0, 16.0, None, mixdown.render)
    out = listen.report(audio, bpm=p.bpm, key=p.key, **extra)
    f = one(out, "masking")
    assert f["start"] >= 4 and "battute" in f["message"]
    assert set(out["metrics"]["tracks"]) == {"Cassa", "Basso"}
    store.apply(p.id, f["ops"], label="rimedio", author="claude")        # il rimedio proposto è un'operazione valida
    p = store.get(p.id)
    after = listen.report(mixdown.render(p, 4.0, 16.0), bpm=p.bpm, key=p.key,
                          **listen_project.context(p, 4.0, 16.0, None, mixdown.render))
    print(out["metrics"]["masking"], "→", after["metrics"]["masking"])
    only = listen_project.context(p, 0.0, 16.0, [ids["Basso"]], mixdown.render)
    assert only["partial"] and [t["id"] for t in only["tracks"]] == [ids["Basso"]]


def test_clash_fix_moves_the_foreign_note_onto_the_chord(tmp_path, monkeypatch):
    """Sol e la bemolle sopra un Mib: si sposta solo il la bemolle, l'op passa dal progetto vero e l'urto sparisce."""
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    from plak.core.store import Store
    from plak.music import listen_project

    store = Store()
    p = store.create("Urto", bpm=120, key="F minor")

    def midi(name, role, pitch, transpose=0):
        return {"op": "track.add", "track": {"id": f"trk_{name}", "name": name, "kind": "midi", "role": role, "instrument": "piano.grand",
                "clips": [{"start": 0, "duration": 8, "transpose": transpose,
                           "notes": [{"pitch": pitch - transpose, "start": 0, "duration": 6, "velocity": .7}]}]}}

    def hear(project):
        def render(pr, a, b, track_ids=None, apply_master=True):
            wanted = [t for t in pr.tracks if not track_ids or t.id in track_ids]
            return sum(melody([t.clips[0].notes[0].pitch + int(t.clips[0].transpose)], length=6, seconds=8)[0] for t in wanted)
        return listen.report(render(project, 0, 8), bpm=120, key=project.key, **listen_project.context(project, 0, 8, None, render))

    chord = {"op": "project.update", "patch": {"chords": [{"name": "Eb", "start": 0, "end": 8}]}}
    p = store.apply(p.id, [chord, midi("Accordi", "keys", 55), midi("Melodia", "lead", 68, transpose=-2)], label="x", author="sistema")
    f = one(hear(p), "clash")
    assert [o["trackId"] for o in f["ops"]] == ["trk_Melodia"] and "Ab4→G4" in f["remedy"]
    p = store.apply(p.id, f["ops"], label="rimedio", author="claude")
    note = p.tracks[1].clips[0]
    assert note.notes[0].pitch + note.transpose == 67 and "clash" not in codes(hear(p))
    # senza accordi non si sa chi ha torto: si propone solo di abbassare chi accompagna
    bare = store.create("Urto 2", bpm=120, key="F minor")
    bare = store.apply(bare.id, [midi("Accordi", "keys", 55), midi("Melodia", "lead", 68)], label="x", author="sistema")
    f = one(hear(bare), "clash")
    assert f["ops"] == [{"op": "track.update", "trackId": "trk_Accordi", "patch": {"gainDb": -4.0}}]


# --- vocals against the rest, holes, and what was already in the recording ------------------

def sung(seconds: float = 24, level: float = 0.2) -> np.ndarray:
    return melody([57, 60, 62, 64], seconds=seconds, level=level, length=1.0, harmonics=12, start=0.0)[0]


def heard_all(*tracks: dict, **kw) -> dict:
    return heard(mix(*tracks), list(tracks), **kw)


def test_the_sum_covers_the_voice_when_no_single_track_does():
    pads = []
    for i, p in enumerate((45, 49, 52, 55, 59, 61)):
        audio = melody([p], seconds=24, level=0.13, length=2.0, harmonics=12, start=0.0)[0]
        audio[:SR * 12] *= 0.2                                     # they all come in at 12 s
        pads.append(track(f"Pad {i}", "pad", audio))
    out = heard_all(track("Voce", "vocals", sung(level=0.1)), *pads)
    f = one_noted(out, "covered")
    assert 9 <= f["start"] <= 13 and f["end"] > 22 and "Pad" in f["note"] and "masking" not in codes(out)
    assert out["metrics"]["vocals"][0]["worstDb"] < -4
    assert "covered" not in codes(heard_all(track("Voce", "vocals", sung(level=0.4)), *pads))


def one_noted(out: dict, code: str) -> dict:
    f = next((f for f in out["findings"] if f["code"] == code), None)
    assert f, out["findings"]
    assert f["note"] and not f["remedy"] and not f["ops"] and not re.search(r"\bdB\b", f["message"])     # it informs, it does not prescribe
    return f


def test_a_low_voice_is_judged_against_the_original():
    voice, base = track("Voce", "vocals", sung(level=0.05)), track("Base", "other", shaped(24))
    was = {"hear": lambda: (mix(voice, base), voice["audio"])}
    out = heard_all(voice, base, original=was)
    assert "covered" not in codes(out) and out["metrics"]["vocals"][0]["db"] == pytest.approx(out["metrics"]["vocals"][0]["originalDb"], abs=1)
    lower = track("Voce", "vocals", voice["audio"] * 0.5)
    assert "in the original" in one_noted(heard_all(lower, base, original=was), "covered")["note"]


def test_the_backing_goes_away_as_a_voice_comes_in():
    gate = np.ones(24 * SR, np.float32)
    gate[12 * SR:16 * SR] = 0.02
    drums, bass = track("Batteria", "drums", kick(24) * gate[:, None]), track("Basso", "bass", melody([33, 36], 24, 0.3)[0] * gate[:, None])
    guest = sung()
    guest[:12 * SR] = 0
    f = one_noted(heard_all(drums, bass, track("Ospite", "vocals", guest)), "hole")
    assert abs(f["start"] - 12) < 0.8 and abs(f["end"] - 16) < 0.8 and "«Ospite»" in f["message"] and "Batteria" in f["note"]
    with_hole = {"hear": lambda: (mix(drums, bass, track("x", "vocals", guest)), guest)}      # the recording does the same there
    assert "hole" not in codes(heard_all(drums, bass, track("Ospite", "vocals", guest), original=with_hole))


def test_what_the_recording_already_had_is_no_fault():
    dark = shaped(16, extra=lambda hz: np.where(hz < 60, 20.0, 0))
    base = track("Base", "other", dark)
    beat = track("Batteria", "drums", kick(level=0.02))
    assert "balance" in codes(heard_all(base, beat))
    assert "balance" not in codes(heard_all(base, beat, original={"hear": lambda: (dark, None)}))
    f = next(f for f in heard_all(base, beat, original={"hear": lambda: (shaped(16), None)})["findings"] if f["code"] == "balance")
    assert "originale" in f["remedy"] and f["ops"][0]["effect"]["params"]["lowGain"] < 0


def test_a_few_notes_do_not_make_a_key():
    audio, _ = melody([58, 61, 63, 65, 66], length=0.4)
    few = audio.copy()
    few[int(SR * 2.5):] = 0
    assert "trackKey" in codes(heard(audio, [track("Chitarra", "guitar", audio)], key="A minor"))
    assert "trackKey" not in codes(heard(few, [track("Chitarra", "guitar", few)], key="A minor"))
    stem = {**track("Chitarra", "guitar", audio), "settled": True}
    assert "trackKey" not in codes(heard(audio, [stem], key="A minor"))


def test_a_stem_is_late_only_if_somebody_moved_it():
    k = {**track("Batteria", "drums", kick()), "place": 0.0}
    slow = melody([33, 36], level=0.3, harmonics=4, shift=0.065)[0]      # an 808 that attacks slowly: it was like that in the record
    assert "timing" not in codes(heard_all(k, {**track("Basso", "bass", slow), "place": 0.0}))
    f = one(heard_all(k, {**track("Basso", "bass", slow), "place": 60.0}), "timing")
    assert "60 ms" in f["remedy"]


def test_loud_is_a_fault_only_when_the_limiter_works_hard():
    loud = np.clip(shaped(16, lufs=-7), -0.89, 0.89)
    t = [track("Base", "other", loud), track("Batteria", "drums", kick(level=0.02))]
    ceiling = {"gainDb": 0.0, "ceilingDb": -1.0, "limiter": True}
    out = heard(loud, t, dry=lambda: loud * 10 ** (4 / 20), master=ceiling)
    f = one(out, "limiter")
    assert "4.0 dB" in f["remedy"] and "loud" not in codes(out)
    assert not {"limiter", "loud"} & set(codes(heard(loud, t, dry=lambda: loud * 10 ** (0.5 / 20), master=ceiling, original={"hear": lambda: (loud, None)})))


def test_the_clash_says_every_place_and_comes_first():
    a_audio, a_notes = melody([75], length=2.0)
    b_audio, b_notes = melody([62], length=2.0)      # a minor ninth
    out = heard_all(track("Piano", "piano", a_audio, a_notes), track("Organo", "keys", b_audio, b_notes), key="G minor")
    f = out["findings"][0]
    assert f["code"] == "clash" and f["severity"] == "alto" and "0:02" in f["remedy"] and "0:04" in f["remedy"]


def test_muting_the_voice_does_not_blame_the_bass():
    voice, base = shaped(16, seed=4, extra=lambda hz: np.where(hz < 90, -60.0, 0), lufs=-6), shaped(16, extra=lambda hz: np.where(hz < 60, 9.0, 0))
    was = {"hear": lambda: (mix({"audio": voice}, {"audio": base}), voice)}
    alone = [track("Base", "other", base), track("Batteria", "drums", kick(level=0.02))]
    relative = bands.deviations(bands.shape(bands.spectrum(meter.mono(base)))[0], bands.shape(bands.spectrum(meter.mono(voice + base)))[0])
    assert relative["sub"] > 6                                     # against the rest it does look raised
    assert "balance" not in codes(heard_all(*alone, original={**was, "lacking": True}))
    boomy = shaped(16, extra=lambda hz: np.where(hz < 60, 9.0, 0), lufs=-14)
    low = boomy + 10 ** (12 / 20) * sosfilt(butter(4, 60, fs=SR, output="sos"), boomy, axis=0).astype(np.float32)
    f = next(f for f in heard_all(track("Base", "other", low), alone[1], original=was)["findings"] if f["code"] == "balance")
    assert f["ops"][0]["effect"]["params"]["lowGain"] < 0          # here somebody did


def test_a_stop_of_the_recording_is_not_a_hole_even_if_short():
    from types import SimpleNamespace

    from plak.music import listen_voice

    level = np.full(240, -13.0)       # 1.4 s of nothing, with a tail before and a rise after: its middle and its average are far apart
    level[120:142] = [-18, -21, -22, -26, *[-70] * 14, -52, -44, -36, -25]
    steps = 10 ** (level / 10) * meter.HOP
    band = [SimpleNamespace(role=r, name=r, struck=False, steps=steps / 2) for r in ("drums", "bass")]
    assert listen_voice.holes(band, [], 240, 1.6, None, True)
    assert not listen_voice.holes(band, [], 240, 1.6, steps, True)


def test_a_bell_dying_away_is_not_a_hole():
    t = np.arange(24 * SR) / SR
    bell = stereo(0.3 * np.sin(2 * np.pi * 400 * t) * np.exp(-(t % 8) / 1.2))
    tolls = {**track("Campana", "drums", bell), "struck": True}
    assert "hole" not in codes(heard_all(tolls, track("Voce", "vocals", sung())))


def _imported(tmp_path, monkeypatch, sounds, extra=()):
    """A song as it is after an import: stems, and the recording hidden under them. Returns the project and how to listen to it."""
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    from plak.core import mixdown
    from plak.core.store import Store

    store = Store()
    monkeypatch.setattr(mixdown, "store", store)
    p = store.create("Prova", bpm=BPM, key="A minor")
    ops, made = [], {}
    for role, origin, audio in [*((r, "separazione", x) for r, x in sounds.items()), ("mix", "importazione", sum(sounds.values()))]:
        made[role] = store.add_asset(p.id, audio)
        ops.append({"op": "track.add", "track": {"id": f"trk_{role}", "name": role, "kind": "audio", "role": role, "origin": origin, "mute": role == "mix",
                                                  "clips": [{"id": f"clip_{role}", "assetId": made[role].id, "start": 0, "duration": made[role].duration}]}})
    return store, store.apply(p.id, ops, label="x", author="sistema"), lambda q, *z: mixdown.listen(q.model_dump(by_alias=True), *z)


def _phrases(seconds, seed):
    pitches = np.random.default_rng(seed).integers(55, 72, 200).tolist()
    return melody(pitches, seconds=seconds, level=0.15, length=0.5, harmonics=12, start=0.0)[0]


def test_the_original_follows_the_vocals_that_were_moved(tmp_path, monkeypatch):
    voice, guest = _phrases(48, 1), _phrases(12, 2)
    voice[24 * SR:36 * SR] *= 0.35                       # the third verse is sung low
    sounds = {"vocals": voice, "drums": kick(48), "bass": melody([33, 36], 48, 0.3)[0]}
    store, p, hear = _imported(tmp_path, monkeypatch, sounds)
    verse = store.add_asset(p.id, voice[24 * SR:36 * SR] * 0.5)          # it was saved as a sound of its own, lower
    other = store.add_asset(p.id, guest)
    for t in p.tracks:
        t.clips = [t.clips[0].model_copy(update={"duration": 24.0})] if t.role == "vocals" else t.clips
    vocals = p.tracks[0]
    vocals.clips.append(vocals.clips[0].model_copy(update={"id": "moved", "asset_id": verse.id, "start": 36.0, "duration": 12.0}))
    p.tracks.append(vocals.model_copy(update={"id": "trk_guest", "name": "Ospite", "origin": "", "clips": [vocals.clips[0].model_copy(update={"id": "guest", "asset_id": other.id, "start": 24.0, "duration": 12.0})]}))
    from plak.core.models import Section
    p.sections = [Section(label=n, start=a, end=a + 12) for n, a in (("One", 12.0), ("Guest", 24.0), ("Moved", 36.0))]
    rows = {r["section"]: r for r in hear(p)["metrics"]["vocals"]}
    assert rows["Guest"]["originalDb"] is None                            # a new singer has no original
    assert rows["One"]["originalDb"] == pytest.approx(rows["One"]["db"], abs=1)
    assert rows["Moved"]["originalDb"] - rows["Moved"]["db"] == pytest.approx(6, abs=1)


def test_stems_cut_without_the_recording_are_still_as_they_were(tmp_path, monkeypatch):
    voice = _phrases(48, 1)
    voice[:20 * SR] *= 3
    voice[20 * SR:] *= 0.3
    beat, bass = kick(48), melody([33, 36], 48, 0.3)[0]
    beat[36 * SR:39 * SR] *= 0.02
    bass[36 * SR:39 * SR] *= 0.02
    _, p, hear = _imported(tmp_path, monkeypatch, {"vocals": voice, "drums": beat, "bass": bass})
    for t in p.tracks[:3]:
        c = t.clips[0]
        t.clips = [c.model_copy(update={"duration": 10.0}), c.model_copy(update={"id": c.id + "b", "start": 10.0, "offset": 24.0, "duration": 24.0})]
    out = hear(p, 0.0, 34.0)
    assert not {"covered", "hole", "balance"} & set(codes(out)), out["findings"]
    assert out["metrics"]["vocals"][0]["originalDb"] == pytest.approx(out["metrics"]["vocals"][0]["db"], abs=1)


def test_a_hole_is_found_wherever_the_listening_starts(tmp_path, monkeypatch):
    guest = sung(40)
    guest[:20 * SR] = 0
    gate = np.ones(40 * SR, np.float32)[:, None]
    gate[20 * SR:23 * SR] = 0.02
    _, p, hear = _imported(tmp_path, monkeypatch, {"vocals": guest, "drums": kick(40) * gate, "bass": melody([33, 36], 40, 0.3)[0] * gate})
    assert "hole" not in codes(hear(p, 20.0, 32.0))                       # the recording was like that
    p.tracks = p.tracks[:3]
    for a in (5.0, 14.0, 17.0, 20.0, 21.0):
        f = one_noted(hear(p, a, 32.0), "hole")
        assert abs(f["start"] - 20) < 0.8 and abs(f["end"] - 23) < 0.8, a
    assert "hole" not in codes(hear(p, 24.0, 36.0))


def test_a_song_is_its_own_original_and_unchanged_tracks_are_not_rendered_again(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    from plak.core import mixdown
    from plak.core.store import Store
    from plak.music import listen_project

    store = Store()
    monkeypatch.setattr(mixdown, "store", store)
    p = store.create("Prova", bpm=BPM, key="A minor")
    sounds = {"vocals": sung(32), "drums": kick(32), "bass": melody([33, 36], 32, 0.3)[0]}
    ops = []
    for role, origin, audio in [*((r, "separazione", x) for r, x in sounds.items()), ("mix", "importazione", sum(sounds.values()))]:
        asset = store.add_asset(p.id, audio)
        ops.append({"op": "track.add", "track": {"id": f"trk_{role}", "name": role, "kind": "audio", "role": role, "origin": origin, "mute": role == "mix",
                                                  "clips": [{"assetId": asset.id, "start": 0, "duration": asset.duration}]}})
    p = store.apply(p.id, ops, label="x", author="sistema")
    asked = []

    def render(project, start=0, end=None, track_ids=None, apply_master=True, **kw):
        asked.append(track_ids)
        return mixdown.render(project, start, end, track_ids=track_ids, apply_master=apply_master, **kw)

    def listening(project):
        asked.clear()
        out = listen.report(mixdown.render(project), bpm=BPM, key=project.key, **listen_project.context(project, 0, project.duration, None, render))
        return out, [x[0] for x in asked if x]

    first, rendered = listening(p)
    assert sorted(rendered) == ["trk_bass", "trk_drums", "trk_vocals"]          # the original is the song itself: not rendered
    assert first["metrics"]["vocals"] and first["metrics"]["vocals"][0]["originalDb"] is None
    again, rendered = listening(p)
    assert not rendered and again["metrics"] == first["metrics"] and again["findings"] == first["findings"]
    p = store.apply(p.id, [{"op": "track.update", "trackId": "trk_vocals", "patch": {"gainDb": -9, "name": "Sotto"}},
                           {"op": "clip.update", "trackId": "trk_bass", "clipId": p.tracks[2].clips[0].id, "patch": {"offset": 0.06, "duration": 31.5}}], label="x", author="claude")
    out, rendered = listening(p)
    assert sorted(rendered) == ["original-vocals", "trk_bass", "trk_mix", "trk_vocals"]         # the drums are as before
    assert one_noted(out, "covered") and "bass" in one(out, "timing")["message"]
    row = out["metrics"]["vocals"][0]
    assert row["originalDb"] - row["db"] == pytest.approx(9, abs=1.5) and "Sotto" in out["metrics"]["tracks"]
