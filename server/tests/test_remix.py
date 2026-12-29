"""Remix: due brani finti con tempi, tonalità e attacchi diversi finiscono sulla stessa griglia, a orecchio e a misura."""
from types import SimpleNamespace

import numpy as np
import pytest

from plak.core import mixdown
from plak.core.errors import PlakError
from plak.core.handlers import settle
from plak.core.jobs import JobError
from plak.core.models import SAMPLE_RATE, Project
from plak.core.renderer import Renderer, render_spec
from plak.instruments import stretch
from plak.remix import match
from plak.remix.align import pulse, short, tempo_ratio
from plak.remix.handlers import remix_job, report_job
from test_core_support import home, store  # noqa: F401

SR = SAMPLE_RATE


def click(times, freq, seconds, length=0.05):
    out = np.zeros(int(seconds * SR), np.float32)
    n = int(length * SR)
    wave = np.sin(2 * np.pi * freq * np.arange(n) / SR) * np.exp(-np.arange(n) / (0.012 * SR)) * 0.5
    for t in times:
        i = int(round(t * SR))
        out[i:i + n] += wave[:max(0, len(out) - i)]
    return np.repeat(out[:, None], 2, 1)


def tone(freq, seconds, bar, first):
    t = np.arange(int(seconds * SR)) / SR
    return np.repeat((0.2 * np.sin(2 * np.pi * freq * t) * (t > first)).astype(np.float32)[:, None], 2, 1)


def song(store, name, bpm, key, first, bars=16, wobble=0.0, freq=1000.0, chords=("C", "Am")):
    """Batteria con un colpo sul primo battito di ogni battuta, voce a nota fissa, sezioni di 8 battute."""
    bar = 240 / bpm
    beats = np.array([first + i * bar / 4 for i in range(bars * 4)])
    beats = beats + wobble * np.sin(np.arange(len(beats)) / 12)
    seconds = float(beats[-1] + 1)
    p = store.create(name, bpm=bpm, key=key, source={"url": "https://example.com/x"}, beats=beats.tolist(), downbeats=beats[::4].tolist(),
                     sections=[{"start": float(beats[i * 4]), "end": float(beats[min(i * 4 + 32, len(beats) - 1)]), "label": lab}
                               for i, lab in zip(range(0, bars, 8), ("Intro", "Strofa", "Ritornello"))],
                     chords=[{"start": float(beats[i * 4]), "end": float(beats[min(i * 4 + 4, len(beats) - 1)]), "name": chords[i % len(chords)]} for i in range(bars)])
    drums = store.add_asset(p.id, click(beats[::4], freq, seconds))
    voice = store.add_asset(p.id, tone(freq / 2, seconds, bar, first))
    ops = [{"op": "track.add", "track": {"name": n, "kind": "audio", "role": r, "clips": [{"start": 0, "duration": seconds, "assetId": a.id}]}}
           for n, r, a in (("Batteria", "drums", drums), ("Voce", "vocals", voice))]
    return store.apply(p.id, ops, author="sistema"), beats


def quick(spec, source, low):
    """La resa vera del core con uno stiramento grezzo ma puntuale: qui conta dove cadono i colpi, non il timbro."""
    def process(audio, semitones=0.0, ratio=1.0, **_):
        n = int(round(len(audio) * ratio))
        at = np.arange(n) / ratio
        return np.stack([np.interp(at, np.arange(len(audio)), audio[:, c]) for c in range(2)], 1).astype(np.float32)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(stretch, "process", process)
        render_spec(spec.kind, spec.payload, spec.asset_id, str(source))


def run(store, a, b, **params):
    ctx = SimpleNamespace(store=store, progress=lambda *_: None, check=lambda: None, cancelled=lambda: False)
    store.renderer = store.renderer or Renderer(store, run=quick, threads=1)
    result = remix_job(ctx, a.id, b.id, **params)
    settle(store, result["projectId"])
    return result, store.get(result["projectId"])


def onsets(audio, gap=0.3):
    level = np.abs(audio[:, 0])
    hits = np.flatnonzero(level > level.max() * 0.35) / SR
    return hits[np.r_[True, np.diff(hits) > gap]] if len(hits) else hits


def track(p, name):
    return next(t for t in p.tracks if t.name == name)


def on_grid(p, name, bar, tolerance=0.012):
    t = track(p, name).model_copy(update={"effects": [], "automation": {}, "mute": False})
    hits = onsets(mixdown.render(p.model_copy(update={"tracks": [t]}), track_ids=[t.id], apply_master=False))
    assert len(hits) > 3, name
    off = np.abs(hits / bar - np.round(hits / bar)) * bar
    assert off.max() < tolerance, (name, off.max(), hits[:5])
    return hits


def test_pulse_e_nomi():
    p = Project(name="x", bpm=100, beats=[0.4 + 0.6 * i for i in range(64)], downbeats=[0.4 + 0.6 * 4 * i + 1.2 for i in range(15)])
    b = pulse(p)
    assert b.bar == pytest.approx(2.4) and b.first == pytest.approx(1.6) and b.drift < 1e-6
    assert short("Tesla feat. Tizio (Prod. Caio)") == "Tesla"
    assert tempo_ratio(80, 160) == pytest.approx(1) and tempo_ratio(120, 100) == pytest.approx(1.2)


def test_tonalita():
    assert match.fifths("C major", "A minor") == 0 and match.fifths("C major", "G major") == 1
    assert (2, 0) in match.shifts("D major", "C major")
    assert match.mild("C major", "C major") == 0


def test_sovrapponi(store):
    a, _ = song(store, "Uno", 100, "C major", 0.7)
    b, _ = song(store, "Due", 110, "D major", 1.3, freq=1500, chords=("D", "Bm"))
    before = store.get(a.id).json_dict(), store.get(b.id).json_dict()
    result, p = run(store, a, b)
    assert (store.get(a.id).json_dict(), store.get(b.id).json_dict()) == before
    assert result["semitones"] == -2 and p.bpm == pytest.approx(100, abs=0.01)
    names = {t.name: t.mute for t in p.tracks}
    assert names == {"Batteria · Uno": False, "Voce · Uno": True, "Voce · Due": False, "Batteria · Due": True}
    on_grid(p, "Batteria · Uno", 2.4)
    on_grid(p, "Batteria · Due", 2.4, 0.02)
    assert track(p, "Voce · Due").color != track(p, "Voce · Uno").color
    assert p.sections and p.chords and len({t.id for t in p.tracks}) == 4


@pytest.mark.parametrize("style", ["morbido", "filtro", "eco", "ponte", "taglio"])
def test_passaggio(store, style):
    a, _ = song(store, "Uno", 120, "C major", 0.5)
    b, _ = song(store, "Due", 126, "G major", 0.2, freq=1500)
    result, p = run(store, a, b, mode="passaggio", style=style, bars=4)
    assert result["semitones"] == 0
    first, second = on_grid(p, "Batteria · Uno", 2.0), on_grid(p, "Batteria · Due", 2.0, 0.02)
    # un kick alla volta, tranne dove si incrociano apposta
    assert first[-1] < second[0] + (8 if style == "filtro" else 0.1)
    meet = result["meet"]
    assert meet % 2 == pytest.approx(0, abs=1e-6) or meet % 2 == pytest.approx(2, abs=1e-6)
    audio = mixdown.render(p, apply_master=False)
    level = [float(np.sqrt(np.mean(audio[int(t * SR):int((t + 1) * SR)] ** 2))) for t in np.arange(1, p.duration - 2, 1.0)]
    assert min(level) > 0.004, ("un buco nel passaggio", meet, [round(v, 3) for v in level])


def test_alterna(store):
    a, _ = song(store, "Uno", 120, "C major", 0.5)
    b, _ = song(store, "Due", 120, "C major", 0.2, freq=1500)
    _, p = run(store, a, b, mode="alterna", bars=8)
    one, two = on_grid(p, "Batteria · Uno", 2.0), on_grid(p, "Batteria · Due", 2.0)
    assert not set(np.round(one / 2)) & set(np.round(two / 2))
    assert [s.label for s in p.sections[:3]] == ["Uno", "Due", "Uno"]


@pytest.mark.skipif(not stretch._lib(), reason="Rubber Band assente")
def test_raddrizza_un_brano_suonato_a_mano(store):
    a, _ = song(store, "Uno", 120, "C major", 0.5)
    b, _ = song(store, "Due", 112, "C major", 0.4, freq=1500, wobble=0.09)
    assert pulse(store.get(b.id)).drift > 0.05
    _, p = run(store, a, b)
    on_grid(p, "Batteria · Due", 2.0, 0.025)


def test_tempo_dimezzato(store):
    a, _ = song(store, "Uno", 150, "C major", 0.5)
    b, _ = song(store, "Due", 75, "C major", 0.2, freq=1500)
    result, p = run(store, a, b)
    assert result["tempo"] == pytest.approx(0, abs=0.1) and result["notes"]
    hits = on_grid(p, "Batteria · Due", 1.6)
    assert np.median(np.diff(hits)) == pytest.approx(3.2, abs=0.02)


def test_errori(store):
    a, _ = song(store, "Uno", 120, "C major", 0.5)
    b, _ = song(store, "Due", 120, "C major", 0.5)
    n = len(store.list_projects())
    for params, text in (({"take": ["bass"]}, "separato"), ({"mode": "boh"}, "sconosciuto"), ({"semitones": 30}, "12")):
        with pytest.raises(Exception, match=text):
            run(store, a, b, **params)
    with pytest.raises(JobError, match="diversi"):
        run(store, a, a)
    assert len(store.list_projects()) == n


def waltz(store, name, bpm, beats, notes):
    p = store.create(name, bpm=bpm, key="C major", time_signature=(beats, 4))
    return store.apply(p.id, [{"op": "track.add", "track": {"id": "trk_0", "name": name, "kind": "midi", "role": "piano", "instrument": "piano.grand",
        "effects": [{"id": "fx_0", "type": "reverb"}],
        "clips": [{"id": "clip_0", "start": 0, "duration": notes * 60 / bpm, "notes": [{"pitch": 60, "start": i * 60 / bpm, "duration": 0.2} for i in range(notes)]}]}}])


def test_tre_quarti_non_si_stira(store):
    a, b = waltz(store, "Valzer", 120, 3, 48), waltz(store, "Altro", 120, 3, 48)
    # gli stessi id scritti a mano nei due brani non si scontrano
    result, p = run(store, a, b, mode="passaggio", bars=2)
    assert p.time_signature == (3, 4) and p.bpm == pytest.approx(120) and result["tempo"] == pytest.approx(0)
    result, p = run(store, a, b, mode="passaggio", bars=2, bpm=130)
    assert p.bpm == pytest.approx(130) and result["tempo"] == pytest.approx(130 / 120 * 100 - 100, abs=0.1)
    four = waltz(store, "Quattro", 120, 4, 64)
    result, p = run(store, four, a, mode="passaggio", bars=2)
    assert result["tempo"] == pytest.approx(0) and any("movimenti" in n for n in result["notes"])


def test_id_nuovi_coerenti():
    from plak.remix.align import fresh_ids

    old = [{"id": "kick", "effects": [{"id": "a", "type": "reverb", "params": {}}], "clips": [{"id": "c"}], "automation": {"a.mix": [], "gainDb": []}},
           {"id": "pad", "effects": [{"id": "d", "type": "duck", "params": {"source": "kick"}}], "clips": [], "automation": {}}]
    new = fresh_ids(old)
    assert new[0]["id"] != "kick" and new[1]["effects"][0]["params"]["source"] == new[0]["id"]
    assert set(new[0]["automation"]) == {f"{new[0]['effects'][0]['id']}.mix", "gainDb"} and old[0]["id"] == "kick"


# --- sulla parola, a più versioni, a scene ---

def flat(name, guest=False, first=0, last=16):
    from plak.remix.align import Song

    clip = {"start": first * 2.0, "duration": (last - first) * 2.0, "offset": 0.0, "stretch": 1.0, "fadeIn": 0.0, "fadeOut": 0.0, "assetId": "a", "gainDb": 0.0, "notes": None}
    tracks = [{"id": f"{name}{r}", "src": f"{name}{r}", "name": r, "role": r, "mute": False, "kind": "audio", "effects": [], "automation": {}, "gainDb": 0.0, "clips": [dict(clip)]}
              for r in ("vocals", "drums", "bass", "other")]
    return Song(name, 2.0, tracks, [], [{"start": first * 2.0, "end": last * 2.0, "label": "Strofa"}], "C major", first, last, guest=guest)


def spans_of(tracks, role, guest):
    return [(round(c["start"] / 2, 3), round((c["start"] + c["duration"]) / 2, 3)) for t in tracks if t["role"] == role and t["guest"] is guest for c in t["clips"]]


def test_la_voce_passa_sulla_parola():
    from plak.remix import build

    # la parola finisce a 7.95, l'altra comincia sul battere 4: si entra a 8, senza battute corte
    tracks, info = build.handoff(flat("A"), flat("B", True), 7.95, 4.0, 4)
    assert info["meet"] == 8 and info["downbeats"] is None and info["gap"] == pytest.approx(0.1)
    assert spans_of(tracks, "vocals", False) == [(0, 7.98)] and spans_of(tracks, "vocals", True)[0][0] == pytest.approx(7.97)
    assert spans_of(tracks, "bass", False)[0][1] == 8 and spans_of(tracks, "bass", True)[0][0] == 8     # un basso alla volta
    assert spans_of(tracks, "other", True)[0][0] < 8 < spans_of(tracks, "other", False)[0][1]           # le basi si incrociano

    # finisce a 7.3: aspettare la battuta 8 lascerebbe un buco, si entra a metà battuta
    _, info = build.handoff(flat("A"), flat("B", True), 7.3, 4.0, 4)
    assert info["meet"] == 7.5 and info["downbeats"][6:10] == [6, 7, 7.5, 8.5]
    assert build.handoff(flat("A"), flat("B", True), 7.3, 4.0, 4, halves=False)[1]["meet"] == 8
    assert build.handoff(flat("A"), flat("B", True), 7.3, 4.0, 4, nudge=2)[1]["meet"] == 8
    with pytest.raises(build.RemixError, match="accavallano"):
        build.handoff(flat("A"), flat("B", True), 7.3, 4.0, 4, nudge=-2)


def test_versioni_da_confrontare():
    from plak.remix import build

    tries = [{"out": 7.95, "into": 4.0, "bars": 4, "name": "Una"}, {"out": 7.3, "into": 6.0, "bars": 4, "name": "Due"}]
    tracks, info = build.versions(flat("A"), flat("B", True), tries, around=4)
    assert [s["label"] for s in info["sections"]] == ["Una", "Due"] and [t["meet"] for t in info["tries"]] == [4, 13.5]
    assert len(tracks) == 8
    for t in tracks:
        spots = sorted((c["start"], c["start"] + c["duration"]) for c in t["clips"])
        assert all(b <= c + 1e-6 for (_, b), (c, _) in zip(spots, spots[1:]))
    downs = info["downbeats"]
    assert 13.5 in downs and 13 in downs and np.diff(downs).min() == 0.5 and np.diff(downs).max() == 1


def test_passaggio_sulla_parola_dal_vero(store):
    a, x = song(store, "Uno", 120, "C major", 0.5)
    b, y = song(store, "Due", 120, "D major", 0.2, freq=1500)
    result, p = run(store, a, b, mode="passaggio", voiceOut=float(x[32]) - 1.4, voiceIn=float(y[16]))
    # un colpo solo a battuta: a metà il ritmo si romperebbe, quindi si aspetta il battere
    assert result["semitones"] == -2 and -0.15 <= result["gap"] < 2 and result["meet"] % 2 == pytest.approx(0, abs=1e-6)
    voices = [next(t for t in p.tracks if t.name == n) for n in ("Voce · Uno", "Voce · Due")]
    assert max(c.start + c.duration for c in voices[0].clips) <= min(c.start for c in voices[1].clips) + 0.15
    from plak.remix import handlers
    with pytest.MonkeyPatch.context() as m:
        m.setattr(handlers, "_halves", lambda *_: True)
        result, p = run(store, a, b, mode="passaggio", voiceOut=float(x[32]) - 1.4, voiceIn=float(y[16]))
    assert result["gap"] < 1 and min(np.diff(p.downbeats)) == pytest.approx(1) and len(p.beats) > 3 * len(p.downbeats)
    result, p = run(store, a, b, mode="prove", versions=[{"voiceOut": float(x[32]), "voiceIn": float(y[16])}, {"voiceOut": float(x[40]), "voiceIn": float(y[8]), "name": "Altra"}])
    assert [v["name"] for v in result["versions"]] == ["Versione 1", "Altra"] and [s.label for s in p.sections] == ["Versione 1", "Altra"]
    for wrong in ({"mode": "passaggio", "voiceOut": 3.0}, {"mode": "prove"}, {"mode": "passaggio", "nudge": 40}):
        with pytest.raises(JobError):
            run(store, a, b, **wrong)


def full(store, name, key, tune, bpm=120, bars=32):
    """Un brano separato con una melodia: ogni nota di `tune` dura un movimento."""
    p, beats = song(store, name, bpm, key, 0.0, bars=bars)
    n, step = int(p.duration * SR), 60 / bpm
    t = np.arange(n) / SR
    line = np.array([tune[i % len(tune)] for i in range(int(p.duration / step) + 2)])[(t / step).astype(int)]
    wave = 0.2 * np.sin(2 * np.pi * np.cumsum(440 * 2 ** ((line - 69) / 12)) / SR) * np.exp(-(t % step) * 3)
    bass = 0.2 * np.sin(2 * np.pi * 440 * 2 ** ((tune[0] - 24 - 69) / 12) * t)
    ops = []
    for label, role, w in (("Tasti", "keys", wave), ("Basso", "bass", bass)):
        asset = store.add_asset(p.id, np.repeat(w.astype(np.float32)[:, None], 2, 1))
        ops.append({"op": "track.add", "track": {"name": label, "kind": "audio", "role": role, "clips": [{"start": 0, "duration": p.duration, "assetId": asset.id}]}})
    return store.apply(p.id, ops, author="sistema")


def test_intreccio_e_idee(store):
    a = full(store, "Uno", "C major", [60, 64, 67, 72, 69, 65, 62, 59])
    b = full(store, "Due", "B major", [59, 63, 66, 71, 68, 64, 61, 58])        # la stessa melodia un semitono sotto
    ideas, _ = remix_ideas(store, a, b)
    assert ideas["semitones"] == 1 and ideas["distance"] == 0 and ideas["pairs"][0]["like"] > 0.7
    scenes = [{"name": "Uno", "bars": 8, "base": 1, "drums": 1, "voice": 1}, {"name": "Due", "bars": 8, "base": 2, "drums": 1, "voice": 2, "hook": True},
              {"name": "Sale", "bars": 4, "base": 2, "drums": 1, "effect": "salita"}, {"name": "Insieme", "bars": 8, "base": 1, "drums": 2, "voice": "insieme"}]
    result, p = run(store, a, b, mode="intreccio", scenes=scenes)
    assert [s.label for s in p.sections] == ["Uno", "Due", "Sale", "Insieme"] and p.duration == pytest.approx(56, abs=1.5)
    assert result["scenes"][1]["hook"]["fit"] > 0.6 and any(t.name == "Salite e colpi" for t in p.tracks)
    level = mixdown.render(p, apply_master=False)
    assert min(float(np.sqrt(np.mean(level[i * SR:(i + 1) * SR] ** 2))) for i in range(1, 54)) > 0.01
    for wrong in ([{"bars": 0}], [{"base": 3}], [{"name": "vuota"}]):
        with pytest.raises(PlakError):
            run(store, a, b, mode="intreccio", scenes=wrong)


def remix_ideas(store, a, b):
    before = len(store.list_projects())
    ctx = SimpleNamespace(store=store, progress=lambda *_: None, check=lambda: None, cancelled=lambda: False)
    result = remix_job(ctx, a.id, b.id, mode="idee")
    assert len(store.list_projects()) == before
    return result, None


def test_the_plan_is_a_remix_and_a_transition_is_a_queue(store):
    a = full(store, "Uno", "C major", [60, 64, 67, 72, 69, 65, 62, 59], bars=48)
    b = full(store, "Due", "C major", [60, 64, 67, 72, 69, 65, 62, 59], bars=48)
    woven, p = run(store, a, b, mode="intreccio")
    how = woven["mixture"]
    assert how["kind"] == "remix" and how["changes"] <= 4 and how["whole"] >= 4 and min(how["over"]) > 0.9 and how["together"] > 0.8, how
    assert [round(f["start"]) for f in woven["fronts"]] == [round(s.start) for s in p.sections] and all(abs(f["tunes"]) < 4 for f in woven["fronts"]), woven["fronts"]
    # with one melody at a time, where the backing changes hands the old one goes on under the new one and fades
    _, q = run(store, a, b, mode="intreccio", scenes=[{"bars": 16, "base": 1, "drums": 1, "hook": False}, {"bars": 16, "base": 2, "drums": 2, "hook": False}])
    keys, turn = {t.name: t for t in q.tracks if t.role == "keys"}, q.sections[1].start
    tail = next(c for c in keys["Tasti · Uno"].clips if c.start < turn < c.start + c.duration - 1)
    assert tail.fade_out > 8 and any(c.start <= turn + 0.1 < c.start + c.duration for c in keys["Tasti · Due"].clips)
    queue, q = run(store, a, b, mode="passaggio", outAt=60.0, bars=2)
    assert queue["mixture"]["kind"] == "queue" and queue["mixture"]["changes"] == 1, queue["mixture"]
    ctx = SimpleNamespace(store=store, project_id=q.id)
    assert report_job(ctx)["mixture"] == queue["mixture"]
    plain = [t.id for t in q.tracks if t.name.endswith("Due")]
    store.apply(q.id, [{"op": "track.update", "trackId": t.id, "patch": {"name": f"x{i}"}} for i, t in enumerate(q.tracks)])
    assert report_job(ctx) == {} and report_job(ctx, plain)["mixture"]["kind"] == "queue"


def test_eight_bars_sung_in_lines_are_a_whole_verse():
    from plak.remix.mixture import SLOTS, VERSE, _turns

    line = [1] * 3 + [0] * (2 * SLOTS - 3)      # three beats sung every two bars
    who = np.array([0 if x else -1 for x in line * 4] + [1 if x else -1 for x in line * 4])
    assert [v for v, _ in _turns(who)] == [0, 1] and all(bars >= VERSE for _, bars in _turns(who))


def test_voices_that_swap_all_the_time():
    from plak.remix.mixture import SLOTS, _turns

    line = np.repeat([0, 1, 0, 1, 0, 1], 4 * SLOTS)
    line[3:5] = -1
    line[-3:] = 0       # an aside of less than a bar
    assert [w for w, _ in _turns(line)] == [0, 1, 0, 1, 0, 1]
    assert _turns(np.repeat([0, -1, 0], 6 * SLOTS)) == [(0, 12.0)] and _turns(np.array([-1, -1])) == []


def test_what_a_change_does_to_the_ear(store):
    from plak.remix.change import heard_job

    a = full(store, "Uno", "C major", [60, 64, 67, 72], bars=16)
    keys, voice = (next(t.id for t in a.tracks if t.name == n) for n in ("Tasti", "Voce"))

    def after(op, ids, start=0.0, end=None):
        since = store.get(a.id).revision
        store.apply(a.id, [op], author="claude")
        return heard_job(SimpleNamespace(store=store, project_id=a.id, cancelled=lambda: False), [(i, start, end) for i in ids], since)["rows"][0]
    up = after({"op": "track.update", "trackId": keys, "patch": {"gainDb": 4.0}}, [keys])
    assert up["level"][1] - up["level"][0] == pytest.approx(4, abs=0.2) and up["rest"][1] - up["rest"][0] == pytest.approx(4, abs=0.3) and not up["tone"]
    assert up["gaps"] == 0       # silence between the notes did not get emptier
    wet = after({"op": "effect.add", "target": keys, "effect": {"type": "eq", "params": {"midGain": 0, "highGain": -12, "highFreq": 2000}}}, [keys], start=4.0, end=12.0)
    assert all(4 <= x < 12 for x in wet["at"]) and wet["level"][1] <= wet["level"][0]
    gone = after({"op": "track.update", "trackId": voice, "patch": {"mute": True}}, [voice])
    assert gone["level"][1] == -70 and gone["level"][0] > -50
    assert after({"op": "master.update", "patch": {"gainDb": -6}}, ["master"])["rest"] is None

    # each one is measured in its own stretch, and the master by itself
    since, ctx = store.get(a.id).revision, SimpleNamespace(store=store, project_id=a.id, cancelled=lambda: False)
    clip = next(t for t in store.get(a.id).tracks if t.id == keys).clips[0]
    store.apply(a.id, [{"op": "clip.split", "trackId": keys, "clipId": clip.id, "time": 8.0}], author="claude")
    late = next(t for t in store.get(a.id).tracks if t.id == keys).clips[-1]
    store.apply(a.id, [{"op": "clip.update", "trackId": keys, "clipId": late.id, "patch": {"gainDb": 6.0}}, {"op": "master.update", "patch": {"gainDb": -12}}], author="claude")
    rows = heard_job(ctx, [(keys, 0.0, 7.5), (keys, 8.5, 16.0), ("master", 0.0, None)], since)["rows"]
    assert [r["id"] for r in rows] == [keys, keys, "master"]
    moved = [r["level"][1] - r["level"][0] for r in rows]
    assert abs(moved[0]) < 0.2 and moved[1] == pytest.approx(6, abs=0.3) and moved[2] < -1 and all(x >= 8.5 for x in rows[1]["at"])

    # alone, there is no rest to compare with; clips still being rendered are not an error
    store.apply(a.id, [{"op": "track.update", "trackId": keys, "patch": {"solo": True}}], author="claude")
    assert after({"op": "track.update", "trackId": keys, "patch": {"gainDb": -3.0}}, [keys])["rest"] is None
    waiting = SimpleNamespace(store=SimpleNamespace(renderer=SimpleNamespace(wait=lambda *_: False)), project_id=a.id, cancelled=lambda: False)
    assert heard_job(waiting, [(keys, 0.0, None)], since) == {"rows": [], "pending": True}


def test_a_backing_dissolves_even_at_the_end_of_its_song():
    from plak.remix.weave import Part, Weaver

    old = SimpleNamespace(song=SimpleNamespace(first=0, last=50), has=lambda g: True, spend=lambda *_: None)
    for ends, start in ((48, 40), (45, 41), (42, 42), (30, 30)):        # no room: the last phrases again, on the same bars of the phrase
        w = Weaver([old, old], [])
        w.parts = [Part(0, "music", ends - 16, ends, 24)]
        w.melt(1, 40, 8, "music")
        assert [(p.a, p.b, p.at, p.fade_out) for p in w.parts[1:]] == [(start, start + 8, 40, 8.0)]


def heard_map(tune, said=(), bar=2.0, songs=1):
    """A song heard bar by bar: `tune` is the pitch class of each half bar, `said` the words (start, end) and the lines they make, in bars."""
    from plak.remix.phrases import FINE, SLOTS, Map

    notes = np.zeros((len(tune) * SLOTS // 2, 12), np.float32)
    for i, pc in enumerate(tune):
        notes[i * SLOTS // 2:(i + 1) * SLOTS // 2, pc] = 1
    n = len(tune) // 2
    song = SimpleNamespace(first=0, last=n, bar=bar, semitones=0, sections=[], chords=[])
    level = {g: np.ones(n * FINE, np.float32) for g in ("vocals", "music")}
    return Map(song, {"music": notes, "vocals": notes}, level, {"vocals": -14.0, "music": -20.0}, words=[w for line in said for w in line], lines=[(x[0][0], x[-1][1]) for x in said])


def test_a_melody_follows_the_chords_of_another_song():
    from plak.remix.follow import follow

    bed = heard_map([0, 0, 5, 7] * 2).notes["music"]
    runs, fit = follow(bed, heard_map([7, 7, 0, 0, 5, 7, 2, 2, 0, 0]))        # its own order is another: the pieces are put in the order of the backing
    assert fit > 0.95 and not any(r.shift for r in runs) and runs[0].a == 1 and len(runs) == 2 and sum(r.n for r in runs) == 4
    runs, fit = follow(bed, heard_map([1, 1, 6, 8]))         # a semitone above, everywhere: moved, and by no more than that
    assert fit > 0.95 and {r.shift for r in runs} == {-1}
    assert follow(bed, heard_map([3, 3, 3, 3, 3, 3]))[1] < 0.45       # nothing sits there, near enough


def test_a_voice_starts_on_the_word_and_stops_where_it_breathes():
    from plak.remix.weave import Scene, Weaver

    lines = [[(1.0, 1.2), (1.2, 1.9)], [(2.3, 2.6), (2.6, 3.0)], [(3.0, 3.5), (3.5, 3.8)], [(4.05, 4.4)], [(5.0, 5.9)]]
    m = heard_map([0] * 24, lines)
    w = Weaver([m, m], [])
    assert w.voices(Scene("A", 2, voice=0, voice_at={0: 2.6})) == [(0, 2, 0, 2)]
    a, b = w.say(0, 2, 2, 8, exact=2.6)
    assert a == pytest.approx(2.6, abs=0.031) and 3.8 <= b < 4.05 and w.parts[-1].at - w.parts[-1].a == pytest.approx(6)       # same beat of the bar as in its song
    a, _ = w.say(0, 4, 2, 10)          # the same verse goes on: one take, no cut
    assert a == b
    # two together: the second one only where the first rests
    w = Weaver([m, heard_map([0] * 24, [[(1.1, 1.6)], [(1.95, 2.25)], [(4.5, 4.9)]])], [])
    assert w.answer(1, 1, 4, 0, (0, 1, 5.9)) == [(1.95, 2.25), (4.5, 4.9)]


def test_both_songs_weigh_the_same_against_the_voice():
    from plak.remix.weave import level

    a, b = heard_map([0, 0]), heard_map([0, 0])
    a.lufs, b.lufs = {"vocals": -12.0, "bass": -7.0, "music": -16.0}, {"vocals": -15.0, "bass": -14.0, "music": -21.0}
    now = [{g: m.lufs[g] + level([a, b], g, i) for g in m.lufs} for i, m in enumerate((a, b))]
    assert now[0] == pytest.approx(now[1]) and now[0]["bass"] == -12 and now[0]["vocals"] == -12        # the 808 no longer stands over the singer


def test_a_voice_that_has_stopped_does_not_take_a_word_of_the_next_line():
    m = heard_map([0] * 8, [[(0.0, 0.5), (0.5, 1.0)], [(2.02, 2.1), (2.1, 2.4)]])
    assert m.closes(2, 0.6, 0.4)[0] == pytest.approx(1.08) and m.closes(2, 0.6, 0.4)[1]


def test_a_stretch_counted_twice_as_fast_is_still_the_same_tempo():
    steady = [0.75 * i for i in range(240)]
    double = sorted([*steady, *(t + 0.375 for t in steady[90:139])])     # an odd number of half beats, too
    for beats in (double, [t for i, t in enumerate(double) if i not in (30, 31, 200)]):
        b = pulse(Project(name="x", bpm=80, beats=beats, downbeats=steady[::4]))
        assert b.bpm == pytest.approx(80, abs=0.01) and b.drift < 0.01 and b.bars(120) == pytest.approx(40, abs=0.01)


def test_a_point_asked_for_follows_a_tempo_that_changes(store, monkeypatch):
    from plak.core.workers import workers
    from plak.remix.handlers import flatten

    monkeypatch.setattr(workers, "call", lambda name, args, **_: flatten(**args))
    monkeypatch.setattr(stretch, "warp", lambda audio, marks, length: np.stack([np.interp(np.interp(np.arange(int(length * SR)) / SR, *zip(*((b, a) for a, b in marks))), np.arange(len(audio)) / SR, audio[:, c])
                                                                               for c in (0, 1)], 1).astype(np.float32))
    a = full(store, "Uno", "C major", [60, 64, 67, 72], bars=40)
    b = full(store, "Due", "C major", [60, 64, 67, 72], bars=40)
    beats = list(np.cumsum([0.0, *[0.5] * 70, *[0.6] * 75]))
    b = store.apply(b.id, [{"op": "project.update", "patch": {"beats": beats, "downbeats": beats[::4]}}], author="sistema")
    result, _ = run(store, a, b, mode="intreccio", scenes=[{"bars": 4, "base": 2, "drums": 2, "baseAt": beats[t]} for t in (24, 64, 96)])
    assert [s["base"]["at"] for s in result["scenes"]] == pytest.approx([beats[t] for t in (24, 64, 96)], abs=0.3)
    assert not any(s.get("asked") for s in result["scenes"])


def test_a_backing_shorter_than_the_scene_comes_round_again(store):
    a = full(store, "Uno", "C major", [60, 64, 67, 72], bars=48)
    b = full(store, "Due", "C major", [60, 64, 67, 72], bars=8)
    for pair in ((a, b), (b, a)):
        _, p = run(store, *pair, mode="intreccio")
        level = mixdown.render(p, 20, 60, apply_master=False)
        assert min(float(np.sqrt(np.mean(level[i * SR:(i + 1) * SR] ** 2))) for i in range(40)) > 0.01


def drummer(late=0.0, bars=32, every=0.25):
    m = heard_map([0] * bars * 2)
    m.song.beats = 4
    m.lufs["drums"], m.level["drums"] = -16.0, m.level["music"]
    m.hits = np.array([(k * every + late / m.song.bar, 1.0) for k in range(int(bars / every))])
    return m


def test_two_drum_sets_play_together_only_if_they_land_together():
    from plak.remix.weave import Scene, Weaver

    rows = [Scene("A", 8, base=0, drums=0, hook=False), Scene("B", 8, base=1, drums=1, hook=False), Scene("C", 8, base=0, drums="insieme", hook=False)]
    def sets(late):
        w = Weaver([drummer(), drummer(late)], rows)
        w.run()
        return [sorted({p.who for p in w.parts if p.group == "drums" and p.at < s["bar"] + 8 and p.at + p.b - p.a > s["bar"]}) for s in w.told], w.told
    together, told = sets(0.01)
    assert together == [[0], [0, 1], [0, 1]] and "alone" not in told[2]        # the old set fades out under the new one
    apart, told = sets(0.04)
    assert apart == [[0], [1], [0]] and told[2]["alone"] == 0 and told[1]["fades"] == 8


def test_the_word_asked_for_is_sung_even_if_it_comes_before_the_bar():
    from plak.remix.weave import Scene, Weaver

    m = heard_map([0] * 48, [[(3.75, 3.95), (4.0, 4.9)], [(5.1, 5.9)], [(7.0, 7.9)], [(11.7, 11.9), (12.0, 13.5)]])
    w = Weaver([m, m], [])
    first = Scene("A", 8, voice=0, voice_at={0: 3.75})
    assert w.voices(first, 0) == [(0, 3, 0, 8)] and w.say(0, 3, 8, 0, exact=3.75)[0] == pytest.approx(3.75, abs=0.031) and w.parts[-1].at > 0.7     # nothing before the song: later
    w = Weaver([m, m], [])
    assert w.voices(first, 8) == [(0, 4, 0, 8)] and w.say(0, 4, 8, 8, exact=3.75)[0] == pytest.approx(3.75, abs=0.031) and w.parts[-1].at < 8
    # who sings before leaves room for it
    full_of = heard_map([0] * 48, [[(k / 2, k / 2 + 0.45)] for k in range(40)])
    w = Weaver([full_of, m], [Scene("A", 4, base=0, drums=None, voice=0, voice_at={0: 4.0}), Scene("B", 8, base=0, drums=None, voice=1, voice_at={1: 11.7})])
    w.run()
    (_, _, end), (_, start, _) = (s["voices"][0] for s in w.told)
    assert start == pytest.approx(11.7, abs=0.031) and end - 4 <= start - 12 + 4 + 0.01


def test_both_voices_and_a_line_asked_for():
    from plak.remix.weave import Weaver

    said = [[(4.0, 5.5)], [(6.0, 6.9)], [(20.0, 21.0)]]
    busy = heard_map([0] * 48, [[(0.0, 3.9)]])
    w = Weaver([busy, heard_map([0] * 48, said)], [])
    assert w.answer(1, 4, 8, 0, (0, 0, 8), 4.0)[0] == (pytest.approx(4.0, abs=0.031), 5.5) and w.parts[0].at == pytest.approx(4, abs=0.05) and not w.choir       # four bars later, where the first rests
    w = Weaver([heard_map([0] * 48, [[(0.0, 16.0)]]), heard_map([0] * 48, said)], [])
    assert [b for _, b in w.answer(1, 4, 8, 0, (0, 0, 16), 4.0)] == [5.5, 6.9] and w.choir        # never: on top, and not another verse


def test_a_verse_sung_softly_still_stands_in_front():
    from plak.remix.weave import Part, Weaver

    m = heard_map([0] * 32)
    m.level["vocals"][:] = 1.0
    m.level["vocals"][:8 * 32] = 0.3
    w = Weaver([m, m], [])
    w.parts = [Part(0, "vocals", 0, 8, 0), Part(1, "music", 0, 8, 0, gain=8.0), Part(0, "vocals", 8, 16, 8), Part(1, "music", 8, 16, 8, gain=8.0)]
    w.ride()
    for at in (0, 8):
        assert w.loudness(None, at, at + 8, "vocals") - w.loudness(None, at, at + 8, "music") >= 1.4


def test_a_song_without_bass_borrows_the_other_ones():
    from plak.mcp.t_remix import _scene
    from plak.remix.weave import Scene, Weaver

    low, dry = heard_map([0, 0, 5, 7] * 16), heard_map([0, 0, 5, 7] * 16)
    low.lufs["bass"], low.level["bass"] = -14.0, low.level["music"].copy()
    low.level["bass"][:16 * 32] = 0         # it only comes in later
    w = Weaver([low, dry], [Scene("A", 8, base=1, drums=None)])
    w.run()
    bass = [p for p in w.parts if p.group == "bass"]
    assert w.told[0]["bass"] == 0 and sum(p.b - p.a for p in bass) == pytest.approx(8, abs=0.1) and all(p.who == 0 and p.a >= 16 for p in bass)
    row = {"start": 0, "name": "A", "bars": 8, "base": {"song": 2, "at": 0}, "voices": []}
    assert "the one of 1 follows its chords" in _scene({**row, "bassOf": 1}, {}, 2) and "none here" in _scene({**row, "bassOf": 0}, {}, 2)
    assert "fades out under the first 8 bars" in _scene({**row, "bare": 8}, {}, 2) and "fades" not in _scene({**row, "bare": 0}, {}, 2)
    said = _scene({**row, "asked": [["voice1", 70.0, 72.5, "two words"], ["voice2", 9.0, 9.6, ""], ["base", 5.0, 6.0, ""]]}, {}, 2)
    assert "WITHOUT “two words”" in said and said.count("WITHOUT") == 1 and "where the word does" not in said and "nearest bar" in said
