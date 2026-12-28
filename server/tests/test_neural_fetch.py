"""Pesi e pacchetti del modello musicale: tutto con lo sha256."""
import ast
import hashlib
import re
from pathlib import Path

import pytest

NEURAL = Path(__file__).resolve().parents[1] / "plak" / "neural"


def from_fetch(*names):
    """Le definizioni di fetch.py senza importarlo: gira solo nel venv neurale."""
    tree = ast.parse((NEURAL / "fetch.py").read_text())
    wanted = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in names)
              or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in names)]
    scope = {"hashlib": hashlib, "Path": Path, "BF16_FILE": "bf16"}
    exec(compile(ast.Module(body=wanted, type_ignores=[]), "fetch.py", "exec"), scope)
    return scope


def test_a_wrong_weight_is_removed_and_refused(tmp_path):
    verify = from_fetch("verify")["verify"]
    f = tmp_path / "pesi.safetensors"
    f.write_bytes(b"veri")
    assert verify(f, hashlib.sha256(b"veri").hexdigest()) == f
    with pytest.raises(SystemExit, match="non corrisponde"):
        verify(f, "0" * 64)
    assert not f.exists()


def test_every_weight_has_its_hash():
    scope = from_fetch("SHA256", "SHARED_FILES")
    hashes = [*scope["SHA256"].values(), *scope["SHARED_FILES"].values()]
    assert len(hashes) == 13 and all(re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes)


def test_every_package_has_its_hash():
    lock = (NEURAL / "requirements.lock").read_text()
    pinned = re.findall(r"^[A-Za-z0-9_.-]+==", lock, re.M)
    blocks = re.split(r"^(?=[A-Za-z0-9_.-]+==)", lock, flags=re.M)[1:]
    assert pinned and all("--hash=sha256:" in b for b in blocks)
    assert "--require-hashes" in (NEURAL / "setup.sh").read_text()
