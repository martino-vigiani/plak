"""The files of the notes and lyrics models: how they are made, how an earlier version becomes the new one, what an interruption leaves.
Without the real models: here they are a few bytes."""
import hashlib
import io
import json
import os
import pickle
import struct
import subprocess
import sys
import zipfile

import numpy as np
import pytest

from plak import downloads
from plak.core import files, paths
from plak.media import weights
from plak.music import checkpoint, lyrics, transcribe_env
from plak.music.lyrics_libs import Encoding, dtw


# --- reading a PyTorch file without PyTorch ----------------------------------------------------------

class _Storage:
    def __init__(self, kind, key):
        self.kind, self.key = kind, key


class _Tensor:
    def __init__(self, *what):
        self.what = what

    def __reduce__(self):
        return _rebuild_tensor_v2, self.what


def _rebuild_tensor_v2(*_):
    raise AssertionError("only its name is used")


class _FloatStorage:
    pass


_rebuild_tensor_v2.__module__, _FloatStorage.__module__ = "torch._utils", "torch"
_FloatStorage.__name__ = _FloatStorage.__qualname__ = "FloatStorage"


class _Trap:
    def __init__(self, path):
        self.path = path

    def __reduce__(self):
        return os.mkdir, (self.path,)


class _Writer(pickle._Pickler):
    """As torch.save does: names of things that are not here, and the numbers apart."""
    def save_global(self, obj, name=None):
        self.write(pickle.GLOBAL + f"{obj.__module__}\n{name or obj.__qualname__}\n".encode())
        self.memoize(obj)

    def persistent_id(self, obj):
        return ("storage", _FloatStorage, obj.key, "cpu", 0) if isinstance(obj, _Storage) else None


def saved(table, numbers, **more):
    body = io.BytesIO()
    writer = _Writer(body, 2)
    writer.dispatch = {**pickle._Pickler.dispatch, type(_rebuild_tensor_v2): _Writer.save_global, type: _Writer.save_global}
    writer.dump({"state_dict": table, **more})
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("m/data.pkl", body.getvalue())
        for key, value in numbers.items():
            z.writestr(f"m/data/{key}", np.asarray(value, "<f4").tobytes())
    return out.getvalue()


def small_checkpoint(tmp_path):
    a = np.arange(12, dtype=np.float32)
    s = _Storage(None, "0")
    return saved({"whole": _Tensor(s, 0, (3, 4), (4, 1), False), "turned": _Tensor(s, 1, (2, 3), (1, 4), False)}, {"0": a},
                 optimizer=_Trap(str(tmp_path / "trap"))), a


def test_a_checkpoint_is_read_without_running_what_it_asks(tmp_path):
    data, a = small_checkpoint(tmp_path)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        found = checkpoint.tensors(z)
        assert np.array_equal(checkpoint.read(z, found["whole"]), a.reshape(3, 4))
        assert np.array_equal(checkpoint.read(z, found["turned"]), a.reshape(3, 4)[:, 1:3].T)
        with open(tmp_path / "x.safetensors", "wb") as out:
            checkpoint.save(out, z, found)
        with pytest.raises(ValueError, match="outside"):
            checkpoint.read(z, found["whole"]._replace(offset=1))
    assert not (tmp_path / "trap").exists()
    import mlx.core as mx

    back = mx.load(str(tmp_path / "x.safetensors"))
    assert np.array_equal(np.array(back["turned"]), a.reshape(3, 4)[:, 1:3].T)


# --- the libraries mlx-whisper no longer needs --------------------------------------------------------

def test_the_tokenizer_joins_the_commonest_pair_first():
    ranks = {bytes([i]): i for i in range(256)} | {b"an": 256, b" b": 257, b"ban": 258, b"ana": 259, b" ban": 260}
    e = Encoding("x", explicit_n_vocab=300, pat_str="", mergeable_ranks=ranks, special_tokens={"<|endoftext|>": 261, "<|it|>": 262})
    assert e.encode(" banana's") == [260, 259, 39, 115]        # "an" twice, then " b", then the longer ones
    for text in ("ciao, com'è?  sì\n\n 123 日本 👍🏽", "", "   ", "a  b"):
        assert e.decode(e.encode(text)) == text
    assert e.eot_token == 261 and e.encode_single_token("<|it|>") == 262


def slow_dtw(x):
    """Cell by cell, as in the original: numba kept the costs in 64 bits."""
    n, m = x.shape
    cost, trace = np.full((n + 1, m + 1), np.inf), -np.ones((n + 1, m + 1), np.int8)
    cost[0, 0] = 0
    for j in range(1, m + 1):
        for i in range(1, n + 1):
            c0, c1, c2 = cost[i - 1, j - 1], cost[i - 1, j], cost[i, j - 1]
            c, t = (c0, 0) if c0 < c1 and c0 < c2 else (c1, 1) if c1 < c0 and c1 < c2 else (c2, 2)
            cost[i, j], trace[i, j] = x[i - 1, j - 1] + c, t
    trace[0, :], trace[:, 0] = 2, 1
    i, j, path = n, m, []
    while i > 0 or j > 0:
        path.append((i - 1, j - 1))
        i, j = i - (trace[i, j] != 2), j - (trace[i, j] != 1)
    return np.array(path)[::-1].T


def test_the_alignment_is_the_same_done_by_diagonals():
    rng = np.random.default_rng(0)
    for n, m in ((1, 1), (1, 9), (7, 1), (12, 40), (40, 12), (5, 5)):
        for x in (rng.normal(size=(n, m)), rng.integers(0, 3, (n, m))):     # whole numbers: many draws
            assert np.array_equal(dtw(x.astype(np.float32)), slow_dtw(x.astype(np.float32)))
    for _ in range(6):                          # tenths, as long as real words: costs added in 32 bits take another path here
        x = rng.normal(size=(30, 200)).round(1).astype(np.float32)
        assert np.array_equal(dtw(x), slow_dtw(x))


# --- small networks and decoders ----------------------------------------------------------------------

def _field(number, value):
    def var(n):
        out = b""
        while n > 127:
            out, n = out + bytes([n & 127 | 128]), n >> 7
        return out + bytes([n])
    return var(number << 3) + var(value) if isinstance(value, int) else var(number << 3 | 2) + var(len(value)) + value


def test_a_small_onnx_network():
    from plak.music.onnx_mlx import Net

    w = np.array([[1, 2], [3, 4], [5, 6]], np.float32)
    node = lambda op, takes, gives: _field(1, b"".join(_field(1, n) for n in takes) + _field(2, gives) + _field(4, op))  # noqa: E731
    fixed = _field(5, _field(1, 3) + _field(1, 2) + _field(2, 1) + _field(8, b"w") + _field(9, w.tobytes()))
    less = _field(5, _field(2, 1) + _field(8, b"less") + _field(9, struct.pack("<f", 20.0)))
    graph = node(b"MatMul", (b"x", b"w"), b"a") + node(b"Sub", (b"a", b"less"), b"b") + node(b"Relu", (b"b",), b"y") + fixed + less
    net = Net(_field(7, graph + _field(11, _field(1, b"x")) + _field(12, _field(1, b"y"))))
    x = np.array([[1, 1, 1], [2, 2, 2]], np.float32)
    assert net.inputs == ["x"] and np.array_equal(net(x=x)["y"], np.maximum(x @ w - 20, 0))


def test_the_transform_rounds_like_pytorch():
    """The number is the sha256 of what PyTorch 2.16 gives on the GPU for the same input. If it changes with a new MLX, some notes may too."""
    import mlx.core as mx

    from plak.music.rfft import rfft

    n = np.arange(3 * 2048, dtype=np.int64)
    x = (((n * n * 7919 + n * 104729) % 65537 - 32768) / 32768 * 10.0 ** -(n // 2048 * 3)).astype(np.float32).reshape(3, 2048)
    y = np.array(rfft(mx.array(x)))
    assert np.abs(y - np.fft.rfft(x.astype(float))).max() < 2e-5
    assert digest((y + 0).tobytes()) == "cf39f0176707ae1d00c7e658f87478e798fac453895adc944beafe5e7a3d7888"


def test_the_times_of_a_voice_are_products(monkeypatch, tmp_path):
    """The notes are decided on exact ties between these times and those of the attacks: another last bit adds or loses some."""
    from plak.music import onnx_mlx, transcribe_worker

    def net(audio, fmin, fmax):
        frames = np.zeros((1, max(1, audio.shape[1] // 256)), np.float32)
        return {"pitch": frames + 220, "confidence": frames + 1}

    monkeypatch.setattr(onnx_mlx, "Net", lambda _: net)
    (tmp_path / "mono.onnx").write_bytes(b"")
    out = transcribe_worker.mono(np.full((48_000 * 20, 2), 0.1, np.float32), {"mono.onnx": str(tmp_path / "mono.onnx")})
    assert len(out["times"]) == 1250
    assert out["times"].tolist() == [i * 0.016 for i in range(1250)]
    assert out["times"].tolist() != [i * 256 / 16_000 for i in range(1250)]


def test_the_best_notes_of_the_piano():
    """Against every possible choice, on a few frames."""
    from plak.music.transcribe_piano import best_path

    def value(s, k, path):
        return sum(s[a, k, b] for a, b in path)

    def best(s, k, at):        # what can still be earned from `at` on
        single = max(0.0, s[at, k, at])
        if at == len(s) - 1:
            return single
        return single + max(best(s, k, at + 1), *(s[at, k, b] + best(s, k, b) for b in range(at + 1, len(s))))

    s = np.random.default_rng(3).normal(-0.3, 1, (7, 5, 7)).astype(np.float32)
    for k, path in enumerate(best_path(s)):
        assert value(s, k, path) == pytest.approx(best(s, k, 0), abs=1e-5)
        assert all(b <= c for (_, b), (c, _) in zip(path, path[1:]))
    assert all(a >= 4 for path in best_path(s, [4] * 5) for a, _ in path)


def test_a_note_held_across_two_segments_is_one():
    from plak.music import transcribe_multi as m

    def segment(*line):
        made = np.zeros((m.CHANNELS, 20), int)
        made[:, 0], made[:, 1] = m.TIE, m.EOS
        made[0, :len(line)] = line
        return made

    on, off, piano = m.VELOCITY + 1, m.VELOCITY, m.PROGRAM
    first = segment(m.TIE, m.SHIFT + 50, piano, on, m.PITCH + 60, m.SHIFT + 60, on, m.PITCH + 64, m.SHIFT + 90, off, m.PITCH + 64, m.EOS)
    held = segment(piano, m.PITCH + 60, m.TIE, m.SHIFT + 30, piano, off, m.PITCH + 60, m.EOS)
    cut = m.SIZE / m.RATE
    a = m.rows([first, held])
    assert a[:, 2].tolist() == [60, 64] and a[:, :2] == pytest.approx(np.array([[0.5, round(cut * 100) / 100 + 0.3], [0.6, 0.9]]), abs=2e-3)
    b = m.rows([first, segment(m.TIE, m.EOS)])                      # nobody confirms it: it ends where the segment does
    assert b[0, 1] == pytest.approx(cut, abs=2e-3)
    assert m.rows([segment(m.EOS)]).shape == (0, 3)


# --- the files of the notes: from the earlier version, from the network ------------------------------

@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    monkeypatch.delenv("PLAK_MODELS", raising=False)
    monkeypatch.setenv("PLAK_LANG", "en")
    return tmp_path


def digest(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def notes(home, monkeypatch):
    """Two pieces: a checkpoint to convert, and a file to take out of a package. What the network would give, by address."""
    data, _ = small_checkpoint(home)
    made = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        checkpoint.save(made, z, checkpoint.tensors(z))
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as z:
        z.writestr("p/net.onnx", b"network")
    site = {"u:one": data, "u:two": package.getvalue()}

    def weight(name, url):
        return weights.Peso(name, url, digest(site[url]), len(site[url]), "", base="transcribe")

    pieces = (transcribe_env.Piece("one.safetensors", digest(made.getvalue()), weight("one.pt", "u:one"), "yourmt3/last.ckpt", table="state_dict"),
              transcribe_env.Piece("two.onnx", digest(b"network"), weight("two.whl", "u:two"), "venv/net.onnx", "p/net.onnx"))
    monkeypatch.setattr(transcribe_env, "PIECES", pieces)
    asked = []

    def arrive(p, part, arrived, cancelled):
        asked.append(p.url)
        if cancelled and cancelled():
            part.write_bytes(site[p.url][:10])
            raise weights.Annullato
        part.write_bytes(site[p.url])

    monkeypatch.setattr(weights, "_arriva", arrive)
    return site, asked


def root():
    return paths.models_dir() / "transcribe"


def put_old(site):
    for name, data in {"yourmt3/last.ckpt": site["u:one"], "venv/net.onnx": b"network", "venv/bin/python": b"x" * 99}.items():
        (root() / name).parent.mkdir(parents=True, exist_ok=True)
        (root() / name).write_bytes(data)


def left():
    return sorted(str(p.relative_to(root())) for p in root().rglob("*") if p.is_file())


NEW = ["one.safetensors", "two.onnx"]


def test_the_earlier_version_becomes_the_new_one_without_the_network(notes):
    site, asked = notes
    put_old(site)
    assert transcribe_env.ready() and transcribe_env.to_renew()          # nobody is told to download again
    assert transcribe_env.renew in downloads.to_renew()
    transcribe_env.renew()
    assert left() == NEW and not asked and transcribe_env.ready() and not transcribe_env.to_renew()


def test_an_earlier_file_that_is_broken_is_downloaded_again(notes):
    site, asked = notes
    put_old(site)
    (root() / "yourmt3/last.ckpt").write_bytes(site["u:one"][:-300])
    transcribe_env.prepare()
    assert left() == NEW and asked == ["u:one"]


@pytest.mark.parametrize("moment", ["save", "sha256", "replace"])
def test_an_interruption_loses_nothing(notes, monkeypatch, moment):
    site, asked = notes
    put_old(site)
    before = left()

    class Off(BaseException):
        """The process dies here: nothing after this runs."""

    def die(*_):
        raise Off

    with monkeypatch.context() as m:
        m.setattr(*{"save": (checkpoint, "save"), "sha256": (weights, "sha256"), "replace": (transcribe_env.os, "replace")}[moment], die)
        with pytest.raises(Off):
            transcribe_env.renew()
    assert set(before) <= set(left()) and transcribe_env.ready()
    (root() / "one.safetensors.new").write_bytes(b"half")               # what a kill would leave
    transcribe_env.renew()
    assert left() == NEW and not asked


def test_a_full_disk_leaves_the_earlier_version(notes, monkeypatch):
    site, _ = notes
    put_old(site)
    before = left()

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(checkpoint, "save", full)
    with pytest.raises(OSError):
        transcribe_env.renew()
    assert left() == before and transcribe_env.ready()


def test_what_cannot_be_removed_is_said_once(notes, monkeypatch):
    site, _ = notes
    put_old(site)
    monkeypatch.setattr(files, "remove", lambda *_: False)
    with pytest.raises(OSError, match="could not be removed"):          # so the renewal stops trying until the next start
        transcribe_env.renew()
    assert transcribe_env.ready() and set(NEW) <= set(left())


def everything(folder):
    """What is there and when it was touched, folders included."""
    return {str(p.relative_to(folder)): (p.lstat().st_ino, p.lstat().st_size, p.lstat().st_mtime_ns) for p in [folder, *folder.rglob("*")]}


@pytest.fixture(params=["PLAK_MODELS", "link"])
def shared(request, home, monkeypatch, tmp_path_factory):
    """Models that may belong to someone else: a folder of theirs, or a link to it."""
    folder = tmp_path_factory.mktemp("theirs") / "models"
    folder.mkdir()
    if request.param == "link":
        (home / "models").symlink_to(folder)
    else:
        monkeypatch.setenv("PLAK_MODELS", str(folder))
    return folder


def test_among_the_models_of_others_nothing_is_written(notes, shared):
    site, asked = notes
    put_old(site)
    before = everything(shared)
    assert transcribe_env.ready() and not transcribe_env.to_renew()
    transcribe_env.prepare()
    transcribe_env.renew()
    downloads.renew(lambda: False)
    assert everything(shared) == before and not asked
    # the old files are read as they are, in memory
    one, two = transcribe_env.PIECES
    assert digest(transcribe_env.content(one.file, str(root() / one.old)).read()) == one.sha
    assert transcribe_env.content(two.file, str(root() / two.old)).read() == b"network"
    assert everything(shared) == before


def test_among_the_models_of_others_nothing_is_installed(notes, words, shared):
    asked = notes[1]
    before = everything(shared)
    with pytest.raises(transcribe_env.TranscriptionError, match="outside.* transcription model"):
        transcribe_env.prepare()
    with pytest.raises(lyrics.LyricsError, match="outside.* lyrics model"):
        lyrics.prepare()
    assert everything(shared) == before and not asked and not words[2]


def test_the_lyrics_of_others_are_read_as_they_are(words, shared):
    code, model, asked = words
    put_old_lyrics(code, model)
    before = everything(shared)
    assert lyrics.ready() and lyrics._code() == lyrics._old() and not lyrics.to_renew()
    lyrics.prepare()
    lyrics.renew()
    downloads.renew(lambda: False)
    assert everything(shared) == before and not asked


@pytest.mark.parametrize("wrong", [b"", b"half", None])
def test_a_new_file_is_believed_for_what_it_holds(notes, wrong):
    """Someone may have left it there halfway, or from another version."""
    site, asked = notes
    put_old(site)
    transcribe_env.renew()
    path = root() / "two.onnx"
    path.write_bytes(b"NETWORK" if wrong is None else wrong)            # None: as long as the right one
    assert not transcribe_env.ready()
    transcribe_env.prepare()
    assert path.read_bytes() == b"network" and transcribe_env.ready() and asked == ["u:two"] and left() == NEW


def test_new_files_already_there_and_right_are_kept(notes):
    site, asked = notes
    put_old(site)
    transcribe_env.renew()
    put_old(site)                                                       # both versions side by side
    before = [(root() / n).stat().st_ino for n in NEW]
    transcribe_env.renew()
    assert [(root() / n).stat().st_ino for n in NEW] == before and left() == NEW and not asked


def test_from_nothing_cancelled_and_resumed(notes):
    _, asked = notes
    assert not transcribe_env.ready()
    stop = iter((False, True))
    with pytest.raises(transcribe_env.TranscriptionError, match="Canceled"):
        transcribe_env.prepare(cancelled=lambda: next(stop))
    assert left() == ["one.pt", "two.whl.part"]
    transcribe_env.prepare()
    assert left() == NEW and asked == ["u:one", "u:two", "u:two"]       # what had arrived is not asked for again


# --- the lyrics ---------------------------------------------------------------------------------------

@pytest.fixture
def words(home, monkeypatch):
    code = {name: f"# {name}\n".encode() for name in lyrics._FILES}
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as z:
        for name, data in code.items():
            z.writestr(f"mlx_whisper/{name}", data)
    model = b"w" * 5000
    site = {"u:model": model, "u:code": package.getvalue()}
    monkeypatch.setattr(lyrics, "MODEL", weights.Peso("whisper/weights.npz", "u:model", digest(model), len(model), "", base="parole"))
    monkeypatch.setattr(lyrics, "CODE", weights.Peso("code.whl", "u:code", digest(site["u:code"]), len(site["u:code"]), "", base="parole"))
    monkeypatch.setattr(lyrics, "_FILES_SHA", digest(b"".join(code.values())))
    asked = []

    def arrive(p, part, *_):
        asked.append(p.url)
        part.write_bytes(site[p.url])

    monkeypatch.setattr(weights, "_arriva", arrive)
    return code, model, asked


def put_old_lyrics(code, model):
    for name, data in code.items():
        path = lyrics._old() / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (lyrics._root() / "whisper").mkdir()
    (lyrics._root() / "whisper/weights.npz").write_bytes(model)
    (lyrics._root() / "whisper/config.json").write_text(json.dumps(lyrics.CONFIG))


def test_the_lyrics_keep_their_weights_and_lose_the_environment(words):
    code, model, asked = words
    put_old_lyrics(code, model)
    before = (lyrics._root() / "whisper/weights.npz").stat()
    assert lyrics.ready() and lyrics.renew in downloads.to_renew()
    lyrics.renew()
    after = (lyrics._root() / "whisper/weights.npz").stat()
    assert lyrics.ready() and not lyrics.to_renew() and not asked and (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)
    assert sorted(p.name for p in lyrics._root().iterdir()) == ["lib", "whisper"]


def test_lyrics_code_that_was_changed_is_not_kept(words):
    code, model, asked = words
    put_old_lyrics(code, model)
    (lyrics._old() / "decoding.py").write_text("something else")
    lyrics.prepare()
    assert lyrics.ready() and asked == ["u:code"] and (lyrics._lib() / "mlx_whisper/decoding.py").read_bytes() == code["decoding.py"]


def test_the_lyrics_from_nothing(words):
    _, _, asked = words
    assert not lyrics.ready()
    lyrics.prepare()
    assert lyrics.ready() and asked == ["u:code", "u:model"]
    assert sorted(p.name for p in lyrics._root().iterdir()) == ["lib", "whisper"]
    assert json.loads((lyrics._root() / "whisper/config.json").read_text())["n_mels"] == 128
    lyrics.prepare()
    assert len(asked) == 2


def test_lyrics_files_that_are_half_there_are_made_again(words):
    code, _, asked = words
    lyrics.prepare()
    (lyrics._lib() / "mlx_whisper/timing.py").write_text("half")
    (lyrics._root() / "whisper/config.json").write_text("{")
    assert not lyrics.ready()
    lyrics.prepare()
    assert lyrics.ready() and asked == ["u:code", "u:model", "u:code"] and (lyrics._lib() / "mlx_whisper/timing.py").read_bytes() == code["timing.py"]


def test_mlx_whisper_is_loaded_without_leaving_a_trace(tmp_path):
    """Its folder may belong to someone else, and beside it, in an old environment, there are other versions of our libraries."""
    package = tmp_path / "site/mlx_whisper"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("from . import timing\nimport tiktoken, numba, tqdm, huggingface_hub\n")
    (package / "timing.py").write_text("import numpy\ndtw = None\n")
    (tmp_path / "site/numpy.py").write_text("raise ImportError('not this one')\n")
    before = everything(tmp_path)
    code = f"import sys; from plak.music.lyrics_libs import dtw, whisper; assert whisper({str(package)!r}).timing.dtw is dtw"
    subprocess.run([sys.executable, "-c", code], check=True, env={k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"})
    assert everything(tmp_path) == before
