"""Audio in FLAC: what comes back is what went in, whatever the format on disk, and the move from the old format loses nothing."""
import errno
import os
import subprocess
import sys
import time

import numpy as np
import pytest

from plak.core import assets, compact, files, paths, pulizia, saved
from plak.core import store as store_module
from plak.core.store import renders_dir
from test_core_support import *  # noqa: F403
from test_core_support import SR, clip, sine, song

DAYS = 86400


def noise(seconds=1.0, amp=0.3, seed=1) -> np.ndarray:
    return (np.random.default_rng(seed).standard_normal((round(seconds * SR), 2)) * amp).astype(np.float32)


def bare(folder, asset_id):
    """Rewrites an asset the way Plak did until December 2026, under all the names it has."""
    flac = folder / f"{asset_id}.flac"
    ino, data = flac.stat().st_ino, assets.read_pcm(folder, asset_id)
    names = [p for p in paths.home().rglob(flac.name) if p.stat().st_ino == ino]
    first = names[0].with_suffix(".f32")
    data.tofile(first)
    for n in names:
        if n != names[0]:
            os.link(first, n.with_suffix(".f32"))
        n.unlink()
    return data


def kinds(store_folder):
    return sorted(p.suffix for p in store_folder.iterdir() if p.suffix in assets.AUDIO)


def closed(store):
    store.flush()
    for e in store._entries.values():
        e.dead = True
    store._entries.clear()


# --- the format -------------------------------------------------------------------------

@pytest.mark.parametrize("top", [0.0, 1e-4, 0.5, 1.0, 1.26, 2.0, 7.9])
def test_nothing_is_clipped(tmp_path, top):
    a = noise(1.5)
    a *= top / np.abs(a).max()
    a[7, 0], a[8, 1] = top, -top
    made = assets.write_asset(tmp_path, "ast_a", a)
    back = assets.read_pcm(tmp_path, "ast_a")
    step = (1 if top == 1 else 2.0 ** max(-12, np.frexp(top)[1])) / 2 ** 23       # of 24 bits, on this peak
    assert back.shape == a.shape and made.frames == len(a)
    assert np.abs(back - a).max() <= (step if top == 1 else step / 2)
    assert abs(back[7, 0] - top) <= step and back[8, 1] == pytest.approx(-top, abs=step / 2)


@pytest.mark.parametrize("frames", [0, 1, 17, 4096, 65536, 65537])
def test_any_length(tmp_path, frames):
    a = noise(2, 0.1)[:frames]
    assets.write_asset(tmp_path, "ast_a", a)
    assert assets.exists(tmp_path, "ast_a")
    assert np.abs(assets.read_pcm(tmp_path, "ast_a") - a).max(initial=0) <= 2 ** -24 and len(assets.read_pcm(tmp_path, "ast_a")) == frames


def test_a_stretch_is_the_same_stretch_of_the_whole(tmp_path):
    assets.write_asset(tmp_path, "ast_a", noise(4, 0.6))
    whole = assets.read_pcm(tmp_path, "ast_a")
    rng = np.random.default_rng(3)
    with assets.Shelf(lambda _: tmp_path) as shelf:
        for start, n in zip(rng.integers(0, len(whole) + 10, 60), rng.integers(0, 90_000, 60)):
            want = whole[start:start + n]
            assert np.array_equal(assets.read_pcm(tmp_path, "ast_a", start, n), want)
            assert np.array_equal(shelf.read("ast_a", int(start), int(n)), want)


def test_a_shelf_keeps_few_files_open(tmp_path, monkeypatch):
    monkeypatch.setattr(assets.Shelf, "OPEN", 3)
    monkeypatch.setattr(assets.Shelf, "BLOCKS", 4)
    all_ = {f"ast_{i}": noise(1, seed=i) for i in range(8)}
    for k, a in all_.items():
        assets.write_asset(tmp_path, k, a)
    with assets.Shelf(lambda _: tmp_path) as shelf:
        for at in range(0, SR, 8192):
            for k, a in all_.items():
                assert np.abs(shelf.read(k, at, 8192) - a[at:at + 8192]).max() <= 2 ** -23
            assert len(shelf._open) <= 3 and len(shelf._blocks) <= 4


def test_a_full_disk_is_said_and_leaves_nothing(tmp_path, monkeypatch):
    real = open

    class Full:
        def __init__(self, *a, **k):
            self.f = real(*a, **k)
            self.seek, self.tell, self.read, self.readinto, self.flush, self.fileno = (getattr(self.f, n) for n in ("seek", "tell", "read", "readinto", "flush", "fileno"))

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.f.close()

        def write(self, data):
            if self.f.tell() > 50_000:
                raise OSError(errno.ENOSPC, "No space left on device")
            return self.f.write(data)

    monkeypatch.setattr(assets, "open", Full, raising=False)
    with pytest.raises(OSError) as e:
        assets.write_asset(tmp_path, "ast_a", noise(3))
    assert e.value.errno == errno.ENOSPC and list(tmp_path.iterdir()) == []


# --- from the old format to the new ---------------------------------------------------------

def test_old_audio_is_read_as_it_was(store):
    p = song(store)
    voice, folder = clip(p, "voce").asset_id, store.asset_folder(p.id)
    data = bare(folder, voice)
    assert kinds(folder) == [".f32", ".flac"] and np.array_equal(store.read_asset(p.id, voice), data)
    assert np.array_equal(store.read_asset(p.id, voice, 100, 50), data[100:150])


def test_one_audio_with_many_names_is_converted_once(store, fake):
    p = song(store)
    store.renderer.wait(p.id, 5)
    fork, voice = store.fork(p.id), clip(p, "voce").asset_id
    keep = saved.save(p.id, "voce", store=store)["id"]
    render = clip(store.get(p.id), "piano").render_asset_id
    for a in (voice, clip(p, "batt").asset_id, render):
        bare(store.asset_folder(p.id), a)
    before, wrote = store.read_asset(p.id, voice).copy(), []
    old = (store.asset_folder(p.id) / f"{voice}.f32").stat().st_mtime_ns
    assert sorted(map(len, compact.pending())) == [2, 3, 3]
    real = assets.encode
    assets.encode = lambda path, *a, **k: wrote.append(path) or real(path, *a, **k)
    try:
        freed, again = compact.run()
    finally:
        assets.encode = real
    assert freed > 0 and not again and len(wrote) == 3 and compact.pending() == []
    names = [f / f"{voice}.flac" for f in (store.asset_folder(p.id), store.asset_folder(fork.id), saved.folder() / keep / "assets")]
    assert len({n.stat().st_ino for n in names}) == 1 and names[0].stat().st_nlink == 3 and names[0].stat().st_mtime_ns == old
    assert (renders_dir() / f"{render}.flac").stat().st_nlink == 3
    assert not list(paths.home().rglob("*.f32")) and not list(paths.home().rglob("*.tmp"))
    assert np.array_equal(store.read_asset(fork.id, voice), before)
    store.delete(p.id)
    assert np.array_equal(store.read_asset(fork.id, voice), before) and store.restore(p.id).id == p.id


@pytest.mark.parametrize("after", range(6))
def test_stopped_between_one_name_and_the_next(store, monkeypatch, after):
    """The process dies after `after` links or removals: whatever is there is whole, and the next pass finishes without a second copy."""
    p = song(store)
    ids = [p.id, store.duplicate(p.id).id, store.duplicate(p.id).id]
    voice = clip(p, "voce").asset_id
    data, left = bare(store.asset_folder(p.id), voice), [after]

    def dies(real):
        def f(*a, **k):
            if str(a[0]).endswith(".tmp") and real is unlink:
                return real(*a, **k)
            if left[0] == 0:
                raise KeyboardInterrupt
            left[0] -= 1
            return real(*a, **k)
        return f

    unlink = type(paths.home()).unlink
    with monkeypatch.context() as m:
        m.setattr(os, "link", dies(os.link))
        m.setattr(type(paths.home()), "unlink", dies(unlink))
        with pytest.raises(KeyboardInterrupt):
            compact.run()
    for i in ids:
        assert np.array_equal(store.read_asset(i, voice), data)
    assert compact.run()[1] is False
    flacs = [store.asset_folder(i) / f"{voice}.flac" for i in ids]
    assert len({f.stat().st_ino for f in flacs}) == 1 and not list(paths.home().rglob("*.f32"))
    assert all(np.array_equal(store.read_asset(i, voice), data) for i in ids)


def test_killed_while_writing(store, home):
    """kill -9 for real, in the middle of the encoding."""
    p = store.create("Lungo")
    a = store.add_asset(p.id, noise(240)).id
    data = bare(store.asset_folder(p.id), a)
    child = subprocess.Popen([sys.executable, "-c", "from plak.core import compact; print('go', flush=True); compact.run()"], stdout=subprocess.PIPE, env={**os.environ, "PLAK_HOME": str(home)})
    child.stdout.readline()
    folder, end = store.asset_folder(p.id), time.time() + 20
    while not list(folder.glob(".*.tmp")) and time.time() < end:
        time.sleep(0.002)
    child.kill()
    child.wait()
    half = list(folder.glob(".*.tmp"))
    assert len(half) == 1 and kinds(folder) == [".f32"] and np.array_equal(store.read_asset(p.id, a), data)
    os.utime(half[0], (1, 1))
    pulizia.giro(store)
    assert not half[0].exists() and compact.run()[0] > 0
    assert kinds(folder) == [".flac"] and np.array_equal(store.read_asset(p.id, a), data)


def test_what_does_not_match_stays_as_it_is(store, monkeypatch):
    p = song(store)
    voice, folder = clip(p, "voce").asset_id, store.asset_folder(p.id)
    data, real = bare(folder, voice), assets.encode
    monkeypatch.setattr(compact, "_kept", set())
    monkeypatch.setattr(assets, "encode", lambda path, a, **k: real(path, a * np.float32(0.999), **k))
    assert compact.run() == (0, False) and kinds(folder) == [".f32", ".flac"]
    assert np.array_equal(store.read_asset(p.id, voice), data) and compact.pending() == [] and not list(folder.glob(".*.tmp"))


def test_no_room_or_an_error_while_writing(store, monkeypatch):
    p = song(store)
    voice, folder = clip(p, "voce").asset_id, store.asset_folder(p.id)
    bare(folder, voice)
    with monkeypatch.context() as m:
        m.setattr(compact, "ROOM", 1 << 60)
        assert compact.run() == (0, False) and kinds(folder) == [".f32", ".flac"]
    with monkeypatch.context() as m:
        m.setattr(assets, "encode", lambda path, *a, **k: path.write_bytes(b"half") and (_ for _ in ()).throw(OSError(errno.ENOSPC, "full")))
        assert compact.run() == (0, False) and kinds(folder) == [".f32", ".flac"] and not list(folder.glob(".*.tmp"))
    assert compact.run()[0] > 0 and kinds(folder) == [".flac", ".flac"]     # and it is not given up for good


def test_it_gives_way(store):
    p = song(store)
    voice, folder = clip(p, "voce").asset_id, store.asset_folder(p.id)
    bare(folder, voice)
    asked = []
    freed, again = compact.run(lambda: asked.append(1) or len(asked) > 3)       # in the middle of the file
    assert (freed, again) == (0, True) and kinds(folder) == [".f32", ".flac"] and not list(folder.glob(".*.tmp"))


def test_a_name_that_cannot_be_seen_is_respected(store, tmp_path):
    p = song(store)
    voice, folder = clip(p, "voce").asset_id, store.asset_folder(p.id)
    bare(folder, voice)
    os.link(folder / f"{voice}.f32", tmp_path / "altrove.f32")
    assert compact.pending() == []


def test_a_fork_during_the_conversion(store, monkeypatch):
    p = song(store)
    voice = clip(p, "voce").asset_id
    data, real, made = bare(store.asset_folder(p.id), voice), assets.encode, []
    monkeypatch.setattr(assets, "encode", lambda *a, **k: (real(*a, **k), made or made.append(store.fork(p.id).id)))
    assert compact.run()[1] is True                 # one more name than expected: next time
    compact.run()
    flacs = [store.asset_folder(i) / f"{voice}.flac" for i in (p.id, made[0])]
    assert len({f.stat().st_ino for f in flacs}) == 1 and np.array_equal(store.read_asset(made[0], voice), data)


# --- projects left alone -----------------------------------------------------------------------

@pytest.fixture
def played(monkeypatch):
    from plak.instruments import catalog

    monkeypatch.setattr(catalog, "installato", lambda i: True)


def idle(store, *ids, days=5):
    closed(store)
    t = time.time() - days * DAYS
    for i in ids:
        folder = store.asset_folder(i).parent
        for f in (*renders_dir().iterdir(), folder):
            os.utime(f, (t, t))


def test_an_idle_project_gives_its_renders_and_takes_them_back(store, fake, played):
    p = song(store)
    store.renderer.wait(p.id, 5)
    folder, render = store.asset_folder(p.id), clip(store.get(p.id), "piano").render_asset_id
    before, seen = store.read_asset(p.id, render).copy(), store.get(p.id)
    idle(store, p.id, days=2)
    assert "rese dei progetti fermi" not in pulizia.giro(store) and assets.exists(folder, render)
    idle(store, p.id)
    told = pulizia.giro(store, conta=True)
    assert sum(told.values()) > 0 and assets.exists(folder, render)
    assert pulizia.giro(store) == told
    assert not assets.exists(folder, render) and not assets.exists(renders_dir(), render)
    assert (folder / f"{render}.peaks").exists() and store.asset_path(p.id, render, ".peaks").exists()     # it still has its shape
    assert assets.exists(folder, clip(p, "voce").asset_id) and assets.exists(folder, clip(p, "batt").asset_id)
    made = len(fake.calls)
    assert render in store.awaited(p.id) and store.renderer.wait(p.id, 5) and len(fake.calls) == made + 1
    assert store.get(p.id).tracks == seen.tracks and np.array_equal(store.read_asset(p.id, render), before)
    assert "rese dei progetti fermi" not in pulizia.giro(store, conta=True)       # opened: in use again


def test_what_would_not_come_back_the_same_stays(store, fake, monkeypatch):
    from plak.instruments import catalog

    p = song(store)
    store.renderer.wait(p.id, 5)
    render = clip(store.get(p.id), "piano").render_asset_id
    idle(store, p.id)
    monkeypatch.setattr(catalog, "installato", lambda i: False)             # the instrument is gone
    pulizia.giro(store)
    assert assets.exists(store.asset_folder(p.id), render)
    monkeypatch.setattr(catalog, "installato", lambda i: True)
    monkeypatch.setattr("plak.core.rendering.RENDER_VERSION", 99)           # the instrument sounds different now
    pulizia.giro(store)
    assert assets.exists(store.asset_folder(p.id), render)


def test_stretched_audio_stays(store, fake, played):
    p = song(store)
    store.apply(p.id, [{"op": "project.setTempo", "bpm": 90}])
    store.renderer.wait(p.id, 5)
    voice, piano = (clip(store.get(p.id), t).render_asset_id for t in ("voce", "piano"))
    idle(store, p.id)
    pulizia.giro(store)
    folder = store.asset_folder(p.id)
    assert assets.exists(folder, voice) and not assets.exists(folder, piano)


def test_the_project_on_the_screen_is_not_idle(store, fake, played):
    p = song(store)
    store.renderer.wait(p.id, 5)
    render = clip(store.get(p.id), "piano").render_asset_id
    idle(store, p.id)
    store.watched = lambda: p.id
    pulizia.giro(store)
    assert assets.exists(store.asset_folder(p.id), render)


def test_an_idle_project_can_still_be_forked_saved_undone_and_restored(store, fake, played):
    p = song(store)
    store.renderer.wait(p.id, 5)
    store.apply(p.id, [{"op": "track.remove", "trackId": "voce"}])
    render = clip(store.get(p.id), "piano").render_asset_id
    keep = saved.save(p.id, "piano", store=store)["id"]
    old = time.time() - 9 * DAYS
    os.utime(saved.folder() / keep, (old, old))
    idle(store, p.id)
    pulizia.giro(store)
    assert not list(paths.home().rglob(f"{render}.flac"))
    fork = store.fork(p.id)
    assert store.renderer.wait(fork.id, 5) and assets.exists(store.asset_folder(fork.id), render)
    other = store.create("Altro").id
    made = saved.use(other, "copy", saved_id=keep, store=store)
    assert store.renderer.wait(other, 5) and clip(store.get(other), made["trackId"]).render_status == "ready"
    assert len(store.read_asset(p.id, clip(store.undo(p.id), "voce").asset_id))
    idle(store, p.id)
    pulizia.giro(store)
    store.delete(p.id)
    store.restore(p.id)
    assert store.renderer.wait(p.id, 5) and assets.exists(store.asset_folder(p.id), render)


def test_the_player_is_told_to_wait(home, played, monkeypatch):
    from fastapi.testclient import TestClient

    from plak import app as app_module
    from plak.core.renderer import Renderer

    store_module.store._entries.clear()
    run = FakeRender()  # noqa: F405
    with TestClient(app_module.create_app(port=4888, renderer=Renderer(store_module.store, run=run)), base_url="http://127.0.0.1:4888") as c:
        s = store_module.store
        p = song(s)
        s.renderer.wait(p.id, 5)
        render = clip(s.get(p.id), "piano").render_asset_id
        url = f"/api/projects/{p.id}/assets/{render}"
        before = c.get(f"{url}/pcm").content
        idle(s, p.id)
        pulizia.giro(s)
        run.gate.clear()
        assert c.get(f"{url}/pcm", headers={"Range": "bytes=0-7"}).status_code == 503 and c.get(f"{url}/peaks").status_code == 200
        run.gate.set()
        s.renderer.wait(p.id, 5)
        assert c.get(f"{url}/pcm").content == before
    store_module.store._entries.clear()


def test_a_small_disk_keeps_fewer_renders(store, monkeypatch):
    import shutil

    for i in range(4):
        assets.write_asset(renders_dir(), f"ast_r{i}", noise(1, seed=i))
        t = time.time() - (i + 2) * 3600
        os.utime(renders_dir() / f"ast_r{i}.flac", (t, t))
    size = (renders_dir() / "ast_r0.flac").stat().st_blocks * 512
    usage = shutil.disk_usage(renders_dir())
    monkeypatch.setattr(pulizia.shutil, "disk_usage", lambda _: usage._replace(free=int(2.5 * size * pulizia.QUOTA)))
    pulizia.giro(store)
    assert {f.stem for f in renders_dir().iterdir()} == {"ast_r0", "ast_r1"}


def test_the_conversion_waits_for_silence_and_then_finishes(store, monkeypatch):
    monkeypatch.setattr(pulizia, "QUIETE", 0.05)
    p = song(store)
    voice, folder, playing = clip(p, "voce").asset_id, store.asset_folder(p.id), [True]
    bare(folder, voice)
    care = pulizia.Pulizia(store, lambda: False, lambda: playing[0])
    try:
        care.avvia()
        time.sleep(0.3)
        assert kinds(folder) == [".f32", ".flac"]
        playing[0] = False
        end = time.time() + 5
        while kinds(folder) != [".flac", ".flac"] and time.time() < end:
            time.sleep(0.02)
        time.sleep(0.1)
        assert kinds(folder) == [".flac", ".flac"] and care._timer.interval == pulizia.RIPOSO        # nothing left: no hurry
    finally:
        care.ferma()


# --- never on the songs of whoever uses this Mac -------------------------------------------------

@pytest.fixture
def lived_in(store, monkeypatch, tmp_path):
    """A home that is not temporary, with an old audio in it: here the temporary folder is somewhere else."""
    p = song(store)
    voice, folder = clip(p, "voce").asset_id, store.asset_folder(p.id)
    bare(folder, voice)
    os.utime(folder.parent, (1, 1))
    closed(store)
    real = compact.Path
    monkeypatch.setattr(compact.tempfile, "gettempdir", lambda: str(tmp_path / "altrove"))
    monkeypatch.setattr(compact, "Path", type("P", (real,), {"home": classmethod(lambda c: real(tmp_path / "utente"))}))
    return folder


def usual(tmp_path, home):
    """The usual place leads to this home."""
    (tmp_path / "utente/Library/Application Support").mkdir(parents=True)
    (tmp_path / "utente/Library/Application Support/Plak").symlink_to(home)


@pytest.mark.parametrize("serving,where,yes", [(None, "usual", False), (4981, "usual", False), (4888, "usual", True), (None, "other", False), (4981, "other", True)])
def test_only_the_real_daemon_works_on_a_real_home(store, lived_in, home, tmp_path, monkeypatch, serving, where, yes):
    if where == "usual":
        usual(tmp_path, home)
    monkeypatch.setattr(compact, "serving", serving)
    assert compact.allowed() is yes
    if not yes:
        with pytest.raises(PermissionError):
            compact.convert(compact.pending()[0])
    assert (compact.run()[0] > 0) is yes and kinds(lived_in) == ([".flac", ".flac"] if yes else [".f32", ".flac"])


def test_a_trial_server_does_nothing_by_itself(store, lived_in, monkeypatch):
    made = []
    monkeypatch.setattr(pulizia, "giro", lambda *a, **k: made.append(1) or {})
    monkeypatch.setattr(pulizia, "QUIETE", 0.01)
    monkeypatch.setattr(store, "rest", lambda *a, **k: made.append(2) or [])
    care = pulizia.Pulizia(store, lambda: False)
    try:
        care.avvia()
        care.fra_poco()
        time.sleep(0.2)
        assert made == [] and kinds(lived_in) == [".f32", ".flac"]
    finally:
        care.ferma()


@pytest.mark.parametrize("name", ["projects", "salvati", "cache", "cache/renders"])
def test_nothing_is_converted_if_a_folder_is_a_link(store, home, tmp_path, name):
    p = song(store)
    keep = saved.save(p.id, "voce", store=store)["id"]
    renders_dir()
    for f in (store.asset_folder(p.id), saved.folder() / keep / "assets"):
        assert f.is_dir()
    bare(store.asset_folder(p.id), clip(p, "voce").asset_id)
    names = compact.pending()[0]
    (home / name).rename(tmp_path / "fuori")
    (home / name).symlink_to(tmp_path / "fuori")
    before = sorted((str(f), f.stat().st_ino) for f in tmp_path.rglob("*") if f.is_file())
    assert compact.pending() == [] and compact.run() == (0, False)
    with pytest.raises(PermissionError):
        compact.convert(names)
    assert sorted((str(f), f.stat().st_ino) for f in tmp_path.rglob("*") if f.is_file()) == before


def test_the_tests_never_use_the_real_home():
    from pathlib import Path

    assert compact.allowed() and compact.serving is None
    assert not paths.home().resolve().is_relative_to((Path.home() / "Library").resolve())
