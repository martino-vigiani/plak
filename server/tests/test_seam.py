"""Verifica di un passaggio: ogni difetto messo apposta si trova, e un montaggio pulito non ne inventa."""
from types import SimpleNamespace

import numpy as np
import pytest

from plak.core import mixdown
from plak.core.jobs import JobError
from plak.core.models import SAMPLE_RATE as SR
from plak.music import lyrics
from plak.music.handlers import seam_job
from plak.remix import seam
from test_core_support import home, store  # noqa: F401

FIRST = "questa sera sono assente e non dico aspettano tutti che esco".split()
SECOND = "ho visto la tua tipa escort trappando come pablo pablo".split()


def words(texts, start=0.5, step=0.5, length=0.4):
    return [(start + i * step, start + i * step + length, t) for i, t in enumerate(texts)]


def sing(said, seconds, freq=220.0):
    out = np.zeros(int(seconds * SR), np.float32)
    for a, b, _ in said:
        t = np.arange(int((b - a) * SR)) / SR
        edge = np.minimum(1, np.minimum(t, t[::-1]) / 0.01)
        i = int(a * SR)
        out[i:i + len(t)] += (0.2 * edge * (np.sin(2 * np.pi * freq * t) + 0.5 * np.sin(4 * np.pi * freq * t))).astype(np.float32)
    return np.repeat(out[:, None], 2, 1)


def tap(times, seconds, freq=180.0):
    out = np.zeros(int(seconds * SR), np.float32)
    n = int(0.08 * SR)
    hit = 0.5 * np.sin(2 * np.pi * freq * np.arange(n) / SR) * np.exp(-np.arange(n) / (0.015 * SR))
    for t in times:
        i = round(t * SR)
        out[i:i + n] += hit[:max(0, len(out) - i)].astype(np.float32)
    return np.repeat(out[:, None], 2, 1)


def pad(seconds, freq=300.0, amp=0.1):
    return np.repeat((amp * np.sin(2 * np.pi * freq * np.arange(int(seconds * SR)) / SR)).astype(np.float32)[:, None], 2, 1)


class Bench:
    """Un progetto a 120 bpm con griglia da zero, montato una traccia alla volta."""

    def __init__(self, store):
        self.store, self.p = store, store.create("Prova", bpm=120)

    def asset(self, audio, said=None):
        asset = self.store.add_asset(self.p.id, audio)
        if said is not None:
            rows = [{"start": a, "end": b, "text": t, "sure": 0.9, "row": 0} for a, b, t in said]
            lyrics.remember(asset.id, {"language": "it", "words": rows, "lines": lyrics.lines(rows), "version": lyrics.VERSION})
        return asset.id

    def track(self, name, role, clips, **more):
        track = {"name": name, "kind": "audio", "role": role, "clips": clips, **more}
        self.p = self.store.apply(self.p.id, [{"op": "track.add", "track": track}])
        return self.p.tracks[-1].id

    def look(self, at, around=4.0, heard=None):
        ear = None if heard is None else (heard if callable(heard) else lambda audio, language: {"words": [{"text": t} for t in heard.split()]})
        return seam.inspect(self.p, at, around, mixdown.render, ear)


@pytest.fixture
def bench(store):
    b = Bench(store)
    b.one = b.asset(sing(words(FIRST), 12), words(FIRST))
    b.two = b.asset(sing(words(SECOND), 12, 330), words(SECOND))
    return b


def clip(asset, start, duration, offset=0.0, **more):
    return {"assetId": asset, "start": start, "duration": duration, "offset": offset, **more}


def kinds(r):
    return [f["kind"] for f in r["faults"]]


# --- parole ---

def handoff(b, end=5.95, start=6.45, skip=None, **more):
    """La prima voce finisce «esco» a 5,9; la seconda, da 6,45, comincia con «ho» a 6,5."""
    b.track("Voce · Uno", "vocals", [clip(b.one, 0, end, **more)])
    b.track("Voce · Due", "vocals", [clip(b.two, start, 5, start - 6 if skip is None else skip)])
    b.track("Altro · Uno", "other", [clip(b.asset(pad(14)), 0, 12)])


def test_cambio_pulito(bench):
    handoff(bench)
    r = bench.look(6.2, heard=" ".join(FIRST[4:] + SECOND[:7]))
    assert r["faults"] == [] and r["verdict"].startswith("Il passaggio regge")
    assert "fra «esco» (Uno) e «ho» (Due) passano 0,6 s" in r["notes"][0]
    assert r["reading"]["like"] > 0.95 and not r["reading"]["missing"]


def test_parola_tagliata_in_fondo_e_in_testa(bench):
    handoff(bench, end=5.65, start=6.75)
    r = bench.look(6.2)
    one, two = sorted(r["faults"], key=lambda f: f["start"])
    assert (one["word"], one["voice"], one["side"]) == ("esco", "Uno", "la fine") and one["lost"] == pytest.approx(0.25, abs=0.04)
    assert (two["word"], two["voice"], two["side"]) == ("ho", "Due", "l'inizio") and two["lost"] == pytest.approx(0.25, abs=0.04)
    assert one["severity"] == "grave" and one["remedy"]


def test_dissolvenza_e_volume_spengono_la_parola(bench):
    handoff(bench, end=5.95, fadeOut=1.0)
    assert [f["word"] for f in bench.look(6.2)["faults"]] == ["esco"]
    points = [{"time": 0, "value": 0}, {"time": 3.18, "value": 0}, {"time": 3.2, "value": -60}, {"time": 4.4, "value": -60}, {"time": 4.45, "value": 0}]
    p = bench.p.tracks[0]
    bench.p = bench.store.apply(bench.p.id, [{"op": "clip.update", "trackId": p.id, "clipId": p.clips[0].id, "patch": {"fadeOut": 0}},
                                             {"op": "automation.set", "trackId": p.id, "param": "gainDb", "points": points}])
    found = [f for f in bench.look(4)["faults"] if f["kind"] == "parola"]
    assert [f["word"] for f in found] == ["non"]


def test_clip_divise_non_sono_un_taglio(bench):
    bench.track("Voce", "vocals", [clip(bench.one, 0, 3.2), clip(bench.one, 3.2, 2.5, 3.2), clip(bench.one, 5.7, 3, 5.7)])
    assert bench.look(3.2)["faults"] == []


def test_la_rilettura_pesa_i_tagli(bench):
    handoff(bench, end=5.75)
    alone = bench.look(6.2)["faults"][0]["severity"]
    fine = bench.look(6.2, heard=" ".join(FIRST[4:] + SECOND[:7]))["faults"][0]
    lost = bench.look(6.2, heard=" ".join(FIRST[4:-1] + SECOND[:7]))
    assert alone == "media" and fine["severity"] == "lieve" and lost["faults"][0]["severity"] == "grave"
    assert lost["reading"]["missing"][0]["text"] == "esco" and "words" not in lost["reading"]["missing"][0]
    odd = bench.look(6.2, heard=" ".join(FIRST[4:-1] + ["escavatore"] + SECOND[:7]))
    assert odd["reading"]["garbled"][0]["heard"] == "escavatore"


def test_parole_coperte_dagli_effetti(bench):
    """Se a secco si capisce è colpa del passaggio; se non si capisce nemmeno così è un limite di chi ascolta."""
    handoff(bench)
    bench.p = bench.store.apply(bench.p.id, [{"op": "effect.add", "target": bench.p.tracks[0].id, "effect": {"type": "delay", "params": {"timeMs": 300, "feedback": 0.5, "mix": 0.6}}}])
    whole, short = (" ".join(x + SECOND[:7]) for x in (FIRST[4:], FIRST[4:-1]))
    answers = iter([short, whole, short, short])
    ear = lambda audio, language: {"words": [{"text": t} for t in next(answers).split()]}  # noqa: E731
    assert [(f["kind"], f["start"]) for f in bench.look(6.2, heard=ear)["faults"]] == [("testo", 5.5)]
    assert bench.look(6.2, heard=ear)["faults"] == []


# --- voci insieme ---

def test_voci_accavallate(bench):
    handoff(bench, start=4.95, skip=0.45)
    found = [f for f in bench.look(5.5)["faults"] if f["kind"] == "accavallate"]
    assert len(found) == 1 and found[0]["start"] == pytest.approx(5.0, abs=0.06) and found[0]["end"] == pytest.approx(5.9, abs=0.06)
    assert "esco" in found[0]["text"] and "ho visto" in found[0]["text"]


def test_voce_bassa_o_eco_non_si_accavallano(bench):
    bench.track("Voce · Uno", "vocals", [clip(bench.one, 0, 5.95)],
                effects=[{"type": "delay", "params": {"timeMs": 400, "feedback": 0.7, "mix": 0.7}}])
    bench.track("Voce · Due", "vocals", [clip(bench.two, 6.45, 5, 0.45)])
    bench.track("Coro · Due", "vocals", [clip(bench.two, 2.45, 3, 0.45)], gainDb=-24)
    assert "accavallate" not in kinds(bench.look(6))


# --- buchi ---

def test_silenzio_e_calo(bench):
    b = pad(12)
    a = bench.asset(b)
    bench.track("Altro", "other", [clip(a, 0, 5.5), clip(a, 6.3, 5.7, 6.3)])
    r = bench.look(6)
    assert kinds(r) == ["buco"] and r["faults"][0]["start"] == pytest.approx(5.5, abs=0.1) and r["faults"][0]["severity"] == "media"
    bench.track("Sotto", "pad", [clip(bench.asset(pad(12, 500, 0.012)), 0, 12)])
    r = bench.look(6)
    assert kinds(r) == ["buco"] and "cala" in r["faults"][0]["text"]
    bench.track("Pieno", "keys", [clip(bench.asset(pad(12, 700)), 0, 12)])
    assert bench.look(6)["faults"] == []


def test_basso_che_manca(bench):
    a, late = bench.asset(pad(20, 60)), pad(20, 60)
    late[:int(9 * SR)] = 0
    bench.track("Altro", "other", [clip(bench.asset(pad(20)), 0, 20)])
    bench.track("Basso · Uno", "bass", [clip(a, 0, 6)])
    two = bench.track("Basso · Due", "bass", [clip(bench.asset(late), 6, 14, 5)])
    r = bench.look(6)
    assert kinds(r) == ["buco"] and r["faults"][0]["text"].startswith("manca il basso per 4")
    bench.p = bench.store.apply(bench.p.id, [{"op": "track.remove", "trackId": two}])
    bench.track("Basso · Due", "bass", [clip(a, 6, 14, 5)])
    assert bench.look(6)["faults"] == []


def test_the_backing_drops_when_a_voice_comes_in(bench):
    """Two songs of a remix: the second voice enters at 6.5, its beat only two bars later. The first one's pad goes on, very low."""
    full, low = bench.asset(pad(24, 300, 0.2)), bench.asset(pad(24, 500, 0.02))
    bench.track("Voce · Uno", "vocals", [clip(bench.one, 0, 5.95)])
    bench.track("Voce · Due", "vocals", [clip(bench.two, 6.45, 5, 0.45)])
    bench.track("Altro · Uno", "other", [clip(low, 0, 24)])
    bench.track("Batteria · Uno", "synth", [clip(full, 0, 6.5)])
    late = bench.track("Batteria · Due", "synth", [clip(full, 10.5, 10)])
    found = [f for f in bench.look(6.4)["faults"] if f["kind"] == "base"]
    assert len(found) == 1 and found[0]["severity"] == "grave" and found[0]["start"] == pytest.approx(6.5, abs=0.1) and "«Due»" in found[0]["text"]
    bench.p = bench.store.apply(bench.p.id, [{"op": "track.remove", "trackId": late}])
    bench.track("Batteria · Due", "synth", [clip(full, 6.5, 10)])
    assert bench.look(6.4)["faults"] == []


def test_the_backing_that_never_comes_back(bench):
    full = bench.asset(pad(24, 300, 0.2))
    bench.track("Voce · Uno", "vocals", [clip(bench.one, 0, 5.95)])
    voice = bench.track("Voce · Due", "vocals", [clip(bench.two, 6.45, 5, 0.45)])
    bench.track("Batteria · Uno", "synth", [clip(full, 0, 6.5)])
    assert "base" not in kinds(bench.look(6.4))         # a last line on its own: the song is ending
    bench.p = bench.store.apply(bench.p.id, [{"op": "clip.add", "trackId": voice, "clip": clip(bench.two, at, 5, 0.45)} for at in (12, 18, 24)])
    found = [f for f in bench.look(6.4)["faults"] if f["kind"] == "base"]
    assert len(found) == 1 and found[0]["severity"] == "grave"


def test_the_song_may_drop_by_itself(bench):
    """A verse quieter than what comes before, in the same recording and with no cut, is how the song goes."""
    fall = pad(24, 300, 0.2)
    fall[int(6.5 * SR):] *= 0.2
    bench.track("Voce", "vocals", [clip(bench.two, 6.45, 5, 0.45)])
    bench.track("Altro", "other", [clip(bench.asset(fall), 0, 24)])
    assert "base" not in kinds(bench.look(6.5))


def test_no_excuse_for_a_missing_bass(bench):
    a = bench.asset(pad(20, 60))
    bench.track("Altro", "other", [clip(bench.asset(pad(20)), 0, 20)])
    bench.track("Basso", "bass", [clip(a, 0, 5), clip(a, 10, 9, 10)])
    fault = next(f for f in bench.look(7)["faults"] if "basso" in f["text"])
    assert fault["severity"] == "media" and "voluto" not in fault["remedy"]
    bench.track("Voce · Due", "vocals", [clip(bench.two, 6.45, 5, 0.45)])
    fault = next(f for f in bench.look(7)["faults"] if "basso" in f["text"])
    assert fault["severity"] == "grave" and "«Due»" in fault["text"]


def test_a_window_heard_badly_is_moved(bench):
    handoff(bench)
    answers = iter(["tutto sbagliato davvero", " ".join(FIRST[4:] + SECOND[:7])])
    r = bench.look(6.2, heard=lambda audio, language: {"words": [{"text": t} for t in next(answers).split()]})
    assert r["faults"] == [] and r["reading"]["like"] > 0.95


# --- colpi ---

def drums(b, late=0.0, second=None, first=None, together=True):
    first = np.arange(0, 40, 0.5) if first is None else first
    second = np.arange(0, 40, 0.5) if second is None else second
    b.track("Batteria · Uno", "drums", [clip(b.asset(tap(first, 40)), 0, 24 if together else 19.98)])
    b.track("Batteria · Due", "drums", [clip(b.asset(tap(second + 0.2, 41, 240)), 20 if not together else 16, 18, (20 if not together else 16) + 0.2 - late)])


def test_colpi_doppi(bench):
    drums(bench, late=0.05)
    r = bench.look(20)
    assert kinds(r) == ["colpi"] and r["faults"][0]["ms"] == pytest.approx(50, abs=5) and "batteria di Due arriva" in r["faults"][0]["text"]


def test_il_tempo_scatta(bench):
    drums(bench, late=0.05, together=False)
    r = bench.look(20)
    assert "colpi" in kinds(r) and next(f for f in r["faults"] if f["kind"] == "colpi")["ms"] == pytest.approx(50, abs=5)


def test_swing_e_terzine_vanno_bene(bench):
    beats = np.arange(0, 40, 0.5)
    drums(bench, first=np.sort(np.r_[beats, beats + 0.25]), second=np.sort(np.r_[beats, beats + 0.333, beats + 0.167]))
    assert kinds(bench.look(20)) == []


# --- punto, lavoro, risposta ---

def test_punto_d_incontro(bench):
    handoff(bench)
    assert seam.meeting(bench.p) == pytest.approx(6.45)
    bench.p = bench.store.apply(bench.p.id, [{"op": "project.update", "patch": {"sections": [{"start": 0, "end": 6, "label": "Intro"}, {"start": 6, "end": 12, "label": "Strofa"}]}}])
    assert seam.meeting(bench.p) == 6


def test_lavoro(bench, monkeypatch):
    heard = []

    def recognise(audio, language="", hint="", progress=None, cancelled=None):
        heard.append(len(audio))
        said = SECOND if len(heard) == 1 else FIRST[4:] + SECOND[:7]
        return {"language": "it", "version": lyrics.VERSION, "lines": [], "words": [{"start": a, "end": b, "text": t, "sure": 0.9, "row": 0} for a, b, t in words(said)]}

    monkeypatch.setattr(lyrics, "recognise", recognise)
    monkeypatch.setattr(lyrics, "ready", lambda: True)
    handoff(bench, end=5.65)
    lyrics._memory(bench.two).unlink()
    seen = []
    ctx = SimpleNamespace(store=bench.store, project_id=bench.p.id, cancelled=lambda: False, check=lambda: None, progress=lambda v, m=None: seen.append(v))
    r = seam_job(ctx, around=4)
    assert lyrics.known(bench.two) and len(heard) == 2 and r["at"] == pytest.approx(6.45) and kinds(r) == ["parola"]
    assert seen == sorted(seen) and seen[-1] < 1
    with pytest.raises(JobError, match="fuori dal brano"):
        seam_job(ctx, at=99)

    from plak.mcp import t_verifica
    monkeypatch.setattr(t_verifica.studio, "project", lambda ref: bench.p.json_dict())
    text = t_verifica.show({"projectId": bench.p.id, "result": r})
    assert "Difetti: " in text.splitlines()[0] and "«esco»" in text and "Fix: " in text and "Words heard" in text and len(text) < 1500


def test_senza_punto_lo_chiede(bench):
    bench.track("Voce", "vocals", [clip(bench.one, 0, 9)])
    ctx = SimpleNamespace(store=bench.store, project_id=bench.p.id, cancelled=lambda: False, check=lambda: None, progress=lambda *_: None)
    with pytest.raises(JobError, match="Quale punto"):
        seam_job(ctx)
    assert seam_job(ctx, cursor=4, read=False, around=3)["at"] == 4


def test_all_the_joints_in_one_go(bench, monkeypatch):
    from plak.mcp import t_verifica
    from plak.remix import joints

    heard = []

    def recognise(audio, language="", hint="", progress=None, cancelled=None):
        heard.append(len(audio) / SR)
        return {"language": "it", "version": lyrics.VERSION, "lines": [], "words": []}

    monkeypatch.setattr(lyrics, "recognise", recognise)
    monkeypatch.setattr(lyrics, "ready", lambda: True)
    joints._known.clear()
    bench.track("Voce · Uno", "vocals", [clip(bench.one, 0, 5.65), clip(bench.one, 24, 6)])
    two = bench.track("Voce · Due", "vocals", [clip(bench.two, 12, 5)])
    bench.track("Altro · Uno", "other", [clip(bench.asset(pad(40)), 0, 34)])
    ctx = SimpleNamespace(store=bench.store, project_id=bench.p.id, cancelled=lambda: False, check=lambda: None, progress=lambda *_: None)
    r = seam_job(ctx, every=True, around=4)["joints"]
    assert [x["at"] for x in r] == [5.65, 12.0, 17.0, 24.0], r
    assert len(heard) <= 3 and max(heard) > 12      # read together, not one by one
    alone = seam.inspect(bench.store.get(bench.p.id), 5.65, 4, mixdown.render, lambda *a: recognise(*a))
    assert [f["text"] for f in alone["faults"]] == [f["text"] for f in r[0]["faults"]]
    # nothing has changed: from memory, also for a point written a little differently
    before = len(heard)
    again = seam_job(ctx, points=[5.0, 16.6], around=4)["joints"]
    assert [x["at"] for x in again] == [5.65, 17.0] and all(x["again"] for x in again) and seam_job(ctx, at=24.5, around=4)["at"] == 24 and len(heard) == before
    # a change far away leaves a joint as it was, one near it does not
    clips = next(t for t in bench.store.get(bench.p.id).tracks if t.id == two).clips
    bench.store.apply(bench.p.id, [{"op": "clip.update", "trackId": two, "clipId": clips[0].id, "patch": {"gainDb": -3}}])
    assert [bool(x.get("again")) for x in seam_job(ctx, points=[17.0, 24.0], around=4, read=False)["joints"]] == [False, False]
    assert not seam_job(ctx, at=17.0, around=4).get("again") and len(heard) > before
    monkeypatch.setattr(t_verifica.studio, "project", lambda ref: bench.store.get(bench.p.id).json_dict())
    text = t_verifica.show({"projectId": bench.p.id, "result": {"joints": r}})
    assert "Joints listened to, words included: 4" in text and "- [" in text and len(text) < 1800, text


def test_several_points_are_one_call(monkeypatch):
    import asyncio

    from plak.mcp import t_verifica

    sent = []
    monkeypatch.setattr(t_verifica.studio.demone, "ensure", lambda: None)
    monkeypatch.setattr(t_verifica.studio, "project", lambda ref: {"id": "prj_a", "name": "A", "bpm": 120, "timeSignature": [4, 4], "sections": [], "duration": 99, "tracks": [], "downbeats": [], "beats": []})
    monkeypatch.setattr(t_verifica.studio, "ui", lambda: {})
    monkeypatch.setattr(t_verifica.studio, "start_job", lambda kind, params, pid: sent.append(params) or {"id": "job_1"})

    async def follow(ctx, job):
        return {"id": job, "status": "running", "progress": 0}
    monkeypatch.setattr(t_verifica.studio, "follow", follow)
    for at in ("all", "0:41.5, 1:08", "0:41,5"):
        asyncio.run(t_verifica.verifica(None, at=at))
    assert sent[0]["every"] and sent[1]["points"] == [41.5, 68] and sent[2]["at"] == 41.5


def test_what_is_remembered_goes_with_the_words_and_the_sections(bench, monkeypatch):
    from plak.remix import joints

    joints._known.clear()
    bench.track("Voce · Uno", "vocals", [clip(bench.one, 0, 5.65)])
    bench.track("Altro", "other", [clip(bench.asset(pad(20)), 0, 7.5), clip(bench.asset(pad(20)), 8.0, 10)])

    def look():
        return joints.check(bench.p, [7.0], 4, mixdown.render, lambda *a: {"words": []})[0]

    def sections(at):
        bench.p = bench.store.apply(bench.p.id, [{"op": "project.update", "patch": {"sections": [{"start": 0, "end": at, "label": "A"}, {"start": at, "end": 18, "label": "B"}]}}])
    hole = lambda r: next(f["severity"] for f in r["faults"] if f["kind"] == "buco")  # noqa: E731
    sections(8.0)
    assert hole(look()) == "lieve" and look()["again"]
    sections(12.0)
    assert hole(moved := look()) == "media" and not moved.get("again")
    rows = [{"start": a, "end": b, "text": "altro", "sure": 0.9, "row": 0} for a, b, _ in words(FIRST)]
    lyrics.remember(bench.one, {"language": "it", "words": rows, "lines": lyrics.lines(rows), "version": lyrics.VERSION})
    assert "altro" in look()["reading"]["expected"]


def test_a_long_silence_before_a_section_is_told(bench, monkeypatch):
    from plak.mcp import t_verifica

    pads = bench.asset(pad(20))
    track = bench.track("Altro", "other", [clip(pads, 0, 6.8), clip(pads, 8.0, 10)])
    bench.p = bench.store.apply(bench.p.id, [{"op": "project.update", "patch": {"sections": [{"start": 0, "end": 8, "label": "A"}, {"start": 8, "end": 18, "label": "B"}]}}])
    assert bench.look(8)["faults"][0]["severity"] == "grave"
    first = next(t for t in bench.p.tracks if t.id == track).clips[0]
    bench.p = bench.store.apply(bench.p.id, [{"op": "clip.update", "trackId": track, "clipId": first.id, "patch": {"duration": 7.5}}])
    r = bench.look(8)
    assert [f["severity"] for f in r["faults"]] == ["lieve"]
    monkeypatch.setattr(t_verifica.studio, "project", lambda ref: bench.p.json_dict())
    assert "silen" in t_verifica.told(bench.p.json_dict(), [r]) and "NOT listened to yet, too many for one call: 1:30" in t_verifica.told(bench.p.json_dict(), [r], [90.0])


def test_joints_past_the_most_are_said(bench, monkeypatch):
    from plak.remix import joints

    monkeypatch.setattr(joints, "MOST", 1)
    bench.track("Voce", "vocals", [clip(bench.one, 0, 4), clip(bench.one, 8, 4), clip(bench.one, 24, 4)])
    ctx = SimpleNamespace(store=bench.store, project_id=bench.p.id, cancelled=lambda: False, check=lambda: None, progress=lambda *_: None)
    r = seam_job(ctx, every=True, around=2, read=False)
    assert len(r["joints"]) == 1 and len(r["left"]) == len(joints.find(bench.p, 2)) - 1 > 0


def test_two_languages_are_read_one_at_a_time(bench):
    rows = [{"start": a, "end": b, "text": t, "sure": 0.9, "row": 0} for a, b, t in words(SECOND)]
    lyrics.remember(bench.two, {"language": "fr", "words": rows, "lines": lyrics.lines(rows), "version": lyrics.VERSION})
    handoff(bench)
    asked = []

    def ear(audio, language):
        asked.append(language)
        said, start = (FIRST[4:], 0) if language == "it" else (SECOND[:7], 9)
        return {"words": [{"text": t, "start": start + i, "end": start + i + 1} for i, t in enumerate(said)]}
    assert bench.look(6.2, heard=ear)["reading"]["like"] > 0.95 and asked == ["it", "fr"]


@pytest.mark.parametrize("at, points", [("0:41,1:08", ["0:41", "1:08"]), ("0:41,5,1:08", ["0:41,5", "1:08"]), ("41,2, 68,5", ["41,2", "68,5"]), ("bar 5,bar 13", ["bar 5", "bar 13"]),
                                        ("bars 5, 13, 21", ["bar 5", "bar 13", "bar 21"]), ("0:41, 13", ["0:41", "13"]), ("bar 5, 0:30", ["bar 5", "0:30"]), ("0:41,5", ["0:41,5"])])
def test_points_as_they_are_written(at, points):
    from plak.mcp.t_verifica import _points

    assert _points(at) == points
