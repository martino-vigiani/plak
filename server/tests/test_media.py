"""Importazione, pesi, processo di lavoro, traduzione dell'analisi: niente rete e niente modelli."""
import os
import pickle
import subprocess
import sys
import time
import zipfile

import numpy as np
import pytest

from plak.media import analysis, ckpt, importer, separation, sep_worker, weights
from plak.media.processo import Processo, scambio
from plak.media.servizio import condivisa
from plak.media.yt_worker import spiega
from test_core_support import *  # noqa: F403
from test_core_support import sine


# --- link e file ------------------------------------------------------------------

@pytest.mark.parametrize("url", ["", "ciao", "file:///etc/passwd", "ftp://a.it/x", "javascript:alert(1)", "https://", "http://a:99999/x",
                                 "https://a.it/x y", "--exec=ls", "https://tizio:segreto@a.it/x"])
def test_bad_links(url):
    with pytest.raises(importer.ErroreImport):
        importer.controlla_url(url)


def test_good_links():
    assert importer.controlla_url(" https://youtu.be/abc?t=3 ") == "https://youtu.be/abc?t=3"
    assert importer.controlla_url("www.youtube.com/watch?v=abc") == "https://www.youtube.com/watch?v=abc"


def test_errors_in_italian():
    assert "privato" in spiega("ERROR: [youtube] x: Private video. Sign in if you've been granted access")
    assert spiega("ERROR: [youtube] dQw4w9WgXcQ: Boh strano; please report this") == "Lo scaricamento non è riuscito: Boh strano"


def _ffmpeg(*args):
    subprocess.run([importer.programma("ffmpeg"), "-v", "error", "-y", *map(str, args)], check=True)


def test_decode_mono_44k_to_stereo_48k(tmp_path):
    f = tmp_path / "-strano nome.m4a"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=44100:duration=2", "-ac", 1, "-metadata", "title=Prova", f)
    a = importer.decode(f)
    assert a.dtype == np.float32 and a.shape[1] == 2 and abs(len(a) - 96_000) < 3000
    assert np.array_equal(a[:, 0], a[:, 1])
    s = np.abs(np.fft.rfft(a[24_000:72_000, 0]))
    assert s.argmax() == 1000  # un secondo esatto a 48 kHz: il bin è la frequenza
    assert importer.sonda(f)["title"] == "Prova"


def test_decode_refuses_non_audio(tmp_path):
    (tmp_path / "a.mp3").write_text("non sono musica")
    with pytest.raises(importer.ErroreImport, match="a.mp3"):
        importer.decode(tmp_path / "a.mp3")
    with pytest.raises(importer.ErroreImport, match="non esiste"):
        importer.decode(tmp_path / "manca.wav")


def test_disguised_playlists_cannot_reach_other_files(tmp_path):
    """Senza la lista chiusa ffmpeg aprirebbe davvero `segreto.ts`: è leggibile e il percorso è giusto."""
    segreto = tmp_path / "segreto.ts"
    _ffmpeg("-f", "lavfi", "-i", "sine=duration=2", "-c:a", "aac", "-f", "mpegts", segreto)
    assert importer.sonda(segreto)["duration"] > 1
    finti = {
        "hls.mp3": f"#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:2,\n{segreto}\n#EXT-X-ENDLIST\n",
        "concat.mp3": f"ffconcat version 1.0\nfile {segreto.name}\n",
        "sdp.wav": "v=0\no=- 0 0 IN IP4 127.0.0.1\ns=x\nc=IN IP4 127.0.0.1\nt=0 0\nm=audio 5004 RTP/AVP 0\n",
        "dash.m4a": '<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static"><Period/></MPD>',
    }
    for nome, testo in finti.items():
        (tmp_path / nome).write_text(testo)
        for prova in (importer.sonda, importer.decode):
            with pytest.raises(importer.ErroreImport, match="non è un file audio|non contiene audio"):
                prova(tmp_path / nome)
    concat = subprocess.run([importer.programma("ffprobe"), "-v", "error", "-show_entries", "format=duration", tmp_path / "concat.mp3"], capture_output=True)
    assert b"duration=" in concat.stdout  # controprova: senza le nostre opzioni il finto mp3 si apre


@pytest.mark.parametrize("est", ["wav", "flac", "aiff", "mp3", "m4a", "ogg", "opus", "mka", "webm", "caf", "mp4", "avi"])
def test_real_formats_are_read(tmp_path, est):
    f = tmp_path / f"a.{est}"
    codec = {"opus": ["-c:a", "libopus"], "webm": ["-c:a", "libopus"], "ogg": ["-c:a", "libopus"]}.get(est, [])
    _ffmpeg("-f", "lavfi", "-i", "sine=duration=1", *codec, f)
    assert abs(len(importer.decode(f)) - 48_000) < 4000


# --- pesi -------------------------------------------------------------------------

def _zip(path, oggetto: bytes):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("m/data.pkl", oggetto)
    return path


def test_ckpt_never_runs_code(tmp_path):
    class Cattivo:
        def __reduce__(self):
            return os.mkdir, (str(tmp_path / "eseguito"),)

    with pytest.raises(pickle.UnpicklingError, match="non ammesso"):
        ckpt.leggi(_zip(tmp_path / "x.ckpt", pickle.dumps({"a": Cattivo()})))
    assert not (tmp_path / "eseguito").exists()


@pytest.fixture
def sito(home, monkeypatch):
    """Un server locale che serve 25 MB e conosce Range."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    monkeypatch.delenv("PLAK_MODELS", raising=False)  # i pesi finti non vanno nella cartella vera
    dati = np.random.default_rng(1).bytes(25_000_000)
    richieste = []

    class Pagina(BaseHTTPRequestHandler):
        def do_GET(self):
            da = int((self.headers.get("Range") or "bytes=0-")[6:-1])
            richieste.append(da)
            self.send_response(206 if da else 200)
            self.send_header("Content-Length", str(len(dati) - da))
            self.end_headers()
            try:
                self.wfile.write(dati[da:])
            except OSError:
                pass

        def log_message(self, *a): ...

    s = ThreadingHTTPServer(("127.0.0.1", 0), Pagina)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}/f", dati, richieste
    s.shutdown(), s.server_close()


def test_download_says_mb_can_stop_and_resumes(sito):
    import hashlib

    url, dati, richieste = sito
    p = weights.Peso("prova/m.bin", url, hashlib.sha256(dati).hexdigest(), len(dati), "")
    detti = []
    with pytest.raises(weights.Annullato):
        weights.scarica_tutti([p], "il modello di prova", lambda f, m: detti.append(m), lambda: len(detti) > 1)
    assert not weights.presente(p) and detti[0] == "Download: il modello di prova, solo la prima volta: 0 di 25 MB"
    detti.clear()
    weights.scarica_tutti([p], "il modello di prova", lambda f, m: detti.append(m))
    assert weights.presente(p) and richieste[1] >= 9_000_000 and detti[-1].endswith("25 di 25 MB") and len(detti) < 6
    assert (weights.cartella() / p.file).read_bytes() == dati
    weights.scarica_tutti([p], "il modello di prova")
    assert len(richieste) == 2  # già presente: nessuna richiesta


def test_weights_with_wrong_content_are_refused(sito):
    url, dati, _ = sito
    p = weights.Peso("prova/finto.bin", url, "0" * 64, len(dati), "")
    with pytest.raises(weights.ErroreModello, match="non corrisponde"):
        weights.scarica(p)
    assert os.listdir(weights.cartella() / "prova") == []


# --- processo di lavoro -----------------------------------------------------------

LAVORO = """
import os, sys, time
sys.path.insert(0, {qui!r})
import numpy as np
from servizio import condivisa, servi
def doppio(ctx, audio, frame):
    x = np.frombuffer(condivisa(audio, frame * 8), np.float32)
    x *= 2
def somma(ctx, a, b):
    print("rumore che non deve finire nel canale")
    return a + b
def lungo(ctx, passo=0.01):
    for i in range(1000):
        ctx.avanza(i / 1000, "conto"); time.sleep(passo)
def sordo(ctx): time.sleep(60)
def muori(ctx): os._exit(9)
def rompi(ctx): raise ValueError("no")
servi(dict(doppio=doppio, somma=somma, lungo=lungo, sordo=sordo, muori=muori, rompi=rompi, pid=lambda ctx: os.getpid()), quiete=0.5)
"""


@pytest.fixture
def lavoro(home):
    codice = LAVORO.format(qui=str(os.path.dirname(weights.__file__)))
    p = Processo("prova", lambda: [sys.executable, "-c", codice])
    yield p
    p.chiudi()
    assert p.pid is None


def test_worker_stays_warm_then_leaves(lavoro):
    assert lavoro.chiama("somma", {"a": 2, "b": 3}) == 5
    primo = lavoro.chiama("pid", {})
    assert lavoro.chiama("pid", {}) == primo
    time.sleep(1.2)
    assert lavoro.pid is None                       # si è chiuso da solo
    assert lavoro.chiama("pid", {}) not in (None, primo)  # e riparte quando serve


def test_worker_cancel_is_quick(lavoro):
    visti = []
    with pytest.raises(weights.Annullato):
        lavoro.chiama("lungo", {}, lambda f, m: visti.append(f), lambda: len(visti) > 5)
    primo = lavoro.pid
    assert primo and visti == sorted(visti) and lavoro.chiama("pid", {}) == primo  # collaborativo: resta caldo
    t = time.monotonic()
    with pytest.raises(weights.Annullato):
        lavoro.chiama("sordo", {}, None, lambda: time.monotonic() - t > 0.2)
    assert time.monotonic() - t < 2.2 and lavoro.pid is None


def test_worker_errors_and_crash(lavoro):
    with pytest.raises(weights.ErroreModello, match="no"):
        lavoro.chiama("rompi", {})
    with pytest.raises(weights.ErroreModello, match="interrotto"):
        lavoro.chiama("muori", {})
    assert lavoro.chiama("somma", {"a": 1, "b": 1}) == 2


def test_audio_passes_in_memory_and_leaves_nothing(lavoro):
    with scambio(1000, 2) as (nome, x):
        x[:] = 0.25
        lavoro.chiama("doppio", {"audio": nome, "frame": 1000})
        with pytest.raises(FileNotFoundError):
            condivisa(nome, 8000)                   # aperta dall'altro, il nome non c'è già più
    assert (x == 0.5).all()                         # e i dati restano di chi li tiene
    with pytest.raises(RuntimeError), scambio(10) as (nome, _):
        raise RuntimeError                          # il processo non è mai partito
    with pytest.raises(FileNotFoundError):
        condivisa(nome, 40)


# --- separazione, senza modello ---------------------------------------------------

class Identita:
    """Rete finta: ogni traccia è il mix per un fattore. La ricucitura dei blocchi deve ridare l'ingresso."""
    stems, chunk = ("a", "b"), 4096

    def __call__(self, x):
        import mlx.core as mx
        return mx.stack([x * 0.25, x * 0.75])


@pytest.mark.parametrize("n", [1, 700, 4096, 30_001])
@pytest.mark.parametrize("passo", [2048, 3072])
def test_chunks_join_without_seams(n, passo):
    x = np.random.default_rng(0).normal(0, 0.1, (2, n)).astype(np.float32)
    y = sep_worker.separa_44k(Identita(), x, passo)
    assert y.shape == (2, 2, n)
    np.testing.assert_allclose(y[0], x * 0.25, atol=1e-6)
    np.testing.assert_allclose(y[1], x * 0.75, atol=1e-6)


def test_absent_instruments_go_away_without_losing_audio():
    voci = {"vocals": sine(300, 2, 0.3), "drums": sine(90, 2, 0.2), "piano": sine(500, 2, 0.0003), "other": sine(700, 2, 0.0001)}
    mix = sum(voci.values())
    out = separation.solo_presenti(voci, mix)
    assert list(out) == ["vocals", "drums"]
    np.testing.assert_allclose(sum(out.values()), mix, atol=1e-6)
    piano_piano = {n: a * 0.004 for n, a in voci.items() if n in ("vocals", "drums")}  # un brano registrato basso resta intero
    assert list(separation.solo_presenti(piano_piano, sum(piano_piano.values()), "drums")) == ["vocals", "drums"]


# --- analisi ----------------------------------------------------------------------

def test_simple_chord_names():
    casi = {("F#m7(9)/E", "m7"): "F#m7", ("CM7", "M7"): "Cmaj7", ("Bbadd9", "add9"): "Bb", ("G7sus4", "7sus4"): "Gsus4",
            ("Bm7-5", "m7-5"): "Bm7b5", ("C", ""): "C", ("Am", "m"): "Am", ("Edim7", "dim7"): "Edim", ("N", None): "N"}
    for (simbolo, q), atteso in casi.items():
        assert analysis.nome_semplice(simbolo, q) == atteso


def _grezzi(bpm, n, metro=(4, 4), **altro):
    passo = 60 / bpm
    return {"beats": [i * passo for i in range(n)], "downbeats": [i * passo for i in range(0, n, metro[0])],
            "bars": [{"beats": metro[0], "unit": metro[1]}] * (n // metro[0]), "keys": [], "chords": [], "sections": [], **altro}


@pytest.mark.parametrize("bpm,atteso,metro", [(96, 96, (4, 4)), (150, 150, (3, 4)), (240, 120, (4, 4)), (40, 80, (4, 4))])
def test_tempo_and_meter(bpm, atteso, metro):
    r = analysis.traduci(_grezzi(bpm, 64, metro if bpm != 40 else (2, 4)), 64 * 60 / bpm)
    assert r["bpm"] == atteso and r["time_signature"] == metro
    assert abs(np.median(np.diff(r["beats"])) - 60 / atteso) < 1e-3
    assert abs(np.median(np.diff(r["downbeats"])) - metro[0] * 60 / atteso) < 1e-3
    assert set(r["downbeats"]) <= set(r["beats"])


def test_chords_snap_to_beats_and_merge():
    g = _grezzi(120, 16, chords=[{"start": 0.04, "end": 1.97, "symbol": "Am7", "quality": "m7"}, {"start": 1.97, "end": 3.1, "symbol": "Am7/G", "quality": "m7"},
                                 {"start": 3.1, "end": 8.4, "symbol": "Dm", "quality": "m"}],
                keys=[{"start": 0, "end": 5, "key": "A:minor"}, {"start": 5, "end": 8, "key": "C:major"}])
    r = analysis.traduci(g, 8.0)
    assert r["chords"] == [{"start": 0.0, "end": 3.0, "name": "Am7"}, {"start": 3.0, "end": 8.0, "name": "Dm"}]
    assert r["key"] == "A minor"


def test_sections_named_only_when_recognised():
    s = lambda *e: [{"start": i * 10 - 0.2, "end": i * 10 + 9.8, "label": x} for i, x in enumerate(e)]  # noqa: E731
    nomi = lambda *e: [x["label"] for x in analysis._sezioni(s(*e), 100)]  # noqa: E731
    assert nomi("intro", "verse", "verse", "chorus", "outro") == ["Intro", "Strofa", "Ritornello", "Finale"]
    assert nomi("intro", "verse", "inst", "verse") == ["Intro", "A", "B", "A"]
    prima = analysis._sezioni(s("verse", "verse"), 15)
    assert prima == [{"start": 0.0, "end": 15.0, "label": "A"}]


def test_silence_is_not_analysed(home):
    r = analysis.analyze(np.zeros((480_000, 2), np.float32))
    assert r["beats"] == [] and r["chords"] == []
