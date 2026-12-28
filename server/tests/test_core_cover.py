"""La copertina dell'export: né indirizzi interni, né file del Mac, né contenuti travestiti."""
import base64
import datetime
import ipaddress
import socket
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from plak.core import mixdown
from plak.core.errors import OpError
from plak.core.store import store as the_store
from test_core_export import engine, export, probe  # noqa: F401
from test_core_support import *  # noqa: F403
from test_core_support import song

GOOD = "https://i.ytimg.com/vi/abc/ok.png"
PLAYLIST = b"#EXTM3U\n#EXTINF:1,\n/etc/hosts\n"
CONCAT = b"ffconcat version 1.0\nfile '/etc/hosts'\n"


def picture(path: Path) -> bytes:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=64x36", "-frames:v", "1", str(path)], check=True)
    return path.read_bytes()


@pytest.fixture
def p(engine):  # noqa: F811
    return song(the_store)


@pytest.fixture
def commands(monkeypatch):
    """I comandi ffmpeg lanciati davvero."""
    seen, real = [], subprocess.Popen

    class Popen(real):
        def __init__(self, command, *a, **kw):
            seen.append(command)
            super().__init__(command, *a, **kw)

    monkeypatch.setattr(mixdown.subprocess, "Popen", Popen)
    return seen


@pytest.fixture
def web(monkeypatch, tmp_path):
    """Rete finta a livello di socket: ogni connessione è annotata e finisce su un server TLS locale,
    con un certificato valido per i.ytimg.com. Niente esce dal Mac."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "prova")])
    now = datetime.datetime.now(datetime.UTC)
    names = [x509.DNSName(n) for n in ("i.ytimg.com", "ytimg.com", "yt3.ggpht.com", "i.ytimg.com.evil.com", "evilytimg.com")]
    names.append(x509.IPAddress(ipaddress.ip_address("127.0.0.1")))
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName(names), False)
            .add_extension(x509.BasicConstraints(True, None), True).sign(key, hashes.SHA256()))
    pem = tmp_path / "cert.pem"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    image = picture(tmp_path / "ok.png")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            server.paths.append(self.path)
            if self.path.endswith("/redirect.png"):
                self.send_response(302)
                self.send_header("Location", GOOD)
                self.end_headers()
                return
            body = {"html.jpg": b"<html>pannello interno</html>", "huge.png": image + b"\0" * (10 << 20)}.get(self.path.rsplit("/", 1)[-1], image)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pem)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    server.paths, server.connected = [], []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real = socket.create_connection

    def connect(address, *a, **kw):
        server.connected.append(address)
        return real(("127.0.0.1", server.server_port), *a, **kw)

    monkeypatch.setattr(socket, "create_connection", connect)
    yield server
    server.shutdown()
    server.server_close()


def attached(p, tmp_path, commands, where) -> bool:
    """Esporta con questa copertina scritta di nascosto nel progetto. Vero se nel file c'è un'immagine."""
    q = p.model_copy(update={"source": p.source.model_copy(update={"thumbnail": where})})
    r = export(q, tmp_path, format="mp3")
    assert Path(r["path"]).stat().st_size > 10_000  # l'esportazione riesce sempre
    has = any(s["codec_type"] == "video" for s in probe(r["path"])["streams"])
    tried = any(c.count("-i") > 1 for c in commands)
    assert has == tried, "a ffmpeg è arrivato un file che non è un'immagine"
    return has


@pytest.mark.parametrize("url", [GOOD, "https://yt3.ggpht.com/a.png", "https://I.YTIMG.COM:443/a.png?x=1"])
def test_good_covers_from_the_web(p, web, commands, tmp_path, url):
    assert attached(p, tmp_path, commands, url)


@pytest.mark.parametrize("url", [
    "https://127.0.0.1/a.png",
    "https://i.ytimg.com.evil.com/a.png",
    "https://evilytimg.com/a.png",
    "https://i.ytimg.com@127.0.0.1/a.png",
    "https://utente:segreto@i.ytimg.com/a.png",
    "https://127.0.0.1\\@i.ytimg.com/a.png",
    "https://i.ytimg.com:8443/a.png",
    "http://i.ytimg.com/a.png",
    "file:///etc/hosts",
])
def test_bad_addresses_are_never_contacted(p, web, commands, tmp_path, url):
    assert not attached(p, tmp_path, commands, url)
    assert web.connected == []


@pytest.mark.parametrize("name,requests", [("redirect.png", 1), ("html.jpg", 1), ("huge.png", 1)])
def test_bad_answers_are_dropped(p, web, commands, tmp_path, name, requests):
    assert not attached(p, tmp_path, commands, f"https://i.ytimg.com/{name}")
    assert len(web.paths) == requests  # un redirect non si segue nemmeno verso un host buono


def test_files_only_inside_the_project(p, web, commands, tmp_path):
    folder = the_store.asset_folder(p.id).parent
    outside = folder.parent / "altro.png"
    picture(outside)
    (folder / "link.png").symlink_to(outside)
    (folder / "sotto").symlink_to(folder.parent)
    for where in ("/etc/hosts", str(outside), "../altro.png", "../../altro", "link.png", "sotto/altro.png", ".", "", "manca.png", "a\0b"):
        commands.clear()
        assert not attached(p, tmp_path, commands, where), where
    picture(folder / "dentro.png")
    commands.clear()
    assert attached(p, tmp_path, commands, "dentro.png")
    assert web.connected == []


@pytest.mark.parametrize("content", [PLAYLIST, CONCAT, b"<html></html>", b"GIF89a....", b""])
def test_disguised_files_never_reach_ffmpeg(p, commands, tmp_path, content):
    (the_store.asset_folder(p.id).parent / "c.jpg").write_bytes(content)
    assert not attached(p, tmp_path, commands, "c.jpg")


@pytest.mark.parametrize("suffix,demuxer", [("png", "png_pipe"), ("jpg", "jpeg_pipe"), ("webp", "webp_pipe")])
def test_format_is_declared_to_ffmpeg(p, commands, tmp_path, suffix, demuxer):
    # il nome mente: conta il contenuto
    folder = the_store.asset_folder(p.id).parent
    if suffix == "webp":  # questo ffmpeg non sa scriverlo: un WebP vero da 1x1
        (folder / "vera.webp").write_bytes(base64.b64decode("UklGRiIAAABXRUJQVlA4IBYAAAAwAQCdASoBAAEADsD+JaQAA3AAAAAA"))
    else:
        picture(folder / f"vera.{suffix}")
    (folder / f"vera.{suffix}").rename(folder / "c.bin")
    assert attached(p, tmp_path, commands, "c.bin")
    command = next(c for c in commands if c.count("-i") > 1)
    at = len(command) - 1 - command[::-1].index("-i")
    assert command[at - 4:at] == ["-protocol_whitelist", "file", "-f", demuxer] and command[at + 1].startswith("file:/")


@pytest.mark.parametrize("source", [
    {"thumbnail": "https://127.0.0.1/a.png"}, {"thumbnail": "https://i.ytimg.com.evil.com/a.png"},
    {"thumbnail": "https://i.ytimg.com@127.0.0.1/a.png"}, {"thumbnail": "http://i.ytimg.com/a.png"},
    {"thumbnail": "/etc/hosts"}, {"thumbnail": "../../altro"}, {"thumbnail": "a/../../b"}, {"thumbnail": "file:///etc/hosts"},
    {"url": "file:///etc/hosts"}, {"url": "javascript:alert(1)"}, {"url": "non un indirizzo"},
])
def test_project_update_refuses_them(p, source):
    with pytest.raises(OpError, match="source"):
        the_store.apply(p.id, [{"op": "project.update", "patch": {"source": source}}])
    assert the_store.get(p.id).source == p.source


def test_project_update_accepts_good_sources(p):
    good = {"url": "https://www.youtube.com/watch?v=abc", "thumbnail": GOOD}
    assert the_store.apply(p.id, [{"op": "project.update", "patch": {"source": good}}]).source.thumbnail == GOOD
    q = the_store.apply(p.id, [{"op": "project.update", "patch": {"source": {"thumbnail": None, "url": None}}}])
    assert q.source.thumbnail is None
    assert the_store.create("X", source={"title": "t", "thumbnail": "/etc/hosts"}).source.thumbnail is None
