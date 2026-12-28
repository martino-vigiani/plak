"""Le pulizie non escono mai dalla casa di Plak e non seguono i collegamenti."""
import os
import time

import pytest

from plak.core import files, paths, pulizia
from plak.core.errors import OpError
from plak.core.store import Store, renders_dir
from test_core_support import *  # noqa: F403
from test_core_support import song


def old(path):
    t = time.time() - 90 * 86400
    for p in [*(path.rglob("*") if path.is_dir() and not path.is_symlink() else ()), path]:     # non si finisce nel cestino prima di essere scritti
        os.utime(p, (t, t), follow_symlinks=False)


@pytest.fixture
def stranger(tmp_path):
    """Una cartella altrui, vecchia e con nomi che sembrano nostri."""
    folder = tmp_path / "altrui"
    (folder / "ast_vecchio").mkdir(parents=True)
    for name in ("ast_abc.f32", "ast_abc.json", "ast_vecchio/dentro.txt", ".ast_x.tmp"):
        (folder / name).write_bytes(b"x")
        old(folder / name)
    old(folder / "ast_vecchio")
    old(folder)
    yield folder
    left = sorted(str(f.relative_to(folder)) for f in folder.rglob("*"))
    assert left == [".ast_x.tmp", "ast_abc.f32", "ast_abc.json", "ast_vecchio", "ast_vecchio/dentro.txt"]


def test_assets_folder_that_is_a_link(store, stranger):
    p = store.create("A")
    folder = store.asset_folder(p.id)
    folder.rmdir()
    folder.symlink_to(stranger)
    Store().get(p.id)


def test_project_folder_that_is_a_link(store, stranger):
    p = store.create("A")
    inside = store.asset_folder(p.id).parent
    (stranger.parent / "vero").mkdir()
    for f in inside.iterdir():
        if f.is_file():
            f.rename(stranger.parent / "vero" / f.name)
    (inside / "assets").rmdir()
    inside.rmdir()
    (stranger.parent / "vero" / "assets").symlink_to(stranger)
    inside.symlink_to(stranger.parent / "vero")
    Store().get(p.id)


def test_link_inside_assets_is_not_followed(store, stranger):
    p = store.create("A")
    link = store.asset_folder(p.id) / "ast_link.f32"
    link.symlink_to(stranger / "ast_abc.f32")
    old(link)
    Store().get(p.id)


def test_trash_that_is_a_link_or_holds_links(store, stranger):
    p = store.create("A")
    store.delete(p.id)
    trash = files_trash()
    (trash / "ast_vecchio").symlink_to(stranger / "ast_vecchio")
    old(trash / "ast_vecchio")
    old(trash / p.id)
    pulizia.giro(store)
    assert not (trash / p.id).exists()  # quello che è nostro invece va via
    for f in trash.iterdir():
        f.unlink()
    trash.rmdir()
    trash.symlink_to(stranger)
    pulizia.giro(store)
    with pytest.raises(OpError, match="collegamento"):
        store.delete(store.create("B").id)


def files_trash():
    from plak.core import store as module
    return module.trash_dir()


def test_cache_that_is_a_link(store, stranger):
    renders_dir().rmdir()
    (paths.cache_dir() / "renders").symlink_to(stranger)
    pulizia.giro(store, tieni=0)


def test_deleting_twice_keeps_outside_files(store, stranger):
    p = store.create("A")
    trash = files_trash()
    trash.mkdir(exist_ok=True)
    (trash / p.id).symlink_to(stranger)
    store.delete(p.id)
    assert store.restore(p.id).name == "A"


def test_remove_refuses_outside(home, stranger):
    assert files.remove(stranger / "ast_abc.f32", paths.projects_dir()) is False
    assert files.remove(paths.projects_dir() / ".." / ".." / "altrui", paths.projects_dir()) is False
    assert files.remove(paths.projects_dir(), paths.projects_dir()) is False
    ours = paths.projects_dir() / "prj_x"
    (ours / "a").mkdir(parents=True)
    assert files.remove(ours, paths.projects_dir()) is True and not ours.exists()


def test_home_reached_through_a_link_still_works(tmp_path, monkeypatch):
    (tmp_path / "disco").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "disco")
    monkeypatch.setenv("PLAK_HOME", str(tmp_path / "link"))
    s = Store()
    p = s.create("A")
    s.delete(p.id)
    old(files_trash() / p.id)
    pulizia.giro(s)
    assert not (tmp_path / "disco/projects/.trash" / p.id).exists() and s.list_projects() == []
