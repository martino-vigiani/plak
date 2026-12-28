"""Le parole cantate, ognuna col suo istante. Whisper large-v3 (Apache 2.0) sulla voce già separata.

Le parole appartengono all'audio, non al progetto: si ricordano per asset e seguono le clip quando si tagliano, si spostano
o si cambia tempo. I pesi (models/parole) arrivano al primo uso.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unicodedata
import zipfile
from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import numpy as np

from plak.core import files, paths, ram
from plak.core.errors import PlakError
from plak.core.fetching import fetching
from plak.core.lang import mark, t
from plak.core.models import SAMPLE_RATE, Project
from plak.media import weights
from plak.media.processo import scambio
from plak.media.weights import Peso

_HUB = "https://huggingface.co/mlx-community/whisper-large-v3-mlx/resolve/49e6aa286ad60c14352c404340ded53710378a11/"
MODEL = Peso("whisper/weights.npz", _HUB + "weights.npz", "05ff791ce3630fae47e7c51004e9666204d786246ec07cac6110af768099b40d", 3_083_520_416, "Apache 2.0", base="parole")
CODE = Peso("mlx_whisper-0.4.3.whl", "https://files.pythonhosted.org/packages/22/b7/a35232812a2ccfffcb7614ba96a91338551a660a0e9815cee668bf5743f0/mlx_whisper-0.4.3-py3-none-any.whl",
            "6b82b6597a994643a3e5496c7bc229a672e5ca308458455bfe276e76ae024489", 890_544, "MIT", base="parole")
WEIGHTS = (CODE, MODEL)
# What we use of mlx-whisper, which is only Python; its libraries (0.5 GB) are not needed, see lyrics_libs.py. The sha256 is of these files in a row.
_FILES = ("__init__.py", "_version.py", "audio.py", "decoding.py", "load_models.py", "timing.py", "tokenizer.py", "transcribe.py", "whisper.py",
          "assets/mel_filters.npz", "assets/multilingual.tiktoken")
_FILES_SHA = "65e69be9c6aea937063526b654a1f45cbf0e9a1eb55354b18ad8b1a72415a0fe"
CONFIG = {"n_mels": 128, "n_audio_ctx": 1500, "n_audio_state": 1280, "n_audio_head": 20, "n_audio_layer": 32, "n_vocab": 51866,
          "n_text_ctx": 448, "n_text_state": 1280, "n_text_head": 20, "n_text_layer": 32, "model_type": "whisper"}
RATE = 16_000
VERSION = 2         # 2: riempie i versi saltati e appoggia le parole alla voce; chi ha la 1 si riascolta quando serve
_preparing = threading.Lock()
_listening = threading.Lock()     # il modello pesa 4 GB: due insieme no


class LyricsError(PlakError):
    pass


def _root() -> Path:
    return paths.models_dir() / "parole"


def _lib() -> Path:
    return _root() / "lib"


def _old() -> Path:
    """Up to December 2026 mlx-whisper had a Python environment of its own."""
    return _root() / "venv/lib/python3.12/site-packages/mlx_whisper"


def _files(read: Callable[[str], bytes]) -> dict[str, bytes] | None:
    """mlx-whisper, if it is all there and it is the version this code wants."""
    try:
        found = {name: read(name) for name in _FILES}
    except (OSError, KeyError, zipfile.BadZipFile):
        return None
    return found if hashlib.sha256(b"".join(found.values())).hexdigest() == _FILES_SHA else None


def _good(folder: Path) -> bool:
    return _files(lambda name: (folder / name).read_bytes()) is not None


def _code() -> Path | None:
    """Where mlx-whisper is, in its place or in the environment of an earlier version."""
    return next((f for f in (_lib() / "mlx_whisper", _old()) if _good(f)), None)


def _config() -> bool:
    try:
        return json.loads((_root() / "whisper/config.json").read_text()) == CONFIG
    except (OSError, ValueError):
        return False


def ready() -> bool:
    return weights.presente(MODEL) and _config() and _code() is not None


def _unpack(found: dict[str, bytes] | None) -> bool:
    """Puts mlx-whisper in its place. The folder gets its name only when it is all written."""
    if found is None:
        return False
    with tempfile.TemporaryDirectory(prefix=".lib-", dir=_root()) as folder:
        new = Path(folder) / "lib"
        for name, data in found.items():
            path = new / "mlx_whisper" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        os.sync()
        if os.path.lexists(_lib()):         # half of it, or another version
            files.remove(_lib(), _root())
        new.rename(_lib())
    return True


def _from_old() -> bool:
    return _good(_lib() / "mlx_whisper") or _unpack(_files(lambda name: (_old() / name).read_bytes()))


def to_renew() -> bool:
    """There is still the environment of the earlier version, half a gigabyte."""
    return paths.ours(_root()) and (_root() / "venv").is_dir()


def renew() -> None:
    """No network. The weights stay as they are."""
    with _preparing:
        if not paths.ours(_root()):
            return
        _from_old()
        _clear()
    if to_renew():
        raise OSError("the environment of the earlier version could not be removed")


def _clear() -> None:
    """What nobody reads any more. The environment last: while it is there, `renew` knows it has not finished."""
    for path in (*_root().glob(".lib-*"), _root() / "whisper/weights.part", _root() / "venv"):
        if os.path.lexists(path):
            files.remove(path, _root())


def prepare(progress: Callable[..., None] | None = None, cancelled: Callable[[], bool] | None = None) -> None:
    """Fetches what is missing or is not right: 3 GB of weights and 1 MB of code. It resumes where it stopped."""
    with _preparing:
        if ready():
            return
        if not paths.ours(_root()):
            raise LyricsError(t("The models are in a folder outside Plak's own: {what} is not installed there", what=t("the lyrics model")))
        try:
            (_root() / "whisper").mkdir(parents=True, exist_ok=True)
            if not _config():
                files.write_atomic(_root() / "whisper/config.json", json.dumps(CONFIG).encode())
            missing = [MODEL] if _from_old() else [CODE, MODEL]
            with fetching("lyrics") as tell:
                weights.scarica_tutti(missing, mark("the lyrics model"), progress, cancelled, tell)
            if CODE in missing:
                with zipfile.ZipFile(weights.posto(CODE)) as z:
                    if not _unpack(_files(lambda name: z.read(f"mlx_whisper/{name}"))):
                        raise LyricsError(t("The downloaded model is corrupted: try again"))
                weights.butta((CODE,))
            _clear()
        except weights.Annullato:
            raise LyricsError(t("Canceled")) from None
        except OSError as exc:
            raise LyricsError(t("Model not downloaded: {error}", error=exc)) from exc


def spans(mono: np.ndarray, rate: int = RATE) -> list[tuple[float, float]]:
    """Dove si canta: pezzi fra una pausa e l'altra, così il modello non inventa parole nel silenzio."""
    hop = rate // 50
    n = len(mono) // hop
    if not n:
        return []
    rms = np.sqrt(np.mean(mono[:n * hop].reshape(n, hop) ** 2, axis=1))
    on = rms > max(1e-4, float(np.percentile(rms, 95)) * 0.05)
    out: list[list[float]] = []
    for i in np.flatnonzero(on):
        t = i / 50
        if out and t - out[-1][1] < 1.2:
            out[-1][1] = t + 0.02
        else:
            out.append([t, t + 0.02])
    end = len(mono) / rate
    return [(max(0.0, a - 0.3), min(end, b + 0.4)) for a, b in out if b - a > 0.25]


def recognise(audio: np.ndarray, language: str = "", hint: str = "", progress: Callable[..., None] | None = None,
              cancelled: Callable[[], bool] | None = None) -> dict[str, Any]:
    """`audio`: la voce a 48 kHz. {language, words: [{start, end, text, sure}], lines: [[prima, ultima parola]]}."""
    import soxr

    if not ready():
        prepare(progress, cancelled)
    mono = soxr.resample(np.asarray(audio, np.float32).mean(1), SAMPLE_RATE, RATE, "HQ").astype(np.float32)
    peak = float(np.abs(mono).max(initial=0))
    if peak < 1e-3 or not (pieces := spans(mono)):
        return {"language": language, "words": [], "lines": [], "version": VERSION}
    with tempfile.TemporaryDirectory(prefix="parole-", dir=paths.cache_dir()) as folder, scambio(len(mono)) as (name, heard):
        box = Path(folder)
        heard[:] = mono / peak * 0.9
        (box / "job.json").write_text(json.dumps({"audio": name, "samples": len(mono), "code": str(_code()), "model": str(_root() / "whisper"), "language": language or None,
                                                  "hint": hint or None, "spans": pieces, "out": str(box / "out.json")}))
        with open(box / "err.txt", "w+") as errors:
            while not _listening.acquire(timeout=0.2):
                if cancelled and cancelled():
                    raise LyricsError(t("Canceled"))
            try:
                ram.only("parole")
                child = subprocess.Popen([sys.executable, "-m", "plak.music.lyrics_worker", str(box / "job.json")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=errors, text=True)
            except BaseException:
                _listening.release()
                raise
            try:
                for line in child.stdout:
                    if cancelled and cancelled():
                        raise LyricsError(t("Canceled"))
                    if line.startswith("@") and progress:
                        progress(float(line[1:]))
                child.wait()
            finally:
                if child.poll() is None:
                    child.kill()
                child.stdin.close()
                child.wait()
                _listening.release()
            if child.returncode or not (box / "out.json").exists():
                errors.seek(0)
                tail = [r for r in errors.read().strip().splitlines() if r.strip()]
                raise LyricsError(t("Could not read the lyrics: {detail}", detail=(tail or [t("process interrupted")])[-1][:300]))
        got = json.loads((box / "out.json").read_text())
    words = settle(_tidy(got["words"]), mono)
    return {"language": got["language"], "words": words, "lines": lines(words), "version": VERSION}


def _tidy(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Via i doppioni ai bordi dei pezzi e le ripetizioni a vuoto del modello."""
    out: list[dict[str, Any]] = []
    for w in sorted(words, key=lambda w: w["start"]):
        text = w["text"].strip()
        if not re.search(r"\w", text) or (out and w["start"] < out[-1]["end"] - 0.08 and bare(text) == bare(out[-1]["text"])):
            continue
        out.append({"start": round(w["start"], 3), "end": round(max(w["end"], w["start"] + 0.04), 3), "text": text, "sure": round(w["sure"], 2), "row": w["row"]})
    return out


def settle(words: list[dict[str, Any]], mono: np.ndarray, rate: int = RATE) -> list[dict[str, Any]]:
    """Appoggia i bordi delle parole a dove la voce comincia e finisce davvero: dopo una pausa il modello le segna anche mezzo secondo prima."""
    hop = rate // 100
    n = len(mono) // hop
    if not n or not words:
        return words
    level = np.sqrt(np.mean(mono[:n * hop].reshape(n, hop) ** 2, axis=1))
    on = level > 0.06 * float(np.percentile(level, 95))
    out = [dict(w) for w in words]
    for i, w in enumerate(out):
        last = out[i - 1]["end"] if i else 0.0
        then = out[i + 1]["start"] if i + 1 < len(out) else n / 100
        a, b = min(n - 1, max(0, round(max(w["start"], last) * 100))), min(n, round(w["end"] * 100))
        if not on[a]:           # l'attacco è nel silenzio: vale il primo suono, anche se cade nella parola dopo (che gliene cede un pezzo)
            stop = min(n, round((out[i + 1]["end"] if i + 1 < len(out) else w["end"] + 0.3) * 100))
            heard = np.flatnonzero(on[a:stop])
            if len(heard) and (first := a + int(heard[0])) > a + 3:
                if first >= b - 4 and i + 1 < len(out):
                    b = first + max(5, round(0.35 * (stop - first)))
                    out[i + 1]["start"] = then = round(b / 100, 3)
                a = first
                b = min(n, max(b, a + 4))
        while b > a + 4 and not on[b - 1]:
            b -= 1
        edge = min(n, round(then * 100), b + 50)
        while b < edge and on[b]:       # la coda che il modello ha tagliato
            b += 1
        w["start"], w["end"] = round(max(a / 100, last), 3), round(max(b / 100, a / 100 + 0.04), 3)
    return out


def islands(audio: np.ndarray, rate: int = SAMPLE_RATE, pause: float = 0.12) -> list[tuple[float, float]]:
    """I tratti di voce fra un silenzio e l'altro, al centesimo: [(inizio, fine)]. «Silenzio» è 16 dB sotto la voce lì attorno, così code e riverberi non contano."""
    from scipy.ndimage import maximum_filter1d

    mono = np.asarray(audio, np.float32)
    mono = mono.mean(1) if mono.ndim == 2 else mono
    hop = rate // 100
    n = len(mono) // hop
    if not n:
        return []
    level = np.sqrt(np.mean(mono[:n * hop].reshape(n, hop) ** 2, axis=1))
    near = maximum_filter1d(level, 201, mode="nearest")
    on = (level > 0.16 * near) & (level > 0.03 * float(level.max(initial=0))) & (level > 1e-4)
    out: list[list[int]] = []
    for i in np.flatnonzero(on):
        if out and i - out[-1][1] < pause * 100:
            out[-1][1] = int(i) + 1
        else:
            out.append([int(i), int(i) + 1])
    return [(a / 100, b / 100) for a, b in out if b - a >= 4]


def exact(audio: np.ndarray, language: str = "", cancelled: Callable[[], bool] | None = None,
          listen: Callable[..., dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Le parole di un tratto breve (fino a una ventina di secondi) coi bordi presi dal suono, non dal modello.

    Le isole di voce si fanno ascoltare staccate da un secondo di silenzio vero: così ogni parola sta nella sua, e la prima
    e l'ultima di ognuna cominciano e finiscono dove comincia e finisce la voce."""
    found = islands(audio)
    if not found:
        return []
    ramp = np.linspace(0, 1, SAMPLE_RATE // 200, dtype=np.float32)[:, None]
    parts, places, at = [], [], 0.0
    for a, b in found:
        x = np.array(audio[max(0, round((a - 0.03) * SAMPLE_RATE)):round((b + 0.06) * SAMPLE_RATE)], np.float32)
        x[:len(ramp)] *= ramp[:len(x)]
        x[-len(ramp):] *= ramp[::-1][-len(x):]
        parts += [np.zeros((SAMPLE_RATE, 2), np.float32), x]
        at += 1.0
        places.append((at, at + len(x) / SAMPLE_RATE, a - min(a, 0.03)))
        at += len(x) / SAMPLE_RATE
    got = (listen or recognise)(np.concatenate([*parts, np.zeros((SAMPLE_RATE, 2), np.float32)]), language, cancelled=cancelled)["words"]
    inside: list[list[dict[str, Any]]] = [[] for _ in found]
    for w in got:
        k = max(range(len(places)), key=lambda i: min(w["end"], places[i][1]) - max(w["start"], places[i][0]))
        if min(w["end"], places[k][1]) - max(w["start"], places[k][0]) > 0.02:
            inside[k].append(w)
    out = []
    for (a, b), (start, end, real), words in zip(found, places, inside):
        for i, w in enumerate(words):
            first = a if i == 0 else max(a, real + w["start"] - start)
            last = b if i == len(words) - 1 else min(b, real + w["end"] - start)
            out.append({"text": w["text"], "start": round(first, 3), "end": round(max(last, first + 0.04), 3), "sure": w["sure"]})
    return out


def lines(words: list[dict[str, Any]]) -> list[list[int]]:
    """Versi: si va a capo dove il modello cambia frase o la voce prende fiato."""
    out: list[list[int]] = []
    for i, w in enumerate(words):
        last = words[i - 1] if i else None
        if last is None or w["start"] - last["end"] > 0.45 or w["row"] != last["row"] or i - out[-1][0] >= 14:
            out.append([i, i])
        out[-1][1] = i
    return out


# --- ciò che si ricorda, e dove cade nel progetto ---

def _memory(asset_id: str) -> Path:
    folder = paths.cache_dir() / "parole"
    folder.mkdir(exist_ok=True)
    return folder / f"{re.sub(r'[^A-Za-z0-9_-]', '', asset_id)}.json"


def known(asset_id: str) -> dict[str, Any] | None:
    try:
        data = json.loads(_memory(asset_id).read_text())
        return data if data.get("version") in (1, VERSION) else None
    except (OSError, ValueError):
        return None


def remember(asset_id: str, data: dict[str, Any]) -> None:
    from plak.core.files import write_atomic

    write_atomic(_memory(asset_id), json.dumps(data, ensure_ascii=False).encode())


def singers(p: Project, track_id: str | None = None) -> list[Any]:
    """Le tracce con una voce registrata: quelle accese, o tutte se sono mute."""
    found = [t for t in p.tracks if t.kind == "audio" and t.clips and (t.id == track_id if track_id else t.role == "vocals")]
    return [t for t in found if not t.mute] or found


def sheet(p: Project, track_id: str | None = None) -> list[dict[str, Any]]:
    """I versi sulla timeline del progetto: [{start, end, text, sure, trackId, words: [{start, end, text}]}]."""
    out = []
    for t in singers(p, track_id):
        for c in t.clips:
            data = known(c.asset_id) if c.asset_id else None
            for a, b in (data or {}).get("lines", []):
                words = []
                for w in data["words"][a:b + 1]:
                    start, end = (c.start + w[k] * c.stretch - c.offset for k in ("start", "end"))
                    if c.start - 0.05 <= (start + end) / 2 <= c.start + c.duration + 0.05:
                        words.append({"start": round(start, 3), "end": round(end, 3), "text": w["text"], "sure": w["sure"]})
                if words:
                    out.append({"start": words[0]["start"], "end": words[-1]["end"], "text": " ".join(w["text"] for w in words),
                                "sure": round(sum(w["sure"] for w in words) / len(words), 2), "trackId": t.id, "words": words})
    return sorted(out, key=lambda v: v["start"])


def bare(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    return re.sub(r"[^a-z0-9 ]+", "", "".join(c for c in text if not unicodedata.combining(c)).replace("'", " ").replace("’", " ")).strip()


def find(verses: list[dict[str, Any]], wanted: str, limit: int = 5) -> list[dict[str, Any]]:
    """Dove si dicono parole simili a `wanted`, anche a cavallo di due versi: [{start, end, text, like}], la più vicina prima."""
    words = [w for v in verses for w in v["words"]]
    goal = bare(wanted)
    size = max(1, len(goal.split()))
    if not goal or not words:
        return []
    plain = [bare(w["text"]) for w in words]
    tries = []
    for n in {max(1, size - 1), size, size + 1}:
        for i in range(len(words) - n + 1):
            like = SequenceMatcher(None, goal, " ".join(plain[i:i + n]), autojunk=False).ratio()
            if like > 0.45:
                tries.append((like, i, n))
    out: list[tuple[float, int, int]] = []
    for t in sorted(tries, reverse=True):
        if all(t[1] + t[2] <= i or t[1] >= i + n for _, i, n in out):
            out.append(t)
        if len(out) == limit:
            break
    return [{"start": words[i]["start"], "end": words[i + n - 1]["end"], "text": " ".join(w["text"] for w in words[i:i + n]), "like": round(k, 2)} for k, i, n in out]


def rhyme(word: str) -> str:
    """La coda che fa rima: dalla penultima vocale in poi («dito» → «ito»), dall'ultima se è accentata («città» → «a»)."""
    accented = bool(re.search(r"[àèéìòóù]\W*$", word.lower()))  # it
    text = bare(word).replace(" ", "")
    at = [m.start() for m in re.finditer(r"[aeiouy]+", text)]
    if not at:
        return text
    return text[at[-1]:] if accented or len(at) == 1 else text[at[-2]:]


def rhymes(one: list[dict[str, Any]], two: list[dict[str, Any]], limit: int = 12) -> list[dict[str, Any]]:
    """Versi dei due brani che finiscono in rima: [{sound, first, second}], i suoni più lunghi prima."""
    out = []
    for a in one:
        x = rhyme(a["words"][-1]["text"])
        for b in two:
            if len(x) >= 2 and x == rhyme(b["words"][-1]["text"]) and bare(a["words"][-1]["text"]) != bare(b["words"][-1]["text"]):
                out.append({"sound": x, "first": a, "second": b})
    out.sort(key=lambda r: -len(r["sound"]) - 0.5 * (r["first"]["sure"] + r["second"]["sure"]))
    picked, seen = [], {}
    for r in out:
        if seen.get(r["sound"], 0) < 3:
            seen[r["sound"]] = seen.get(r["sound"], 0) + 1
            picked.append(r)
    return picked[:limit]
