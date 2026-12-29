"""L'app vera, con le sue rotte, su una casa temporanea e con la resa finta."""
import json
import os
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from plak import app as app_module
from plak.core import paths
from plak.core.jobs import job
from plak.core.renderer import Renderer
from plak.core.store import store as the_store
from plak.core.workers import Workers
from test_core_support import *  # noqa: F403
from test_core_support import SR, FakeRender, clip, song

BASE = "http://127.0.0.1:4888"


@pytest.fixture
def client(home):
    the_store._entries.clear()
    fake = FakeRender()
    app = app_module.create_app(port=4888, renderer=Renderer(the_store, run=fake))
    with TestClient(app, base_url=BASE) as c:
        c.fake = fake
        yield c
    the_store._entries.clear()


def test_project_life(client):
    r = client.post("/api/projects", json={"name": "Uno", "bpm": 90, "timeSignature": [3, 4]})
    assert r.status_code == 201 and r.json()["timeSignature"] == [3, 4]
    pid = r.json()["id"]
    r = client.post(f"/api/projects/{pid}/ops", json={"ops": [{"op": "project.update", "patch": {"name": "Due"}}], "label": "Nome", "author": "claude"})
    assert r.json()["name"] == "Due"
    assert client.get("/api/projects").json()[0]["name"] == "Due"
    assert client.get(f"/api/projects/{pid}/history").json()[0]["label"] == "Nome"
    assert client.post(f"/api/projects/{pid}/undo").json()["name"] == "Uno"
    assert client.post(f"/api/projects/{pid}/undo").json() == {"error": "Non c'è niente da annullare"}
    assert client.post(f"/api/projects/{pid}/redo").json()["name"] == "Due"
    copy = client.post(f"/api/projects/{pid}/duplicate").json()
    assert copy["name"] == "Due (copia)"
    assert client.delete(f"/api/projects/{pid}").json() == {"ok": True}
    r = client.get(f"/api/projects/{pid}")
    assert r.status_code == 404 and "non esiste" in r.json()["error"]
    assert client.post(f"/api/projects/{pid}/restore").json()["name"] == "Due"


def test_errors_are_json_in_italian(client):
    for method, url, body, status in [
        ("GET", "/api/boh", None, 404), ("GET", "/api/projects/..%2f..", None, 404), ("POST", "/api/jobs", {"type": "boh"}, 400),
        ("POST", "/api/jobs", {}, 422), ("POST", "/api/projects/x/ops", {"ops": []}, 404), ("GET", "/api/jobs/x", None, 404),
        ("POST", "/api/ui/command", {"command": "esplodi"}, 400), ("GET", "/api/exports/..%2f..%2fproject.json", None, 404),
        ("POST", "/api/projects", {"name": "x", "tracks": []}, 400),
    ]:
        r = client.request(method, url, json=body)
        assert r.status_code == status, (url, r.text)
        assert r.json()["error"] and set(r.json()) <= {"error", "detail"}


# --- audio e Range ---------------------------------------------------------------------

def test_pcm_ranges(client):
    p = song(the_store)
    asset = clip(p, "voce").asset_id
    url = f"/api/projects/{p.id}/assets/{asset}/pcm"
    full = the_store.read_asset(p.id, asset).tobytes()
    r = client.get(url, headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.content == full and "content-encoding" not in r.headers
    assert r.headers["accept-ranges"] == "bytes" and r.headers["cache-control"] == "no-store"
    etag = r.headers["etag"]
    size = len(full)

    r = client.get(url, headers={"Range": "bytes=800-1599", "Accept-Encoding": "gzip"})
    assert r.status_code == 206 and r.content == full[800:1600]
    assert r.headers["content-range"] == f"bytes 800-1599/{size}" and r.headers["content-length"] == "800"
    assert client.get(url, headers={"Range": f"bytes={size - 8}-"}).content == full[-8:]
    assert client.get(url, headers={"Range": "bytes=-16"}).content == full[-16:]
    assert client.get(url, headers={"Range": f"bytes=0-{size * 2}"}).content == full
    r = client.get(url, headers={"Range": f"bytes={size}-"})
    assert r.status_code == 416 and r.headers["content-range"] == f"bytes */{size}"

    assert client.get(url, headers={"Range": "bytes=0-7", "If-Range": etag}).status_code == 206
    r = client.get(url, headers={"Range": "bytes=0-7", "If-Range": '"altro"'})
    assert r.status_code == 200 and r.content == full
    r = client.get(url, headers={"If-None-Match": etag})
    assert r.status_code == 304 and not r.content
    assert client.get(f"/api/projects/{p.id}/assets/{asset}/peaks").content[:4] == b"OTPK"
    assert client.get(f"/api/projects/{p.id}/assets/{asset}").json()["frames"] == 4 * SR
    assert client.get(f"/api/projects/{p.id}/assets/ast_no/pcm").status_code == 404


def test_browser_keeps_no_copy_of_api_answers(client):
    p = song(the_store)
    for url in (f"/api/projects/{p.id}", "/api/projects", "/api/health", "/api/boh"):
        r = client.get(url, headers={"Accept-Encoding": "gzip"})
        assert r.headers["cache-control"] == "no-store" and "content-encoding" not in r.headers


# --- sicurezza -----------------------------------------------------------------------------

@pytest.mark.parametrize("headers,ok", [
    ({}, True),
    ({"Host": "localhost:4888"}, True),
    ({"Origin": "http://127.0.0.1:4888"}, True),
    ({"Origin": "http://localhost:5188"}, True),
    ({"Host": "plak.evil.com:4888"}, False),       # DNS rebinding
    ({"Host": "127.0.0.1"}, False),
    ({"Host": "127.0.0.1:4888.evil.com"}, False),
    ({"Origin": "https://evil.com"}, False),         # CSRF
    ({"Origin": "null"}, False),
    ({"Origin": "http://localhost:3000"}, False),
    ({"Origin": "https://localhost:4888"}, False),
    ({"Sec-Fetch-Site": "cross-site"}, False),       # <img> da un altro sito
])
def test_only_local_pages(client, headers, ok):
    r = client.post("/api/projects", json={"name": "x"}, headers=headers)
    assert r.status_code == (201 if ok else 403), r.text
    assert len(client.get("/api/projects").json()) == (1 if ok else 0)
    if ok:
        with client.websocket_connect(BASE.replace("http", "ws") + "/ws", headers=headers):
            pass
    else:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(BASE.replace("http", "ws") + "/ws", headers=headers):
                pass


def test_no_cors_headers(client):
    r = client.options("/api/projects", headers={"Origin": "http://localhost:5188", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in r.headers


# --- WebSocket, dashboard ---------------------------------------------------------------------

def until(ws, kind, check=lambda m: True):
    for _ in range(50):
        m = ws.receive_json()
        if m["type"] == kind and check(m):
            return m
    raise AssertionError(f"nessun messaggio {kind}")


def test_ws_tells_changes_and_renders(client):
    p = song(the_store)
    with client.websocket_connect(BASE.replace("http", "ws") + "/ws") as ws:
        body = {"ops": [{"op": "clip.update", "trackId": "voce", "clipId": "cv", "patch": {"transpose": 2}}], "label": "Più acuta", "author": "claude"}
        client.post(f"/api/projects/{p.id}/ops", json=body)
        m = until(ws, "project", lambda m: m["author"] == "claude")
        assert m["label"] == "Più acuta" and m["project"]["revision"] > p.revision
        m = until(ws, "project", lambda m: m["project"]["tracks"][0]["clips"][0]["renderStatus"] == "ready")
        assert m["author"] == "sistema" and m["project"]["tracks"][0]["clips"][0]["renderAssetId"]
        ws.send_json({"type": "ui", "projectId": p.id, "playhead": 1.5, "playing": True})
        ws.send_text("non è json")
        for _ in range(50):
            ui = client.get("/api/ui").json()
            if ui.get("playhead"):
                break
            time.sleep(0.01)
        assert ui["playhead"] == 1.5 and ui["connected"] is True
        r = client.post("/api/ui/command", json={"command": "seek", "time": 3})
        assert r.json() == {"ok": True, "delivered": 1}
        assert until(ws, "ui.command") == {"type": "ui.command", "command": "seek", "time": 3}
        client.delete(f"/api/projects/{p.id}")
        assert until(ws, "project.removed")["id"] == p.id
    client.put("/api/ui", json={"projectId": "x"})
    assert client.get("/api/ui").json()["projectId"] == "x"


def test_slow_window_gets_only_the_last_state():
    from plak.core.hub import _Client
    c = _Client()
    for i in range(100):
        c.push({"type": "project", "id": "a", "n": i})
        c.push({"type": "agent", "n": i})
    c.push({"type": "project", "id": "b", "n": 0})
    left = list(c.queue.values())
    assert len([m for m in left if m["type"] == "agent"]) == 100
    assert [m["n"] for m in left if m["type"] == "project"] == [99, 0]


def test_jobs_over_http(client):
    @job("t.api")
    def run(ctx, volte: int = 1):
        return {"volte": volte}

    r = client.post("/api/jobs", json={"type": "t.api", "params": {"volte": 3}})
    assert r.status_code == 202
    for _ in range(100):
        j = client.get(f"/api/jobs/{r.json()['id']}").json()
        if j["status"] == "done":
            break
        time.sleep(0.01)
    assert j["result"] == {"volte": 3} and client.get("/api/jobs").json()[0]["id"] == j["id"]


def test_upload_never_escapes(client):
    r = client.post("/api/upload", files={"file": ("../../evil/Canzone: bella?.mp3", b"abc")})
    path = r.json()["path"]
    assert path.startswith(str(paths.cache_dir() / "uploads")) and path.endswith("/Canzone bella.mp3")
    assert open(path, "rb").read() == b"abc"
    assert client.post("/api/upload", files={"file": ("v.mp3", b"")}).status_code == 400


def test_dashboard_files(client, tmp_path, monkeypatch):
    from plak.core import web
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<h1>Plak</h1>")
    (dist / "assets/m-1.wasm").write_bytes(b"\0asm")
    (tmp_path / "segreto.txt").write_text("no")
    monkeypatch.setattr(web, "DIST", dist)
    assert client.get("/").text == "<h1>Plak</h1>" == client.get("/progetti/abc").text
    r = client.get("/assets/m-1.wasm")
    assert r.headers["content-type"] == "application/wasm" and "immutable" in r.headers["cache-control"]
    assert client.get("/").headers["cache-control"] == "no-cache"
    assert client.get("/assets/manca.js").status_code == 404
    assert client.get("/..%2fsegreto.txt").status_code == 404
    monkeypatch.setattr(web, "DIST", tmp_path / "vuota")
    assert client.get("/").status_code == 503


def test_health_says_what_is_missing(client):
    h = client.get("/api/health").json()
    assert h["ok"] and set(h["capabilities"]) >= {"separation", "neural", "instruments", "agent", "engine"}
    assert all(not h["capabilities"][name] for name in h["missing"])
    assert "export" in h["jobs"]
    assert set(h["detail"]) == set(h["missing"]) and not any("plak." in t or "Error" in t for t in h["missing"].values())


@pytest.mark.parametrize("code,said", [
    ("from plak.music import manca_del_tutto", "Trascrizione e accompagnamento non sono ancora disponibili"),
    ("from plak.music import listen_x", "L'ascolto del brano non è ancora disponibile"),
    ("import libreria_strana", "Manca un componente di Plak: va reinstallato"),
    ("import numpy; numpy.zeros(2) + numpy.zeros(3)", "Qualcosa non ha funzionato"),
    ("{}['x']", "Qualcosa non ha funzionato"),
    ("from plak.core.assets import as_stereo; import numpy; as_stereo(numpy.zeros((2, 5)))", "L'audio deve avere forma (frames, 2), non (2, 5)"),
])
def test_user_never_reads_technical_words(client, monkeypatch, code, said):
    """Dal processo di lavoro fino alla risposta HTTP: frase umana in `error`, il resto in `detail`."""
    p = song(the_store)
    monkeypatch.setenv("PYTHONPATH", os.path.dirname(__file__))
    pool = Workers(limit=1)
    monkeypatch.setattr(app_module.workers, "call", lambda target, args, **kw: pool.call("test_core_api:run_code", {"code": code}))
    r = client.post(f"/api/projects/{p.id}/listen", json={})
    pool.close()
    assert r.status_code == 500 and r.json()["error"] == said and "Error: " in r.json()["detail"]


def test_loudness_of_groups(client, monkeypatch):
    """Tracks heard together, nothing else measured; a group that is empty, unknown or outside the song is refused before the work."""
    p = song(the_store)
    asked = []
    monkeypatch.setattr(app_module.workers, "call", lambda target, args, **kw: asked.append((target, args)) or [-20.0])
    ids = [t.id for t in the_store.get(p.id).tracks]
    url = f"/api/projects/{p.id}/loudness"
    assert client.post(url, json={"start": 0, "end": 1e6, "groups": [ids]}).json() == {"lufs": [-20.0]}
    assert asked[0][0] == "plak.core.mixdown:loudness" and asked[0][1]["end"] == the_store.get(p.id).duration
    assert client.post(url, json={"start": 0, "end": 1, "groups": [["trk_no"]]}).status_code == 404
    assert client.post(url, json={"start": 9e5, "end": 1e6, "groups": [ids]}).status_code == 400
    assert client.post(url, json={"start": 0, "end": 1, "groups": [[]]}).status_code in (400, 422) and len(asked) == 1


def run_code(code):
    exec(code, {})


def test_varianti(client):
    piece = the_store.create("Brano")
    the_store.apply(piece.id, [{"op": "project.setTempo", "bpm": 90}], label="Più lento")
    r = client.post(f"/api/projects/{piece.id}/fork", json={"move": True, "name": "Prova"})
    assert r.status_code == 201 and r.json()["name"] == "Prova" and r.json()["parent"]["id"] == piece.id
    assert [x["name"] for x in client.get(f"/api/projects/{piece.id}/tree").json()] == ["Brano", "Prova"]
    listed = {p["name"]: p["parent"] for p in client.get("/api/projects").json()}
    assert listed["Brano"] is None and listed["Prova"]["id"] == piece.id
    assert "error" in client.post("/api/projects", json={"name": "X", "parent": {"id": "prj_x"}}).json()


def test_retract_takes_back_only_those_changes(client):
    """“Undo” next to what a tool did: what came after it stays."""
    p = client.post("/api/projects", json={"name": "One"}).json()
    op = lambda patch, label: client.post(f"/api/projects/{p['id']}/ops", json={"ops": [{"op": "project.update", "patch": patch}], "label": label, "author": "utente"}).json()["revision"]
    mine = op({"bpm": 90}, "a tool")
    op({"name": "Two"}, "after")
    r = client.post(f"/api/projects/{p['id']}/retract", json={"revisions": [mine], "label": "Undid it"})
    assert r.status_code == 200 and r.json()["bpm"] == p["bpm"] and r.json()["name"] == "Two"
    assert client.get(f"/api/projects/{p['id']}/history").json()[-1]["label"] == "Undid it"
    assert client.post(f"/api/projects/{p['id']}/retract", json={"revisions": [99999], "label": "x"}).status_code == 400
    assert client.post(f"/api/projects/{p['id']}/retract", json={"revisions": [], "label": "x"}).status_code == 422
