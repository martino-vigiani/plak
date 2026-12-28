"""Chiusure brusche, disco pieno, progetti eliminati a metà lavoro, modifiche senza annullamento, avvio."""
import builtins
import errno
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from plak import app as app_module
from plak import cli
from plak.core import assets, delta, errors, files, history, jobs
from plak.core import store as store_module
from plak.core.errors import NotFound, OpError
from plak.core.jobs import JobManager
from plak.core.renderer import Renderer
from plak.core.workers import WorkerCancelled, Workers
from test_core_support import *  # noqa: F403
from test_core_support import FakeRender, sine, song, track

REPO = Path(__file__).resolve().parents[2]


def full(*args, **kwargs):
    raise OSError(errno.ENOSPC, "No space left on device")


def rename(store, pid, name, **kwargs):
    return store.apply(pid, [{"op": "project.update", "patch": {"name": name}}], label=name, **kwargs)


def running(text):
    out = subprocess.run(["/bin/ps", "-axo", "stat=,command="], capture_output=True, text=True).stdout
    return [line for line in out.splitlines() if text in line and not line.strip().startswith("Z")]


def wait_until(check, timeout=10.0):
    end = time.monotonic() + timeout
    while not check() and time.monotonic() < end:
        time.sleep(0.05)
    return check()


# --- annullamento -------------------------------------------------------------------

def test_unrecorded_changes_stay_out_of_undo(store):
    p = store.create("Importato")
    rename(store, p.id, "Uno", record=False)
    assert store.history(p.id) == [] and store.get(p.id).name == "Uno"
    with pytest.raises(OpError, match="niente da annullare"):
        store.undo(p.id)


def test_undo_keeps_what_was_added_without_history(store):
    """Annullare uno spostamento fatto prima che arrivassero le tracce separate non le cancella."""
    p = song(store)
    store.apply(p.id, [{"op": "track.move", "trackId": "piano", "index": 0}], label="Sposta")
    new = {"id": "nuova", "name": "Basso", "kind": "audio", "role": "bass"}
    store.apply(p.id, [{"op": "track.add", "track": new, "index": 2}], label="Separazione", record=False)
    after = store.undo(p.id)
    assert [t.id for t in after.tracks] == ["voce", "nuova", "batt", "piano"]
    assert [t.id for t in store.redo(p.id).tracks] == ["piano", "voce", "nuova", "batt"]


def test_order_keeps_unknown_items(store):
    p = song(store)
    moved = p.model_copy(update={"tracks": [p.tracks[2], p.tracks[0], p.tracks[1]]})
    back = delta.diff(moved, p)
    extra = p.tracks[0].model_copy(update={"id": "extra"})
    later = moved.model_copy(update={"tracks": [extra, *moved.tracks]})
    assert [t.id for t in delta.patch(later, back).tracks] == ["extra", "voce", "batt", "piano"]


# --- progetto eliminato mentre ci si scrive -----------------------------------------

def test_deleted_project_is_not_reborn(store, monkeypatch):
    pid = store.create("Via").id
    folder = store.asset_folder(pid)

    def deleted_just_after(project_id):
        store.delete(project_id)
        return folder

    monkeypatch.setattr(store, "asset_folder", deleted_just_after)
    with pytest.raises(NotFound):
        store.add_asset(pid, sine())
    assert not folder.parent.exists()
    assert store.restore(pid).name == "Via"


# --- disco pieno ----------------------------------------------------------------------

def test_full_disk_on_save_keeps_project_and_history(store, monkeypatch):
    p = store.create("Pieno")
    rename(store, p.id, "Uno")
    journal = store.asset_folder(p.id).parent / "history.jsonl"
    before = journal.read_bytes()
    with monkeypatch.context() as m:
        m.setattr(store_module, "write_atomic", full)
        m.setattr(history, "write_atomic", full)
        m.setattr(files.os, "fsync", full)
        with pytest.raises(OSError):
            rename(store, p.id, "Due")
        assert store.get(p.id).name == "Uno"   # si apre anche a disco ancora pieno
        assert journal.read_bytes() == before
    rename(store, p.id, "Tre")
    assert [h["label"] for h in store.history(p.id)] == ["Uno", "Tre"]
    assert store.undo(p.id).name == "Uno"


def test_half_written_history_line_does_not_spoil_the_next(store, monkeypatch):
    p = store.create("Riga")
    rename(store, p.id, "Uno")

    class Half:
        def __init__(self, path, mode):
            self.file = builtins.open(path, mode)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.file.close()

        def write(self, data):
            self.file.write(data[: len(data) // 2])
            full()

    with monkeypatch.context() as m:
        m.setattr(files, "open", Half, raising=False)
        with pytest.raises(OSError):
            rename(store, p.id, "Due")
    rename(store, p.id, "Tre")
    store._entries.clear()
    assert [h["label"] for h in store.history(p.id)] == ["Uno", "Tre"]


def test_full_disk_leaves_no_half_asset(store, monkeypatch):
    pid = store.create("Mezzo").id
    monkeypatch.setattr(assets, "write_atomic", full)
    with pytest.raises(OSError):
        store.add_asset(pid, sine())
    assert list(store.asset_folder(pid).iterdir()) == []


def test_jobs_go_on_when_their_list_cannot_be_saved(store, monkeypatch):
    monkeypatch.setitem(jobs.REGISTRY, "prova.pieno", jobs.Handler(lambda ctx: {"ok": 1}, False))
    manager = JobManager(store)
    monkeypatch.setattr(jobs, "append_line", full)
    try:
        assert manager.wait(manager.submit("prova.pieno").id).status == "done"
    finally:
        manager.shutdown()


def test_numpy_full_disk_is_said():
    assert errors.readable(OSError("96000 requested and 1024 written")) == "Il disco è pieno"


def test_a_job_is_tied_to_its_project_on_disk_at_once(store, home, monkeypatch):
    go = threading.Event()

    def make(ctx):
        ctx.project_id = store.create("Nato dal lavoro").id
        go.wait(10)

    monkeypatch.setitem(jobs.REGISTRY, "prova.crea", jobs.Handler(make, False))
    manager = JobManager(store)
    try:
        job = manager.submit("prova.crea")
        saved = lambda: json.loads((home / "jobs.jsonl").read_text().splitlines()[-1])["projectId"]
        assert wait_until(lambda: saved() is not None, 3)
    finally:
        go.set()
        manager.wait(job.id)
        manager.shutdown()


# --- avanzi e processi ----------------------------------------------------------------

def test_startup_removes_work_files_of_a_killed_daemon(home):
    cache = home / "cache"
    stale = [cache / "media-tmp" / f"{'ab' * 16}.f32", cache / "neural-a1_b2c3d" / "0.npy", cache / "trascrivi-a1_b2c3d" / "in.npy",
             cache / "renders" / ".ast_r.f32.1-aa11bb.tmp"]
    for path in stale:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    keep = cache / "renders" / "ast_r.f32"
    keep.write_bytes(b"x")
    app = app_module.create_app(port=4888, renderer=Renderer(store_module.store, run=FakeRender()))
    with TestClient(app, base_url="http://127.0.0.1:4888"):
        assert not [p for p in stale if p.exists()] and keep.exists()


def test_failed_upload_leaves_nothing(home, monkeypatch):
    def half(source, target, size=0):
        target.write(b"x" * 100)
        full()

    app = app_module.create_app(port=4888, renderer=Renderer(store_module.store, run=FakeRender()))
    with TestClient(app, base_url="http://127.0.0.1:4888", raise_server_exceptions=False) as client:
        monkeypatch.setattr(app_module.shutil, "copyfileobj", half)
        r = client.post("/api/upload", files={"file": ("a.wav", b"1234")})
        assert r.status_code == 500 and r.json()["error"] == "Il disco è pieno"
    assert not list((home / "cache" / "uploads").glob("*"))


def test_cancelling_a_worker_stops_what_it_started(home):
    """L'ffmpeg di un'esportazione annullata non resta in giro."""
    pool = Workers(limit=1)
    marker = "/bin/sleep 37.125"
    try:
        with pytest.raises(WorkerCancelled):
            pool.call("subprocess:run", {"args": marker.split()}, cancelled=lambda: bool(running(marker)))
        assert wait_until(lambda: not running(marker), 5)
    finally:
        pool.close()


# --- comando --------------------------------------------------------------------------

def test_two_starts_at_once_are_not_two_plaks(home, monkeypatch):
    """Il demone si accende tra il controllo del lock e la domanda sulla porta."""
    looks = iter([None, {"pid": 42, "port": cli.port()}])
    monkeypatch.setattr(cli, "running", lambda: next(looks, {"pid": 42, "port": cli.port()}))
    monkeypatch.setattr(cli, "health", lambda timeout=1.5: {"ok": True, "pid": 42})
    assert cli.start()


def test_bad_port_is_said_without_traceback(home):
    r = subprocess.run([sys.executable, "-m", "plak.cli", "status"], env={**os.environ, "PLAK_PORT": "abc"},
                       capture_output=True, text=True, timeout=30)
    assert r.returncode and "PLAK_PORT" in r.stderr and "Traceback" not in r.stderr


def test_daemon_gets_a_full_path_and_gives_memory_back(monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    env = cli.environment()
    assert env["PATH"].split(":")[:2] == ["/usr/bin", "/bin"] and "/opt/homebrew/bin" in env["PATH"]
    assert env["MallocLargeCache"] == "0"


def test_started_daemon_has_that_environment(home, monkeypatch):
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "PLAK_PORT": str(port), "PATH": "/usr/bin:/bin"}
    env.pop("MallocLargeCache", None)
    command = [sys.executable, "-m", "plak.cli"]
    process = subprocess.Popen([*command, "serve"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        monkeypatch.setenv("PLAK_PORT", str(port))
        assert wait_until(lambda: cli.health(), 30)
        shown = subprocess.run(["/bin/ps", "eww", "-o", "command=", "-p", str(process.pid)], capture_output=True, text=True).stdout
        assert "MallocLargeCache=0" in shown and "/opt/homebrew/bin" in shown
    finally:
        process.terminate()
        process.wait(15)


def test_log_rotates_while_running(home):
    code = """
import logging, os
from plak import cli
cli.LOG_LIMIT = 400
fd = os.open(cli.log_path(), os.O_WRONLY | os.O_APPEND | os.O_CREAT)
os.dup2(fd, 1); os.dup2(fd, 2)
logging.basicConfig(level=logging.INFO, handlers=cli._handlers())
for n in range(12):
    logging.getLogger("x").info("riga %03d %s", n, "." * 60)
os.write(2, b"dal figlio\\n")
"""
    subprocess.run([sys.executable, "-c", code], check=True, timeout=30)
    logs = home / "logs"
    assert (logs / "demone.log.1").exists() and (logs / "demone.log").stat().st_size < 600
    assert "dal figlio" in (logs / "demone.log").read_text()


@pytest.mark.skipif(any(Path(p).exists() for p in ("/opt/homebrew/bin/uv", "/usr/local/bin/uv")), reason="uv di sistema")
def test_first_run_without_uv_says_what_to_install(tmp_path):
    (tmp_path / "repo" / "scripts").mkdir(parents=True)
    (tmp_path / "repo" / "server").mkdir()
    script = tmp_path / "repo" / "scripts" / "plak"
    script.write_bytes((REPO / "scripts" / "plak").read_bytes())
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}

    def run(**more):
        return subprocess.run(["/bin/bash", str(script)], env={**env, **more}, capture_output=True, text=True, timeout=30)

    r = run()
    assert r.returncode == 1 and "Install it with: brew install uv" in r.stderr
    assert "Manca «uv»" in run(PLAK_LANG="it").stderr
    data = tmp_path / "Library/Application Support/Plak"      # senza PLAK_LANG vale la scelta salvata
    data.mkdir(parents=True)
    (data / "settings.json").write_text('{"language":"it"}')
    assert "Manca «uv»" in run().stderr and "Manca «uv»" not in run(PLAK_LANG="en").stderr


def test_a_corrupted_instrument_download_is_thrown_away(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("install_instruments", REPO / "scripts" / "install-instruments.py")
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    monkeypatch.setattr(installer, "SRC", tmp_path)
    monkeypatch.setattr(installer, "scarica_http", lambda url, dest: dest.write_bytes(b"rovinato"))
    source = {"id": "x", "tipo": "http", "url": "https://esempio.it/x.bin", "file": "x.bin", "sha256": "0" * 64}
    with pytest.raises(SystemExit, match="diverso"):
        installer.scarica([source], blocca=False)
    assert not (tmp_path / "x.bin").exists()
