import json
import os
import struct
import threading
import time

import numpy as np
import pytest

from plak.core import assets, events, files, pulizia
from plak.core.errors import OpError
from plak.core.history import LIMIT, SLACK
from plak.core.renderer import Renderer
from plak.core.store import Store, renders_dir
from test_core_support import *  # noqa: F403
from test_core_support import SR, FakeRender, clip, core, sine, song, track


def gain(tid, db):
    return [{"op": "track.update", "trackId": tid, "patch": {"gainDb": db}}]


def tr(n, tid="voce", cid="cv"):
    return [{"op": "clip.update", "trackId": tid, "clipId": cid, "patch": {"transpose": n}}]


# --- asset ------------------------------------------------------------------------

def test_asset_measures(store):
    p = store.create("A")
    rng = np.random.default_rng(1)
    audio = (rng.standard_normal((SR * 5 + 77, 2)) * 0.1).astype(np.float32)
    a = store.add_asset(p.id, audio)
    import pyloudnorm
    assert a.lufs == pytest.approx(pyloudnorm.Meter(SR).integrated_loudness(audio), abs=0.05)
    assert a.frames == len(audio) and a.peak_db == pytest.approx(20 * np.log10(np.abs(audio).max()), abs=0.01)
    back = store.read_asset(p.id, a.id)
    assert back.dtype == np.float32 and np.abs(back - audio).max() <= 2 ** -24      # half a step of 24 bits
    assert np.array_equal(store.read_asset(p.id, a.id, 1000, 50), back[1000:1050])
    assert len(store.read_asset(p.id, a.id, len(audio) - 5, 50)) == 5


def test_peaks_format_and_bands(store):
    p = store.create("A")
    for freq, band in ((60, "low"), (1000, "mid"), (7900, "high")):
        audio = sine(freq, 1.0, 0.5)
        audio[:, 1] *= -1  # in controfase: l'energia non deve sparire
        a = store.add_asset(p.id, audio)
        path = store.asset_path(p.id, a.id, ".peaks")
        raw = path.read_bytes()
        assert raw[:4] == b"OTPK" and struct.unpack_from("<II", raw, 4) == (1, 4)
        counts = [struct.unpack_from("<II", raw, 12 + 8 * i) for i in range(4)]
        assert counts == [(256, 188), (1024, 47), (4096, 12), (16384, 3)]
        assert len(raw) == 12 + 32 + 6 * sum(n for _, n in counts)
        row = assets.read_peaks(path, 16384)[1]
        others = {"low", "mid", "high"} - {band}
        assert row["rms"] == pytest.approx(255 * 0.5 / 2 ** 0.5, abs=2) and abs(row[band] - row["rms"]) <= 2
        assert all(row[o] < 12 for o in others)
        assert abs(row["max"] - 63.5) <= 1 and row["min"] == -row["max"]


def test_strange_audio_is_tamed(store):
    p = store.create("A")
    a = store.add_asset(p.id, np.array([np.nan, np.inf, 0.5]))
    assert a.frames == 3 and a.lufs is None
    assert np.array_equal(store.read_asset(p.id, a.id)[2], [0.5, 0.5])
    assert store.add_asset(p.id, np.zeros((0, 2), np.float32)).frames == 0


# --- annullamento -------------------------------------------------------------------

def test_history_is_limited_and_persistent(store):
    p = song(store)
    for i in range(LIMIT + SLACK + 80):
        store.apply(p.id, gain("voce", -i / 10), label=f"v{i}", author="claude")
    h = store.history(p.id)
    assert len(h) == LIMIT and h[-1]["label"] == f"v{LIMIT + SLACK + 79}" and h[-1]["author"] == "claude"
    lines = (store.asset_folder(p.id).parent / "history.jsonl").read_text().count("\n")
    assert lines <= LIMIT + SLACK + 1
    again = Store()
    for _ in range(LIMIT):
        again.undo(p.id)
    with pytest.raises(OpError, match="annullare"):
        again.undo(p.id)
    assert track(again.get(p.id), "voce").gain_db == -(SLACK + 79) / 10
    assert all(e["undone"] for e in again.history(p.id))


def test_jump_in_a_long_history_survives_a_reload(store):
    """Oltre il limite le voci più vecchie sono già uscite dalla memoria ma non dal file."""
    p = song(store)
    for i in range(LIMIT + 40):
        store.apply(p.id, gain("voce", -i / 10), label=f"v{i}")
    store.fork(p.id, revision=store.history(p.id)[-10]["revision"], move=True)
    again = Store()
    assert again.history(p.id) == store.history(p.id) and sum(e["undone"] for e in again.history(p.id)) == 10
    assert again.get_json(p.id) == store.get_json(p.id)
    assert track(again.undo(p.id), "voce").gain_db == -22.8


def test_new_change_drops_redo(store):
    p = song(store)
    store.apply(p.id, gain("voce", -1))
    store.undo(p.id)
    store.apply(p.id, gain("voce", -2))
    with pytest.raises(OpError, match="ripetere"):
        store.redo(p.id)
    assert track(store.undo(p.id), "voce").gain_db == 0


# --- rese ---------------------------------------------------------------------------

def test_render_flow_and_undo_uses_cache(store, fake):
    p = song(store)
    assert store.renderer.wait(p.id, 5)
    p = store.get(p.id)
    first = clip(p, "piano").render_asset_id
    assert first and clip(p, "piano").render_status == "ready" and len(fake.calls) == 1
    assert clip(p, "voce").render_asset_id is None
    before = len(store.history(p.id))

    fake.gate.clear()
    p = store.apply(p.id, tr(3, "piano", "cp"))
    # finché la resa nuova non c'è si continua a sentire la vecchia
    assert clip(p, "piano").render_status == "pending" and clip(p, "piano").render_asset_id == first
    fake.gate.set()
    assert store.renderer.wait(p.id, 5)
    second = clip(store.get(p.id), "piano").render_asset_id
    assert second != first and len(store.history(p.id)) == before + 1
    assert fake.calls[-1].payload["notes"][0][0] == 63  # le note arrivano già trasposte

    p = store.undo(p.id)
    assert clip(p, "piano").render_asset_id == first and clip(p, "piano").render_status == "ready"
    p = store.redo(p.id)
    assert clip(p, "piano").render_asset_id == second
    assert len(fake.calls) == 2


def test_undo_while_rendering(store, fake):
    p = song(store)
    store.renderer.wait(p.id, 5)
    before = core(store.get(p.id))
    fake.gate.clear()
    store.apply(p.id, tr(5))
    store.apply(p.id, gain("batt", -3))
    store.undo(p.id)
    p = store.undo(p.id)
    assert core(p) == before and clip(p, "voce").render_asset_id is None and clip(p, "voce").render_status == "ready"
    fake.gate.set()
    time.sleep(0.2)  # la resa superata finisce e non deve toccare niente
    assert core(store.get(p.id)) == before and clip(store.get(p.id), "voce").render_asset_id is None
    store.redo(p.id)
    p = store.redo(p.id)
    store.renderer.wait(p.id, 5)
    assert clip(store.get(p.id), "voce").render_asset_id and track(store.get(p.id), "batt").gain_db == -3


def test_burst_renders_only_the_last(store, fake):
    p = song(store)
    store.renderer.wait(p.id, 5)
    fake.calls.clear()
    for n in range(1, 11):
        store.apply(p.id, tr(n))
    assert store.renderer.wait(p.id, 5)
    done = [c.payload["semitones"] for c in fake.calls]
    assert done[-1] == 10 and len(done) <= 2  # la prima parte subito, le otto in mezzo mai
    assert clip(store.get(p.id), "voce").render_status == "ready"


def test_last_touched_goes_first_and_muted_last(store, home):
    fake = FakeRender()
    p = song(store)
    store.renderer = Renderer(store, run=fake, threads=1)
    fake.gate.clear()
    store.apply(p.id, tr(1))                           # occupa l'unico posto
    time.sleep(0.05)
    store.apply(p.id, [{"op": "track.update", "trackId": "batt", "patch": {"mute": True}}, *tr(1, "batt", "cb")])
    store.apply(p.id, tr(1, "piano", "cp"))
    time.sleep(0.1)  # oltre l'attesa delle raffiche
    fake.gate.set()
    assert store.renderer.wait(p.id, 5)
    kinds = [(c.kind, c.payload.get("asset")) for c in fake.calls]
    assert fake.low == [False, False, True]
    assert kinds[1][0] == "midi" and kinds[-1][1] == clip(store.get(p.id), "batt").asset_id
    store.renderer.close()


def test_tempo_change_renders_at_low_priority(store, fake):
    p = song(store)
    store.renderer.wait(p.id, 5)
    fake.low.clear()
    store.apply(p.id, [{"op": "project.setTempo", "bpm": 100}])  # tre rese insieme
    store.renderer.wait(p.id, 5)
    assert fake.low == [True] * 3
    store.apply(p.id, tr(1))
    store.renderer.wait(p.id, 5)
    assert fake.low[-1] is False


def test_split_trim_and_move_do_not_render_again(store, fake):
    p = song(store)
    store.apply(p.id, tr(2))
    store.renderer.wait(p.id, 5)
    n = len(fake.calls)
    p = store.apply(p.id, [{"op": "clip.split", "trackId": "voce", "clipId": "cv", "time": 2},
                           {"op": "clip.update", "trackId": "piano", "clipId": "cp", "patch": {"start": 9, "duration": 1.5}}])
    assert store.pending(p.id) == [] and len(fake.calls) == n
    assert len({c.render_asset_id for c in track(p, "voce").clips}) == 1


def test_failed_render_is_said_and_retried(store, fake):
    p = song(store)
    store.renderer.wait(p.id, 5)
    fake.fail = "campioni mancanti"
    store.apply(p.id, tr(4))
    store.renderer.wait(p.id, 5)
    p = store.get(p.id)
    assert clip(p, "voce").render_status == "error"
    assert store.render_errors(p.id) == {"cv": "campioni mancanti"}
    fake.fail = None
    store.apply(p.id, gain("batt", -1))
    assert clip(store.get(p.id), "voce").render_status == "error"  # altrove non si ritenta
    store.apply(p.id, [{"op": "clip.update", "trackId": "voce", "clipId": "cv", "patch": {"gainDb": -1}}])
    store.renderer.wait(p.id, 5)
    assert clip(store.get(p.id), "voce").render_status == "ready"


# --- due autori ------------------------------------------------------------------------

def test_two_authors_at_once(store, fake):
    p = song(store)
    seen = []
    stop = events.subscribe(lambda m: seen.append(m) if m["type"] == "project" else None)
    errors = []

    def work(author, tid, cid):
        try:
            for i in range(40):
                store.apply(p.id, [{"op": "clip.update", "trackId": tid, "clipId": cid, "patch": {"gainDb": -i / 4}}], author=author)
                if i % 5 == 0:
                    store.apply(p.id, tr(i % 7 + 1, tid, cid), author=author)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=work, args=a) for a in (("utente", "voce", "cv"), ("claude", "piano", "cp"))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert store.renderer.wait(p.id, 10)
    stop()
    assert not errors
    p = store.get(p.id)
    assert clip(p, "voce").gain_db == clip(p, "piano").gain_db == -9.75
    revisions = [m["revision"] for m in seen]
    assert revisions == list(range(revisions[0], revisions[0] + len(revisions)))  # in ordine, senza buchi
    assert json.loads(seen[-1]["_json"])["project"] == json.loads(store.get_json(p.id))
    h = store.history(p.id)
    assert {a: sum(e["author"] == a for e in h) for a in ("utente", "claude")} == {"utente": 48, "claude": 48}
    for _ in h:
        store.undo(p.id)
    assert store.get(p.id).tracks == []


# --- chiusure brusche ----------------------------------------------------------------------

def test_crash_before_the_state_is_rewritten(store):
    p = song(store)
    folder = store.asset_folder(p.id).parent
    old = (folder / "project.json").read_bytes()
    store.apply(p.id, gain("voce", -1), label="buona")
    store.apply(p.id, gain("voce", -2), label="ultima")
    assert (folder / "project.json").read_bytes() == old  # il processo muore qui
    again = Store()
    assert again.list_projects()[0]["trackCount"] == 3    # l'elenco lo sa senza che si apra il progetto
    assert [e["label"] for e in again.history(p.id)] == ["Brano", "buona", "ultima"]
    assert again.get_json(p.id) == store.get_json(p.id)
    again.apply(p.id, gain("voce", -5), label="dopo")
    fresh = Store()
    assert track(fresh.undo(p.id), "voce").gain_db == -2
    assert track(fresh.undo(p.id), "voce").gain_db == -1


def test_a_saved_journal_counts_only_its_own_lines(store):
    """Il codice di prima conta le voci di una riga «at» dall'inizio del file: a progetto salvato non ce ne sono di già scartate."""
    p = store.create("Lungo")
    for i in range(LIMIT + 30):
        store.apply(p.id, [{"op": "project.update", "patch": {"name": f"n{i}"}}])
    store.retract(p.id, [e["revision"] for e in store.history(p.id)][-7:], "Tolte")
    store.flush()
    lines = [json.loads(x) for x in open(store.asset_folder(p.id).parent / "history.jsonl")]
    assert [x["k"] for x in lines] == ["do"] * LIMIT + ["at"] and lines[-1]["position"] == LIMIT - 7
    assert Store().undo(p.id).name == f"n{LIMIT + 21}"


def test_the_list_is_right_after_the_clock_goes_back(store):
    """`project.json` salvato quando l'orologio era avanti: il giornale è più nuovo lo stesso, e l'elenco lo sa."""
    p = store.create("Prima")
    folder = store.asset_folder(p.id).parent
    os.utime(folder / "project.json", (time.time() + 3600,) * 2)
    for name in ("Dopo", "Ancora"):
        store.apply(p.id, [{"op": "project.update", "patch": {"name": name}}])
        assert Store().list_projects()[0]["name"] == name     # chiuso di colpo
    store.flush()
    assert Store()._unsaved(folder) is None


def test_journal_rebuilds_any_state(store, fake):
    """Da ogni `project.json` vecchio, il giornale riporta esattamente allo stato di adesso."""
    import random
    rnd = random.Random(4)
    p = song(store)
    folder = store.asset_folder(p.id).parent
    old = []
    for i in range(120):
        q, t = store.get(p.id), rnd.choice(["voce", "batt", "piano"])
        c = track(q, t).clips
        try:
            match rnd.randrange(9):
                case 0 | 1: store.apply(p.id, gain(t, -i / 7), label=f"v{i}")
                case 2: store.apply(p.id, [{"op": "clip.split", "trackId": t, "clipId": c[0].id, "time": c[0].start + c[0].duration / 3}])
                case 3: store.apply(p.id, [{"op": "notes.edit", "trackId": "piano", "clipId": "cp", "add": [
                    {"pitch": rnd.randrange(40, 80), "start": rnd.random() * 3, "duration": 0.25}]}])
                case 4: store.apply(p.id, [{"op": "track.move", "trackId": t, "index": rnd.randrange(3)}], author="claude")
                case 5: store.apply(p.id, tr(rnd.randrange(-5, 6), t, c[0].id))
                case 6 | 7: store.undo(p.id)
                case 8: store.redo(p.id)
        except OpError:
            pass
        if i == 60:
            store.retract(p.id, [e["revision"] for e in store.history(p.id) if not e["undone"]][-3:], "Tolte")
        if i % 9 == 0:
            store.flush()
            old.append((folder / "project.json").read_bytes())
    assert store.renderer.wait(p.id, 10)
    now, steps = store.get_json(p.id), store.history(p.id)
    assert len(steps) > 20
    for data in old:
        (folder / "project.json").write_bytes(data)
        os.utime(folder / "project.json", (0, 0))
        again = Store()
        assert again.get_json(p.id) == now and again.history(p.id) == steps
        again.flush()
        assert (folder / "project.json").read_bytes() == now


def test_state_is_rewritten_now_and_then(store, monkeypatch):
    from plak.core import store as module
    monkeypatch.setattr(module, "FLUSH", 0.2)
    p = song(store)
    path = store.asset_folder(p.id).parent / "project.json"
    writes = []
    real = module.write_atomic
    monkeypatch.setattr(module, "write_atomic", lambda *a, **k: (writes.append(a[0].name), real(*a, **k)))
    for i in range(30):
        store.apply(p.id, gain("voce", -i))
    end = time.monotonic() + 5
    while path.read_bytes() != store.get_json(p.id) and time.monotonic() < end:
        time.sleep(0.02)
    assert path.read_bytes() == store.get_json(p.id) and len(writes) <= 3


def test_idle_projects_leave_memory(store, monkeypatch):
    from plak.core import store as module
    monkeypatch.setattr(module, "IDLE", 0.15)
    monkeypatch.setattr(module, "FLUSH", 0.05)
    p = song(store)
    store.apply(p.id, [{"op": "track.remove", "trackId": "piano"}])
    end = time.monotonic() + 5
    while store._entries and time.monotonic() < end:
        time.sleep(0.02)
    assert not store._entries and store._timer is None
    assert store.undo(p.id).tracks[2].id == "piano"


def test_half_written_line_and_leftovers(store):
    p = song(store)
    store.apply(p.id, gain("voce", -1), label="buona")
    folder = store.asset_folder(p.id).parent
    with open(folder / "history.jsonl", "ab") as f:
        f.write(b'{"k":"do","revision":99,"lab')
    (folder / ".project.json.1-aa.tmp").write_bytes(b"{")
    again = Store()
    assert track(again.undo(p.id), "voce").gain_db == 0
    again.redo(p.id)
    assert track(Store().get(p.id), "voce").gain_db == -1


def test_failed_save_rolls_back(store, monkeypatch):
    from plak.core import files, store as module
    p = song(store)

    def full(*args, **kw):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(files.os, "fsync", full)
        with pytest.raises(OSError):
            store.apply(p.id, gain("voce", -1), label="persa")
        with pytest.raises(OSError):  # fuori dal giornale: si salva lo stato, o niente
            store.apply(p.id, gain("voce", -1), record=False)
    for s in (store, Store()):
        assert track(s.get(p.id), "voce").gain_db == 0 and len(s.history(p.id)) == 1
    with monkeypatch.context() as m:
        m.setattr(module, "write_atomic", full)
        store.apply(p.id, gain("voce", -2), label="buona")
        store.flush()                 # non riesce, ma la modifica è già nel giornale
        assert track(Store().get(p.id), "voce").gain_db == -2
    store.flush()
    assert (store.asset_folder(p.id).parent / "project.json").read_bytes() == store.get_json(p.id)


def test_pending_renders_restart_after_crash(store, home):
    p = song(store)
    store.apply(p.id, tr(2))  # nessuno rende: come se il demone fosse morto
    again, fake = Store(), FakeRender()
    again.renderer = Renderer(again, run=fake)
    again.get(p.id)
    assert again.renderer.wait(p.id, 5)
    assert again.pending(p.id) == [] and len(fake.calls) == 2
    again.renderer.close()


def test_kill_during_writes(home):
    """Un processo vero, ucciso con SIGKILL mentre scrive: il progetto si riapre sempre."""
    import signal
    import subprocess
    import sys
    code = """
import sys
from plak.core.store import Store
s = Store(); p = s.create("K", bpm=100); print(p.id, flush=True)
i = 0
while True:
    i += 1; s.apply(p.id, [{"op": "project.update", "patch": {"name": f"n{i}"}}], label=f"n{i}")
    if i % 3 == 0: s.undo(p.id)
    if i % 5 == 0: s.flush()
    print(s.get(p.id).revision, flush=True)
"""
    for delay in (0.05, 0.11, 0.23, 0.31, 0.47):
        proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        pid = proc.stdout.readline().strip()
        time.sleep(delay)
        proc.send_signal(signal.SIGKILL)
        said = [int(x) for x in proc.stdout.read().split("\n")[:-1]]
        proc.wait()
        proc.stdout.close()
        s = Store()
        assert s.get(pid).revision >= said[-1]  # ciò che ha confermato c'è
        p, h = s.get(pid), [e for e in s.history(pid) if not e["undone"]]
        assert h, "il processo non ha scritto nulla"
        assert p.name == h[-1]["label"]  # stato e giornale d'accordo
        if len(h) > 1:
            assert s.undo(pid).name == h[-2]["label"]


# --- pulizia, copia, cestino ------------------------------------------------------------------

def age(path, hours=3):
    t = time.time() - hours * 3600
    os.utime(path, (t, t))


def test_orphans_go_but_undo_assets_stay(store, fake, monkeypatch):
    monkeypatch.setattr(files, "changed", lambda path: path.stat().st_mtime)     # la data di un collegamento non si può invecchiare
    p = song(store)
    store.renderer.wait(p.id, 5)
    lost = store.add_asset(p.id, sine())
    fresh = store.add_asset(p.id, sine())
    voice = clip(p, "voce").asset_id
    store.apply(p.id, [{"op": "track.remove", "trackId": "voce"}])
    folder = store.asset_folder(p.id)
    for path in folder.iterdir():
        if fresh.id not in path.name:
            age(path)
    again = Store()
    p = again.get(p.id)
    names = {f.stem for f in folder.iterdir()}
    assert lost.id not in names                      # non serve a nessuno
    assert fresh.id in names                         # troppo recente per giudicare
    assert voice in names                            # serve ad «annulla»
    assert clip(p, "piano").render_asset_id in names  # in uso
    assert clip(again.undo(p.id), "voce").asset_id == voice


def test_cache_limit_spares_renders_in_use(store, fake):
    p = song(store)
    store.renderer.wait(p.id, 5)
    used = clip(store.get(p.id), "piano").render_asset_id
    assets.write_asset(renders_dir(), "ast_r" + "0" * 24, sine())
    for path in renders_dir().iterdir():
        age(path)
    pulizia.giro(store, tieni=0)
    assert {f.stem for f in renders_dir().iterdir()} == {used}


def test_duplicate_delete_restore(store, fake):
    p = song(store)
    store.renderer.wait(p.id, 5)
    copy = store.duplicate(p.id)
    assert copy.name == "Prova (copia)" and store.history(copy.id) == []
    store.delete(p.id)
    assert [s["id"] for s in store.list_projects()] == [copy.id]
    voice = clip(copy, "voce").asset_id
    assert len(store.read_asset(copy.id, voice)) == 4 * SR and store.pending(copy.id) == []
    assert core(store.restore(p.id))["name"] == "Prova"
    assert len(store.history(p.id)) == 1


def test_summary(store, fake):
    p = song(store)
    s = store.list_projects()[0]
    assert s["trackCount"] == 3 and s["duration"] == 4 and s["key"] == "A minor" and s["bpm"] == 120
    assert len(s["overview"]) == 200 and max(s["overview"]) == 1.0
    store.apply(p.id, [{"op": "project.update", "patch": {"name": "Altro"}}])
    assert store.list_projects()[0]["name"] == "Altro"


def test_get_returns_a_copy(store):
    p = song(store)
    p.tracks[0].name = "manomessa"
    p.tracks[0].clips.clear()
    assert track(store.get(p.id), "voce").name == "Voce" and clip(store.get(p.id), "voce")


def test_many_projects_are_evicted_and_come_back(store):
    ids = [store.create(f"P{i}").id for i in range(12)]
    assert len(store._entries) <= 6
    assert [store.get(i).name for i in ids] == [f"P{i}" for i in range(12)]


def test_un_progetto_di_prima_dei_segnaposti_esce_intero():
    import json

    from plak.core import paths
    from plak.core.store import Store, store as kept

    made = kept.create("Vecchio")
    path = next(paths.home().rglob(f"{made.id}/project.json"))
    old = json.loads(path.read_text())
    old.pop("markers")
    path.write_text(json.dumps(old))
    assert json.loads(Store().get_json(made.id))["markers"] == []
