"""La richiesta fissata e controllata, e i lavori che uniscono due brani: di punta a punta sul progetto."""
from types import SimpleNamespace

import numpy as np
import pytest

from plak.core import mixdown
from plak.core.jobs import JobError
from plak.music import lyrics
from plak.remix import asked, moves
from test_blend import by, ear, rms, sung, two  # noqa: F401
from test_core_support import home, store  # noqa: F401


def go(fn, store, pid, **params):  # noqa: F811
    ctx = SimpleNamespace(store=store, project_id=pid, progress=lambda *_: None, check=lambda: None, cancelled=lambda: False)
    return fn(ctx, **params)


def test_attese_scritte_male():
    for bad, why in (([], "da 1 a"), ([{"tipo": "boh"}], "`tipo`"), ([{"tipo": "segue", "prima": "x"}], "manca poi"), ([{"tipo": "si_sente", "testo": "x", "db": 3}], "db"),
                     ([{"tipo": "livello", "cosa": "x", "da": 0, "a": 1, "come": "forte"}], "cresce")):
        with pytest.raises(asked.AskedError, match=why):
            asked.valid(bad)


def test_attese_scritte_in_inglese(monkeypatch):
    english = [{"type": "follows", "after": "tutti che", "then": "escort", "within": 1}, {"type": "not_heard", "text": "x", "start": 4, "end": 9},
               {"type": "level", "what": "Uno", "from": 8, "to": 16, "how": "falls", "at_least": 3}, {"type": "together", "one": "Uno", "other": "Due", "start": 9, "end": 14},
               {"type": "same", "tracks": "Voce"}, {"type": "unchanged"}, {"type": "code", "text": "x", "code": "True"}]
    italian = [{"tipo": "segue", "prima": "tutti che", "poi": "escort", "entro": 1}, {"tipo": "non_si_sente", "testo": "x", "da": 4, "a": 9},
               {"tipo": "livello", "cosa": "Uno", "da": 8, "a": 16, "come": "cala", "almeno": 3}, {"tipo": "insieme", "uno": "Uno", "altro": "Due", "da": 9, "a": 14},
               {"tipo": "uguale", "tracce": "Voce"}, {"tipo": "uguale"}, {"tipo": "codice", "testo": "x", "codice": "True"}]
    assert asked.valid(english) == italian and asked.valid([{"type": "follows", "first": "a", "then": "b"}]) == [{"tipo": "segue", "prima": "a", "poi": "b"}]
    monkeypatch.setenv("PLAK_LANG", "en")
    for bad, why in (([], "Between 1 and"), ([{"type": "boh"}], "one of follows, heard, not_heard, level, together, same, code"), ([{"type": "follows", "after": "x"}], "missing then"),
                     ([{"type": "heard", "text": "x", "db": 3}], "unknown db"), ([{"type": "level", "what": "x", "start": 0, "end": 1, "how": "loud"}], "rises, falls, silent")):
        with pytest.raises(asked.AskedError, match=why):
            asked.valid(bad)
    assert asked.tell(italian[2]) == "Uno falls from 8 to 16" and asked.tell(italian[5]) == "stays as it was: everything"


def test_richiesta_con_le_azioni_in_inglese(store, two):  # noqa: F811
    seen = go(moves.check_job, store, two.p.id, action="set", request="keep it", expects=[{"type": "same", "start": 0, "end": 4, "tracks": "everything"}])
    assert seen["action"] == "fissa" and seen["ok"]
    seen = go(moves.check_job, store, two.p.id, action="check")
    assert seen["action"] == "controlla" and seen["ok"], seen["rows"]


def test_dissolvenza_dalla_richiesta_al_controllo(store, two):  # noqa: F811
    pid = two.p.id
    wants = [{"tipo": "livello", "cosa": "Uno", "da": 8, "a": 16, "come": "cala"}, {"tipo": "livello", "cosa": "Due", "da": 8, "a": 16, "come": "cresce"},
             {"tipo": "insieme", "uno": "Melodia · Uno", "altro": "Melodia · Due", "da": 9.5, "a": 14.5}, {"tipo": "livello", "cosa": "Uno", "da": 17, "a": 30, "come": "tace"},
             {"tipo": "uguale", "tracce": "Voce · Uno"}, {"tipo": "codice", "testo": "quattro basi", "codice": "len(o.tracce()) == 5"}]
    seen = go(moves.check_job, store, pid, action="fissa", request="sciogli  Uno in Due", expects=wants)
    assert [r["ok"] for r in seen["rows"]] == [False, False, True, False, True, True] and seen["request"] == "sciogli Uno in Due"
    made = go(moves.dissolve_job, store, pid, first="Uno", second="Due", start=8, full=16)
    assert made["together"] >= 2 and not made["again"]
    seen = go(moves.check_job, store, pid)
    assert seen["ok"], seen["rows"]
    once = [rms(store.get(pid), [by(store.get(pid), "Melodia · Uno").id], t, t + 0.5) for t in (9, 12, 14)]
    again = go(moves.dissolve_job, store, pid, first="Uno", second="Due", start=8, full=16)      # rifatta non si somma a quella di prima
    assert again["again"] and [rms(store.get(pid), [by(store.get(pid), "Melodia · Uno").id], t, t + 0.5) for t in (9, 12, 14)] == pytest.approx(once, abs=0.05)
    with pytest.raises(Exception, match="dentro al brano"):
        go(moves.dissolve_job, store, pid, first="Uno", second="Due", start=8, full=90)
    assert len(store.get(pid).tracks[0].automation["gainDb"]) > 2       # la richiesta sbagliata non toglie quella buona
    store.apply(pid, [{"op": "track.update", "trackId": by(store.get(pid), "Voce · Uno").id, "patch": {"gainDb": -6}}], label="x")
    seen = go(moves.check_job, store, pid)
    assert [r["text"] for r in seen["rows"] if not r["ok"]] == ["resta com'era: Voce · Uno"]


def test_la_variante_eredita_la_richiesta(store, two):  # noqa: F811
    go(moves.check_job, store, two.p.id, action="fissa", request="x", expects=[{"tipo": "uguale", "da": 0, "a": 4}])
    fork = store.fork(two.p.id)
    assert asked.load(store, fork.id)["request"] == "x" and go(moves.check_job, store, fork.id)["ok"]
    from plak.agent import context
    assert "“x”" in context.asked(fork.id) and "all expectations were met (1)" in context.asked(fork.id) and context.asked(None) == ""
    with pytest.raises(JobError, match="fissa"):
        go(moves.check_job, store, store.create("Vuoto").id)


def test_aggancio_dalla_richiesta_al_controllo(store, sung, monkeypatch):  # noqa: F811
    b, listen = sung
    monkeypatch.setattr(lyrics, "recognise", listen)
    pid = b.p.id
    wants = [{"tipo": "segue", "prima": "tutti che", "poi": "escort trappando"}, {"tipo": "non_si_sente", "testo": "la tua tipa", "da": 4, "a": 9}, {"tipo": "si_sente", "testo": "come pablo"}]
    seen = go(moves.check_job, store, pid, action="fissa", request="dopo tutti che attacca escort", expects=wants)
    assert not seen["rows"][0]["ok"] and "esco" in seen["rows"][0]["saw"]
    before = store.get(pid).revision
    made = go(moves.join_job, store, pid, first="tutti che", then="escort trappando")
    assert made["applied"] and store.get(pid).revision == before + 1
    seen = go(moves.check_job, store, pid)
    assert seen["ok"], seen["rows"]
    # un aggancio che riascoltato non si capisce non arriva sul progetto
    monkeypatch.setattr("plak.remix.joined.check", lambda *a, **k: {"ok": False, "heard": "boh", "why": "non si capisce", "gap": None})
    made = go(moves.join_job, store, pid, first="non dico", then="come pablo")
    assert not made["applied"] and store.get(pid).revision == before + 1
    assert np.isfinite(mixdown.render(store.get(pid), 0, 5)).all()


def wave(store, p, freq=220.0, seconds=8):  # noqa: F811
    t = np.arange(int(seconds * 48000)) / 48000
    return store.add_asset(p.id, np.repeat((0.1 * np.sin(2 * np.pi * freq * t)).astype(np.float32)[:, None], 2, 1)).id


@pytest.fixture
def plain(store):  # noqa: F811
    p = store.create("Plain", bpm=120)
    return store.apply(p.id, [{"op": "track.add", "track": {"name": name, "kind": "audio", "clips": [{"assetId": wave(store, p, freq), "duration": 8}]}} for name, freq in (("Uno", 220), ("Due", 330))])


def test_set_says_what_proves_nothing(store, plain, monkeypatch):  # noqa: F811
    from plak.mcp import t_unisci
    monkeypatch.setenv("PLAK_LANG", "en")

    def told(*expects, **more):
        return t_unisci._asked(go(moves.check_job, store, plain.id, action="set", request="make it better", expects=list(expects), **more), plain.id)

    level = {"type": "level", "what": "Uno", "start": 0, "end": 4}
    text = told({**level, "how": "louder"}, {"type": "same", "tracks": ["Due"]})
    assert "To achieve (✗ is normal now):\n✗ Uno is louder than before from 0 to 4" in text and "To keep" in text and "= stays as it was: Due" in text and "Warning" not in text and "✓" not in text
    text = told({**level, "how": "plays"}, {"type": "same"})
    assert "Already true" in text and "nothing here is still to achieve" in text
    assert "only proves there is sound" in told({**level, "what": "Strings", "how": "plays"})       # a track still to be made is no mistake
    assert "cannot hold together with ‹stays as it was: everything" in told({**level, "how": "silent"}, {"type": "same"})
    text = told({"type": "same", "tracks": ["Nobody"]}, {**level, "how": "silent"})
    assert "Cannot be measured as written" in text and "No track" in text


def test_louder_and_quieter_are_against_before(store, plain):  # noqa: F811
    wants = [{"type": "level", "what": ["Uno"], "start": 0, "end": 8, "how": "quieter", "at_least": 2}, {"type": "level", "what": "Due", "start": 0, "end": 8, "how": "louder"},
             {"type": "level", "what": "Uno", "start": 0, "end": 8, "how": "falls"}]
    go(moves.check_job, store, plain.id, action="set", request="x", expects=wants)
    store.apply(plain.id, [{"op": "track.update", "trackId": plain.tracks[0].id, "patch": {"gainDb": -3}}])
    rows = go(moves.check_job, store, plain.id)["rows"]
    assert [r["ok"] for r in rows] == [True, False, False] and "-3.0" in rows[0]["saw"] and "-3.0 dB" in rows[2]["saw"]


def test_set_after_the_first_changes_looks_at_the_song_before_them(store, plain):  # noqa: F811
    import time
    since = time.time()
    time.sleep(0.02)
    store.apply(plain.id, [{"op": "track.update", "trackId": plain.tracks[0].id, "patch": {"gainDb": -3}}], label="Quieter", author="claude")
    seen = go(moves.check_job, store, plain.id, action="set", request="x", expects=[{"type": "same"}], since=since)
    assert seen["early"] == ["Quieter"] and not go(moves.check_job, store, plain.id)["ok"]
    assert go(moves.check_job, store, plain.id, action="set", request="x", expects=[{"type": "same"}], since=time.time())["early"] == [] and go(moves.check_job, store, plain.id)["ok"]


def test_check_waits_for_a_change_sent_together(store, plain):  # noqa: F811
    import threading
    go(moves.check_job, store, plain.id, action="set", request="x", expects=[{"type": "level", "what": "Uno", "start": 0, "end": 8, "how": "quieter"}])
    late = threading.Timer(0.15, lambda: store.apply(plain.id, [{"op": "track.update", "trackId": plain.tracks[0].id, "patch": {"gainDb": -6}}]))
    late.start()
    assert go(moves.check_job, store, plain.id)["ok"]
    late.join()


def test_exact_promises_outlive_the_next_request():
    follows = {"tipo": "segue", "prima": "tutti che", "poi": "escort"}
    first = {"action": "controlla", "expects": [follows, {"tipo": "si_sente", "testo": "come pablo", "da": 3, "a": 5}, {"tipo": "uguale"}], "rows": [{"ok": True}] * 3}
    louder = [{"tipo": "livello", "cosa": "Uno", "da": 0, "a": 4, "come": "louder"}]
    second = {"action": "controlla", "expects": louder, "rows": [{"ok": True}], "held": asked.hold(first, louder, False)}
    assert second["held"] == [{"expect": follows, "was": True}] and asked.hold(second, louder, False) == second["held"] and "escort" in asked.still(second)
    for other in ({"tipo": "segue", "prima": "tutti che", "poi": "ho visto"}, {"tipo": "non_si_sente", "testo": "escort trappando"}, follows):
        assert asked.hold(second, [other], False) == []
    assert asked.hold(first, louder, True) == [] and asked.hold(None, louder, False) == [] and asked.still(first) == ""


def test_a_broken_promise_is_told(store, sung, monkeypatch):  # noqa: F811
    from plak.mcp import t_unisci
    b, listen = sung
    monkeypatch.setattr(lyrics, "recognise", listen)
    pid = b.p.id
    go(moves.join_job, store, pid, first="tutti che", then="escort trappando")
    go(moves.check_job, store, pid, action="set", request="after tutti che, escort", expects=[{"type": "follows", "after": "tutti che", "then": "escort trappando"}])
    assert go(moves.check_job, store, pid)["ok"]
    voice = by(store.get(pid), "Voce · Uno").id
    go(moves.check_job, store, pid, action="set", request="quieter", expects=[{"type": "level", "what": "Voce · Uno", "start": 0, "end": 4, "how": "quieter"}])
    store.apply(pid, [{"op": "track.update", "trackId": voice, "patch": {"gainDb": -3}}])
    seen = go(moves.check_job, store, pid)
    assert seen["ok"] and "Earlier requests still hold (1)" in t_unisci._asked(seen, pid)
    store.apply(pid, [{"op": "track.remove", "trackId": by(store.get(pid), "Voce · Due").id}])
    seen = go(moves.check_job, store, pid)
    text = t_unisci._asked(seen, pid)
    assert seen["ok"] and not seen["held"][0]["ok"] and "not true now" in text and "escort" in text


def test_a_stretch_heard_badly_is_tried_again(store, sung):  # noqa: F811
    from plak.remix import hear
    b, listen = sung
    clean, calls = [w["text"] for w in hear.sung(store.get(b.p.id), 0, 4, listen=listen)], []

    def first_time_wrong(audio, language="", cancelled=None):
        calls.append(len(audio))
        got = listen(audio, language, cancelled=cancelled)
        return got if len(calls) > 1 else {**got, "words": [{**w, "text": "zzz"} for w in got["words"]]}

    assert clean and set(clean) <= {w["text"] for w in hear.sung(store.get(b.p.id), 0, 4, listen=first_time_wrong)} and len(calls) == 2


def test_words_under_their_reverb(store, sung, monkeypatch):  # noqa: F811
    """`heard` is about what comes out: a voice clear when dry and drowned by its reverb does not pass."""
    from plak.remix import hear
    b, listen = sung
    real, wets = hear.sung, []

    def drowned(p, start, end, track_id=None, cancelled=None, listen=None, wet=False):
        wets.append(wet)
        return [{"text": "mmm", "start": 4.5, "end": 5, "sure": 0.1}] if wet else real(p, start, end, track_id, cancelled, listen)

    monkeypatch.setattr(lyrics, "recognise", listen)
    monkeypatch.setattr(hear, "sung", drowned)
    wish = {"tipo": "si_sente", "testo": "tutti che"}
    look = lambda: asked.Exam(store.get(b.p.id), mixdown.render).look(wish)  # noqa: E731
    assert look()["ok"] and True not in wets
    store.apply(b.p.id, [{"op": "effect.add", "target": by(store.get(b.p.id), "Voce · Uno").id, "effect": {"type": "reverb", "params": {"mix": 1}}}])
    seen = look()
    assert not seen["ok"] and "mmm" in seen["saw"] and wets[-1]


def test_a_part_moved_to_another_track_is_still_that_part(store, plain):  # noqa: F811
    drums = plain.tracks[0]
    store.apply(plain.id, [{"op": "track.update", "trackId": drums.id, "patch": {"name": "Batteria", "role": "drums"}}])
    go(moves.check_job, store, plain.id, action="set", request="x", expects=[{"type": "level", "what": "Batteria", "start": 0, "end": 8, "how": "louder", "at_least": 2}])
    clip = {"assetId": drums.clips[0].asset_id, "duration": 8}
    store.apply(plain.id, [{"op": "track.update", "trackId": drums.id, "patch": {"mute": True}}, {"op": "track.add", "track": {"name": "Hits", "kind": "audio", "role": "drums", "gainDb": 3, "clips": [clip]}}])
    store.apply(plain.id, [{"op": "clip.update", "trackId": drums.id, "clipId": drums.clips[0].id, "patch": {"muted": True}}])
    seen = go(moves.check_job, store, plain.id)
    assert seen["ok"] and "+3.0" in seen["rows"][0]["saw"]
    store.apply(plain.id, [{"op": "track.update", "trackId": drums.id, "patch": {"name": "First hits", "mute": False}}])       # now the name fits both
    assert go(moves.check_job, store, plain.id)["ok"]


def test_set_again_without_repeating_the_request(store, plain):  # noqa: F811
    want = [{"type": "same"}]
    with pytest.raises(JobError, match="richiesta"):
        go(moves.check_job, store, plain.id, action="set", expects=want)
    go(moves.check_job, store, plain.id, action="set", request="softer", expects=want, since=5.0)
    assert go(moves.check_job, store, plain.id, action="set", expects=want, since=5.0)["request"] == "softer"
    with pytest.raises(JobError, match="richiesta"):        # another message: the old words are not its request
        go(moves.check_job, store, plain.id, action="set", expects=want, since=9.0)


def test_a_voice_split_over_two_tracks_is_the_same(store, two):  # noqa: F811
    pid, voice = two.p.id, by(two.p, "Voce · Uno")
    clip = voice.clips[0]
    go(moves.check_job, store, pid, action="set", request="x", expects=[{"type": "same"}, {"type": "same", "tracks": "Voce · Uno"}, {"type": "same", "tracks": "vocals"}])
    p = store.apply(pid, [{"op": "track.add", "track": {"name": "Voce 2 · Uno", "kind": "audio", "role": "vocals", "clips": [{"assetId": clip.asset_id, "start": 16, "duration": 16, "offset": 16}]}},
                          {"op": "clip.update", "trackId": voice.id, "clipId": clip.id, "patch": {"duration": 16}}])
    seen = go(moves.check_job, store, pid)
    assert seen["ok"], seen["rows"]
    store.apply(pid, [{"op": "track.update", "trackId": by(p, "Voce 2 · Uno").id, "patch": {"gainDb": 2}}])
    assert [r["ok"] for r in go(moves.check_job, store, pid)["rows"]] == [False] * 3
    store.undo(pid)
    store.apply(pid, [{"op": "clip.update", "trackId": voice.id, "clipId": clip.id, "patch": {"duration": clip.duration}}])      # copied, not moved: louder there
    assert not go(moves.check_job, store, pid)["rows"][2]["ok"]


@pytest.fixture
def jobs(store):  # noqa: F811
    from plak.core.jobs import REGISTRY, JobManager
    before, manager = set(REGISTRY), JobManager(store)
    yield manager
    manager.shutdown()
    manager.settle(5)
    for name in set(REGISTRY) - before:
        del REGISTRY[name]


def test_check_lets_a_waiting_job_use_the_heavy_queue(store, plain, jobs):  # noqa: F811
    """A light job that needs a large model stands in the heavy queue: the check must wait for it without holding that queue."""
    import threading
    import time

    from plak.core.jobs import job
    going = threading.Event()

    @job("test.light")
    def light(ctx):
        going.set()
        time.sleep(0.3)
        ctx.alone(lambda: time.sleep(0.1))
        store.apply(plain.id, [{"op": "track.update", "trackId": plain.tracks[0].id, "patch": {"gainDb": -9}}])

    ask = {"action": "set", "request": "x", "expects": [{"type": "same", "tracks": "Uno"}]}
    assert jobs.wait(jobs.submit("request.check", ask, plain.id).id, 20).result["ok"]
    jobs.submit("test.light", {}, plain.id)
    assert going.wait(5)
    start = time.monotonic()
    seen = jobs.wait(jobs.submit("request.check", {"action": "check"}, plain.id).id, 40).result
    assert time.monotonic() - start < 15 and not seen["late"] and "volume -9.0 dB" in seen["rows"][0]["saw"]


def test_a_check_that_could_not_wait_enough_proves_nothing(store, plain, jobs, monkeypatch):  # noqa: F811
    import threading

    from plak.core.jobs import job
    from plak.mcp import t_unisci
    done = threading.Event()

    @job("test.endless")
    def endless(ctx):
        done.wait(30)

    quiet = moves._quiet
    monkeypatch.setattr(moves, "_quiet", lambda ctx: quiet(ctx, 0.5))
    jobs.wait(jobs.submit("request.check", {"action": "set", "request": "x", "expects": [{"type": "same"}]}, plain.id).id, 20)
    jobs.submit("test.endless", {}, plain.id)
    seen = jobs.wait(jobs.submit("request.check", {"action": "check"}, plain.id).id, 20).result
    done.set()
    text = t_unisci._asked(seen, plain.id)
    assert seen["late"] and not seen["ok"] and "proves nothing" in text and "All as asked" not in text and asked.load(store, plain.id)["action"] == "fissa"


def test_a_joint_brings_back_the_words_taken_out():
    gone = {"tipo": "non_si_sente", "testo": "non dico"}
    before = {"action": "controlla", "expects": [gone], "rows": [{"ok": True}]}
    for first, then in (("sono assente", "e non dico"), ("sono assente e non", "dico aspettano"), ("non dico", "come pablo")):
        joint = {"tipo": "segue", "prima": first, "poi": then}
        assert asked.hold(before, [joint], False) == []
        assert asked.hold({"action": "controlla", "expects": [joint], "rows": [{"ok": True}]}, [gone], False) == []
    assert asked.hold(before, [{"tipo": "segue", "prima": "sono assente", "poi": "aspettano tutti"}], False) == [{"expect": gone, "was": True}]


def test_a_voice_drowned_at_set_is_the_work_to_do(store, sung, monkeypatch):  # noqa: F811
    from plak.mcp import t_unisci
    from plak.remix import hear
    b, listen = sung
    real = hear.sung
    monkeypatch.setattr(lyrics, "recognise", listen)
    monkeypatch.setattr(hear, "sung", lambda *a, wet=False, **k: [] if wet else real(*a, **k))
    store.apply(b.p.id, [{"op": "effect.add", "target": by(store.get(b.p.id), "Voce · Uno").id, "effect": {"type": "reverb", "params": {"mix": 1}}}])
    for more in ({}, {"start": 0, "end": 8}):
        seen = go(moves.check_job, store, b.p.id, action="set", request="I can't make out what he says", expects=[{"type": "heard", "text": "tutti che", **more}])
        assert seen["rows"][0]["state"] == "reach" and "note" not in seen["rows"][0], seen["rows"]
        assert "To achieve" in t_unisci._asked(seen, b.p.id)
