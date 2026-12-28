"""Ogni regola: che cosa va via, che cosa resta. E ciò che non si tocca mai."""
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import _posixshmem
import pytest
from fastapi.testclient import TestClient

from plak import app as app_module
from plak.core import assets, events, files, jobs, paths, pulizia, saved
from plak.core import store as store_module
from plak.core.errors import PlakError
from plak.core.renderer import Renderer
from plak.core.models import Job, new_id
from plak.core.store import HIDDEN, Store, renders_dir
from plak.media.processo import scambio
from test_core_support import *  # noqa: F403
from test_core_support import FakeRender, clip, sine, song

ORA, GIORNO = 3600, 86400
RESA = "ast_r" + "0" * 23


@pytest.fixture(autouse=True)
def only_mtime(monkeypatch):
    """La data in cui un file è stato collegato non si può invecchiare: qui conta quella di scrittura."""
    monkeypatch.setattr(files, "changed", lambda path: path.lstat().st_mtime)


def put(path: Path, age: float = 0, size: int = 10) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return aged(path, age)


def aged(path: Path, age: float) -> Path:
    t = time.time() - age
    for p in ([*path.rglob("*"), path] if path.is_dir() else [path]):
        os.utime(p, (t, t), follow_symlinks=False)
    return path


# voce, percorso, età a cui va via
H = "0123456789abcdef"
RULES = [
    ("file di lavoro", f"cache/media-tmp/{H * 2}/in.f32", ORA), ("file di lavoro", f"cache/media-tmp/{H * 2}.f32", ORA),
    ("file di lavoro", "cache/attrezzo-a1_b2c3d/mio/codice.py", ORA), ("file di lavoro", "cache/neural-a1_b2c3d/0.npy", ORA),
    ("file di lavoro", "cache/trascrivi-a1_b2c3d/in.npy", ORA), ("file di lavoro", "cache/parole-a1_b2c3d/in.npy", ORA), ("file di lavoro", f"cache/export-job_{H[:10]}/mix.wav", ORA),
    ("file di lavoro", f"cache/export-{H}.wav", ORA), ("file di lavoro", f"projects/prova_{H[:10]}/assets/ast_a.f32", ORA), ("file di lavoro", f"projects/.trash/prova_{H[:10]}/project.json", ORA),
    ("scritture a metà", "cache/renders/.ast_r.f32.1-aa11bb.tmp", ORA), ("scritture a metà", "cache/previews/.x.wav.1-aa11bb.tmp", ORA), ("scritture a metà", "cache/instruments/tmpa1_b2c3d.dylib", ORA),
    ("scritture a metà", f"cache/transcribe/{H * 2}.1.part.npz", ORA), ("scritture a metà", "projects/prj_x/.project.json.1-aa11bb.tmp", ORA),
    ("scritture a metà", "projects/prj_x/assets/.ast_a.f32.1-aa11bb.tmp", ORA), ("scritture a metà", "agent/chat/prj_a.tmp", ORA), ("scritture a metà", "agent/testo-prj_a.tmp", ORA),
    ("scritture a metà", "agent/.quote.json.1-aa11bb.tmp", ORA), ("scritture a metà", "agent/richieste/.prj_a.json.1-aa11bb.tmp", ORA),
    ("scritture a metà", "salvati/sav_a/.salvato.json.1-aa11bb.tmp", ORA), ("scritture a metà", ".jobs.jsonl.1-aa11bb.tmp", ORA), ("scritture a metà", "attrezzi/mio/.attrezzo.py.1-aa11bb.tmp", ORA),
    ("file caricati", f"cache/uploads/{H}/brano.wav", ORA), ("biglietti per Claude", "agent/mcp-prj_a.json", GIORNO), ("biglietti per Claude", "agent/testo-prj_a.json", GIORNO),
    ("anteprime", "cache/instruments/anteprime/x.npy", ORA), ("cestino", "projects/.trash/prj_a/project.json", 7 * GIORNO),
    ("cestino", "salvati/.cestino/sav_a/salvato.json", 30 * GIORNO), ("cestino", "attrezzi/.cestino/mio/attrezzo.py", 30 * GIORNO),
]


def top(home, name):
    """Ciò che la regola toglie: la cartella intera, se il file sta in una cartella di lavoro."""
    parts = Path(name).parts
    keep = {"media-tmp": 3, "uploads": 3, ".trash": 3, ".cestino": 3}.get(parts[1] if len(parts) > 1 else "", 0)
    if not keep and (parts[1].startswith(("attrezzo-", "neural-", "trascrivi-", "parole-", "export-job", "prova_")) if len(parts) > 1 else False):
        keep = 2
    return home.joinpath(*parts[:keep]) if keep else home / name


@pytest.mark.parametrize("voce,name,age", RULES)
def test_each_rule(home, voce, name, age):
    put(home / name)
    target = top(home, name)
    aged(target, age - 60)
    assert pulizia.giro() == {} and target.exists()                                     # troppo recente
    aged(target, age + 60)
    assert set(pulizia.giro(conta=True)) == {voce} and target.exists()                  # contare non toglie
    lavoro = next(r for r in pulizia.REGOLE if r.voce == voce and any(target in (home / r.dove).glob(q) for q in r.quali)).lavoro
    if lavoro:
        assert pulizia.giro(occupato=True) == {} and target.exists()                    # può essere di chi sta lavorando
    assert set(pulizia.giro()) == {voce} and not os.path.lexists(target)


def test_a_folder_still_being_written_is_recent(home):
    put(home / "cache/export-job_0123456789/mix.wav")
    old = put(home / "cache/export-job_0123456789/vecchio.wav", 5 * ORA)
    aged(old.parent / "vecchio.wav", 5 * ORA)
    os.utime(old.parent, (1, 1))
    assert pulizia.giro() == {} and old.exists()


def test_what_is_never_touched(home):
    names = ["projects/prj_x/project.json", "projects/prj_x/history.jsonl", "projects/prj_x/assets/altro.f32", "exports/Brano.wav", "exports/Brano (tracce)/01.wav",
             "salvati/sav_a/salvato.json", "salvati/sav_a/assets/ast_a.f32", "attrezzi/mio/attrezzo.py", "attrezzi/proposte.json", "agent/chat/prj_a.json", "agent/quote.json",
             "agent/richieste/prj_a.json", "agent/immagini/x.png", "logs/demone.log", "logs/claude/2026/eventi.jsonl", "models/pesi.safetensors", "models/.x.tmp",
             "instruments/a.i16", "instruments/tmpabc.npy", "cache/parole/ast_a.json", "cache/neural-worker.log", "cache/media-separazione.log", "cache/instruments/nucleo-a.dylib", "jobs.jsonl"]
    for name in names:
        put(home / name, 400 * GIORNO)
    for folder in home.rglob("*"):
        if folder.is_dir():
            os.utime(folder, (1, 1))
    pulizia.giro(Store(), tieni=0)
    pulizia.avvio()
    # un file `ast_…` senza progetto intorno non si giudica: qui `prj_x` cita solo niente, e «altro» non è un nostro asset
    assert [n for n in names if not (home / n).exists()] == []


def test_caches_keep_the_most_recent(home, monkeypatch):
    monkeypatch.setattr(pulizia, "REGOLE", (pulizia.Regola("anteprime", "cache/previews", ("*.wav",), ORA, tieni=250_000),))
    made = [put(home / f"cache/previews/{i}.wav", (i + 2) * ORA, 100_000) for i in range(4)]
    pulizia.giro()
    assert [p.exists() for p in made] == [True, True, False, False]


def test_open_file_stays(home):
    path = put(home / "cache/previews/a.wav", 5 * ORA)
    folder = put(home / "cache/export-job_0123456789/mix.wav", 5 * ORA).parent
    aged(folder, 5 * ORA)
    rule = pulizia.Regola("x", "cache", ("previews/*.wav", "export-*"), ORA)
    with open(path), open(folder / "mix.wav"):
        assert not list(pulizia._scelti(rule, time.time(), pulizia._aperti()))
    assert len(list(pulizia._scelti(rule, time.time(), pulizia._aperti()))) == 2


# --- collegamenti che escono dalla casa -------------------------------------------------------

@pytest.mark.parametrize("name", ["cache", "cache/uploads", "cache/media-tmp", "cache/previews", "cache/renders", "projects/.trash", "salvati/.cestino", "agent", "projects/prj_x", "projects/prj_x/assets"])
@pytest.mark.parametrize("inside", [False, True])
def test_nothing_behind_a_link(home, tmp_path, name, inside):
    """`inside`: il collegamento porta in un altro posto della casa, per esempio dentro un progetto. È vietato lo stesso."""
    other = home / "projects/prj_vero" if inside else tmp_path / "altrui"
    for f in ("a.wav", "x/y.wav", ".b.tmp", "c.tmp", RESA + ".f32", "mcp-a.json", "assets/.d.tmp", "uploads/z/z.wav", "renders/.e.tmp", "ast_lost.f32", "assets/ast_lost.f32"):
        put(other / f, 90 * GIORNO)
    (home / name).parent.mkdir(parents=True, exist_ok=True)
    (home / name).symlink_to(other)
    before = sorted(p for p in other.rglob("*") if p.is_file())
    if inside:      # le scritture a metà del progetto vero invece sono sue
        for f in (".b.tmp", "assets/.d.tmp"):
            (other / f).unlink()
        before = sorted(p for p in other.rglob("*") if p.is_file())
    pulizia.giro(Store(), tieni=0)
    pulizia.avvio()
    pulizia.caricato(home / "cache/uploads/z/z.wav")
    assert sorted(p for p in other.rglob("*") if p.is_file()) == before


def test_a_link_among_the_leftovers_goes_and_its_target_stays(home, tmp_path):
    mine = put(tmp_path / "mio.wav", 90 * GIORNO)
    folder = home / "cache/export-job_0123456789"
    folder.mkdir(parents=True)
    (folder / "fuori.wav").symlink_to(mine)
    (home / "cache/export-job_012345678a").symlink_to(tmp_path)
    aged(folder, 5 * ORA)
    os.utime(home / "cache/export-job_012345678a", (1, 1), follow_symlinks=False)
    pulizia.giro()
    assert mine.exists() and not list((home / "cache").glob("export-*"))


# --- progetti -----------------------------------------------------------------------------------

def closed(store):
    """Tutti i progetti fuori dalla memoria, come dopo dieci minuti che nessuno li guarda."""
    store.flush()
    for e in store._entries.values():
        e.dead = True
    store._entries.clear()


def names(store, pid):
    return {f.stem for f in store.asset_folder(pid).iterdir()}


def test_undo_brings_back_audio_no_longer_used(store, fake):
    p = song(store)
    store.renderer.wait(p.id, 5)
    lost = store.add_asset(p.id, sine()).id
    voice, drums = clip(p, "voce").asset_id, clip(p, "batt").asset_id
    store.apply(p.id, [{"op": "track.remove", "trackId": "voce"}])
    store.apply(p.id, [{"op": "track.remove", "trackId": "batt"}])
    store.undo(p.id)                                                # «ripeti» toglie la batteria, «annulla» riporta la voce
    aged(store.asset_folder(p.id), 5 * ORA)
    assert pulizia.giro(store) == {} and lost in names(store, p.id)     # aperto: non si guarda
    closed(store)
    assert pulizia.giro(store, occupato=True) == {}                 # c'è un lavoro in corso, forse suo
    voce = "audio che nessun progetto usa più"
    assert pulizia.giro(store, conta=True)[voce] > 0 and lost in names(store, p.id)
    assert pulizia.giro(store)[voce] > 0
    assert lost not in names(store, p.id) and {voice, drums} <= names(store, p.id)
    assert clip(store.undo(p.id), "voce").asset_id == voice and len(store.read_asset(p.id, voice))
    store.redo(p.id)
    assert "batt" not in {t.id for t in store.redo(p.id).tracks}
    assert clip(store.undo(p.id), "batt").asset_id == drums and len(store.read_asset(p.id, drums))


def test_closed_project_is_read_again_only_if_it_changed(store, monkeypatch):
    p = song(store)
    closed(store)
    aged(store.asset_folder(p.id), 5 * ORA)
    read = []
    real = store_module._orphans
    monkeypatch.setattr(store_module, "_orphans", lambda *a: read.append(a) or real(*a))
    for _ in range(3):
        pulizia.giro(store)
    assert len(read) == 1
    lost = store.add_asset(p.id, sine()).id
    closed(store)
    pulizia.giro(store)
    assert lost in names(store, p.id)       # appena scritto: si tornerà a guardarlo
    aged(store.asset_folder(p.id) / f"{lost}.flac", 5 * ORA)
    pulizia.giro(store)
    assert not (store.asset_folder(p.id) / f"{lost}.flac").exists()


def test_a_project_behind_its_journal_is_left_alone(store):
    p = song(store)
    lost = store.add_asset(p.id, sine()).id
    store.apply(p.id, [{"op": "track.remove", "trackId": "voce"}])
    store._entries.clear()                  # chiuso di colpo: project.json non sa ancora l'ultima modifica
    aged(store.asset_folder(p.id), 5 * ORA)
    assert pulizia.giro(store) == {} and lost in names(store, p.id)


def test_a_shared_audio_survives_the_trash(store):
    p = song(store)
    copy = store.duplicate(p.id)
    keep = saved.save(copy.id, "batt", store=store)["id"]
    voice = clip(p, "voce").asset_id
    store.delete(p.id)
    aged(store_module.trash_dir() / p.id, 8 * GIORNO)
    pulizia.giro(store)
    assert not (store_module.trash_dir() / p.id).exists()
    assert len(store.read_asset(copy.id, voice)) == len(sine(440, 4))
    assert assets.exists(saved.folder() / keep / "assets", clip(p, "batt").asset_id)


def test_renders_in_use_do_not_count(store, fake):
    p = song(store)
    store.renderer.wait(p.id, 5)
    used = clip(store.get(p.id), "piano").render_asset_id
    made = [RESA + str(i) for i in range(4)]
    for i, name in enumerate(made):
        assets.write_asset(renders_dir(), name, sine())
        aged(renders_dir() / f"{name}.flac", (i + 2) * ORA)
    aged(renders_dir() / f"{used}.flac", 90 * GIORNO)
    size = (renders_dir() / f"{made[0]}.flac").stat().st_blocks * 512
    pulizia.giro(store, tieni=2 * size)
    assert {f.stem for f in renders_dir().iterdir()} == {used, *made[:2]}
    aged(renders_dir() / f"{made[0]}.flac", 60)
    pulizia.giro(store, tieni=0)
    assert {f.stem for f in renders_dir().iterdir()} == {used, made[0]}     # di pochi minuti fa: resta


def test_what_can_be_freed_is_what_gets_freed(store, fake):
    """Una resa che il progetto ha superato sta ancora in due posti: conta come liberabile lo stesso."""
    p = song(store)
    store.renderer.wait(p.id, 5)
    store.apply(p.id, [{"op": "track.remove", "trackId": "piano"}])
    aged(store.asset_folder(p.id), 5 * ORA)
    closed(store)
    told = pulizia.giro(store, tieni=0, conta=True)
    assert set(told) == {"rese non usate"} and told == pulizia.giro(store, tieni=0) and os.listdir(renders_dir()) == []


def test_a_render_taken_away_while_it_is_being_used_is_made_again(store, fake, monkeypatch):
    p = song(store)
    store.renderer.wait(p.id, 5)
    before = clip(store.get(p.id), "piano").render_asset_id
    store.apply(p.id, [{"op": "track.remove", "trackId": "piano"}])
    assets.remove(store.asset_folder(p.id), before)
    real = assets.link

    def link(src, dst, asset_id):
        monkeypatch.setattr(assets, "link", real)
        assets.remove(src, asset_id)
        real(src, dst, asset_id)

    monkeypatch.setattr(assets, "link", link)
    store.undo(p.id)
    store.renderer.wait(p.id, 5)
    assert store.pending(p.id) == [] and clip(store.get(p.id), "piano").render_asset_id == before and before in names(store, p.id)


# --- chi crea toglie, anche se va male ----------------------------------------------------------------

@pytest.fixture
def client(home):
    store_module.store._entries.clear()
    app = app_module.create_app(port=4888, renderer=Renderer(store_module.store, run=FakeRender()))
    with TestClient(app, base_url="http://127.0.0.1:4888") as c:
        yield c
    store_module.store._entries.clear()


@pytest.mark.parametrize("how", ["done", "error", "cancelled"])
def test_an_uploaded_file_goes_as_soon_as_it_is_read(client, home, monkeypatch, how):
    from plak.media import importer

    began, go = threading.Event(), threading.Event()

    def decode(path, progress, cancelled):
        assert Path(path).exists()
        began.set()
        assert go.wait(10)
        if how == "error":
            raise jobs.JobError("rovinato")
        if cancelled():
            raise jobs.JobCancelled
        return sine()

    monkeypatch.setattr(importer, "sonda", lambda p: {"title": "", "artist": ""})
    monkeypatch.setattr(importer, "decode", decode)
    pid = client.post("/api/projects", json={"name": "A"}).json()["id"]
    path = client.post("/api/upload", files={"file": ("a.wav", b"1234")}).json()["path"]
    job = client.post("/api/jobs", json={"type": "import.file", "projectId": pid, "params": {"path": path, "separate": False}}).json()["id"]
    assert began.wait(10)
    if how == "cancelled":
        client.delete(f"/api/jobs/{job}")
    go.set()
    assert client.app.state.jobs.wait(job).status == how
    assert os.listdir(home / "cache/uploads") == []


def test_a_file_of_the_user_is_never_a_copy(home, tmp_path):
    for path in (put(tmp_path / "Musica/uploads/album/brano.wav"), put(home / "exports/uploads/x/brano.wav"), put(home / "cache/uploads/x/y/brano.wav"), put(home / "cache/uploads/brano.wav")):
        pulizia.caricato(path)
        assert path.exists()
    pulizia.caricato(home / "cache/uploads/x/../../../exports/uploads/x/brano.wav")
    assert (home / "exports/uploads/x/brano.wav").exists()


def test_a_killed_daemon_leaves_nothing_at_the_next_start(home):
    """Arresto a metà vero: un processo che stava scrivendo muore con kill -9."""
    code = """
import sys, time
from plak.core.draft import draft
from plak.core.store import Store
from plak.core import paths
import tempfile, numpy as np
s = Store(); p = s.create("A"); s.add_asset(p.id, np.zeros((4800, 2), np.float32))
box = tempfile.TemporaryDirectory(prefix="parole-", dir=paths.cache_dir())
with draft(s, p.id):
    f = open(paths.cache_dir() / "export-0123456789abcdef.wav", "wb"); f.write(b"x" * 100); f.flush()
    print("pronto", flush=True); time.sleep(60)
"""
    env = {**os.environ, "PLAK_HOME": str(home), "PYTHONPATH": str(Path(app_module.__file__).parents[1])}
    child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, env=env)
    assert child.stdout.readline() == "pronto\n"
    child.kill()
    child.wait()
    real = [p.name for p in paths.projects_dir().glob("prj_*")]
    assert list(paths.projects_dir().glob("prova_*")) and list(paths.cache_dir().glob("*-*"))
    pulizia.avvio()
    assert not list(paths.projects_dir().glob("prova_*")) and not list(paths.cache_dir().glob("*-*"))
    assert [p.name for p in paths.projects_dir().glob("prj_*")] == real and len(real) == 1


def test_the_memory_of_a_killed_process_is_given_back(home):
    """Annullare uccide il processo di lavoro: se l'altro non aveva ancora aperto la memoria in comune, il nome la teneva occupata."""
    code = "import time\nfrom plak.media.processo import scambio\nwith scambio(1000, 2) as (name, x):\n    print(name, flush=True); time.sleep(60)"
    child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True,
                             env={**os.environ, "PLAK_HOME": str(home), "PYTHONPATH": str(Path(app_module.__file__).parents[1])})
    name = child.stdout.readline().strip()
    child.kill()
    child.wait()
    os.close(_posixshmem.shm_open(name, os.O_RDWR, mode=0o600))         # c'è ancora
    with scambio(10) as (alive, _):
        pulizia.giro(conta=True)
        os.close(_posixshmem.shm_open(name, os.O_RDWR, mode=0o600))     # contare non tocca
        pulizia.giro(occupato=True)
        with pytest.raises(FileNotFoundError):
            _posixshmem.shm_open(name, os.O_RDWR, mode=0o600)
        os.close(_posixshmem.shm_open(alive, os.O_RDWR, mode=0o600))    # chi è vivo la tiene
    with pytest.raises(OSError), scambio(0):
        pass
    assert list((home / "cache/comune").iterdir()) == []


# --- quando ------------------------------------------------------------------------------------------

def test_no_timer_until_something_ends(store, monkeypatch):
    monkeypatch.setattr(pulizia, "QUIETE", 0.05)
    monkeypatch.setattr(pulizia, "RIPOSO", 0.05)
    busy, made = [True], []
    monkeypatch.setattr(pulizia, "giro", lambda *a, **k: made.append(1) or {})
    p = pulizia.Pulizia(store, lambda: busy[0])
    try:
        song(store)
        events.publish({"type": "job", "job": {"status": "running"}})
        events.publish({"type": "agent", "event": {"kind": "text"}})
        assert p._timer is None                                             # niente timer, niente risvegli
        events.publish({"type": "job", "job": {"status": "done"}})
        time.sleep(0.3)
        assert made == []                                                   # occupato: ci pensa chi finisce dopo
        busy[0] = False
        for _ in range(5):
            events.publish({"type": "agent", "event": {"kind": "done"}})
        time.sleep(0.3)
        assert made == [1] and p._timer.interval == pulizia.GIORNO          # cinque fini vicine, un giro solo; il prossimo domani
    finally:
        p.ferma()
    events.publish({"type": "job", "job": {"status": "done"}})
    assert p._timer is None


def test_disk_over_http(client, home):
    pid = client.post("/api/projects", json={"name": "A"}).json()["id"]
    store_module.store.add_asset(pid, sine())
    client.post(f"/api/projects/{pid}/duplicate")
    old = aged(put(home / "cache/export-job_0123456789/mix.wav", size=200_000).parent, 5 * ORA)
    d = client.get("/api/disk").json()
    assert d["voci"]["progetti"] >= 30_000 and d["liberi"] > 0
    assert d["liberabili"] == {"file di lavoro": pytest.approx(200_000, rel=0.1)} and old.exists()
    assert client.post("/api/disk/clean").json()["liberati"] == d["liberabili"] and not old.exists()
    assert client.get("/api/disk").json()["liberabili"] == {}


# --- ciò che sembra da buttare e non lo è ------------------------------------------------------------

@pytest.mark.parametrize("damage", [lambda b: b[:len(b) // 3], lambda b: b"", lambda b: bytes(len(b)), lambda b: b"{}", lambda b: b.replace(b'"tracks"', b'"tracce"')])
def test_a_damaged_project_does_not_lose_its_audio(store, damage):
    """Il file si può rimettere a posto da una copia; l'audio, una volta tolto, no."""
    p = store.create("Importato")
    a = store.add_asset(p.id, sine())
    store.apply(p.id, [{"op": "track.add", "track": {"id": "mix", "name": "Mix", "kind": "audio", "role": "mix", "clips": [{"assetId": a.id}]}}], record=False)
    closed(store)
    aged(store.asset_folder(p.id), 5 * ORA)
    file = store.asset_folder(p.id).parent / "project.json"
    good = file.read_bytes()
    file.write_bytes(damage(good))
    pulizia.giro(store)
    file.write_bytes(good)
    assert len(store.read_asset(p.id, a.id)) == len(sine()) and store.get(p.id).tracks


@pytest.mark.parametrize("how", ["closed", "loaded"])
def test_a_damaged_journal_does_not_lose_its_audio(store, how):
    p = store.create("Importato")
    a = store.add_asset(p.id, sine())
    store.apply(p.id, [{"op": "track.add", "track": {"id": "mix", "name": "Mix", "kind": "audio", "role": "mix", "clips": [{"assetId": a.id}]}}], record=False)
    store.apply(p.id, [{"op": "track.remove", "trackId": "mix"}])       # adesso l'audio lo sa solo questa riga
    file = store.asset_folder(p.id).parent / "history.jsonl"

    def later():
        closed(store)
        aged(file.parent, 5 * ORA)

    later()
    good = file.read_bytes()
    file.write_bytes(good[:-9] + b"\n")
    for _ in range(2 if how == "loaded" else 0):
        store.get(p.id)
        store.apply(p.id, [{"op": "project.update", "patch": {"name": "B"}}])
        later()
    pulizia.giro(store)
    assert a.id in names(store, p.id)


@pytest.mark.parametrize("how", ["closed", "loaded"])
def test_a_render_used_as_a_recording_comes_back_with_undo(store, fake, how):
    """Un programmino può mettere la resa di una clip midi in una traccia audio («congela»): lì è audio come un altro, e nessuno sa rifarla."""
    p = song(store)
    store.renderer.wait(p.id, 5)
    sound = clip(store.get(p.id), "piano").render_asset_id
    store.apply(p.id, [{"op": "track.add", "track": {"id": "gelo", "name": "Gelo", "kind": "audio", "role": "other", "clips": [{"id": "cg", "assetId": sound}]}}])
    store.apply(p.id, [{"op": "track.remove", "trackId": "piano"}, {"op": "track.remove", "trackId": "gelo"}])
    closed(store)
    aged(store.asset_folder(p.id).parent, 5 * ORA)
    aged(renders_dir(), 5 * ORA)
    if how == "loaded":
        store.get(p.id)
    pulizia.giro(store, tieni=0)
    pulizia.giro(store, tieni=0)
    assert clip(store.undo(p.id), "gelo").asset_id == sound and len(store.read_asset(p.id, sound))


def test_work_in_progress_survives_a_night_asleep(client, monkeypatch):
    """Il Mac si addormenta a metà di una separazione: l'audio già scritto ha ore ma nessuna clip lo usa ancora."""
    store, began, go = store_module.store, threading.Event(), threading.Event()
    pid = client.post("/api/projects", json={"name": "A"}).json()["id"]

    def work(ctx):
        a = ctx.store.add_asset(pid, sine())
        began.set()
        assert go.wait(10)
        ctx.store.apply(pid, [{"op": "track.add", "track": {"name": "Voce", "kind": "audio", "role": "vocals", "clips": [{"assetId": a.id}]}}])

    monkeypatch.setitem(jobs.REGISTRY, "prova.lunga", jobs.Handler(work, False))
    job = client.post("/api/jobs", json={"type": "prova.lunga", "projectId": pid}).json()["id"]
    assert began.wait(10)
    closed(store)                                       # più di dieci minuti senza che nessuno lo guardi
    aged(store.asset_folder(pid), 9 * ORA)
    client.post("/api/disk/clean")
    client.get(f"/api/projects/{pid}")
    go.set()
    assert client.app.state.jobs.wait(job).status == "done"


def test_a_clock_moved_ahead_does_not_empty_the_trash(store, monkeypatch):
    p = song(store)
    store.delete(p.id)
    keep = saved.save(song(store).id, "voce", store=store)["id"]
    saved.remove(keep)
    other = saved.save(song(store).id, "voce", store=store)["id"]
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 400 * GIORNO)
    pulizia.giro(store)
    saved.remove(other)
    monkeypatch.setattr(time, "time", real)
    assert store.restore(p.id).name == "Prova" and saved.restore(keep)["id"] == keep


def test_a_home_shared_with_someone_else(home):
    """PLAK_HOME su una cartella che ha già `projects` e `cache` di altri: si toglie solo ciò che ha un nome fatto da Plak."""
    names = ["projects/prova_sito/index.html", "projects/prova_/a", "projects/.trash/tesi/capitolo.txt", "projects/.trash/tesi.txt", "cache/export-clienti/a.csv", "cache/export-2026.csv",
             "cache/neural-net/pesi.bin", "cache/attrezzo-mio/a", "cache/parole-chiave/a.txt", "cache/trascrivi-intervista/a.txt", "cache/uploads/foto/a.jpg", "cache/media-tmp/film/a.mov",
             "cache/instruments/tmp-note/a.txt", "agent/lavoro.tmp", "agent/x/lavoro.tmp", "agent/mcp-mio.json", "salvati/.cestino/ricette/a.txt"]
    for name in names:
        put(home / name, 400 * GIORNO)
    for folder in home.rglob("*"):
        if folder.is_dir():
            os.utime(folder, (1, 1))
    pulizia.avvio()
    pulizia.giro(Store(), tieni=0)
    assert [n for n in names if not (home / n).exists()] == []


def test_every_name_plak_makes_is_recognised(home):
    """Le regole vogliono il nome intero: chi crea i file di lavoro deve farli proprio così."""
    cache = paths.cache_dir()
    for name in ("instruments", "media-tmp", "uploads"):
        (cache / name).mkdir()
    made = [Path(tempfile.mkdtemp(prefix=f"{who}-", dir=cache)) for who in ("attrezzo", "neural", "trascrivi", "parole") for _ in range(20)]
    made += [cache / "export-{}".format(Job(type="export").id), cache / f"export-{secrets.token_hex(8)}.wav", cache / "media-tmp" / uuid.uuid4().hex, cache / "uploads" / f"{time.time_ns():x}",
             paths.projects_dir() / new_id(HIDDEN.rstrip("_")), files.temp_name(renders_dir() / f"{RESA}.flac"), files.temp_name(home / "jobs.jsonl")]
    for _ in range(20):
        fd, name = tempfile.mkstemp(suffix=".dylib", dir=cache / "instruments")
        os.close(fd)
        made.append(Path(name))
    for path in made:
        path.exists() or path.write_bytes(b"x")
    pulizia.giro(ora=time.time() + 2 * ORA)
    assert [p for p in made if p.exists()] == []


def test_an_audio_is_named_as_it_is_written(store):
    """Il disco del Mac non distingue le maiuscole, chi cerca l'audio in uso sì: «AST_A» suonerebbe finché non lo si butta."""
    p = store.create("A")
    a = store.add_asset(p.id, sine())
    for wrong in (a.id.upper(), "Ast" + a.id[3:]):
        with pytest.raises(PlakError):
            store.apply(p.id, [{"op": "track.add", "track": {"name": "V", "kind": "audio", "role": "vocals", "clips": [{"assetId": wrong}]}}])


def test_one_file_that_cannot_go_does_not_stop_the_rest(home):
    stuck, free = put(home / "cache/export-0123456789abcdef.wav", 5 * ORA), put(home / "projects/.trash/prj_0123456789/project.json", 90 * GIORNO)
    aged(free.parent, 90 * GIORNO)
    os.chflags(stuck, 0x2)       # «protetto», come dal Finder
    try:
        assert set(pulizia.giro()) == {"cestino"} and stuck.exists() and not free.parent.exists()
        pulizia.avvio()
    finally:
        os.chflags(stuck, 0)


def test_the_number_told_counts_shared_audio_once_everyone_lets_it_go(store, fake):
    """Lo stesso audio in due posti che si tolgono tutti e due: si libera, e va detto prima."""
    p = song(store)
    store.renderer.wait(p.id, 5)
    copy = store.duplicate(p.id)
    lost = store.add_asset(p.id, sine()).id
    twin = store.create("B")
    assets.link(store.asset_folder(p.id), store.asset_folder(twin.id), lost)
    aged(renders_dir(), 5 * ORA)
    for x in (p, copy):
        store.delete(x.id)
    aged(store_module.trash_dir(), 8 * GIORNO)
    closed(store)
    aged(store.asset_folder(twin.id), 8 * GIORNO)

    def used():
        return sum({s.st_ino: s.st_blocks * 512 for s in (f.lstat() for f in paths.home().rglob("*") if f.is_file())}.values())

    before, told = used(), pulizia.giro(store, tieni=0, conta=True)
    assert before == used()
    done = pulizia.giro(store, tieni=0)
    assert told == done and sum(told.values()) == before - used() > 200_000


def test_closing_in_the_middle_of_a_delete_does_not_skip_the_days_in_the_trash(store, monkeypatch):
    """Il progetto è di mesi fa: se arriva nel cestino con la sua data, il primo giro lo butta per sempre."""
    p = song(store)
    store.flush()
    keep = saved.save(p.id, "voce", store=store)["id"]
    real = Path.rename

    def rename(self, target):
        real(self, target)
        raise KeyboardInterrupt

    for folder in (store.asset_folder(p.id).parent, saved.folder() / keep):
        aged(folder, 90 * GIORNO)
    monkeypatch.setattr(Path, "rename", rename)
    for go in (lambda: saved.remove(keep), lambda: store.delete(p.id)):
        with pytest.raises(KeyboardInterrupt):
            go()
    monkeypatch.setattr(Path, "rename", real)
    again = Store()
    pulizia.giro(again)
    assert again.restore(p.id).name == "Prova" and saved.restore(keep)["id"] == keep
