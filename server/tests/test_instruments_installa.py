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
