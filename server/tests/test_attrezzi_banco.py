"""What the bench can do since December 2026: notes and real instruments, trials, variants, other tools, real bars, measurements."""
from types import SimpleNamespace

import numpy as np
import pytest

from plak.attrezzi import finto, recinto, scaffale
from plak.attrezzi.banco import Banco
from plak.attrezzi.handlers import attrezzo_job, codice_job
from plak.attrezzi.ospite import Ospite
from plak.core import paths
from plak.core.errors import PlakError
from plak.core.jobs import JobError, JobManager, job
from plak.core.store import HIDDEN
from test_core_support import home, store  # noqa: F401

SR = 48_000


@pytest.fixture
def song(store):  # noqa: F811
    with finto.progetto(store) as pid:
        yield pid


@pytest.fixture
def o(store, song):  # noqa: F811
    host = Ospite(store, song)
    yield Banco(host, song)
    host.tidy()


def ctx(store, pid):  # noqa: F811
    return SimpleNamespace(store=store, project_id=pid, progress=lambda *_: None, check=lambda: None, cancelled=lambda: False)


def run(store, pid, code, **more):  # noqa: F811
    return codice_job(ctx(store, pid), code, **more)


def hidden():
    return [p.name for p in paths.projects_dir().iterdir() if p.name.startswith(HIDDEN)]


def tool(name, body, head="", params="o"):
    """A personal tool whose test has passed."""
    code = f'"""A trial."""\n{head}\ndef run({params}):\n' + "\n".join("    " + r for r in body.strip("\n").splitlines()) + "\ndef test(o):\n    pass\n"
    scaffale.salva(name, code)
    scaffale.segna(name, code, True, "")
    return code


# --- time ---------------------------------------------------------------------------------------

def test_bars_with_chords_and_section(o):
    bars = o.bars()
    assert [b["chord"] for b in bars] == ["Am", "F", "C", "G"] * 2 and [b["n"] for b in bars] == list(range(1, 9))
    assert bars[4] == {"n": 5, "start": 8.0, "end": 10.0, "beats": [8.0, 8.5, 9.0, 9.5], "chord": "Am", "chords": [{"name": "Am", "start": 8.0, "end": 10.0, "root": 9, "bass": 9, "tones": [0, 4, 9]}],
                       "section": o.project["sections"][1]["label"]}


@pytest.mark.parametrize("text, wanted", [("bars 3-4", (4, 8)), ("bar 3", (4, 6)), ("4.5-6", (4.5, 6)), ("0:04-0:08", (4, 8)), ("ritornello", (8, 16)),
                                          ("chorus", (8, 16)), ("", (0, 16)), ("bar 2 - bar 4", (2, 8)), ("bar 2 - 0:05", (2, 5)), ("bar 2.3 - bar 3.3", (3, 5)), ("1,5 – 2,5", (1.5, 2.5))])
def test_span(o, text, wanted):
    assert o.span(text) == pytest.approx(wanted)


@pytest.mark.parametrize("text", ["12", "6-4", "chissà", "1:23"])
def test_span_refused(o, text):
    with pytest.raises(PlakError):
        o.span(text)


# --- notes and instruments ------------------------------------------------------------------------

def test_notes_and_new_part(o, song):
    notes = o.notes("keys", 4, 8)
    assert len(notes) == 6 and {n["pitch"] for n in notes} == {55, 60, 64, 59, 62} and notes[0]["start"] == 4.0
    with pytest.raises(PlakError, match="audio"):
        o.notes("vocals")
    made = o.track(o.new_part("Doubled", "piano", [{**n, "pitch": n["pitch"] + 12} for n in notes]))
    assert made["kind"] == "midi" and made["instrument"].startswith("piano.") and made["role"] == "piano" and made["clips"][0]["start"] == 4.0
    assert [(n["pitch"], n["start"]) for n in o.notes(made["id"])] == [(n["pitch"] + 12, n["start"]) for n in notes]
    assert o.project["duration"] == 16
    with pytest.raises(ValueError, match="note"):
        o.new_part("Empty", "piano", [])


def test_play_is_plaks_own_instrument(o):
    before = o.project
    notes = [{"pitch": 57, "start": 1.0, "duration": 0.5}, {"pitch": 69, "start": 2.0, "duration": 0.5}]
    sound = o.play("piano.grand", notes)
    assert o.project == before and sound.shape[1] == 2 and len(sound) >= 2.5 * SR
    assert np.abs(sound[: int(0.95 * SR)]).max() < 1e-3 < 0.01 < np.abs(sound[SR: int(1.5 * SR)]).max()

    def pitch(a):
        x = sound[int(a * SR): int((a + 0.4) * SR)].mean(1)
        s = np.abs(np.fft.rfft(x * np.hanning(len(x)), 1 << 17))
        return np.fft.rfftfreq(1 << 17, 1 / SR)[s.argmax()]

    assert pitch(1.05) == pytest.approx(220, rel=0.01) and pitch(2.05) == pytest.approx(440, rel=0.01)
    assert np.abs(o.play("piano.grand", notes, start=1.0)[: SR // 4]).max() > 0.01       # the sound begins where asked
    with pytest.raises(ValueError):
        o.play("piano.grand", notes, start=1.5)
    with pytest.raises(PlakError):
        o.play("piano.grand", [{"pitch": 60, "start": 700, "duration": 1}])


# --- replace and mark -------------------------------------------------------------------------------

def test_replace_changes_only_the_stretch(o, store, song):  # noqa: F811
    drums = o.track("drums")["id"]
    before, revision = o.audio(drums, dry=True).copy(), store.get(song).revision
    new = np.repeat(0.2 * np.sin(2 * np.pi * 330 * np.arange(3 * SR) / SR).astype(np.float32)[:, None], 2, 1)
    o.replace(drums, new, 5.0)
    after = o.audio(drums, dry=True)
    a, b = 5 * SR, 8 * SR
    assert np.array_equal(after[:a], before[:a]) and np.array_equal(after[b:], before[b:])
    assert np.abs(after[a + 96: b - 96] - new[96:-96]).max() < 1e-6
    # the join is a crossfade: never quieter than both, and gone after 2 ms
    x = (np.arange(96) + 0.5) / 96
    up = (x * x * (3 - 2 * x))[:, None]
    assert np.abs(after[a: a + 96] - (before[a: a + 96] * (1 - up) + new[:96] * up)).max() < 1e-4
    assert np.abs(after[b - 96: b] - (new[-96:] * (1 - up) + before[b - 96: b] * up)).max() < 1e-4
    assert store.get(song).revision == revision + 1
    o.replace(drums, new * 0.5, 5.0)            # again on the same stretch: no pieces pile up
    assert len(o.track(drums)["clips"]) == 3 and np.array_equal(o.audio(drums, dry=True)[:a], before[:a]) and np.array_equal(o.audio(drums, dry=True)[b:], before[b:])
    store.undo(song)
    store.undo(song)
    assert np.array_equal(Banco(Ospite(store, song), song).audio(drums, dry=True), before)
    with pytest.raises(ValueError, match="note"):
        o.replace("keys", new, 1)


def test_mark(o):
    o.mark(4, "here it opens")
    o.mark(8, "chorus", end=12)
    assert [(m["start"], m["end"], m["text"], m["by"]) for m in o.project["markers"]] == [(4, None, "here it opens", "claude"), (8, 12, "chorus", "claude")]


# --- trials and variants ------------------------------------------------------------------------------

def test_trial_leaves_nothing(o, store, song):  # noqa: F811
    before, there = store.get_json(song), hidden()
    with o.trial() as t:
        t.apply([{"op": "track.update", "trackId": "drums", "patch": {"mute": True}}], "x")
        t.new_track("Beep", np.full((SR, 2), 0.1, np.float32), 1)
        assert t.level(None, 6.2, 7.9) < o.level(None, 6.2, 7.9) and len(t.tracks(audible=False)) == 5
        kept = []
        with pytest.raises(PlakError, match="copie di prova"):
            for _ in range(3):
                kept.append(o.trial())
                kept[-1].__enter__()
    o._chiama.tidy()        # what `recinto` does at the end, whatever was left open
    assert store.get_json(song) == before and hidden() == there and not o._chiama.passi
    with pytest.raises(PlakError):          # a copy already thrown away is nobody's
        t.apply([{"op": "track.update", "trackId": "drums", "patch": {"mute": True}}], "x")


@pytest.fixture
def real(store):  # noqa: F811
    """A project the user would see, not a hidden one."""
    p = store.create("Real", bpm=120)
    a = store.add_asset(p.id, np.repeat(finto.suoni()["drums"][:, :1], 2, 1))
    store.apply(p.id, [{"op": "track.add", "track": {"name": "Drums", "kind": "audio", "role": "drums", "clips": [{"start": 0, "duration": 16, "assetId": a.id}]}}])
    return p.id


def test_variant_stays_or_goes_with_the_tool(store, real):  # noqa: F811
    code = "v = o.variant('Quieter')\nv.apply([{'op': 'track.update', 'trackId': 'drums', 'patch': {'gainDb': -12}}], 'down')\n"
    done = run(store, real, code + "len(v.tracks())", applica=True)
    (made,) = done["variants"]
    assert made["name"] == "Quieter" and done["passi"] == 0 and store.get(made["id"]).parent.id == real
    assert store.get(made["id"]).tracks[0].gain_db == -12 and store.get(real).tracks[0].gain_db == 0
    before = {p["id"] for p in store.list_projects()}
    with pytest.raises(JobError):
        run(store, real, code + "1/0", applica=True)
    assert {p["id"] for p in store.list_projects()} == before
    assert "variants" not in run(store, real, code) and {p["id"] for p in store.list_projects()} == before and not hidden()      # tried on a copy
    with pytest.raises(JobError, match="4"):
        run(store, real, "for i in range(5): o.variant(str(i))", applica=True)
    assert {p["id"] for p in store.list_projects()} == before


# --- other tools --------------------------------------------------------------------------------------

def test_a_tool_uses_another(store, song):  # noqa: F811
    tool("quieter", "o.apply([{'op': 'track.update', 'trackId': track, 'patch': {'gainDb': -by}}], 'x')\nreturn f'{by:g} dB'",
         'PARAMETERS = {"track": ("drums", "x", "track"), "by": (3.0, "dB", [0, 12])}', "o, track, by")
    done = run(store, song, "a = o.tool('quieter', by=6)\nb = o.tool('find_entrances', track='drums')\nwith o.trial() as t: t.tool('quieter', track='bass')\n"
               "[a, b[:8], o.track('drums')['gainDb'], o.track('bass')['gainDb']]")
    assert done["testo"] == '["6 dB", "In→out i", -6.0, 0.0]' and done["passi"] == 1
    for code, why in (("o.tool('quieter', by=40)", "fra 0 e 12"), ("o.tool('nothing')", "non c'è"), ("o.tool('../x')", "minuscole"), ("o.tool('quieter', wrong=1)", "sconosciuti")):
        with pytest.raises(JobError, match=why):
            run(store, song, code)


def test_tools_inside_tools_stop_somewhere(store, song):  # noqa: F811
    tool("ping", "return o.tool('pong')")
    tool("pong", "return o.tool('ping')")
    with pytest.raises(JobError) as e:
        attrezzo_job(ctx(store, song), "ping")
    assert "se stesso" in e.value.detail
    for i in range(6):
        tool(f"level{i}", f"return o.tool('level{i + 1}')" if i < 5 else "return 'bottom'")
    assert attrezzo_job(ctx(store, song), "level3")["testo"] == "bottom"
    with pytest.raises(JobError) as e:
        attrezzo_job(ctx(store, song), "level0")
    assert "Troppi attrezzi" in e.value.detail
    tool("breaks", "x = 1\nreturn 1 / 0")
    with pytest.raises(JobError, match=r"«breaks» si è fermato alla riga 5: ZeroDivisionError"):
        run(store, song, "o.tool('breaks')")
    scaffale.salva("untested", '"""x"""\ndef run(o): return "x"\ndef test(o): pass\n')
    with pytest.raises(JobError, match="prova"):
        run(store, song, "o.tool('untested')")


# --- measuring ------------------------------------------------------------------------------------------

@pytest.fixture
def here(monkeypatch):
    """The worker processes keep the home of the first test that started them: here the work is done in this one."""
    from importlib import import_module

    monkeypatch.setattr(Ospite, "_worker", lambda self, target, arguments, **_: getattr(import_module(target.split(":")[0]), target.split(":")[1])(**arguments))


def test_check_gives_numbers(o, here):
    seen = o.check(0, 8)
    assert -40 < seen["metrics"]["lufs"] < 0 and seen["faults"] is not None and seen["start"] == 0 and seen["end"] == 8
    voice = o.track("vocals")
    o.apply([{"op": "clip.update", "trackId": voice["id"], "clipId": voice["clips"][0]["id"], "patch": {"duration": 1.1}}], "cut in the middle of a word")
    cut = o.check(0, 4, at=1.1)["faults"]
    assert any(f["kind"] == "parola" and f["severity"] in ("severe", "medium") and abs(f["end"] - 1.1) < 0.4 for f in cut), cut


def test_models_run_alone_and_are_never_downloaded(store, song, monkeypatch):  # noqa: F811
    from plak.media import analysis, separation
    from plak.music import transcribe_env

    order = []
    monkeypatch.setattr(analysis, "da_scaricare", lambda: 0)
    monkeypatch.setattr(analysis, "analyze", lambda audio, stems=None, progress=None, cancelled=None: order.append("model") or
                        {"bpm": 120.0, "beats": [0.0], "downbeats": [0.0], "time_signature": (4, 4), "key": "A minor", "chords": [], "sections": []})

    @job("slow.model", heavy=True)
    def slow(c):
        import time

        time.sleep(1.5)
        order.append("heavy job")

    manager = JobManager(store)
    try:
        manager.submit("slow.model")
        j = manager.submit("attrezzo.codice", {"codice": "a = o.analyze(o.audio('drums', 0, 4))\n[a['bpm'], a['timeSignature'], a['key']]"}, song)
        done = manager.wait(j.id, 30)
        assert done.result["testo"] == '[120.0, [4, 4], "A minor"]' and order == ["heavy job", "model"], done
    finally:
        manager.shutdown()
        manager.settle(5)
    monkeypatch.setattr(analysis, "da_scaricare", lambda: 500)
    monkeypatch.setattr(transcribe_env, "ready", lambda: False)
    monkeypatch.setattr(separation, "convertito", lambda model: paths.home() / "missing")
    for code in ("o.analyze(o.audio('drums', 0, 4))", "o.transcribe('bass', 0, 4)", "o.separate(o.audio(None, 0, 4))"):
        with pytest.raises(JobError, match="non è ancora su questo Mac"):
            run(store, song, code)
    assert run(store, song, "len(o.transcribe('keys', 0, 4))")["testo"] == "6"        # already notes: no model needed
    with pytest.raises(JobError, match="3 minuti"):
        run(store, song, "o.separate(np.zeros((200 * SR, 2)))")


# --- the boundary ---------------------------------------------------------------------------------------

WRONG = [("play", {"instrument": "piano", "notes": []}), ("play", {"instrument": "piano", "notes": [{"pitch": 300, "start": 0, "duration": 1, "velocity": 1}]}),
         ("play", {"instrument": "piano", "notes": [{"pitch": 60, "start": 0, "duration": 1, "velocity": 1, "path": "/etc"}]}), ("play", {"instrument": "piano", "notes": "all"}),
         ("play", {"instrument": "piano", "notes": [{"pitch": 60, "start": -1, "duration": 1, "velocity": 1}]}), ("play", {"instrument": 1, "notes": [{}]}),
         ("notes", {"project": "x", "track": "keys", "start": -1, "end": None}), ("check", {"project": "x", "start": 0, "end": "1", "at": None}),
         ("tool", {"name": "x", "params": []}), ("tool", {"name": "x"}), ("variant", {"name": 3}), ("trial", {}), ("discard", {"project": None}),
         ("analyze", {"audio": {"npy": "../x.npy"}}), ("separate", {"audio": "a.npy"}), ("bars", {"project": "x", "more": 1}), ("span", {"project": "x", "when": ["1"]}),
         ("transcribe", {"project": "x", "track": None, "start": 0, "end": 1}), ("instruments", {"text": "x" * 400}), ("tidy", {}), ("_copy", {"project": "x"})]


def test_new_requests_are_checked(store, song):  # noqa: F811
    code = f"wrong = {WRONG!r}\nsaid = []\nfor name, data in wrong:\n    try:\n        o._chiama(name, **data) if 'audio' not in data else None\n        said.append(name)\n    except Exception as e:\n        pass\nsaid"
    assert run(store, song, code)["testo"] == '["analyze", "separate"]'
    host = Ospite(store, song)
    giro = recinto._Giro.__new__(recinto._Giro)
    giro.ospite, giro.models, giro.suoni = host, 0, 0
    for name, data in WRONG:
        with pytest.raises(PlakError):
            giro._dati({"chiama": name, "dati": data})


def test_other_projects_stay_read_only(store, song, real):  # noqa: F811
    for code in ("o.other('Real').apply([{'op': 'track.update', 'trackId': 'drums', 'patch': {'mute': True}}], 'x')", "o.other('Real').mark(1, 'x')",
                 "o.other('Real').trial().__enter__()", "o._chiama('discard', project=o.other('Real')._id)\no.other('Real').replace('drums', np.ones((9000, 2)), 1)"):
        with pytest.raises(JobError, match="solo il progetto su cui lavora"):
            run(store, song, code)
    assert store.get(real).tracks[0].mute is False and not store.get(real).markers and len(store.get(real).tracks[0].clips) == 1


def test_limits_on_trials_and_models(store, song, monkeypatch, here):  # noqa: F811
    monkeypatch.setattr(recinto, "TRIED", 3)
    monkeypatch.setattr(recinto, "MODELS", 1)
    monkeypatch.setattr(recinto, "PLAYS", 1)
    with pytest.raises(JobError, match="copie di prova"):
        run(store, song, "with o.trial() as t:\n    for i in range(5): t.mark(i, 'x')")
    with pytest.raises(JobError, match="Troppe misure"):
        run(store, song, "o.check(0, 2)\no.check(0, 2)")
    with pytest.raises(JobError, match="Troppe note"):
        run(store, song, "o.instruments('piano')\no.instruments('piano')")


# --- parameters and time -----------------------------------------------------------------------------------

def test_limits_of_the_parameters():
    code = ('"""x"""\nSECONDS = 300\nPARAMETERS = {"by": (3.0, "dB", [0, 12]), "step": ("1/8", "step", ["1/8", "1/16"]), "track": ("vocals", "which", "track"),\n'
            '"where": ("", "where", "stretch"), "at": ("bar 3", "at", "moment"), "n": (4, "times", [1, 2, 4]), "old": (1, "as before")}\n'
            'def run(o, by, step, track, where, at, n, old): pass\ndef test(o): pass\n')
    a = scaffale.analizza(code)
    p = a["parametri"]
    assert a["seconds"] == 300 and p["by"]["range"] == [0, 12] and p["step"]["choices"] == ["1/8", "1/16"] and p["n"]["choices"] == [1, 2, 4]
    assert [p[k]["kind"] for k in ("track", "where", "at")] == ["track", "stretch", "moment"] and p["old"] == {"valore": 1, "spiega": "as before"}
    assert scaffale.valori(p, {"by": "4,5", "step": "1/16", "n": "2"}) | {} == {"by": 4.5, "step": "1/16", "track": "vocals", "where": "", "at": "bar 3", "n": 2, "old": 1}
    for wrong, why in (({"by": 40}, "fra 0 e 12"), ({"step": "1/7"}, "1/8, 1/16"), ({"n": 3}, "1, 2, 4"), ({"by": None}, "fra 0 e 12")):
        with pytest.raises(PlakError, match=why):
            scaffale.valori(p, wrong)
    for third in ("[0]", "[12, 0]", '"colour"', "[0, 'a']", "{}", "[5, 9]", '["a", "b"]', "[1, 2], 3"):
        with pytest.raises(PlakError):
            scaffale.analizza(f'"""x"""\nPARAMETERS = {{"by": (3.0, "dB", {third})}}\ndef run(o, by): pass\ndef test(o): pass\n')
    for seconds in ("0", "601", "3.5", "10 * 60", "'60'", "True"):
        with pytest.raises(PlakError, match="600"):
            scaffale.analizza(f'"""x"""\nSECONDS = {seconds}\ndef run(o): pass\ndef test(o): pass\n')


def test_seconds_reach_the_sandbox(store, song, monkeypatch):  # noqa: F811
    asked = []
    monkeypatch.setattr(recinto, "esegui", lambda *a, secondi=0, **k: asked.append(secondi) or {"testo": "", "stampe": ""})
    run(store, song, "SECONDS = 300\n1")
    run(store, song, "1")
    tool("long_one", "return ''", "SECONDS = 400")
    attrezzo_job(ctx(store, song), "long_one")
    assert asked == [300, recinto.SECONDI, 400]


def test_a_person_reads_reasons_not_lines_of_code(store, song):  # noqa: F811
    tool("refuses", "raise ValueError('Pick another point')")
    with pytest.raises(JobError) as e:
        attrezzo_job(ctx(store, song), "refuses", person=True)
    assert str(e.value) == "Pick another point"
    with pytest.raises(JobError, match="non è riuscito"):
        attrezzo_job(ctx(store, song), "refuses")
    tool("slips", "return str(float('57.3.5'))")
    with pytest.raises(JobError, match="non è riuscito"):       # Python's own words are not for a person
        attrezzo_job(ctx(store, song), "slips", person=True)
    tool("marks", "o.mark(1, 'x')\no.mark(2, 'y')\nreturn 'two'")
    done = attrezzo_job(ctx(store, song), "marks", person=True)
    assert done["testo"] == "two" and len(done["revisions"]) == 2 and store.history(song)[-1]["author"] == "utente"


def test_a_question_already_answered_is_not_asked_again():
    """A program asks “bar 9” for every note and the level of every tenth of a second: one trip each would take minutes."""
    from plak.attrezzi.banco import SR, Banco

    asked, song = [], np.random.default_rng(1).normal(0, 0.1, (30 * SR, 2)).astype(np.float32)

    def other_side(name, **data):
        asked.append(name)
        if name == "audio":
            return song[round(data["da"] * SR):round(data["a"] * SR)]
        return {"progetto": {"duration": 30.0, "tracks": []}, "secondi": 8.0, "battuta": "5", "applica": None}[name]  # it
    o = Banco(other_side, "prj_x")
    assert [o.seconds("bar 5") for _ in range(50)] == [8.0] * 50 and [o.bar(8.0) for _ in range(50)] == ["5"] * 50
    for i in range(280):
        a = i / 10
        assert np.array_equal(o.audio(None, a, a + 0.25), song[round(a * SR):round((a + 0.25) * SR)])
    assert asked.count("secondi") == asked.count("battuta") == 1 and asked.count("audio") <= 2 + 3  # it
    o.audio(None, 9.9, 10.1)[:] = 0        # what a program does to a sound stays its own
    assert np.array_equal(o.audio(None, 9.9, 10.1), song[round(9.9 * SR):round(10.1 * SR)])
    o.apply([], "x")
    o.seconds("bar 5")
    assert asked.count("secondi") == 2      # it  (after a change the answers may be others)


def test_twenty_tracks_side_by_side_are_played_once_each():
    from plak.attrezzi.banco import SR, Banco

    asked = []

    def other_side(name, **data):
        asked.append(name)
        return np.zeros((round((data["a"] - data["da"]) * SR), 2), np.float32) if name == "audio" else {"duration": 60.0, "tracks": []}
    o = Banco(other_side, "prj_x")
    for i in range(24):
        for track in range(20):
            o.audio(f"trk_{track}", i * 2.3, i * 2.3 + 2.3)
    assert asked.count("audio") <= 20 * (2 + 6)
