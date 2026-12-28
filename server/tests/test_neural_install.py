"""The optional model: put together from a small site that behaves like the real ones, stopped, resumed, and only then in place."""
import hashlib
import io
import json
import re
import shutil
import struct
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from plak import downloads
from plak.core import fetching
from plak.core.errors import PlakError
from plak.media import weights
from plak.neural import client, install

NEURAL = Path(install.__file__).parent


def safetensors(tensors):
    table, data = {}, b""
    for name, (kind, shape, raw) in tensors.items():
        table[name] = {"dtype": kind, "shape": shape, "data_offsets": [len(data), len(data) + len(raw)]}
        data += raw
    head = json.dumps(table).encode()
    return struct.pack("<Q", len(head)) + head + data


def opened(path):
    raw = Path(path).read_bytes()
    n = struct.unpack("<Q", raw[:8])[0]
    table = json.loads(raw[8:8 + n])
    assert n % 8 == 0
    return table.pop("__metadata__", None), {k: (v["dtype"], v["shape"], raw[8 + n + v["data_offsets"][0]:8 + n + v["data_offsets"][1]]) for k, v in table.items()}


@pytest.fixture
def site():
    """Ranges, a redirect to a second address that expires after a few requests, and files that can vanish."""
    s = SimpleNamespace(files={}, asked=[], ticket=0, left=3)

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            name, _, ticket = self.path[1:].partition("?")
            s.asked.append((name, bool(ticket), self.headers.get("Range")))
            if name not in s.files:
                return self.send_error(404)
            if not ticket:
                s.ticket, s.left = s.ticket + 1, 3
                self.send_response(302)
                self.send_header("Location", f"/{name}?{s.ticket}")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            s.left -= 1
            if s.left < 0 or int(ticket) != s.ticket:
                return self.send_error(403)
            data, span = s.files[name], self.headers.get("Range")
            if span:
                a, b = span[6:].split("-")
                data = data[int(a):int(b) + 1 if b else None]
            self.send_response(206 if span else 200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a): ...

    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    s.url = f"http://127.0.0.1:{server.server_port}/"
    yield s
    server.shutdown(), server.server_close()


@pytest.fixture
def small(site, tmp_path, monkeypatch):
    """The real assembly, on a model of two layers."""
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    monkeypatch.delenv("PLAK_MODELS", raising=False)
    monkeypatch.setenv("PLAK_LANG", "en")
    r = np.random.default_rng(4)
    rand = lambda *shape: ("BF16", list(shape), (r.normal(0, 0.05, shape).astype(np.float32).view(np.uint32) >> 16).astype(np.uint16).tobytes())  # noqa: E731
    big = {"decoder.condition_embedder.weight": rand(8, 4)}
    for i in range(2):
        big |= {f"decoder.layers.{i}.mlp.up_proj.weight": rand(6, 128), f"decoder.layers.{i}.mlp_norm.weight": rand(6), f"decoder.layers.{i}.self_attn.q_proj.weight": rand(4, 64)}
    big |= {"decoder.proj_in.1.weight": rand(5, 3, 2), "decoder.proj_out.1.weight": rand(5, 3, 2), "encoder.norm.weight": rand(7), "tokenizer.proj.weight": rand(3, 2)}
    parts = [{}, {}]
    for name, (kind, shape, raw) in big.items():
        if name.startswith("decoder.layers."):
            into = parts[int(name.split(".")[2])]
            if name.endswith("_proj.weight"):
                q, (n, m), stem = install._quantized(raw, shape), shape, name.removesuffix("weight")
                side = 2 * n * (m // 64)
                into |= {name: ("U32", [n, m // 4], q[2 * side:]), stem + "scales": ("BF16", [n, m // 64], q[side:2 * side]), stem + "biases": ("BF16", [n, m // 64], q[:side])}
            else:
                into[name] = (kind, shape, raw)
    parts[1]["detokenizer.extra.weight"] = rand(9)      # the real ones carry more than is needed
    site.files = {"bf16": safetensors(big), "q0": safetensors(parts[0]), "q1": safetensors(parts[1]), "vae": b"v" * 5000}
    monkeypatch.setattr(install, "_BF16", site.url + "bf16")
    monkeypatch.setattr(install, "_Q8", [site.url + "q0", site.url + "q1"])

    def pinned(p, url):
        """The size and the sha of what comes out, as if someone had written them down."""
        import httpx

        with httpx.Client(follow_redirects=True) as c:
            data = b""
            for n, what in p.pezzi(weights._Rete(c).leggi):
                piece = what if isinstance(what, bytes) else site.files[what[0].removeprefix(site.url)][what[1]:what[2]] if isinstance(what, tuple) else what()
                assert len(piece) == n
                data += piece
        return weights.Peso(p.file, url, hashlib.sha256(data).hexdigest(), len(data), "", base=p.base, pezzi=p.pezzi)

    ready, made = pinned(install._READY, site.url + "q0"), pinned(install._MADE, site.url + "bf16")
    cond = pinned(install.OTHERS[-1], site.url + "bf16")
    vae = weights.Peso("vae/x.safetensors", site.url + "vae", hashlib.sha256(site.files["vae"]).hexdigest(), 5000, "", base="neural/ace")
    for name, value in {"_READY": ready, "_MADE": made, "WEIGHTS": (vae, cond, ready), "PACKAGES": 1000, "UNPACKED": 1000}.items():
        monkeypatch.setattr(install, name, value)
    monkeypatch.setattr(install, "DOWNLOAD", 1000 + sum(p.size for p in install.WEIGHTS))

    def packages(root, *_):
        (root / "venv/bin").mkdir(parents=True, exist_ok=True)
        (root / "venv/bin/python").touch()
        (root / "venv/plak-ok").write_text(install._signature())

    monkeypatch.setattr(install, "_packages", packages)
    monkeypatch.setattr(install, "_code", lambda root: (root / "src/acestep").mkdir(parents=True, exist_ok=True))
    site.big, site.asked = big, []
    return site


def test_both_ways_give_the_same_weights(small):
    install.prepare()
    folder = client.root() / "ace/xl-turbo"
    first = opened(folder / "decoder-q8.safetensors")[1]
    meta, cond = opened(folder / "cond.safetensors")
    assert meta == {"format": "pt"} and cond == {k: v for k, v in small.big.items() if not k.startswith("decoder.")}
    kind, shape, raw = first["proj_out.weight"]
    assert shape == [3, 2, 5] and raw == np.frombuffer(small.big["decoder.proj_out.1.weight"][2], np.uint16).reshape(5, 3, 2).transpose(1, 2, 0).tobytes()
    assert client.available() and sorted(f.name for f in folder.iterdir()) == ["cond.safetensors", "decoder-q8.safetensors", "ok"]
    assert any(not ticket for _, ticket, _ in small.asked[8:])      # the second address expired on the way, and nobody noticed

    shutil.rmtree(client.root())
    del small.files["q1"]           # whoever published the light one took it away
    install.prepare()
    assert opened(folder / "decoder-q8.safetensors")[1] == first and client.available()


def test_stopped_and_resumed(small, monkeypatch):
    there = install._READY
    stop = lambda: weights.posto(there).with_name(there.file.split("/")[1] + ".part").exists()  # noqa: E731
    with pytest.raises(weights.Annullato):
        install.prepare(cancelled=stop)
    row = next(m for m in downloads.listing() if m["id"] == "neural")
    assert row["state"] == "missing" and row["optional"] and row["got"] == install.arrived() and 6000 < row["got"] < install.DOWNLOAD and row["removable"]
    before, small.asked = install.arrived(), []

    class Seen(dict):
        got = []

        def __setitem__(self, key, value):
            self.got += [value[0]] if value[1] else []
            super().__setitem__(key, value)

    monkeypatch.setattr(fetching, "_now", Seen())
    install.prepare()
    got = Seen.got
    assert got[0] == before and got == sorted(got) and got[-1] == install.DOWNLOAD
    assert "vae" not in {name for name, *_ in small.asked}
    assert downloads.remove("neural") > 0 and not client.available() and install.arrived() == 0


def test_a_broken_piece_never_becomes_the_model(small):
    small.files["q0"] = small.files["q0"][:-3] + b"\0\0\0"
    with pytest.raises(weights.ErroreModello, match="does not match"):
        install.prepare()
    assert not client.available() and not (client.root() / "ace" / install.DECODER).exists()


def test_too_little_space_is_said_before_starting(small, monkeypatch):
    monkeypatch.setattr(install.shutil, "disk_usage", lambda _: SimpleNamespace(free=1_000_000_000))
    with pytest.raises(PlakError, match="needs 2 GB free to install, and this Mac has 1"):
        install.prepare()
    assert not small.asked


def test_the_code_is_checked_by_what_is_inside(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAK_LANG", "en")

    def archive(level, extra=b""):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz", compresslevel=level) as t:
            for name, data in {"X-1/LICENSE": b"MIT", "X-1/acestep/a.py": b"a = 1" + extra, "X-1/acestep/deep-er/b.py": b"", "X-1/acestep/logo.png": b"no", "X-1/../../out.py": b"no"}.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
        return out.getvalue()

    import httpx

    sent = {}
    monkeypatch.setattr(httpx, "get", lambda url, **_: httpx.Response(200, content=sent["data"], request=httpx.Request("GET", url)))
    sha = hashlib.sha256(b"LICENSE 3\nMIT" + b"acestep/a.py 5\na = 1" + b"acestep/deep-er/b.py 0\n").hexdigest()
    monkeypatch.setattr(install, "CODE_SHA", sha)
    sent["data"] = archive(9, b"0")
    with pytest.raises(PlakError, match="does not match"):
        install._code(tmp_path)
    assert not list(tmp_path.iterdir())
    for level in (1, 9):
        sent["data"] = archive(level)
        install._code(tmp_path)
        assert sorted(str(f.relative_to(tmp_path)) for f in tmp_path.rglob("*") if f.is_file()) == ["src/LICENSE", "src/acestep/a.py", "src/acestep/deep-er/b.py"]
        shutil.rmtree(tmp_path / "src")


def test_everything_has_its_hash():
    lock = (NEURAL / "requirements.lock").read_text()
    blocks = re.split(r"^(?=[A-Za-z0-9_.-]+==)", lock, flags=re.M)[1:]
    assert blocks and all("--hash=sha256:" in b for b in blocks) and "--require-hashes" in Path(install.__file__).read_text()
    pesi = (*install.WEIGHTS, install._MADE)
    assert len(pesi) == 15 and all(re.fullmatch(r"[0-9a-f]{64}", p.sha256) and p.size for p in pesi) and re.fullmatch(r"[0-9a-f]{64}", install.CODE_SHA)
    assert all(re.search(r"/resolve/[0-9a-f]{40}/", p.url) for p in pesi) and 7.9e9 < install.DOWNLOAD < 8.1e9
