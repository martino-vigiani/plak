"""«Giusto, prima o dopo?»: la domanda, dal tool alla scheda e ritorno, col demone vero e una finestra finta."""
import asyncio
import json
import socket
import threading
import time

import httpx
import numpy as np
import pytest
import soundfile as sf
import uvicorn
from mcp import Client
from websockets.sync.client import connect

from plak import app as app_module
from plak.agent.translate import Translator
from plak.core import asks, mixdown
from plak.core.models import Project
from plak.core.renderer import Renderer
from plak.core.store import store as the_store
from mcp_client import linked
from plak.mcp import daemon
from plak.mcp.server import mcp
from plak.mcp.studio import studio
from test_core_support import *  # noqa: F403
from test_core_support import FakeRender, sine


class Window:
    """Una dashboard: riceve gli eventi e risponde come farebbe la pagina."""

    def __init__(self, port, project):
        self.ws, self.port = connect(f"ws://127.0.0.1:{port}/ws"), port
        self.ws.send(json.dumps({"type": "ui", "projectId": project, "playhead": 1.0}))

    def next(self, kind="ask"):
        while True:
            message = json.loads(self.ws.recv(timeout=20))
            if message["type"] == kind:
                return message


@pytest.fixture
def live(home, monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    the_store._entries.clear()
    server = uvicorn.Server(uvicorn.Config(app_module.create_app(port=port, renderer=Renderer(the_store, run=FakeRender())), host="127.0.0.1", port=port,
                                           log_level="error", timeout_graceful_shutdown=1))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    monkeypatch.setenv("PLAK_PORT", str(port))
    monkeypatch.setenv("PLAK_AUTOSTART", "0")
    monkeypatch.delenv("PLAK_CHAT_PROGETTO", raising=False)
    for name, value in (("demone", daemon.Demone()), ("current", None), ("_ui_seen", None)):
        monkeypatch.setattr(studio, name, value)
    windows = []

    class Live:
        base = f"http://127.0.0.1:{port}"

        def song(self, name="Brano"):
            p = the_store.create(name, bpm=120)
            a = the_store.add_asset(p.id, sine(440, 20))
            the_store.apply(p.id, [{"op": "track.add", "track": {"name": "Mix", "kind": "audio", "role": "mix", "clips": [{"assetId": a.id, "start": 0, "duration": 20}]}},
                                   {"op": "marker.add", "marker": {"start": 10, "text": "incastro"}}])
            return p.id

        def window(self, project):
            windows.append(w := Window(port, project))
            while httpx.get(f"{self.base}/api/ui").json().get("projectId") != project:
                time.sleep(0.01)
            return w

        def answer(self, ask, choice):
            return httpx.post(f"{self.base}/api/ask/{ask['id']}", json={"choice": choice})

    yield Live()
    for w in windows:
        w.ws.close()
    server.should_exit = True
    thread.join(10)
    the_store._entries.clear()


def conferma(**args):
    """Il tool in un altro thread, come il processo di Claude: `result()` ne aspetta la risposta."""
    async def go():
        async with Client(linked(mcp)) as client:
            r = await client.call_tool("ask_user", args)
            return "\n".join(b.text for b in r.content if b.type == "text"), bool(r.is_error)

    box = {}
    thread = threading.Thread(target=lambda: box.update(out=asyncio.run(go())), daemon=True)
    thread.start()

    def result():
        thread.join(30)
        return box["out"]
    return result


def test_domanda_e_risposta(live):
    pid = live.song()
    window = live.window(pid)
    result = conferma(question="L'incastro è a tempo? <b>", at="segnaposto incastro")
    ask = window.next()["ask"]
    assert (ask["projectId"], ask["start"], ask["point"], ask["end"]) == (pid, 7.5, 10, 12.5)
    assert ask["options"] == ["Giusto", "Prima", "Dopo"] and ask["question"] == "L'incastro è a tempo? <b>"
    assert httpx.get(f"{live.base}/api/ask", params={"projectId": pid}).json()["ask"] == ask     # chi ricarica la pagina la ritrova
    assert live.answer({"id": "ask_0000000000"}, 0).status_code == 404 and live.answer(ask, 3).status_code == 400
    assert live.answer(ask, 1).json() == {"ok": True}
    assert result() == ("The user chose “Prima” (earlier).", False)
    assert window.next()["ask"] is None
    assert live.answer(ask, 1).status_code == 404
    assert httpx.get(f"{live.base}/api/ask", params={"projectId": pid}).json() == {"ask": None}


def test_ai_bordi_e_opzioni_proprie(live):
    pid = live.song()
    window = live.window(pid)
    result = conferma(question="Quale?", at="0:01", seconds=99, options=["La prima", "La seconda"])
    ask = window.next()["ask"]
    assert (ask["start"], ask["end"], ask["options"]) == (0, 11, ["La prima", "La seconda"])
    live.answer(ask, 1)
    assert result() == ("The user chose “La seconda”.", False)
    for args in ({"options": ["una"]}, {"options": ["a", "a"]}, {"at": "1:00"}, {"question": " "}):
        assert conferma(**{"question": "x", "at": "1", **args})()[1], args


def test_senza_dashboard_lo_dice_subito(live):
    pid = live.song()
    began = time.monotonic()
    text, error = conferma(question="Va bene?", at="5", project=pid)()
    assert "not open" in text and not error and time.monotonic() - began < 10
    assert httpx.post(f"{live.base}/api/ask", json={"projectId": pid, "question": "x", "start": 0, "end": 5, "point": 2, "options": ["a", "b"]}).json() == {"open": False, "answer": None}


def test_nessuna_risposta(live, monkeypatch):
    monkeypatch.setattr(asks, "WAIT", 0.3)
    window = live.window(live.song())
    result = conferma(question="Va bene?", at="5")
    assert window.next()["ask"] and window.next()["ask"] is None
    text, error = result()
    assert "No answer" in text and not error


def test_l_attesa_sta_sotto_il_tempo_morto_della_chat():
    from plak.agent.runner import timeout_idle
    from plak.mcp.t_conferma import PATIENCE

    assert asks.WAIT < PATIENCE < timeout_idle()


def test_se_claude_si_ferma_la_scheda_sparisce(live):
    pid = live.song()
    window = live.window(pid)

    async def stopped():
        async with Client(linked(mcp)) as client:
            task = asyncio.create_task(client.call_tool("ask_user", {"question": "Va bene?", "at": "5"}))
            ask = await asyncio.to_thread(window.next)
            task.cancel()
            return ask

    assert asyncio.run(stopped())["ask"]
    assert window.next()["ask"] is None
    assert httpx.get(f"{live.base}/api/ask", params={"projectId": pid}).json() == {"ask": None}


def test_una_alla_volta(live):
    window = live.window(live.song())
    first = conferma(question="Uno?", at="5")
    ask = window.next()["ask"]
    text, error = conferma(question="Due?", at="6")()
    assert error and "una alla volta" in text
    live.answer(ask, 0)
    assert first() == ("The user chose “Giusto” (just right).", False)


def test_in_chat_la_scheda_sta_nella_conversazione(live, monkeypatch):
    home, made = live.song("Partenza"), live.song("Remix")
    monkeypatch.setenv("PLAK_CHAT_PROGETTO", home)
    window = live.window(home)
    result = conferma(question="Va bene?", at="5", project="Remix")
    message = window.next()
    assert message["projectId"] == home and message["ask"]["projectId"] == made
    live.answer(message["ask"], 2)
    assert result() == ("The user chose “Dopo” (later).", False)


def test_da_fuori_si_apre_il_progetto(live):
    shown, other = live.song("Uno"), live.song("Due")
    window = live.window(shown)
    result = conferma(question="Va bene?", at="5", project="Due")
    assert window.next("ui.command")["projectId"] == other
    live.answer(window.next()["ask"], 0)
    result()


def test_nella_conversazione_resta_la_scelta():
    events = []
    t = Translator(events.append)
    t.feed({"type": "assistant", "message": {"id": "m", "content": [{"type": "tool_use", "id": "t1", "name": "mcp__plak__ask_user", "input": {"question": "La rima cade bene?"}}]}})
    t.feed({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "The user chose “Prima” (earlier)."}]}})
    assert events[0]["label"] == "Chiedo di ascoltare"
    assert events[1]["label"] == t.tools[0]["label"] == "La rima cade bene? Prima"


def test_il_tratto_da_un_altro_progetto(live, monkeypatch, tmp_path):
    monkeypatch.setattr(mixdown, "render", lambda p, a, b: sine(440, b - a, 0.5))
    path = tmp_path / "x.wav"
    mixdown.write_piece(Project(name="x").json_dict(), 1, 3, str(path))
    audio, rate = sf.read(path)
    assert rate == 48000 and len(audio) == 96000 and np.abs(audio[:5]).max() < 0.01 and np.abs(audio[-5:]).max() < 0.01 and np.abs(audio[48000:]).max() > 0.45
    asked = []

    def work(target, args):
        asked.append(args)
        mixdown.write_piece(args["project"], args["start"], args["end"], args["path"])

    monkeypatch.setattr(app_module.workers, "call", work)
    pid = live.song()
    r = httpx.get(f"{live.base}/api/projects/{pid}/piece", params={"start": 18, "end": 23})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content[:4] == b"RIFF" and asked[0]["end"] == 20
    for bad in ({"start": 5, "end": 5}, {"start": 0, "end": 1e9}, {"start": -1, "end": 3}, {"start": 30, "end": 33}):
        status = httpx.get(f"{live.base}/api/projects/{pid}/piece", params=bad).status_code
        assert status == (200 if bad["end"] == 1e9 else 400), bad     # il brano è di 20 s: il resto non c'è
    assert not list((the_store_cache()).glob("export-*"))


def the_store_cache():
    from plak.core import paths

    return paths.cache_dir()
