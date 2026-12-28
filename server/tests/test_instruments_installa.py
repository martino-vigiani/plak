"""Installatore: gli archivi sono dati non fidati."""
from __future__ import annotations

import importlib.util
import io
import json
import tarfile
import zipfile
from pathlib import Path

import pytest

RADICE = Path(__file__).parents[2]


@pytest.fixture(scope="module")
def inst():
    spec = importlib.util.spec_from_file_location("installa", RADICE / "scripts/install-instruments.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.parametrize("nome", ["../fuori.wav", "a/../../fuori.wav", "/tmp/fuori.wav"])
def test_percorsi_ostili(inst, tmp_path, nome):
    z = tmp_path / "x.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr(nome, b"x")
    with pytest.raises(RuntimeError, match="sospetto"):
        inst.estrai(z, tmp_path / "dest")
    assert not (tmp_path / "fuori.wav").exists()


def test_niente_link(inst, tmp_path):
    t = tmp_path / "x.tar.gz"
    with tarfile.open(t, "w:gz") as f:
        i = tarfile.TarInfo("link")
        i.type, i.linkname = tarfile.SYMTYPE, "/etc/passwd"
        f.addfile(i)
        i = tarfile.TarInfo("buono.txt")
        i.size = 2
        f.addfile(i, io.BytesIO(b"ok"))
    inst.estrai(t, tmp_path / "dest")
    assert (tmp_path / "dest/buono.txt").read_text() == "ok" and not (tmp_path / "dest/link").is_symlink() and not (tmp_path / "dest/link").exists()


def test_fonti_complete():
    fonti = json.loads((RADICE / "scripts/install-instruments-fonti.json").read_text())
    assert len({f["id"] for f in fonti}) == len(fonti) > 30
    for f in fonti:
        assert f["url"].startswith("https://") and f["licenza"] and f["credito"] and len(f["sha256"]) == 64, f["id"]
        assert f["tipo"] != "git" or len(f["commit"]) == 40


@pytest.fixture
def giro(inst, tmp_path, monkeypatch):
    """The installer with three tiny packs and fake sources: `run(*args)` says what was downloaded and built, and what was on the disk meanwhile."""
    from plak.instruments import build, calibra, packfile, ricette

    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    monkeypatch.delenv("PLAK_INSTRUMENTS", raising=False)
    src = tmp_path / "cache/instruments-src"
    monkeypatch.setattr(inst, "SRC", src)
    fonti = [{"id": i, "tipo": "git", "file": i, "nome": i, "url": "https://x/" + i, "commit": "c", "licenza": "l", "credito": "c", "sha256": i * 64} for i in "abc"]
    base = [{**fonti[0], "id": i, "file": i} for i in ("gm", "gm-licenza", "ir-york")]
    (tmp_path / "fonti.json").write_text(json.dumps(fonti + base))
    monkeypatch.setattr(inst, "FONTI", tmp_path / "fonti.json")
    visti = []

    def pacco(p, dove):
        import numpy as np
        visti.append((p.nome, sorted(q.name for q in dove.iterdir())))
        if giro.rotto == p.nome:
            raise KeyboardInterrupt
        p.campione(np.ones((100, 1), np.float32) * .5, 48_000)
        p.strumenti["s"] = {"regioni": [], "lo": 0, "hi": 1}

    def scarica(quali, blocca):
        for f in quali:
            if not (src / f["id"]).exists():
                giro.scaricate.append(f["id"])
                (src / f["id"]).mkdir(parents=True)

    def base_():
        d = packfile.instruments_dir()
        (d / "riverberi").mkdir(exist_ok=True)
        for f in ("MuseScore_General.sf2", "riverberi/chiesa.npy"):
            (d / f).write_bytes(b"x")
    monkeypatch.setattr(inst, "scarica", scarica)
    monkeypatch.setattr(inst, "base", base_)
    monkeypatch.setattr(ricette, "PACCHI", {"uno": (["a"], pacco), "due": (["a", "b"], pacco), "tre": (["c"], pacco)})
    monkeypatch.setattr(build, "PACCHI", ricette.PACCHI)
    monkeypatch.setattr(calibra, "da_tarare", lambda nuovi: set())

    def giro(*args):
        visti.clear()
        giro.scaricate = []
        monkeypatch.setattr("sys.argv", ["x", *args])
        inst.main()
        return giro.scaricate, list(visti)
    giro.rotto, giro.packs, giro.src, giro.visti = "", packfile.folder(), src, visti
    return giro


def test_un_pacco_alla_volta(giro):
    scaricate, visti = giro()
    assert scaricate == ["gm", "gm-licenza", "ir-york", "a", "b", "c"]
    assert visti == [("uno", ["a"]), ("due", ["a", "b"]), ("tre", ["c"])]     # what nobody needs any more has gone
    assert not giro.src.exists() and sorted(p.name for p in giro.packs.glob("*.flacs")) == ["due.flacs", "tre.flacs", "uno.flacs"]
    assert giro() == ([], [])       # everything is there: nothing to do
    assert giro("--solo", "due") == (["a", "b"], [("due", ["a", "b"])])
    assert [n for n, _ in giro("--rifai")[1]] == ["uno", "due", "tre"]


def test_riprende_dal_pacco_dove_era(giro):
    giro.rotto = "due"
    with pytest.raises(KeyboardInterrupt):
        giro()
    assert not list(giro.packs.glob(".*.tmp"))
    giro.rotto = ""
    assert giro() == (["c"], [("due", ["a", "b"]), ("tre", ["c"])])


def test_un_pacco_rovinato_si_rifa(giro):
    giro()
    f = giro.packs / "due.flacs"
    f.write_bytes(f.read_bytes()[:-1])
    assert [n for n, _ in giro()[1]] == ["due"]


def test_nomi_e_spazio(giro, inst, monkeypatch):
    with pytest.raises(SystemExit, match="boh"):
        giro("--solo", "boh")
    monkeypatch.setattr(inst, "SPACE", 1 << 60)
    with pytest.raises(SystemExit, match="GB"):
        giro()


def test_archivio_tolto_dopo_l_estrazione(inst, tmp_path, monkeypatch):
    monkeypatch.setattr(inst, "SRC", tmp_path / "src")
    (tmp_path / "src").mkdir()
    z = tmp_path / "src/x.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("a.wav", b"x")
    fonte = {"id": "x", "tipo": "http", "file": "x.zip", "url": "https://x/x.zip", "sha256": inst.sha256(z)}
    inst.scarica([fonte], False)
    assert not z.exists() and (tmp_path / "src/x/a.wav").exists()
    monkeypatch.setattr(inst, "scarica_http", lambda *a: pytest.fail("already extracted"))
    inst.scarica([fonte], False)
