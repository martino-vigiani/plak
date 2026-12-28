"""Models from “Disk space”: what is there, how far a download is, removing one. Always in a home of their own: here things are deleted."""
import hashlib
import os
import time

import pytest
from fastapi.testclient import TestClient

from plak import downloads
from plak.app import create_app
from plak.core import fetching, paths, pulizia
from plak.core.errors import PlakError
from plak.core.store import store
from plak.media import separation, weights


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    monkeypatch.delenv("PLAK_MODELS", raising=False)
    monkeypatch.setenv("PLAK_LANG", "en")
    pulizia.cambiati()
    return tmp_path


@pytest.fixture
def client(home):
    with TestClient(create_app(), base_url="http://127.0.0.1:4888") as c:
        yield c


def one(ident):
    return next((m for m in downloads.listing() if m["id"] == ident), None)


def put(path, size):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def test_nothing_yet(home):
    every = downloads.listing()
    assert [m["id"] for m in every] == ["6stem", "mega", "analysis", "drums", "notes", "lyrics", "neural"]
    assert [m["id"] for m in every if m["optional"]] == ["neural"]
    assert all(m["state"] == "missing" and not m["removable"] and not m["got"] and m["download"] > 1e8 for m in every)


def test_what_is_there_can_be_removed_alone(home):
    put(separation.convertito("6stem"), 300_000)
    drums = put(separation.convertito("drums"), 200_000)
    here = one("6stem")
    assert here["state"] == "ready" and here["removable"] and here["size"] == pytest.approx(300_000, rel=0.05)
    assert downloads.remove("6stem") == here["size"] and one("6stem")["state"] == "missing"
    assert drums.exists() and one("drums")["state"] == "ready"
    assert weights.cartella().is_dir()


def test_an_interrupted_download_says_where_it_stopped(home):
    put(weights.cartella() / (separation.MODELLI["mega"].file + ".part"), 400_000)
    now = one("mega")
    assert now["state"] == "missing" and now["got"] == 400_000 and now["removable"]


def test_a_shared_folder_is_never_touched(home, tmp_path_factory, monkeypatch):
    other = tmp_path_factory.mktemp("shared")
    monkeypatch.setenv("PLAK_MODELS", str(other))
    kept = put(separation.convertito("6stem"), 1000)
    assert one("6stem")["state"] == "ready" and not one("6stem")["removable"]
    with pytest.raises(PlakError, match="shared"):
        downloads.remove("6stem")
    monkeypatch.delenv("PLAK_MODELS")
    os.symlink(other, home / "models")
    with pytest.raises(PlakError, match="shared"):
        downloads.remove("6stem")
    assert kept.exists()


def test_progress_is_seen_whoever_asked(home, monkeypatch):
    """The same numbers for an import and for a download started by hand."""
    seen = []

    def download(files, what, progress, cancelled, tell):
        tell(320, 700)
        seen.append(one("6stem"))
        with pytest.raises(PlakError, match="downloading"):
            downloads.remove("6stem")
        put(weights.cartella() / files[0].file, 10)

    monkeypatch.setattr(weights, "scarica_tutti", download)
    monkeypatch.setattr(separation._processo, "chiama", lambda what, args, *_: put(separation.convertito("6stem"), 10))
    separation.prepara("6stem")
    assert seen[0]["state"] == "arriving" and (seen[0]["got"], seen[0]["total"]) == (320, 700)
    assert fetching.now("6stem") is None and one("6stem")["state"] == "ready"


def test_job_and_removal_over_http(client, monkeypatch):
    go = []

    def prepare(model, progress, cancelled):
        with fetching.fetching(model) as tell:
            tell(1, 2)
            progress(0.5, "half")
            while not go and not cancelled():
                time.sleep(0.01)
            put(separation.convertito(model), 5000)

    monkeypatch.setattr(separation, "prepara", prepare)
    job = client.post("/api/jobs", json={"type": "models.get", "params": {"model": "drums"}}).json()["id"]
    for _ in range(500):
        if client.get("/api/models").json()[3]["state"] == "arriving":
            break
        time.sleep(0.01)
    assert client.delete("/api/models/drums").status_code == 400      # a job is running
    go.append(1)
    assert client.app.state.jobs.wait(job).status == "done"
    assert client.get("/api/models").json()[3]["state"] == "ready"
    assert client.delete("/api/models/drums").json()["freed"] >= 5000
    assert client.delete("/api/models/nope").status_code == 404


def test_transcription_download_counts_mb(home, monkeypatch, tmp_path_factory):
    from plak.music import transcribe_env

    source = tmp_path_factory.mktemp("site") / "model"
    source.write_bytes(os.urandom(25_000_000))
    said, told = [], []
    target = paths.models_dir() / "transcribe/model"
    transcribe_env._download(source.as_uri(), target, hashlib.sha256(source.read_bytes()).hexdigest(), "the lyrics model",
                             lambda v, m=None: said.append((v, m)), None, lambda got, total: told.append((got, total)))
    words = list(dict.fromkeys(m for _, m in said if m))
    assert target.stat().st_size == 25_000_000 and told[-1] == (25_000_000, 25_000_000) and said[-1][0] == 1
    assert words[-1] == "Download: the lyrics model, first time only: 25 of 25 MB" and len(words) <= 5


def test_emptying_the_trash_leaves_the_rest(client):
    keep, gone = (client.post("/api/projects", json={"name": n}).json()["id"] for n in "AB")
    client.delete(f"/api/projects/{gone}")
    trash = paths.projects_dir() / ".trash"
    foreign = put(trash / "thesis/chapter.txt", 10)
    assert (trash / gone).exists()
    assert client.delete("/api/disk/trash").json()["freed"] > 0
    assert not (trash / gone).exists() and foreign.exists() and store.get(keep).name == "A"


# --- who installed an earlier version -----------------------------------------------------------

@pytest.fixture
def earlier(home, monkeypatch):
    from plak.media import analysis

    monkeypatch.setattr(downloads, "_gave_up", False)
    old, new = put(analysis._file("f16"), 2_000_000), analysis._file("q8")
    asked = []

    def convert(what, args, *_):
        asked.append(args["fonte"])
        assert args["cartella"] == str(old) and old.exists()
        put(new, 1_000_000)

    monkeypatch.setattr(analysis._processo, "chiama", convert)
    return old, new, asked


def test_earlier_weights_are_renewed_when_nobody_waits(earlier):
    from plak.media import analysis

    old, new, asked = earlier
    assert analysis.convertito() == old and one("analysis")["state"] == "ready"
    assert downloads.renew(lambda: True) and old.exists() and not asked       # somebody works or listens: later
    assert not downloads.renew(lambda: False)
    assert asked == ["f16"] and new.exists() and not old.exists() and analysis.convertito() == new
    assert not downloads.to_renew() and not downloads.renew(lambda: False) and len(asked) == 1


def test_a_renewal_that_fails_loses_nothing_and_does_not_insist(earlier, monkeypatch):
    from plak.media import analysis

    old, new, asked = earlier

    def full(*_):
        asked.append(1)
        raise OSError("disk full")

    monkeypatch.setattr(analysis._processo, "chiama", full)
    assert not downloads.renew(lambda: False) and not downloads.renew(lambda: False)
    assert len(asked) == 1 and old.exists() and analysis.convertito() == old


def test_a_renewal_yields_to_an_analysis_and_to_a_stop_in_the_middle(earlier):
    from plak.media import analysis

    old, new, asked = earlier
    with analysis._pesi:
        analysis.rinnova()
    assert not asked and old.exists()
    put(new, 1_000_000)             # stopped after writing the new one and before removing the old one
    analysis.rinnova()
    assert not asked and new.exists() and not old.exists()


def test_the_round_comes_back_only_if_something_is_left(home, monkeypatch):
    left, again = [True, False], []
    p = pulizia.Pulizia(store, lambda: False, lambda: left.pop(0))
    try:
        monkeypatch.setattr(p, "fra_poco", lambda: again.append(1))
        p._passa()
        p._passa()
        assert len(again) == 1 and not left
    finally:
        p.ferma()


def test_somebody_elses_folder_is_read_as_it_is(home, tmp_path_factory, monkeypatch):
    """The tests themselves read the models of whoever runs them."""
    from plak.media import analysis
    from plak.neural import install

    other = tmp_path_factory.mktemp("models")
    monkeypatch.setenv("PLAK_MODELS", str(other))
    monkeypatch.setattr(downloads, "_gave_up", False)
    put(analysis._file("f16"), 1000), put(separation.convertito("mega"), 5_000_000), put(other / "neural/venv/lib/big", 5_000_000)
    kept = [put(weights.posto(p), 10) for p in (weights.ROFORMER_SW, weights.ENCODER_8, install._MADE)]
    monkeypatch.setattr(analysis._processo, "chiama", lambda *_: pytest.fail("converted"))
    monkeypatch.setattr(install, "_packages", lambda *_: pytest.fail("installed"))
    before = {f: (f.stat().st_ino, f.stat().st_mtime_ns, f.stat().st_blocks) for f in other.rglob("*") if f.is_file()}
    downloads.renew(lambda: False)
    analysis.rinnova()
    fetching.compact(separation.convertito("mega")), fetching.compact(other / "neural/venv")
    weights.butta((weights.ROFORMER_SW, weights.ENCODER_8, install._MADE))
    with pytest.raises(PlakError, match="outside"):
        install.prepare()
    assert analysis.convertito() == analysis._file("f16") and all(f.exists() for f in kept)
    assert before == {f: (f.stat().st_ino, f.stat().st_mtime_ns, f.stat().st_blocks) for f in other.rglob("*") if f.is_file()}
