"""Il demone vero, in un processo, su una porta e una casa di prova."""
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def daemon(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    link = tmp_path / "bin" / "plak"
    link.parent.mkdir()
    link.symlink_to(REPO / "scripts" / "plak")
    env = {**os.environ, "PLAK_HOME": str(tmp_path / "casa"), "PLAK_PORT": str(port)}

    def run(*args):
        return subprocess.run([str(link), *args], env=env, capture_output=True, text=True, timeout=60, cwd=tmp_path)

    run.port, run.home, run.env = port, tmp_path / "casa", env
    yield run
    run("stop")


def pid_of(run):
    return json.loads((run.home / "demone.lock").read_text())["pid"]


def call(run, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"http://127.0.0.1:{run.port}{path}", data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as r:
        return json.load(r)


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def test_start_once_status_stop(daemon):
    assert "spento" in daemon("status").stdout
    assert daemon("start").returncode == 0
    pid = pid_of(daemon)
    assert daemon("start").returncode == 0 and pid_of(daemon) == pid
    second = daemon("serve")
    assert second.returncode == 3 and str(pid) in second.stderr
    out = daemon("status").stdout
    assert f"pid {pid}" in out and "MB" in out
    assert daemon("logs").returncode == 0
    assert daemon("stop").returncode == 0
    assert not alive(pid) and "spento" in daemon("status").stdout


def test_kill_and_come_back(daemon):
    daemon("start")
    project = call(daemon, "/api/projects", {"name": "Resto qui"})
    pid = pid_of(daemon)
    os.kill(pid, signal.SIGKILL)
    for _ in range(100):
        if not alive(pid):
            break
        time.sleep(0.02)
    assert "spento" in daemon("status").stdout       # il file col pid vecchio non inganna
    assert "spento" in daemon("stop").stdout
    assert daemon("start").returncode == 0
    assert call(daemon, f"/api/projects/{project['id']}")["name"] == "Resto qui"


def test_stop_never_touches_a_stranger(daemon):
    """Il lock è di un processo che non è il demone: non si chiude."""
    daemon.home.mkdir(exist_ok=True)
    code = ("import fcntl,json,os,sys,time\nf=open(sys.argv[1],'w');fcntl.flock(f,fcntl.LOCK_EX)\n"
            "f.write(json.dumps({'pid':os.getpid()}));f.flush();print('ok',flush=True);time.sleep(30)")
    other = subprocess.Popen([sys.executable, "-c", code, str(daemon.home / "demone.lock")], stdout=subprocess.PIPE, text=True)
    try:
        other.stdout.readline()
        r = daemon("stop")
        assert r.returncode == 1 and "non lo chiudo" in r.stderr and other.poll() is None
    finally:
        other.kill()
        other.wait()
        other.stdout.close()


def test_busy_port_is_said_at_once(daemon):
    with socket.socket() as other:
        other.bind(("127.0.0.1", daemon.port))
        other.listen()
        started = time.monotonic()
        r = daemon("start")
        assert r.returncode == 1 and "non è libera" in r.stderr and time.monotonic() - started < 15
    assert daemon("start").returncode == 0
    stranger = {**daemon.env, "PLAK_HOME": str(daemon.home) + "2"}
    r = subprocess.run([sys.executable, "-m", "plak.cli", "start"], env=stranger, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "altri dati" in r.stderr


def test_stop_puts_back_what_a_program_left_halfway(daemon):
    daemon("start")
    p = call(daemon, "/api/projects", {"name": "Com'era"})["id"]
    code = "import time\no.applica([{'op': 'project.update', 'patch': {'name': 'a metà'}}], 'a metà')\nwhile True: time.sleep(0.01)"
    made = call(daemon, "/api/jobs", {"type": "attrezzo.codice", "projectId": p, "params": {"codice": code, "applica": True}})["id"]
    end = time.monotonic() + 20
    while call(daemon, f"/api/projects/{p}")["name"] != "a metà" and time.monotonic() < end:
        time.sleep(0.02)
    assert daemon("stop").returncode == 0
    assert str(daemon.home) not in subprocess.run(["/bin/ps", "-axo", "command="], capture_output=True, text=True).stdout
    assert json.loads((daemon.home / "projects" / p / "project.json").read_text())["name"] == "Com'era"
    daemon("start")
    assert call(daemon, f"/api/projects/{p}")["name"] == "Com'era"
    assert "Interrotto" in call(daemon, f"/api/jobs/{made}")["error"]
