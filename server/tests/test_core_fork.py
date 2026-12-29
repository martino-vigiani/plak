"""Varianti: da qui, da un punto dello storico, spostando modifiche già fatte."""
import json

import pytest

from plak.core import events, history
from plak.core.errors import OpError
from plak.core.store import Store
from test_core_support import *  # noqa: F403
from test_core_support import sine


def gain(store, p, db, **kw):
    return store.apply(p.id, [{"op": "track.update", "trackId": p.tracks[0].id, "patch": {"gainDb": db}}], label=f"Volume {db}", **kw)


def level(store, pid):
    return store.get(pid).tracks[0].gain_db


@pytest.fixture
def piece(store):
    p = store.create("Brano")
    a = store.add_asset(p.id, sine(220, 1.0, 0.3))
    store.apply(p.id, [{"op": "track.add", "track": {"name": "Voce", "kind": "audio", "clips": [{"start": 0, "duration": 1, "assetId": a.id}]}}], record=False)
    return store.get(p.id)


def labels(store, pid):
    return [(h["label"], h["undone"]) for h in store.history(pid)]


def test_da_adesso_e_da_un_punto(store, piece):
    gain(store, piece, -1), gain(store, piece, -2), gain(store, piece, -3)
    before = store.get_json(piece.id)
    now = store.fork(piece.id)
    first = store.history(piece.id)[0]["revision"]
    then = store.fork(piece.id, revision=first, name="Piano")
    start = store.fork(piece.id, revision=0)
    assert [level(store, x.id) for x in (now, then, start)] == [-3, -1, 0]
    assert (now.name, then.name, start.name) == ("Variante 1", "Piano", "Variante 2")
    assert store.get_json(piece.id) == before and labels(store, now.id) == []
    assert then.parent.id == piece.id and then.parent.revision == first and then.parent.label == "Volume -1" and then.parent.song == "Brano"
    assert start.parent.revision == 0
    # audio e suono ci sono anche se la madre sparisce
    store.delete(piece.id)
    asset = now.tracks[0].clips[0].asset_id
    assert store.asset_info(now.id, asset).duration == pytest.approx(1)
    gain(store, now, -9)
    assert level(store, now.id) == -9 and level(store, then.id) == -1


def test_sposta_l_ultima_modifica(store, piece):
    gain(store, piece, -1), gain(store, piece, -2)
    v = store.fork(piece.id, move=True)
    assert v.name == "Volume -2" and level(store, v.id) == -2 and level(store, piece.id) == -1
    assert v.parent.label == "Volume -1"
    assert labels(store, v.id) == [("Volume -2", False)] and labels(store, piece.id) == [("Volume -1", False), ("Volume -2", True)]
    # nella variante si torna al punto di partenza, e non oltre
    store.undo(v.id)
    assert level(store, v.id) == -1
    with pytest.raises(OpError):
        store.undo(v.id)
    store.redo(v.id)
    # la strada di partenza la può riavere
    store.redo(piece.id)
    assert level(store, piece.id) == -2


def test_sposta_da_un_punto_in_poi_e_rilegge_dal_disco(store, piece):
    for db in (-1, -2, -3, -4):
        gain(store, piece, db)
    second = store.history(piece.id)[1]["revision"]
    v = store.fork(piece.id, revision=second, move=True, author="claude")
    assert v.name == "Variante 1" and level(store, v.id) == -4 and level(store, piece.id) == -1
    fresh = Store()
    assert labels(fresh, piece.id) == [("Volume -1", False), ("Volume -2", True), ("Volume -3", True), ("Volume -4", True)]
    assert [x for x, _ in labels(fresh, v.id)] == ["Volume -2", "Volume -3", "Volume -4"]
    for _ in range(3):
        fresh.undo(v.id)
    assert level(fresh, v.id) == -1
    gain(fresh, piece, 5)
    assert labels(fresh, piece.id) == [("Volume -1", False), ("Volume 5", False)]


def test_sposta_una_modifica_annullata(store, piece):
    gain(store, piece, -1), gain(store, piece, -2), gain(store, piece, -3)
    store.undo(piece.id), store.undo(piece.id)
    two, three = (h["revision"] for h in store.history(piece.id)[1:])
    revision = store.get(piece.id).revision
    v = store.fork(piece.id, revision=two, move=True)
    assert level(store, v.id) == -2 and level(store, piece.id) == -1 and store.get(piece.id).revision == revision
    with pytest.raises(OpError):
        store.fork(piece.id, revision=three, move=True)
    assert level(store, store.fork(piece.id, revision=three).id) == -3


def test_errori_e_tutto_o_niente(store, piece, monkeypatch):
    with pytest.raises(OpError):
        store.fork(piece.id, move=True)
    with pytest.raises(OpError):
        store.fork(piece.id, revision=999)
    gain(store, piece, -1)
    count = len(store.list_projects())

    def full(path, value, **kw):
        assert path.parent.name == piece.id
        raise OSError("disco pieno")

    with monkeypatch.context() as only_here, pytest.raises(OSError):  # non `undo()`: toglierebbe anche la casa di prova
        only_here.setattr(history, "append_line", full)
        store.fork(piece.id, move=True)
    assert len(store.list_projects()) == count and level(store, piece.id) == -1 and labels(store, piece.id) == [("Volume -1", False)]


def test_albero_famiglia_e_madre_eliminata(store, piece):
    gain(store, piece, -1)
    a = store.fork(piece.id, name="A")
    gain(store, a, -5)
    b = store.fork(a.id, name="B")
    other = store.create("Altro")
    for start in (piece.id, a.id, b.id):
        assert [x["name"] for x in store.tree(start)] == ["Brano", "A", "B"]
    tree = {x["name"]: x for x in store.tree(b.id)}
    assert tree["B"]["parent"]["id"] == a.id and tree["B"]["parent"]["song"] == "Brano" and tree["A"]["steps"][0]["label"] == "Volume -5"
    assert [x["name"] for x in store.tree(other.id)] == ["Altro"]
    assert store.duplicate(a.id).parent is None
    store.delete(piece.id)
    assert [x["name"] for x in store.tree(b.id)] == ["A", "B"]
    store.restore(piece.id)
    assert [x["name"] for x in store.tree(b.id)] == ["Brano", "A", "B"]


def test_annullare_nella_variante_non_tocca_il_legame(store, piece):
    v = store.fork(piece.id)
    store.apply(v.id, [{"op": "project.update", "patch": {"name": "Notte"}}], label="Nome")
    store.undo(v.id)
    assert store.get(v.id).parent.id == piece.id
    with pytest.raises(OpError):
        store.apply(v.id, [{"op": "project.update", "patch": {"parent": None}}])


def test_eventi(store, piece):
    gain(store, piece, -1)
    seen = []
    stop = events.subscribe(seen.append)
    try:
        store.fork(piece.id, move=True)
    finally:
        stop()
    moved = next(m for m in seen if m["type"] == "project")
    assert moved["travel"] and moved["label"] == "Spostato in «Volume -1»" and json.loads(moved["_json"])["travel"]
    assert any(m["type"] == "projects" for m in seen)


def test_a_remix_knows_its_songs(store):
    def song(name, hz, url=None):
        p = store.create(name)
        a = store.add_asset(p.id, sine(hz, 0.5, 0.3))
        store.apply(p.id, [{"op": "track.add", "track": {"name": "Voice", "kind": "audio", "clips": [{"start": 0, "duration": 0.5, "assetId": a.id}]}},
                           {"op": "project.update", "patch": {"source": {"url": url, "title": name}}}], record=False)
        return p.id, a.id

    from plak.core import assets

    (one, a), (two, b), (alone, _), (long, _) = song("First", 220), song("Second", 330), song("Loner", 440), song("Très long (live)", 550, "https://y/1")
    mix = store.create("Mix")
    for pid, i in ((one, a), (two, b)):
        assets.link(store.asset_path(pid, i).parent, store.asset_folder(mix.id), i)
    store.apply(mix.id, [{"op": "track.add", "track": {"name": "Voice", "kind": "audio", "origin": "remix", "clips": [{"start": 0, "duration": 0.5, "assetId": i}]}} for i in (a, b)], record=False)
    copy, by_hand, video = store.duplicate(mix.id), store.fork(alone, name="Loner x Tres long"), song("Loner x First", 660, "https://y/2")[0]
    said = {p["id"]: p for p in store.list_projects()}
    assert set(said[mix.id]["songs"]) == set(said[copy.id]["songs"]) == {one, two}
    assert said[by_hand.id]["songs"] == [long]             # made by hand: its name says it, and its own song is not a song used
    assert not any(said[i]["songs"] for i in (one, two, alone, long, video))
    assert "audio" not in said[one]
