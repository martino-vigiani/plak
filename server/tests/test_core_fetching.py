"""Files kept compressed by macOS: the same bytes in less space, and never a moment without them."""
import os
import stat
import subprocess
from pathlib import Path

import pytest

from plak.core import fetching, paths


def squeezed(f: Path) -> bool:
    return bool(f.stat().st_flags & stat.UF_COMPRESSED)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))


@pytest.fixture
def env(tmp_path):
    d = tmp_path / "venv"
    (d / "bin").mkdir(parents=True)
    (d / "lib.dylib").write_bytes(b"the same words again. " * 200_000)
    (d / "bin/tool").write_text("#!/bin/sh\necho hello\n")
    (d / "bin/tool").chmod(0o755)
    (d / "bin/link").symlink_to("tool")
    return d


def test_a_file_reads_the_same_and_takes_less(tmp_path):
    f = tmp_path / "weights"
    data = os.urandom(500_000) + bytes(4_000_000)
    f.write_bytes(data)
    before = f.stat().st_blocks * 512
    with open(f, "rb") as reading:              # whoever has it open goes on
        saved = fetching.compact(f)
        assert reading.read() == data
    assert saved > 3_000_000 and before - f.stat().st_blocks * 512 == saved and squeezed(f)
    assert f.read_bytes() == data and fetching.compact(f) == 0
    assert [p.name for p in tmp_path.iterdir()] == ["weights"]


def test_what_does_not_shrink_is_tried_once(tmp_path, monkeypatch):
    f = tmp_path / "noise"
    f.write_bytes(os.urandom(3_000_000))
    assert fetching.compact(f) == 0 and not squeezed(f) and fetching.settled(f)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("tried again"))
    assert fetching.compact(f) == 0


def test_a_folder_keeps_links_and_permissions(env):
    assert fetching.compact(env) > 3_000_000 and squeezed(env / "lib.dylib") and fetching.settled(env)
    assert subprocess.run([env / "bin/link"], capture_output=True, text=True).stdout == "hello\n" and (env / "bin/link").is_symlink()
    assert [p.name for p in env.parent.iterdir()] == ["venv"]


def test_an_interruption_or_a_bad_copy_leaves_the_old_one(env, monkeypatch):
    half = env.parent / ".venv.compact"
    half.mkdir()
    (half / "lib.dylib").write_bytes(b"half")
    real = subprocess.run

    def spoiled(*a, **k):
        r = real(*a, **k)
        (half / "bin/tool").write_text("something else")
        return r

    monkeypatch.setattr(subprocess, "run", spoiled)
    assert fetching.compact(env) == 0 and not half.exists() and "hello" in (env / "bin/tool").read_text()


def test_a_failed_swap_loses_nothing(env, monkeypatch):
    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(fetching, "_swap", full)
    assert fetching.compact(env) == 0 and (env / "lib.dylib").stat().st_size == 4_400_000 and not (env.parent / ".venv.compact").exists()
    assert not fetching.settled(env)            # it can be tried again


def test_only_what_is_in_its_own_home_is_changed(tmp_path, tmp_path_factory, monkeypatch):
    """Another folder from PLAK_MODELS, or a link at any height: someone else may be using what is in there."""
    other = tmp_path_factory.mktemp("someone else")
    data = bytes(4_000_000)
    for place in (tmp_path / "models/media/a", other / "media/a"):
        place.parent.mkdir(parents=True)
        place.write_bytes(data)
    (tmp_path / "linked").symlink_to(other)
    (tmp_path / "models/one").symlink_to(other / "media/a")
    monkeypatch.setattr(paths, "models_dir", lambda: other)
    for path in (other / "media/a", tmp_path / "linked/media/a", tmp_path / "models/one", tmp_path / "models/../linked/media/a", tmp_path.parent):
        assert not paths.ours(path) and fetching.compact(path) == 0
    assert not squeezed(other / "media/a") and [f.name for f in (other / "media").iterdir()] == ["a"]
    assert paths.ours(tmp_path / "models/not yet there") and fetching.compact(tmp_path / "models/media/a") > 3_000_000
    monkeypatch.setenv("PLAK_HOME", str(tmp_path / "linked"))       # the home itself may be behind a link: it is still Plak's
    assert paths.ours(tmp_path / "linked/media/a")
