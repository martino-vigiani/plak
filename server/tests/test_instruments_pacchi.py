"""Packs on disk: nothing is lost in the FLAC, in the conversion, or in rendering a piece at a time."""
from __future__ import annotations

import errno
import json
import os
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from plak.core.models import Note
from plak.instruments import conversion, packfile, pacchi

SR = 48_000


def region(c, lo, hi, **more):
    return {"c": c, "lo": lo, "hi": hi, "lv": 0, "hv": 127, "root": (lo + hi) // 2, "tr": 1.0, "g": .5, "pan": 0.0, "rr": [1, 1], "vt": .5, "a": .001, "h": 0, "d": 0,
            "s": 1, "r": .2, "un": False, **more}


@pytest.fixture
def packs(tmp_path, monkeypatch):
    """An old pack: a one-shot, a loop and an organ pipe with its release, mono and stereo."""
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    monkeypatch.delenv("PLAK_INSTRUMENTS", raising=False)
    monkeypatch.setattr(pacchi, "_aperti", {})
    monkeypatch.setattr(pacchi, "_memoria", pacchi._Memoria(pacchi.MEMORIA))
    d = tmp_path / "instruments/packs"
    d.mkdir(parents=True)
    r, pcm, samples, regions, at = np.random.default_rng(1), [], [], [], 0
    for i in range(24):
        n, ch, kind = 30_000 + 4_000 * i, 1 + i % 2, i % 3
        t = np.arange(n)[:, None]
        x = 12_000 * np.sin(2 * np.pi * (200 + 10 * i) * t / SR + np.arange(ch)) * np.exp(-t / (20_000 if kind == 0 else 1e9)) + r.normal(0, 300, (n, ch))
        loop = (0, 0, 0) if kind == 0 else (n // 2, n - 50, 200)
        samples.append({"pos": at, "n": n, "ch": ch, "sr": SR, "g": .9, "ls": loop[0], "le": loop[1], "xf": loop[2], "per": SR / (200 + 10 * i)})
        pcm.append(np.clip(np.rint(x), -32768, 32767).astype("<i2").ravel())
        at += n * ch
        if kind == 2:       # the sample before this one is its attack
            regions += [region(i - 1, 34 + 2 * i, 37 + 2 * i, rg=i), region(i, 34 + 2 * i, 37 + 2 * i, rg=i, rel=2, mx=1e9)]
        elif kind == 0:
            regions.append(region(i, 34 + 2 * i, 37 + 2 * i))
    np.concatenate(pcm).tofile(d / "x.i16")
    (d / "x.json").write_text(json.dumps({"versione": 1, "campioni": samples, "strumenti": {"s": {"regioni": regions, "lo": 34, "hi": 90}}}))  # it
    return d


def notes(n=150, seconds=9.0):
    r = np.random.default_rng(2)
    return [Note(pitch=int(r.integers(34, 84)), start=float(r.uniform(0, seconds)), duration=float(r.choice([.05, .4, 2])), velocity=float(r.uniform(.1, 1))) for _ in range(n)]


def play(monkeypatch=None, memory=None, poison=False, **k):
    pacchi._aperti.clear()
    m = pacchi._memoria = pacchi._Memoria(memory or pacchi.MEMORIA)
    if memory:
        monkeypatch.setattr(pacchi, "MEMORIA", memory)
    if poison:      # what is not decoded must not be read
        def loud(data, into, frames, real=packfile.decode):
            into[:] = 32767
            return real(data, into, frames)
        monkeypatch.setattr(packfile, "decode", loud)
    return pacchi.rendi("x", "s", notes(), 10 * SR, 14 * SR, **k), m


def test_same_bits_after_the_conversion(packs, monkeypatch):
    before, _ = play()
    raw = np.fromfile(packs / "x.i16", "<i2")
    index = (packs / "x.json").read_bytes()
    made = packfile.convert("x")
    assert not (packs / "x.i16").exists() and (packs / "x.json").read_bytes() == index and made["after"] < made["before"]
    with packfile.Reader(packs / "x.flacs", index) as r:
        for i, c in enumerate(json.loads(index)["campioni"]):  # it
            x = packfile.decode(r.data(i), np.empty((c["n"], c["ch"]), np.int16), c["n"])
            assert np.array_equal(x.ravel(), raw[c["pos"]: c["pos"] + c["n"] * c["ch"]])
    assert np.abs(before).max() > .05 and np.array_equal(before, play()[0])
    assert pacchi.esiste("x") and packfile.old() == []


def test_a_render_in_pieces_and_only_what_plays(packs, monkeypatch):
    before, _ = play()
    packfile.convert("x")
    whole, m = play(monkeypatch, poison=True)
    assert np.array_equal(before, whole)
    small, m = play(monkeypatch, memory=600_000, poison=True)
    assert np.array_equal(before, small) and m.byte <= 600_000


def test_short_notes_decode_a_short_piece(packs, monkeypatch):
    packfile.convert("x")
    pacchi._aperti.clear()
    m = pacchi._memoria = pacchi._Memoria(pacchi.MEMORIA)
    n = [Note(pitch=72, start=0, duration=.05, velocity=.8)]
    pacchi.rendi("x", "s", n, SR)
    (x, frames), = m.dati.values()
    assert frames < len(x) / 2


def test_many_threads_with_a_tiny_memory(packs, monkeypatch):
    before, _ = play()
    packfile.convert("x")
    play(monkeypatch, memory=600_000)
    with ThreadPoolExecutor(6) as ex:
        for x in ex.map(lambda _: pacchi.rendi("x", "s", notes(), 10 * SR, 14 * SR), range(18)):
            assert np.array_equal(before, x)


@pytest.mark.parametrize("wait", [.0, .1, .2, .35, .5, .7, .9, 1.2])
def test_killed_at_any_moment(packs, wait):
    """kill -9 while it converts, again and again: something always plays, and the end result is right."""
    before, _ = play()
    code = "from plak.instruments import packfile\nimport time\nreal = packfile.encode\n" \
           "def slow(x):\n    time.sleep(.03)\n    return real(x)\npackfile.encode = slow\nprint('go', flush=True)\npackfile.convert('x')"
    for _ in range(3):
        if not packfile.old():
            break
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, env=os.environ)
        p.stdout.readline()
        time.sleep(wait)
        p.send_signal(signal.SIGKILL)
        p.wait()
        p.stdout.close()
        assert np.array_equal(before, play()[0])
    if packfile.old():
        packfile.convert("x")
    assert sorted(f.name for f in packs.iterdir()) == ["x.flacs", "x.json"] and np.array_equal(before, play()[0])


def test_it_goes_on_from_where_it_was(packs, monkeypatch):
    real, seen = packfile.encode, []

    def stops(x):
        seen.append(1)
        if len(seen) == 10:
            raise KeyboardInterrupt
        return real(x)
    monkeypatch.setattr(packfile, "encode", stops)
    with pytest.raises(KeyboardInterrupt):
        packfile.convert("x")
    (tmp,) = packs.glob(".x.*.tmp")
    with tmp.open("r+b") as f:      # the last record half written
        f.truncate(f.seek(0, 2) - 100)
    packfile.convert("x")
    assert len(seen) == 10 + 24 - 8


def test_full_disk(packs, monkeypatch):
    before, _ = play()
    monkeypatch.setattr(packfile, "SPARE", 1 << 60)
    with pytest.raises(OSError) as e:
        packfile.convert("x")
    assert e.value.errno == errno.ENOSPC
    monkeypatch.setattr(packfile, "SPARE", 0)
    monkeypatch.setattr(packfile.Writer, "add", lambda self, x: (_ for _ in ()).throw(OSError(errno.ENOSPC, "full")))
    with pytest.raises(OSError):
        packfile.convert("x")
    assert sorted(f.name for f in packs.iterdir()) == ["x.i16", "x.json"] and np.array_equal(before, play()[0])


def test_damaged_pack(packs):
    before, _ = play()
    raw = (packs / "x.i16").read_bytes()
    packfile.convert("x")
    f = packs / "x.flacs"
    good = f.read_bytes()
    for at in (5_000, len(good) - 60, len(good) - 10):     # a sample, the table, the tail
        f.write_bytes(good[:at] + bytes([good[at] ^ 1]) + good[at + 1:])
        with pytest.raises(packfile.Damaged, match="--solo x"):
            play()
    f.write_bytes(good[:-5000])
    with pytest.raises(packfile.Damaged):
        play()
    (packs / "x.i16").write_bytes(raw)      # with the old one still there, that plays, and the conversion makes a new one
    assert np.array_equal(before, play()[0])
    packfile.convert("x")
    assert f.read_bytes() == good and not (packs / "x.i16").exists()


@pytest.mark.parametrize("how", ["variable", "variable on the home itself", "link to instruments", "link to packs"])
def test_only_plaks_own_folder(packs, tmp_path, monkeypatch, how):
    """Someone else's packs are played as they are: no conversion, no thread, not one file written, changed or removed."""
    before, _ = play()
    if how.startswith("variable"):
        monkeypatch.setenv("PLAK_INSTRUMENTS", str(tmp_path / "instruments"))
    if how != "variable on the home itself":
        monkeypatch.setenv("PLAK_HOME", str(tmp_path / "other"))
        (tmp_path / "other/instruments").mkdir(parents=True)
    if how == "link to instruments":
        (tmp_path / "other/instruments").rmdir()
        (tmp_path / "other/instruments").symlink_to(tmp_path / "instruments")
    elif how == "link to packs":
        (tmp_path / "other/instruments/packs").symlink_to(packs)

    def state():
        return [(f.name, f.stat().st_mtime_ns, f.stat().st_ino, f.stat().st_size) for f in sorted(packs.iterdir())], packs.stat().st_mtime_ns
    was = state()
    assert packfile.old() == []
    c = conversion.Conversion(lambda: False, calm=0, look=.01)
    assert c.thread.ident is None
    with pytest.raises(PermissionError):
        packfile.convert("x")
    assert np.array_equal(before, play()[0]) and state() == was


def test_it_waits_for_calm(packs):
    busy = threading.Event()
    busy.set()
    c = conversion.Conversion(busy.is_set, calm=.2, look=.05)
    time.sleep(.6)
    assert (packs / "x.i16").exists()
    busy.clear()
    c.thread.join(60)
    assert not c.thread.is_alive() and packfile.old() == [] and not (packs / "x.i16").exists()
    assert not conversion.Conversion(busy.is_set).thread.is_alive()     # nothing left: no thread


def test_the_builder_writes_the_new_format(packs):
    from plak.instruments import campioni
    x = np.random.default_rng(3).normal(0, .2, (5000, 2)).astype(np.float32)
    (packs / ".x.0123abcd.flacs.tmp").write_bytes(b"a conversion left halfway")
    p = campioni.Pacco(packs, "x")
    p.campione(x, 44_100)
    p.strumenti["s"] = {"regioni": [], "lo": 0, "hi": 1}
    p.chiudi()
    assert sorted(f.name for f in packs.iterdir()) == ["x.flacs", "x.json"]
    with packfile.Reader(packs / "x.flacs", (packs / "x.json").read_bytes()) as r:
        got = packfile.decode(r.data(0), np.empty((5000, 2), np.int16), 5000)
    assert np.array_equal(got, np.round(x / np.abs(x).max() * 32600).astype(np.int16))
