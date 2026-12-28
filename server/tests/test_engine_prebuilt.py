"""The library in engine/prebuilt spares whoever installs Plak the Rust compiler: 2 GB that would serve once."""
import getpass
import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[2] / "engine"
READY = ENGINE / "prebuilt/libplak_engine.dylib"
MADE = "target/release/libplak_engine.dylib"
CARGO = shutil.which("cargo") or shutil.which("cargo", path=str(Path.home() / ".cargo/bin"))


@pytest.fixture
def copy(tmp_path):
    shutil.copytree(ENGINE, tmp_path / "engine", ignore=shutil.ignore_patterns("target"))
    return tmp_path / "engine"


def without_rust(engine):
    return subprocess.run(["/bin/bash", str(engine / "build.sh"), "native"], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "HOME": os.devnull})


def origin(engine=ENGINE):
    return dict(line.split(" ", 1) for line in (engine / "prebuilt/origin.txt").read_text().splitlines())


def test_without_rust_the_ready_one_is_used(copy):
    """If this fails: scripts/heavy.sh engine/build.sh, and commit engine/prebuilt too."""
    r = without_rust(copy)
    assert r.returncode == 0, r.stderr
    assert (copy / MADE).read_bytes() == READY.read_bytes() and hashlib.sha256(READY.read_bytes()).hexdigest() == origin()["dylib"]


def test_from_other_sources_it_is_refused(copy):
    with open(copy / "src/lib.rs", "a") as f:
        f.write("// changed\n")
    r = without_rust(copy)
    assert r.returncode == 127 and "Rust is not installed" in r.stderr and not (copy / MADE).exists()


def test_a_changed_library_is_refused(copy):
    data = bytearray(READY.read_bytes())
    data[len(data) // 2] ^= 1
    (copy / "prebuilt/libplak_engine.dylib").write_bytes(data)
    r = without_rust(copy)
    assert r.returncode == 3 and "not the file it should be" in r.stderr and not (copy / MADE).exists()


def test_nobodys_folders_are_inside():
    """The linker writes the full path of the output unless it is given a name: `strings` does not show it, `otool -D` does."""
    data = READY.read_bytes()
    assert not [w for w in ("/Users/", "/private/", "/home/", "/var/", str(Path.home()), getpass.getuser()) if w.encode() in data]
    assert b"@rpath/libplak_engine.dylib" in data


@pytest.mark.skipif(not CARGO, reason="Rust is not installed")
def test_building_from_the_sources_gives_the_same_file(copy):
    env = {**os.environ, "CARGO_BUILD_JOBS": "2"}
    env.pop("CARGO_TARGET_DIR", None)
    tools = subprocess.run(["/bin/bash", str(copy / "build.sh"), "tools"], capture_output=True, text=True, env=env).stdout.strip()
    if tools != origin()["tools"]:
        pytest.skip(f"built with {origin()['tools']}, here there is {tools}")
    (copy / "prebuilt/libplak_engine.dylib").write_bytes(b"not this one")      # with Rust the ready one is not even looked at
    r = subprocess.run(["/bin/bash", str(copy / "build.sh"), "native"], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    assert (copy / MADE).read_bytes() == READY.read_bytes()
