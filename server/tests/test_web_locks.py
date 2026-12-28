"""Who installs Plak builds the page with deno.lock, who develops it uses package-lock.json: the same packages, the same bytes."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_two_locks_agree():
    """If this fails: in web/, npm install, remove deno.lock, deno install --lockfile-only; then commit both."""
    npm = {(k.split("node_modules/")[-1], v["version"]): v["integrity"] for k, v in json.loads((ROOT / "web/package-lock.json").read_text())["packages"].items() if k}
    deno = {re.match(r"(@?[^@]+)@([^_]+)", k).groups(): v["integrity"] for k, v in json.loads((ROOT / "web/deno.lock").read_text())["npm"].items()}
    assert len(npm) > 50 and npm == deno


def test_the_installer_refuses_anything_else():
    assert re.search(r"deno install [^\n&]*--frozen", (ROOT / "install.sh").read_text())
