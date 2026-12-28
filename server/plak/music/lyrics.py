"""Le parole cantate, ognuna col suo istante. Whisper large-v3 (Apache 2.0) sulla voce già separata.

Le parole appartengono all'audio, non al progetto: si ricordano per asset e seguono le clip quando si tagliano, si spostano
o si cambia tempo. L'ambiente (models/parole) si prepara al primo uso.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unicodedata
from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import numpy as np

from plak.core import paths, ram
from plak.core.errors import PlakError
from plak.core.fetching import fetching
from plak.core.lang import mark, t
from plak.core.models import SAMPLE_RATE, Project
from plak.media.processo import scambio

from .transcribe_env import _download, _install, alone

HERE = Path(__file__).resolve().parent
LOCK, WORKER = HERE / "lyrics.lock", HERE / "lyrics_worker.py"
_HUB = "https://huggingface.co/mlx-community/whisper-large-v3-mlx/resolve/49e6aa286ad60c14352c404340ded53710378a11/"
WEIGHTS_SHA = "05ff791ce3630fae47e7c51004e9666204d786246ec07cac6110af768099b40d"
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


def _python() -> Path:
    return _root() / "venv/bin/python"


def ready() -> bool:
    mark = _root() / "venv/plak-ok"
    return mark.is_file() and mark.read_text() == hashlib.sha256(LOCK.read_bytes()).hexdigest() and (_root() / "whisper/weights.npz").is_file()


def prepare(progress: Callable[..., None] | None = None, cancelled: Callable[[], bool] | None = None) -> None:
    with _preparing:
        if ready():
            return
        with fetching("lyrics") as tell:
            say, root = progress or (lambda *_: None), _root()
            (root / "whisper").mkdir(parents=True, exist_ok=True)
            mark, sign = root / "venv/plak-ok", hashlib.sha256(LOCK.read_bytes()).hexdigest()
            if not (mark.is_file() and mark.read_text() == sign):
                say(0.0, t("Setting up the lyrics reader, first time only (about 4 GB)"))
                uv = shutil.which("uv") or next((str(p) for p in (Path.home() / ".local/bin/uv", Path("/opt/homebrew/bin/uv")) if p.exists()), None)
                if uv is None:
                    raise LyricsError(t("Reading lyrics needs “uv” (https://docs.astral.sh/uv)"))
                _install([uv, "venv", "-q", "--clear", "--python", "3.12", str(root / "venv")], cancelled)
                _install([uv, "pip", "install", "-q", "--no-deps", "--python", str(_python()), "-r", str(LOCK)], cancelled)
                mark.write_text(sign)
            (root / "whisper/config.json").write_text(json.dumps(CONFIG))
            if not (root / "whisper/weights.npz").is_file():
                _download(_HUB + "weights.npz", root / "whisper/weights.npz", WEIGHTS_SHA, mark("the lyrics model"), say, cancelled, tell)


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
        (box / "job.json").write_text(json.dumps({"audio": name, "samples": len(mono), "model": str(_root() / "whisper"), "language": language or None,
                                                  "hint": hint or None, "spans": pieces, "out": str(box / "out.json")}))
        with open(box / "err.txt", "w+") as errors:
            while not _listening.acquire(timeout=0.2):
                if cancelled and cancelled():
                    raise LyricsError(t("Canceled"))
            try:
                ram.only("parole")
                child = subprocess.Popen([str(_python()), alone(), str(WORKER), str(box / "job.json")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=errors, text=True, env={**os.environ, "HF_HUB_OFFLINE": "1"})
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
