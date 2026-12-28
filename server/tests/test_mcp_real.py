"""Gli strumenti contro il demone VERO, acceso dal server MCP su una porta e una casa temporanee.

Ciò che dipende da moduli non installati (strumenti, ascolto, separazione…) si salta dichiarandolo.
"""
import json
import os
import socket
import stat
import sys
import time
import urllib.request

import numpy as np
import pytest
import soundfile as sf

from plak import cli
from plak.mcp import daemon
from plak.mcp.studio import studio
from test_agent_chat import FAKE
from test_mcp_fake import bad, call, ok, one


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    home = tmp_path_factory.mktemp("casa")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    script = home / "claude-finto"
    script.write_text(FAKE.replace("PYTHON", sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    patch = pytest.MonkeyPatch()
    patch.setenv("PLAK_HOME", str(home))
    patch.setenv("PLAK_MODELS", str(home / "modelli"))  # questo server importa davvero: nei modelli installati scriverebbe
    patch.setenv("PLAK_PORT", str(port))
    patch.setenv("PLAK_CLAUDE", str(script))  # la chat di questa prova non consuma il piano
    patch.setenv("FAKE_LOG", str(home / "claude.jsonl"))
    for name in ("PLAK_AUTOSTART", "PLAK_CHAT", "FAKE_SCENARIO"):
        patch.delenv(name, raising=False)
    patch.setattr(studio, "demone", daemon.Demone())
    patch.setattr(studio, "current", None)
    patch.setattr(studio, "_ui_seen", None)

    def api(path, body=None, method=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data,
                                         {"Content-Type": "application/json"}, method=method)
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    api.home, api.port = home, port
    started = time.monotonic()
    first = ok("get_status")  # demone spento: lo accende il server MCP
    api.boot, api.first = time.monotonic() - started, first
    yield api
    cli.stop()
    patch.undo()


def need(real, *capabilities):
    health = real("/api/health")
    missing = [c for c in capabilities if not health["capabilities"].get(c)]
    if missing:
        pytest.skip("; ".join(f"{c}: {health.get('missing', {}).get(c, 'manca')}" for c in missing))


def test_il_demone_si_accende_da_solo(real):
    assert "no project" in real.first.lower()
    assert real("/api/health")["ok"] and cli.running()["port"] == real.port
    assert real.boot < 30


def test_progetto_e_modifiche(real):
    assert "Created “Vero”" in ok("manage_projects", action="create", name="Vero", bpm=100, key="A minor")
    ok("edit_project", label="Traccia", operations=[{"op": "track.add", "track": {
        "name": "Basso", "kind": "midi", "role": "bass", "instrument": "bass.electric.finger",
        "clips": [{"start": 0, "duration": 9.6, "notes": [{"pitch": 33, "start": 0, "duration": 2}]}]}}])
    ok("mix_tracks", changes=[{"track": "basso", "change_db": -3}])
    ok("set_effect", track="basso", type="compressore", params={"ratio": 4})
    ok("edit_clips", track="basso", action="duplicate", start="battute 1-4", times=1)
    ok("set_tempo_and_key", bpm=120, semitones=2)
    text = ok("read_project")
    assert "120 bpm · B minor" in text and "compressor" in text and "-3 dB" in text and "(8 bars)" in text
    assert "B1" in ok("read_notes", track="basso")
    assert "Undone: “Più veloce, 120 bpm, un tono sopra”" in ok("undo_changes")
    assert "100 bpm · A minor" in ok("read_project")
    assert "Operazione sconosciuta" in bad("edit_project", label="x", operations=[{"op": "boh"}])
    assert "gainDb" in bad("mix_tracks", changes=[{"track": "basso", "volume_db": 90}])
    assert "not open" in ok("control_playback")
    assert "Copy made" in ok("manage_projects", action="duplicate")
    assert "Deleted" in ok("manage_projects", action="delete", project=studio.current, confirm=True)


def test_varianti(real):
    ok("manage_projects", action="create", name="Madre", bpm=100)
    mother = studio.current
    assert "no change to move" in bad("manage_forks", action="move")
    ok("set_tempo_and_key", bpm=110)
    ok("set_tempo_and_key", bpm=130)
    # «metti questa modifica in un fork»
    text = ok("manage_forks", action="move")
    moved = studio.current
    assert moved != mother and moved in text.split("born from")[0] and "went back to how it was" in text and "130 bpm" in text
    assert real(f"/api/projects/{mother}")["bpm"] == 110 and real(f"/api/projects/{moved}")["bpm"] == 130
    # «crea un fork da ora e fai questa modifica»
    ok("manage_projects", action="open", project=mother)
    ok("manage_forks", action="create", name="Più notturna")
    night = studio.current
    ok("set_tempo_and_key", bpm=70)
    assert real(f"/api/projects/{night}")["bpm"] == 70 and real(f"/api/projects/{mother}")["bpm"] == 110
    tree = ok("manage_forks")
    assert "“Madre”" in tree and "“Più notturna” " + night in tree and "← current" in tree and "born from “Madre”" in tree
    first = real(f"/api/projects/{mother}/history")[0]["revision"]
    ok("manage_forks", action="create", point=0, project=mother)
    assert real(f"/api/projects/{studio.current}")["bpm"] == 100
    ok("manage_forks", action="move", point=first, project=mother, name="Tutto")
    assert real(f"/api/projects/{mother}")["bpm"] == 100 and real(f"/api/projects/{studio.current}")["bpm"] == 110
    assert "fork of “Madre”" in ok("manage_projects") and "It is a fork of “Madre”" in ok("get_status")
    for p in real(f"/api/projects/{mother}/tree"):
        real(f"/api/projects/{p['id']}", method="DELETE")
    studio.current = None


def _ws_events(real, project_id, send):
    from websockets.sync.client import connect

    with connect(f"ws://127.0.0.1:{real.port}/ws") as socket_:
        send()
        events = []
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            message = json.loads(socket_.recv(timeout=30))
            if message["type"] == "agent" and message["projectId"] == project_id:
                events.append(message["event"])
                if message["event"]["kind"] in ("done", "error"):
                    return events
    raise AssertionError(f"la chat non ha finito: {events}")


def test_chat_dal_demone_al_websocket(real):
    need(real, "agent")
    project = real("/api/projects", {"name": "Chat"})
    pid = project["id"]
    events = _ws_events(real, pid, lambda: real("/api/agent/message", {
        "projectId": pid, "text": "abbassa il basso", "model": "haiku"}))
    assert [e["kind"] for e in events] == ["text", "tool", "toolResult", "text", "done"]
    history = real(f"/api/agent/history?projectId={pid}")
    assert [m["role"] for m in history["messages"]] == ["user", "assistant"]
    sent = json.loads((real.home / "claude.jsonl").read_text().splitlines()[-1])
    assert f"Open project: “Chat” ({pid})" in sent["stdin"]
    for body, status in (({"projectId": pid, "text": ""}, 400), ({"projectId": pid, "text": "x", "model": "gpt"}, 400),
                         ({"projectId": "prj_nonesiste", "text": "x"}, 400)):
        with pytest.raises(urllib.error.HTTPError) as error:
            real("/api/agent/message", body)
        assert error.value.code == status and "error" in json.load(error.value)
    assert real("/api/agent/cancel", {"projectId": pid}) == {"ok": True, "cancelled": False}
    assert real("/api/agent/reset", {"projectId": pid}) == {"ok": True}
    assert real(f"/api/agent/history?projectId={pid}")["messages"] == []


def test_importa_ascolta_ed_esporta(real, tmp_path):
    need(real, "engine")
    rate = 48_000
    t = np.arange(rate * 8) / rate
    pulse = np.sin(2 * np.pi * 110 * t) * (0.3 * ((t * 2 % 1) < 0.2))
    path = tmp_path / "battito.wav"
    sf.write(path, np.stack([pulse, pulse], 1), rate)
    text = ok("import_song", source=str(path), separate=False)
    while "wait_for_job" in text:
        text = ok("wait_for_job")
    listened, error, blocks = one("listen_back")
    assert not error, listened
    assert "Measures:" in listened and any(b.type == "image" for b in blocks)
    exported = ok("export_song", format="wav24")
    while "wait_for_job" in exported:
        exported = ok("wait_for_job")
    assert "LUFS" in exported and ".wav" in exported


def test_beat_e_parti(real):
    need(real, "instruments", "engine")
    text = ok("create_beat", genre="house", bpm=124, key="A minor", bars=8)
    assert "124 bpm" in text
    assert "bars" in ok("write_part", instrument="organo", music="| Am | F | C | G |", start="battuta 1")
    ok("write_drums", grid="kick: x...x...x...x...", start="battuta 9", bars=4)
    assert "\nb1  " in ok("read_notes", track="basso")
    assert "grid" in ok("read_notes", track="batteria")
    listened, error, blocks = one("listen_back", start="battute 1-4")
    assert not error, listened
    assert any(b.type == "image" for b in blocks)
    print(listened[:1500])


def test_chiudendo_il_demone_non_restano_claude(real):
    """Ultima prova del file: spegne il demone con una richiesta in corso."""
    pid = real("/api/projects", {"name": "Lenta"})["id"]
    real("/api/agent/message", {"projectId": pid, "text": "LENTO", "model": "haiku"})
    marker = real.home / "claude.jsonl.pids"
    deadline = time.monotonic() + 20
    while not (marker.exists() and marker.read_text()) and time.monotonic() < deadline:
        time.sleep(0.5)
    children = [int(p) for p in marker.read_text().split()]
    cli.stop()
    time.sleep(1)
    for child in children:
        with pytest.raises(ProcessLookupError):
            os.kill(child, 0)


def test_salvati_e_altri_progetti(real):
    """«Usa lo stile di quella traccia»: si trova per nome anche senza segnalibro, si studia e se ne riusa il suono."""
    ok("manage_projects", action="create", name="Sorgente", bpm=100, key="A minor")
    ok("edit_project", label="Traccia", operations=[{"op": "track.add", "track": {
        "name": "Piano alla Chopin", "kind": "midi", "role": "piano", "instrument": "piano.grand", "effects": [{"type": "reverb", "params": {"mix": 0.3}}],
        "clips": [{"start": 0, "duration": 4.8, "notes": [{"pitch": 57 + 3 * i, "start": 0.6 * i, "duration": 0.5} for i in range(8)]}]}}])
    ok("manage_projects", action="create", name="Arrivo", bpm=120, key="A minor")
    assert "Piano alla Chopin" in ok("manage_saved", item="chopin")
    text = ok("manage_saved", action="study", item="piano alla chopin")
    assert "Register" in text and "piano.grand" in text and "reverb" in text and "Example" in text
    assert "same sound" in ok("manage_saved", action="use", item="piano alla chopin", how="sound")
    assert "Saved" in ok("manage_saved", action="save", item="piano alla chopin", note="largo e cantabile")
    assert "largo e cantabile" in ok("manage_saved")
    assert "Added" in ok("manage_saved", action="use", item="piano alla chopin", from_project="Sorgente", how="copy")
    assert "exactly" in bad("manage_saved", action="remove", item="chopin")
    assert "Removed" in ok("manage_saved", action="remove", item="piano alla chopin")


def test_un_insieme_salvato(real):
    """«Salva questo momento»: un salvato solo, coi pezzi dentro, che un'altra chat sa rileggere e portare altrove."""
    ok("manage_projects", action="create", name="Assurdo", bpm=120, key="A minor")
    note = [{"pitch": 57 + 3 * (i % 4), "start": i * 0.5, "duration": 0.4} for i in range(32)]
    ok("edit_project", label="Tracce", operations=[{"op": "track.add", "track": {"name": n, "kind": "midi", "role": "piano", "instrument": "piano.grand", "clips": [
        {"start": 0, "duration": 16, "notes": note if n == "Piano" else note[20:]}]}} for n in ("Piano", "Archi alti")])
    testo = "La base tace per un movimento e poi rientra tutto. Funziona per il vuoto, non per il volume.\n" * 3
    args = {"action": "save", "item": "Il momento assurdo", "parts": {"archi alti": "entrano dopo il vuoto"}}
    assert "note" in bad("manage_saved", **args, start="battuta 5", end="battuta 8", note="bello")
    assert "stretch" in bad("manage_saved", **args, note=testo)
    assert "“Archi alti”" in ok("manage_saved", **args, start="battuta 5", end="battuta 8", note=testo)
    assert "group of “Archi alti”" in ok("manage_saved", item="archi alti")
    text = ok("manage_saved", action="study", item="il momento assurdo")
    assert "non per il volume" in text and "entrano dopo il vuoto" in text and "Piano" in text.split("What it really was like")[1]     # la base si vede, anche se non è un pezzo
    assert "Register" in ok("manage_saved", action="study", item="il momento assurdo/archi alti")
    ok("manage_projects", action="create", name="Arrivo due", bpm=100, key="A minor")
    assert "one piece at a time" in bad("manage_saved", action="use", item="il momento assurdo")
    assert "same sound" in ok("manage_saved", action="use", item="il momento assurdo/archi")
    assert "Archi alti" in ok("manage_saved", action="use", item="il momento assurdo", how="copy", start="battuta 9")
    assert "Removed" in ok("manage_saved", action="remove", item="il momento assurdo")
