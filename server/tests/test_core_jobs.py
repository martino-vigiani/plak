import os
import threading
import time

import pytest

from plak.core import events, jobs
from plak.core.files import write_json
from plak.core.jobs import JobError, JobManager, job
from plak.core.workers import WorkerCancelled, WorkerError, Workers
from test_core_support import *  # noqa: F403


@pytest.fixture
def manager(store, monkeypatch):
    monkeypatch.setattr(jobs, "REGISTRY", dict(jobs.REGISTRY))
    m = JobManager(store)
    yield m
    m.shutdown()


def test_params_in_both_styles(manager):
    @job("t.snake")
    def snake(ctx, track_id, mute_original=True, **rest):
        return {"track": track_id, "mute": mute_original, "rest": rest}

    @job("t.camel")
    def camel(ctx, trackId):
        return {"track": trackId}

    r = manager.wait(manager.submit("t.snake", {"trackId": "a", "muteOriginal": False, "altroNome": 1}).id)
    assert r.status == "done" and r.result == {"track": "a", "mute": False, "rest": {"altroNome": 1}} and r.progress == 1
    assert manager.wait(manager.submit("t.camel", {"trackId": "b"}).id).result == {"track": "b"}
    with pytest.raises(JobError, match="mancano trackId"):
        manager.submit("t.camel", {})
    with pytest.raises(JobError, match="sconosciuto «x»"):
        manager.submit("t.camel", {"trackId": "b", "x": 1})
    with pytest.raises(JobError, match="non è ancora disponibile") as e:
        manager.submit("t.boh")
    assert "t.camel" in e.value.detail


def test_heavy_one_at_a_time_and_queue_cancel(manager):
    running, top, gate = [], [], threading.Event()

    @job("t.heavy", heavy=True)
    def heavy(ctx):
        running.append(1)
        top.append(len(running))
        gate.wait(5)
        ctx.check()
        running.pop()

    ids = [manager.submit("t.heavy").id for _ in range(3)]
    time.sleep(0.1)
    assert [manager.get(i).status for i in ids] == ["running", "queued", "queued"]
    assert manager.cancel(ids[1]).status == "cancelled"
    gate.set()
    assert [manager.wait(i).status for i in ids] == ["done", "cancelled", "done"]
    assert max(top) == 1


def test_cancel_running_and_errors(manager):
    @job("t.loop")
    def loop(ctx):
        while True:
            ctx.progress(0.5, "giro")
            time.sleep(0.005)

    @job("t.bad")
    def bad(ctx):
        raise FileNotFoundError(2, "x", "/tmp/brano.mp3")

    j = manager.submit("t.loop")
    time.sleep(0.05)
    manager.cancel(j.id)
    assert manager.wait(j.id, 3).status == "cancelled"
    r = manager.wait(manager.submit("t.bad").id)
    assert r.status == "error" and r.error == "File non trovato: brano.mp3" and "/tmp/brano.mp3" in r.detail


def test_progress_is_throttled_but_last_value_arrives(manager):
    seen = []
    stop = events.subscribe(lambda m: seen.append((time.monotonic(), m["job"])) if m["type"] == "job" else None)

    @job("t.fast")
    def fast(ctx):
        for i in range(1000):
            ctx.progress(i / 2000)
            time.sleep(0.0005)
        ctx.progress(0.2)  # non torna indietro
        time.sleep(0.25)
        assert ctx.job.progress >= 0.4995

    t = time.monotonic()
    assert manager.wait(manager.submit("t.fast").id).status == "done"
    took = time.monotonic() - t
    stop()
    assert 4 <= len(seen) <= took * 10 + 4
    values = [j["progress"] for _, j in seen]
    assert values == sorted(values) and values[-2] == 0.4995


def test_interrupted_jobs_are_told(store, home):
    write_json(home / "jobs.json", [
        {"id": "job_1", "type": "export", "status": "running", "progress": 0.4},
        {"id": "job_2", "type": "export", "status": "done"}, {"rotto": 1}])
    m = JobManager(store)
    assert m.get("job_1").status == "error" and "Interrotto" in m.get("job_1").error
    assert m.get("job_2").status == "done"
    m.shutdown()


# --- processi di lavoro --------------------------------------------------------------

@pytest.fixture
def pool(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", os.path.dirname(__file__))
    w = Workers(limit=2, idle=0.4)
    yield w
    w.close()


def test_worker_reuse_error_and_crash(pool):
    a = pool.call("os:getpid")
    assert pool.call("os:getpid") == a
    with pytest.raises(WorkerError, match="File non trovato"):
        pool.call("os:listdir", {"path": "/non/esiste"})
    assert pool.call("os:getpid") == a
    with pytest.raises(WorkerError, match="all'improvviso"):
        pool.call("os:_exit", {"status": 7})
    assert pool.call("os:getpid") != a


def test_workers_stay_on_one_core_and_change_priority(pool):
    assert pool.call("os:getenv", {"key": "PLAK_THREADS"}) == "1"
    qos = lambda low: pool.call("test_core_jobs:my_qos", low=low)
    assert [qos(False), qos(True), qos(False)] == [0x15, 0x11, 0x15]


def my_qos():
    import ctypes
    return ctypes.CDLL(None).qos_class_self()


def test_closing_kills_busy_workers():
    w, seen = Workers(limit=1), []

    def slow():
        try:
            w.call("subprocess:run", {"args": ["/bin/sleep", "20"]})
        except WorkerError as exc:
            seen.append(exc)

    t = threading.Thread(target=slow)
    t.start()
    while not w._busy:
        time.sleep(0.01)
    process = next(iter(w._busy)).process
    w.close()
    t.join(3)
    assert seen and process.poll() is not None


def test_worker_cancel_and_idle_exit(pool):
    t = time.monotonic()
    with pytest.raises(WorkerCancelled):
        pool.call("subprocess:run", {"args": ["/bin/sleep", "20"]}, cancelled=lambda: time.monotonic() - t > 0.8)
    assert time.monotonic() - t < 3
    pool.call("os:getpid")
    process = pool._free[0].process
    time.sleep(1.0)
    assert pool._count == 0 and process.poll() is not None  # a riposo non resta nulla


def test_job_list_survives_and_stays_small(store, home, monkeypatch):
    monkeypatch.setitem(jobs.REGISTRY, "t.tanti", jobs.Handler(lambda ctx, n: {"n": n}, False))
    write_json(home / "jobs.json", [{"id": "job_vecchio", "type": "export", "status": "done"}])
    m = JobManager(store)
    assert not (home / "jobs.json").exists()  # l'elenco di prima passa nel file nuovo
    ids = [m.submit("t.tanti", {"n": n}).id for n in range(4 * jobs.KEEP)]
    assert all(m.wait(i).result == {"n": n} for n, i in enumerate(ids) if n > 3 * jobs.KEEP)
    m.shutdown()
    file = home / "jobs.jsonl"
    assert file.read_bytes().count(b"\n") <= 5 * jobs.KEEP + 1
    with open(file, "ab") as f:
        f.write(b'{"id":"job_a_meta","ty')  # il processo è morto scrivendo
    again = JobManager(store)
    assert [j.id for j in again.list()][:50] == ids[::-1][:50] and len(again.list()) <= jobs.KEEP + 1
    assert file.read_bytes().endswith(b"}\n")
    again.shutdown()
