"""Two languages: what the user reads is English unless Italian is chosen; what Claude reads is English only."""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from plak import app as app_module
from plak import cli
from plak.core import lang, web
from plak.core.renderer import Renderer
from plak.core.store import store as the_store
from test_core_support import FakeRender, home  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:4888"


@pytest.fixture
def client(home):  # noqa: F811
    the_store._entries.clear()
    with TestClient(app_module.create_app(port=4888, renderer=Renderer(the_store, run=FakeRender())), base_url=BASE) as c:
        yield c
    the_store._entries.clear()


def test_every_user_text_has_its_italian():
    """Reads the whole repository: it passes only when every area is translated."""
    r = subprocess.run([sys.executable, str(ROOT / "scripts/check-language.py")], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]


@pytest.mark.parametrize("language, bad_op, lost, generation", [
    ("en", "Unknown operation 'explode'", "Project “prj_none” does not exist", "Music generation is not available yet"),
    ("it", "Operazione sconosciuta 'explode'", "Il progetto «prj_none» non esiste", "La generazione di musica non è ancora disponibile"),
])
def test_the_server_speaks_the_chosen_language(client, monkeypatch, language, bad_op, lost, generation):
    from plak.neural import client as neural

    monkeypatch.setenv("PLAK_LANG", language)
    monkeypatch.setattr(neural, "missing", lambda: "model")
    made = client.post("/api/projects", json={}).json()
    assert made["name"] == {"en": "Untitled", "it": "Senza titolo"}[language]
    r = client.post(f"/api/projects/{made['id']}/ops", json={"ops": [{"op": "explode"}]})
    assert r.status_code == 400 and r.json()["error"].startswith(bad_op)
    r = client.get("/api/projects/prj_none")
    assert r.status_code == 404 and r.json()["error"] == lost
    health = client.get("/api/health").json()
    assert health["language"] == language and health["missing"]["neural"] == generation


def test_the_saved_choice(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("PLAK_LANG", raising=False)
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    said = lambda: lang.t("Nothing to undo")     # noqa: E731
    assert lang.language() == "en" and said() == "Nothing to undo"
    (tmp_path / "settings.json").write_text(json.dumps({"language": "it"}))
    assert lang.language() == "it" and said() == "Non c'è niente da annullare"
    (tmp_path / "settings.json").write_text("{broken")
    assert lang.language() == "en" and said() == "Nothing to undo"
    # `plak language`, with no daemon
    assert cli.main(["language", "it"]) == 0 and cli.main(["language"]) == 0
    assert capsys.readouterr().out.splitlines() == ["Lingua: Italiano", "it"]
    assert cli.main(["language", "en"]) == 0 and capsys.readouterr().out == "Language: English\n"
    with pytest.raises(SystemExit):
        cli.main(["status", "it"])


def test_settings_change_the_language_of_the_page(client, tmp_path, monkeypatch):
    monkeypatch.delenv("PLAK_LANG", raising=False)
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text('<!doctype html><html lang="en"><title>Plak</title></html>')
    monkeypatch.setattr(web, "DIST", dist)
    assert '<html lang="en">' in client.get("/").text
    assert client.put("/api/settings", json={"language": "it"}).json()["language"] == "it"
    assert '<html lang="it">' in client.get("/").text
    r = client.put("/api/settings", json={"language": "xx"})
    assert r.status_code == 400 and r.json()["error"] == "Lingua sconosciuta. Scegline una tra: en, it"
    client.put("/api/settings", json={"language": "en"})
    assert '<html lang="en">' in client.get("/").text


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def test_what_claude_reads_is_short_and_english():
    """Instructions and tool cards of the MCP server: Claude Code cuts them at 2048 characters."""
    from plak.mcp import server  # noqa: F401  (registers the tools)
    from plak.mcp.app import INSTRUCTIONS, SOUND, mcp

    # the same words the repository check calls Italian
    script = ROOT / "scripts/check-language.py"
    check = {"__file__": str(script), "__name__": "check_language"}
    exec(compile(script.read_text().replace("sys.exit(main(sys.argv[1:]))", ""), str(script), "exec"), check)

    texts = {"INSTRUCTIONS": INSTRUCTIONS, "SOUND": SOUND, **{name: tool.card["description"] for name, tool in mcp.tools.items()}}
    assert len(texts) > 30
    assert not {name: len(text) for name, text in texts.items() if len(text) > 2048}
    italian = {name: line for name, text in texts.items() for line in text.splitlines() if check["italian"](line)}
    italian |= {f"{name} schema": word for name, tool in mcp.tools.items() for word in _strings(tool.card["inputSchema"]) if check["italian"](word)}
    assert not italian
