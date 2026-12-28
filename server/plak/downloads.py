"""The models on this Mac: what each one is for, how much it takes, how far its download is, and how to get or remove it.

Every model arrives by itself the first time it is needed, except the optional ones: those only when a person asks from here. From here a model
can also be fetched ahead of time, or removed to free space: nothing is lost, it downloads again. Paths, checksums and conversions stay with the module that uses the model.
"""
from __future__ import annotations

import logging
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .core import fetching, files, paths, pulizia, ram
from .core.errors import NotFound, PlakError
from .core.jobs import JobContext, job
from .core.lang import mark, t
from .media import analysis, separation, weights
from .music import lyrics, transcribe_env
from .neural import client as neural
from .neural import install as neural_install

log = logging.getLogger("plak.downloads")


@dataclass(frozen=True)
class Model:
    id: str
    name: str
    what: str
    folders: tuple[str, ...]                    # inside models/
    ready: Callable[[], bool]
    download: int                               # bytes to fetch when nothing is there yet
    prepare: Callable[..., None]
    weights: tuple[weights.Peso, ...] = ()
    optional: bool = False                      # Plak works without it, and it never downloads by itself
    arrived: Callable[[], int] | None = None    # what an interrupted download left, when the weights alone do not say it


def _media(ident: str, name: str, what: str, files_: tuple[weights.Peso, ...], ready: Callable[[], bool], prepare: Callable[..., None], *more: str) -> Model:
    folders = tuple(dict.fromkeys([*(f"media/{p.file.split('/')[0]}" for p in files_), *more]))
    return Model(ident, name, what, folders, ready, sum(p.size for p in files_), prepare, files_)


def _separation(ident: str, name: str, what: str) -> Model:
    return _media(ident, name, what, (separation.MODELLI[ident],), lambda: separation.convertito(ident).exists(), lambda *a: separation.prepara(ident, *a))


MODELS = (
    _separation("6stem", mark("Track separation##model"), mark("Splits a song into vocals, drums, bass, guitar, piano, and the rest")),
    _separation("mega", mark("Instrument recognition"), mark("Finds the other instruments in a song")),
    _media("analysis", mark("Tempo and chords##model"), mark("Finds tempo, key, chords, and sections"), weights.ANALISI_16,
           lambda: analysis.convertito().exists(), analysis.prepara, "media/analisi"),
    _separation("drums", mark("Drum splitting"), mark("Splits the drums into kick, snare, toms, hi-hat, and cymbals")),
    Model("notes", mark("Notes from audio"), mark("Turns a track into notes, for another instrument or for sheet music"), ("transcribe",),
          transcribe_env.ready, sum(p.size for p in transcribe_env.WEIGHTS), transcribe_env.prepare, transcribe_env.WEIGHTS),
    Model("lyrics", mark("Lyrics##model"), mark("Reads the words, and when each one is sung"), ("parole",), lyrics.ready,     # it
          sum(p.size for p in lyrics.WEIGHTS), lyrics.prepare, lyrics.WEIGHTS),
    Model("neural", mark("Generated audio"), mark("Invents audio and sung voices from a description"), ("neural",), neural.available, neural_install.DOWNLOAD,
          neural_install.prepare, optional=True, arrived=neural_install.arrived),
)


def _find(ident: str) -> Model:
    model = next((m for m in MODELS if m.id == ident), None)
    if model is None:
        raise NotFound(t("This model does not exist"))
    return model


def removable() -> bool:
    """Only the models inside Plak's own folder: with PLAK_MODELS, or behind a link, they may belong to someone else too."""
    return paths.ours(paths.models_dir())


def listing() -> list[dict[str, Any]]:
    """`state`: ready, arriving (`got` of `total` bytes; total 0 = not known yet), missing (`got`: what an interrupted download left)."""
    out = []
    for m in MODELS:
        size = sum(pulizia.fermi(paths.models_dir() / f) for f in m.folders if (paths.models_dir() / f).is_dir())
        now, ready = fetching.now(m.id), m.ready()
        parts = [weights.posto(p) for p in m.weights]
        left = m.arrived() if m.arrived else sum(f.stat().st_size for p in parts for f in (p, p.with_name(p.name + ".part")) if f.exists())
        got, total = now or (left, m.download)
        out.append({"id": m.id, "name": t(m.name), "what": t(m.what), "state": "arriving" if now else "ready" if ready else "missing",
                    "size": size, "download": m.download, "got": 0 if ready and not now else got, "total": total,
                    "removable": bool(size) and not now and removable(), "optional": m.optional})
    return out


def remove(ident: str) -> int:
    """Frees its space and says how much. The caller has checked that no job is running."""
    m = _find(ident)
    if not removable():
        raise PlakError(t("The models are in a folder shared with others: remove them from there"))
    if fetching.now(ident):
        raise PlakError(t("This model is downloading: stop it first"))
    ram.only("")        # who still has it open would keep the space taken
    freed = 0
    for name in m.folders:
        folder = paths.home() / "models" / name
        if folder.is_dir():
            size = pulizia.fermi(folder)
            if not files.remove(folder, paths.home() / "models"):
                raise PlakError(t("The model could not be removed completely: try again"))
            freed += size
    pulizia.cambiati()
    return freed


def _smaller(path: Path) -> None:
    fetching.compact(path)
    if not fetching.settled(path):
        raise OSError(f"{path.name} was not compressed")


def to_renew() -> list[Callable[[], object]]:
    whole = [p for p in (separation.convertito("mega"), neural.root() / "venv") if p.exists() and paths.ours(p) and not fetching.settled(p)]
    return [m.renew for m in (transcribe_env, lyrics) if m.to_renew()] + [lambda p=p: _smaller(p) for p in whole]


_gave_up = False


def renew(wait: Callable[[], bool]) -> bool:
    """Whoever installed an earlier version gets the lighter files, made from the ones already there: a few seconds, nothing to download,
    the same numbers inside.

    `wait`: somebody is working or listening. True if something is left for later. The old files stay readable, so nobody has to wait for this."""
    global _gave_up
    if _gave_up or not removable():
        return False
    for step in to_renew():
        if wait():
            return True
        if shutil.disk_usage(paths.models_dir()).free < 3e9:
            return False        # the new files are written beside the old ones
        try:
            step()
        except Exception:
            log.warning("a model was not made lighter: it stays as it was", exc_info=True)
            _gave_up = True     # not again until the next start: each try writes hundreds of MB
            return False
        pulizia.cambiati()
    return False


@job("models.get", heavy=True)
def get_job(ctx: JobContext, model: str) -> dict[str, Any]:
    m = _find(model)
    ctx.progress(0.0, t("Preparing the download"))
    m.prepare(lambda value, message=None: ctx.progress(0.99 * value, message), ctx.cancelled)
    return {"model": model}
