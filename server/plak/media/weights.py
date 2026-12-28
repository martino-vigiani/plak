"""Pesi dei modelli: indirizzi bloccati a una revisione, sha256 registrati, scaricamento con ripresa.

Un file che non corrisponde al suo sha256 viene cancellato e non si carica mai.
"""
from __future__ import annotations

import fcntl
import hashlib
import shutil
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from plak.core import lang, paths
from plak.core.errors import PlakError

Progress = Callable[[float, str], None]
Cancelled = Callable[[], bool]


class Annullato(Exception):
    """L'utente ha annullato."""


class ErroreModello(PlakError):
    """Message for the user, already in their language."""


@dataclass(frozen=True)
class Peso:
    file: str      # percorso relativo a models/media
    url: str
    sha256: str
    size: int
    licenza: str


def _hf(repo: str, rev: str, file: str) -> str:
    return f"https://huggingface.co/{repo}/resolve/{rev}/{file}"


_SW = ("enerjazzer/BS-ROFO-SW-Fixed", "a443a2985534b3bc815ef54a5d446c6a0390f974")
_SS2 = ("anime-song/SheetSage2-Refined", "5e9c494941b8c0bb322d9f17f365a6f886d5e562")
_TSU = ("anime-song/Tsumugi-Chords", "a6731e1eea7353773188421702ff67049a84ce7a")
_NC = "CC BY-NC 4.0"


def _ss2(file: str, sha: str, size: int) -> Peso:
    return Peso(f"sheetsage2-refined/{file}", _hf(*_SS2, file), sha, size, _NC)


def _tsu(file: str, sha: str, size: int) -> Peso:
    return Peso(f"tsumugi-chords/{file}", _hf(*_TSU, file), sha, size, _NC)


ROFORMER_SW = Peso(
    "bs-roformer-sw/BS-Rofo-SW-Fixed.ckpt", _hf(*_SW, "BS-Rofo-SW-Fixed.ckpt"),
    "24e7d35ee9c64415673d3fd33e06a67cac2c103c5df6267ba1576459c775916e", 699_412_152, "not declared")

DRUMSEP = Peso(
    "drumsep-mdx23c/drumsep_5stems_mdx23c_jarredou.ckpt",
    _hf("xavriley/source_separation_mirror", "da6dc5af5458a296e04cbf52b97babced90eb908", "drumsep_5stems_mdx23c_jarredou.ckpt"),
    "1f8e636fb674b88a52c8399fde9a4ebe2b72b065ca07eed4e03ab1c9f0bfb2e0", 437_648_758, "CC BY-NC-SA 4.0 (according to Intel, which redistributes it)")

# 53 strumenti, di ZFTurbo (MVSep Mega v1). Il codice con cui è pubblicato è MIT; per i pesi non c'è una licenza a parte.
MEGA = Peso(
    "mega53/mvsep_mega_53_v1.ckpt",
    _hf("oulianov/mvsep_mega_53", "911881e9f5c306e3f4f021fc6c4f61890ef32955", "mvsep_mega_model_bs_roformer_53_stems_v1.ckpt"),
    "c62820893bbf86d4e734f966bd142d9157cfc8bb8e79e9d8f9ea553f3ff3519f", 1_368_919_887, "MIT (the repository)")

ANALISI = (
    _ss2("sheetsage2/model.safetensors", "68ea331558421117c5cdffe7f26c80ed1296fca3780508b7262810915e90ff26", 2_708_194_940),
    _ss2("heads/beat-v7u.safetensors", "52e60b821924a3100ffd523c12d5851dd445f1f92356da4ed6c969daf5f3ab07", 7_974_664),
    _ss2("heads/melody-m4.safetensors", "0e5ddc07e8322a23667db266d35527a86ff28210d553503fe8cbcc71a9fa65ef", 8_100_640),
    _ss2("heads/section-s3.safetensors", "41d5d2aecc223f84f049ce841805910dad8ea287eeeeb78aacdcad28bcfc6bb4", 18_082_956),
    _ss2("heads/key-k10.safetensors", "af7985790665922da185ab20dab719ebd6c449f3793fa4f597fd4dd48f360d15", 19_602_336),
    _ss2("heads/chord-detail-c3.safetensors", "301048eaedcafa65d871cc822dedbaa29efddd9d7fae59c35349b0b91934c60a", 34_995_676),
    _tsu("chord-model.safetensors", "6b62daef6d164ca433486abdda1b74a5e513c48297a4f57e0e19fdf536c0ee0a", 67_647_992),
    _tsu("chord_lm.npz", "a801c54a78401a464d8546ae5ffade6d59fcf9f51f3e2c83d939e9ebdf34ab0f", 929_808),
    _tsu("semi_tables.npz", "c3d3fc2f38d79b617d27cc77f876792900b33f00d5e1741dd67f895450d3c1b9", 2_156),
)


def cartella() -> Path:
    d = paths.models_dir() / "media"
    d.mkdir(parents=True, exist_ok=True)
    return d


@contextmanager
def lucchetto(nome: str):
    """Un solo processo alla volta scarica o converte lo stesso file."""
    with open(cartella() / f".{nome}.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def presente(p: Peso) -> bool:
    """Il file col nome definitivo esiste solo dopo la verifica dello sha256."""
    f = cartella() / p.file
    return f.exists() and f.stat().st_size == p.size


def mancano(pesi) -> int:
    """Byte ancora da scaricare."""
    return sum(p.size for p in pesi if not presente(p))


def scarica(p: Peso, arrivati: Callable[[int], None] | None = None, cancelled: Cancelled | None = None) -> Path:
    """Scarica, verifica lo sha256 e solo allora dà al file il suo nome. Riprende da dov'era rimasto."""
    dest = cartella() / p.file
    if presente(p):
        return dest
    import httpx

    dest.parent.mkdir(parents=True, exist_ok=True)
    with lucchetto(dest.name):
        if presente(p):
            return dest
        part = dest.with_name(dest.name + ".part")
        done = part.stat().st_size if part.exists() else 0
        if done > p.size:
            part.unlink()
            done = 0
        try:
            if done < p.size:
                headers = {"Range": f"bytes={done}-"} if done else {}
                with httpx.stream("GET", p.url, headers=headers, follow_redirects=True, timeout=10) as r:
                    r.raise_for_status()
                    if done and r.status_code != 206:
                        done = 0
                    with open(part, "ab" if done else "wb") as f:
                        for block in r.iter_bytes(1 << 20):
                            if cancelled and cancelled():
                                raise Annullato()
                            f.write(block)
                            done += len(block)
                            if arrivati:
                                arrivati(done)
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise ErroreModello(lang.t("The model cannot be downloaded: check the connection and try again. It resumes where it stopped.")) from e
        if sha256(part) != p.sha256:
            part.unlink()
            raise ErroreModello(lang.t("The downloaded file {name} does not match the expected one. Try again.", name=dest.name))
        part.rename(dest)
    return dest


def scarica_tutti(pesi, cosa: str, progress: Progress | None = None, cancelled: Cancelled | None = None, tell: Callable[[int, int], None] | None = None) -> None:
    """«Download: il modello di separazione, solo la prima volta: 320 di 700 MB». `cosa` passa da `t`."""
    da_fare = [p for p in pesi if not presente(p)]
    if not da_fare:
        return
    totale, fatti, detto = sum(p.size for p in da_fare), 0, -1
    if shutil.disk_usage(cartella()).free < totale + 2e9:
        raise ErroreModello(lang.t("Downloading {what} needs {size} MB, but the disk is almost full. Free up space and try again.", what=lang.t(cosa), size=round(totale / 1e6)))

    def arrivati(n: int) -> None:
        nonlocal detto
        if tell:
            tell(fatti + n, totale)
        mega = int((fatti + n) / 1e6)
        if progress and (mega // 10 != detto // 10 or fatti + n == totale):
            detto = mega
            progress((fatti + n) / totale, lang.t("Download: {what}, first time only: {done} of {total} MB", what=lang.t(cosa), done=mega, total=round(totale / 1e6)))

    for p in da_fare:
        arrivati(0)
        scarica(p, arrivati, cancelled)
        fatti += p.size
