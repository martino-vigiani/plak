"""Mixdown con lo stesso motore che suona nel browser, ed esportazione su file."""
from __future__ import annotations

import contextlib
import logging
import re
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np

from . import assets, lang, paths
from .cover import fetch_cover
from .errors import NotFound, PlakError
from .models import SAMPLE_RATE, Project
from .store import store

log = logging.getLogger("plak.mixdown")
TAIL = 8.0              # coda massima di riverberi e strumenti dopo l'ultima clip
SILENCE = 10 ** (-70 / 20)
FORMATS = {"wav24": "wav", "wav32": "wav", "flac": "flac", "mp3": "mp3", "m4a": "m4a"}


class ExportError(PlakError):
    pass


def render(
    project: Project, start: float = 0, end: float | None = None, track_ids: list[str] | None = None,
    apply_master: bool = True, tail: float = 0.0, progress: Callable[[float], None] | None = None,
) -> np.ndarray:
    """L'audio che si sente tra `start` e `end`. Le clip ancora in resa suonano com'erano prima."""
    from . import engine_native

    end = project.duration if end is None else end
    if end <= start:
        raise ExportError(lang.t("There is no audio here: the end comes before the start") if end else lang.t("The project is empty"))
    with assets.Shelf(lambda asset_id: _where(project.id, asset_id)) as shelf:     # il motore legge a pezzi da 8192
        return engine_native.render(project, shelf.read, start, end, track_ids=track_ids, apply_master=apply_master, tail=tail, progress=progress)


def _where(project_id: str, asset_id: str) -> Path:
    try:
        return store.asset_path(project_id, asset_id).parent
    except NotFound:        # a render put aside while the project was idle: it is being made again, with the same id
        if store.renderer is None or asset_id not in store.awaited(project_id) or not store.renderer.wait(project_id):
            raise
        return store.asset_path(project_id, asset_id).parent


def true_peak_db(audio: np.ndarray) -> float | None:
    """Picco vero, sovracampionato 4 volte."""
    import soxr

    if not len(audio):
        return None
    peak = max(
        float(np.abs(soxr.resample(audio[max(0, at - 512):at + 960_512], SAMPLE_RATE, SAMPLE_RATE * 4, "HQ")).max())
        for at in range(0, len(audio), 960_000)
    )
    return round(20 * float(np.log10(peak)), 2) if peak > 1e-9 else None


def reach_loudness(
    project: Project, target: float, make: Callable[[Project], np.ndarray], tolerance: float = 0.2,
) -> tuple[Project, np.ndarray]:
    """Regola il volume del master, che sta prima del limiter, finché il mix arriva a `target` LUFS."""
    audio = make(project)
    for _ in range(3):
        now = assets.loudness(audio)
        if now is None or abs(target - now) <= tolerance:
            break
        gain = float(np.clip(project.master.gain_db + target - now, -60, 36))
        if gain == project.master.gain_db:
            break
        project = project.model_copy(update={"master": project.master.model_copy(update={"gain_db": gain})})
        audio = make(project)
    return project, audio


def trim_tail(audio: np.ndarray, minimum: int) -> np.ndarray:
    """Toglie il silenzio dopo `minimum` frame; se la coda è ancora viva la sfuma."""
    loud = np.flatnonzero(np.abs(audio[minimum:]).max(axis=1) > SILENCE) if len(audio) > minimum else []
    if not len(loud):
        return audio[:minimum]
    stop = min(len(audio), minimum + int(loud[-1]) + 1)
    out = np.array(audio[:stop])
    fade = min(stop - minimum, SAMPLE_RATE // 2 if stop == len(audio) else SAMPLE_RATE // 50)
    out[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)[:, None]
    return out


# --- file --------------------------------------------------------------------------

def clean_name(text: str, fallback: str | None = None) -> str:
    """Un nome di file leggibile e sicuro."""
    text = re.sub(r"[\x00-\x1f\x7f/\\:*?\"<>|]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    while len(text.encode()) > 160:
        text = text[:-1]
    return text.strip(" .") or fallback or lang.t("Untitled")


def free_path(folder: Path, stem: str, suffix: str) -> Path:
    path = folder / f"{stem}{suffix}"
    n = 2
    while path.exists():
        path = folder / f"{stem} ({n}){suffix}"
        n += 1
    return path


def blocks24(audio: np.ndarray, seed: int | None = None) -> Iterator[np.ndarray]:
    """24 bit con dither triangolare (±1 LSB), a pezzi: int32 allineati a sinistra come li vuole libsndfile."""
    rng = np.random.default_rng(seed)
    for at in range(0, len(audio), 1 << 18):
        x = audio[at:at + (1 << 18)].astype(np.float64) * 8388608.0
        x += rng.random(x.shape) - rng.random(x.shape)
        yield np.clip(np.rint(x), -8388608, 8388607).astype(np.int32) << 8


def write_file(path: Path, audio: np.ndarray, fmt: str, tags: dict[str, str], cover: tuple[Path, str] | None = None) -> None:
    import soundfile as sf

    if fmt in ("wav24", "wav32"):
        with sf.SoundFile(path, "w", SAMPLE_RATE, 2, "PCM_24" if fmt == "wav24" else "FLOAT", format="WAV") as f:
            for name in ("title", "artist", "comment"):
                if tags.get(name):
                    setattr(f, name, tags[name])
            for block in blocks24(audio) if fmt == "wav24" else [audio]:
                f.write(block)
        return
    ffmpeg = shutil.which("ffmpeg") or next((p for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg") if Path(p).exists()), None)
    if ffmpeg is None:
        raise ExportError(lang.t("This format needs ffmpeg (brew install ffmpeg)"))
    # Al FLAC arrivano 24 bit già con dither; ai formati compressi i float originali. Per un tubo: niente file di passaggio.
    command = [ffmpeg, "-y", "-nostdin", "-hide_banner", "-loglevel", "error", "-f", "s24le" if fmt == "flac" else "f32le", "-ar", str(SAMPLE_RATE), "-ac", "2", "-i", "pipe:0"]
    if cover:
        # Il formato è quello riconosciuto dai byte: ffmpeg non deve indovinare, o un file di testo
        # travestito da immagine potrebbe fargliene aprire altri.
        image, kind = cover
        command += ["-protocol_whitelist", "file", "-f", f"{kind}_pipe", "-i", f"file:{image}", "-map", "0:a", "-map", "1:v", "-c:v", "mjpeg", "-q:v", "3",
                    "-vf", "scale='min(1000,iw)':-2,format=yuvj420p", "-disposition:v:0", "attached_pic"]
    command += {
        "flac": ["-c:a", "flac", "-compression_level", "8"],
        "mp3": ["-c:a", "libmp3lame", "-b:a", "320k", "-id3v2_version", "3"],
        "m4a": ["-c:a", _aac(ffmpeg), "-b:a", "256k", "-movflags", "+faststart"],
    }[fmt]
    for name, value in tags.items():
        if value:
            command += ["-metadata", f"{name}={value}"]
    sound = (np.ascontiguousarray(b).view(np.uint8).reshape(-1, 4)[:, 1:].tobytes() for b in blocks24(audio)) if fmt == "flac" else [np.ascontiguousarray(audio)]
    with tempfile.TemporaryFile("w+", errors="replace") as said:
        child = subprocess.Popen([*command, str(path)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=said)
        limit = threading.Timer(900, child.kill)
        limit.start()
        try:
            for block in sound:
                child.stdin.write(block)
        except BrokenPipeError:
            pass        # si è fermato prima della fine: il perché è in `said`
        except BaseException:
            child.kill()
            raise
        finally:
            with contextlib.suppress(BrokenPipeError):
                child.stdin.close()
            child.wait()
            limit.cancel()
        said.seek(0)
        errors = said.read().strip()
    if child.returncode:
        if cover:  # una copertina strana non deve costare l'esportazione
            log.warning("cover discarded: %s", errors[-300:])
            return write_file(path, audio, fmt, tags)
        raise ExportError(lang.t("ffmpeg failed: {error}", error=errors.splitlines()[-1] if errors else child.returncode))


def _aac(ffmpeg: str) -> str:
    """L'encoder AAC di Apple, che a 256 kbps suona meglio di quello di ffmpeg."""
    known = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    return "aac_at" if " aac_at " in known else "aac"


def export_files(
    project: dict[str, Any], work: str, format: str, start: float | None, end: float | None, stems: bool,
    target_lufs: float | None, progress: Callable[[float, str | None], None] = lambda value, message=None: None,
) -> dict[str, Any]:
    """Gira nel processo di lavoro. Scrive in `work` e sposta in `exports/` solo a file completi."""
    p = Project.model_validate(project)
    folder, out = Path(work), paths.exports_dir()
    folder.mkdir(parents=True, exist_ok=True)
    whole = end is None or end >= p.duration - 1e-3
    first, last = start or 0.0, p.duration if whole else end
    tail = TAIL if whole else 0.0
    length = round((last - first) * SAMPLE_RATE)
    title = clean_name(f"{p.parent.song}, {p.name}" if p.parent and p.parent.song else p.name)
    tags = {"title": p.source.title or p.name, "artist": p.source.artist, "comment": "Plak"}
    cover = fetch_cover(p.source.thumbnail, paths.projects_dir() / p.id, folder)
    suffix = "." + FORMATS[format]

    progress(0.05, lang.t("Mixing tracks"))
    passes = iter((0.05, 0.25, 0.35, 0.42))  # con targetLufs si mescola più volte
    steps = iter((0.45 if target_lufs is None else 0.2, 0.1, 0.07, 0.05))

    def make(q: Project) -> np.ndarray:
        at, size = next(passes), next(steps)
        return trim_tail(render(q, first, last, tail=tail, progress=lambda v: progress(at + size * v, None)), length)

    if target_lufs is None:
        audio = make(p)
    else:
        p, audio = reach_loudness(p, target_lufs, make)
    progress(0.5, lang.t("Writing the file"))
    temp = folder / ("mix" + suffix)
    write_file(temp, audio, format, tags, cover)
    result: dict[str, Any] = {
        "duration": round(len(audio) / SAMPLE_RATE, 3), "lufs": assets.loudness(audio), "peakDb": true_peak_db(audio),
        "gainDb": round(p.master.gain_db, 2), "stems": [],
    }
    made: list[tuple[Path, str]] = []
    if stems:
        solo_off = p.model_copy(update={"tracks": [t.model_copy(update={"solo": False}) for t in p.tracks]})
        tracks = [t for t in p.tracks if t.clips and not t.mute]
        for i, track in enumerate(tracks):
            progress(0.55 + 0.4 * i / len(tracks), lang.t("Exporting {name}", name=track.name))
            stem = render(solo_off, first, last, track_ids=[track.id], apply_master=False, tail=tail)[:len(audio)]
            name = f"{i + 1:02d} {clean_name(track.name)}{suffix}"
            write_file(folder / name, stem, format, {**tags, "title": f"{tags['title']} ({track.name})"})
            made.append((folder / name, name))
    progress(0.97, None)
    final = free_path(out, title, suffix)
    shutil.move(temp, final)
    result |= {"file": final.name, "path": str(final), "size": final.stat().st_size}
    if made:
        stems_dir = free_path(out, lang.t("{name} (stems)", name=final.stem), "")
        stems_dir.mkdir()
        for path, name in made:
            shutil.move(path, stems_dir / name)
            result["stems"].append(f"{stems_dir.name}/{name}")
        result["folder"] = stems_dir.name
    return result


def write_piece(project: dict[str, Any], start: float, end: float, path: str) -> None:
    """Gira nel processo di lavoro: un tratto del brano così come suona, con bordi senza clic."""
    audio = np.array(render(Project.model_validate(project), start, end))
    edge = min(len(audio) // 2, SAMPLE_RATE // 100)
    ramp = np.linspace(0, 1, edge, dtype=np.float32)[:, None]
    audio[:edge] *= ramp
    audio[len(audio) - edge:] *= ramp[::-1]
    write_file(Path(path), audio, "wav24", {})


def loudness(project: dict[str, Any], start: float, end: float, groups: list[list[str]]) -> list[float | None]:
    """In the worker: LUFS of each group of tracks heard together, before the master. None = silent there."""
    p = Project.model_validate(project)
    return [assets.loudness(render(p, start, end, track_ids=ids, apply_master=False)) for ids in groups]


def listen(
    project: dict[str, Any], start: float | None = None, end: float | None = None,
    track_ids: list[str] | None = None, reference: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Gira nel processo di lavoro: mixdown della zona e rapporto d'ascolto di `music.listen`."""
    from plak.music import listen as ears, listen_project

    def section(q: Project, ids: list[str] | None) -> np.ndarray:
        # con tracce scelte si ascoltano loro, senza il master che le coprirebbe
        return render(q, start or 0.0, min(end, q.duration) if end is not None else None, track_ids=ids, apply_master=ids is None)

    p = Project.model_validate(project)
    audio = section(p, track_ids)
    first, last = start or 0.0, (start or 0.0) + len(audio) / SAMPLE_RATE
    beats = [b - first for b in p.beats if first <= b <= last] or None
    other = section(Project.model_validate(reference["project"]), reference.get("trackIds")) if reference else None
    return ears.report(audio, bpm=p.bpm, beats=beats, key=p.key or None, reference=other,
                       **listen_project.context(p, first, last, track_ids, render))
