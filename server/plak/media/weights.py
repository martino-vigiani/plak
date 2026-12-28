"""Pesi dei modelli: indirizzi bloccati a una revisione, sha256 registrati, scaricamento con ripresa.

Un file che non corrisponde al suo sha256 viene cancellato e non si carica mai.
"""
from __future__ import annotations

import bisect
import fcntl
import hashlib
import io
import json
import shutil
import time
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


class Sparito(ErroreModello):
    """The file is no longer at that address: another source may still have it."""


Leggi = Callable[[str, int, int], bytes]                                    # (address, from, to)
Pezzo = tuple[int, bytes | tuple[str, int, int] | Callable[[], bytes]]     # how long it is, and what it is: known already, to download, or to make


@dataclass(frozen=True)
class Peso:
    file: str      # percorso relativo a models/<base>
    url: str
    sha256: str
    size: int      # bytes to download
    licenza: str
    tratti: tuple[tuple[int, int], ...] = ()   # only these stretches of the file (from, to), one after the other; `sha256` and `size` are theirs
    base: str = "media"
    pezzi: Callable[[Leggi], list[Pezzo]] | None = None        # the file is put together from several places; `sha256` and `size` are of the result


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


# Which stretches of the larger files are needed, and where each tensor is in a file that does not say it.
_SORGENTI = json.loads(Path(__file__).with_name("sorgenti.json").read_text())


def sorgenti(nome: str):
    return _SORGENTI[nome]


def _tratti(nome: str) -> tuple[tuple[int, int], ...]:
    return tuple(map(tuple, _SORGENTI[nome]))


ROFORMER_SW = Peso(
    "bs-roformer-sw/BS-Rofo-SW-Fixed.ckpt", _hf(*_SW, "BS-Rofo-SW-Fixed.ckpt"),
    "24e7d35ee9c64415673d3fd33e06a67cac2c103c5df6267ba1576459c775916e", 699_412_152, "not declared")

DRUMSEP = Peso(
    "drumsep-mdx23c/drumsep_5stems_mdx23c_jarredou.ckpt",
    _hf("xavriley/source_separation_mirror", "da6dc5af5458a296e04cbf52b97babced90eb908", "drumsep_5stems_mdx23c_jarredou.ckpt"),
    "1f8e636fb674b88a52c8399fde9a4ebe2b72b065ca07eed4e03ab1c9f0bfb2e0", 437_648_758, "CC BY-NC-SA 4.0 (according to Intel, which redistributes it)")

# 53 instruments, by ZFTurbo (MVSep Mega v1). The code it is published with is MIT; there is no separate license for the weights.
# Of the 53 heads only 13 are used: the others (1 GB) are not even downloaded.
MEGA = Peso(
    "mega53/mvsep_mega_53_v1.tratti",
    _hf("oulianov/mvsep_mega_53", "911881e9f5c306e3f4f021fc6c4f61890ef32955", "mvsep_mega_model_bs_roformer_53_stems_v1.ckpt"),
    "63cc60d509b097678682aaa96d7955e64521b46720c785f0c34991f93f1b566d", 396_348_759, "MIT (the repository)", _tratti("mega"))
MEGA_SHA = "c62820893bbf86d4e734f966bd142d9157cfc8bb8e79e9d8f9ea553f3ff3519f"     # of the whole file: it names the converted one

# The same weights already rounded to 16 bits by others: checked tensor by tensor, they are the bytes the conversion gives. Half the download.
# If one disappears, the next is tried; the original comes last.
_SW_16 = "6c8303a829575d03f21562ea185be7b6b23e922052883dec1b9518ca00a920fc", 349_521_144, "not declared"
ROFORMER_SW_16 = tuple(Peso("bs-roformer-sw/bs_roformer_sw.safetensors", _hf(*r, "bs_roformer_sw.safetensors"), *_SW_16) for r in (
    ("MrSimmo/BS_Roformer_SW-MLX", "13edef2e713151522e4049e92f011e0543c45d53"), ("lumabeat/bs-roformer-sw", "24f22b26c5adbbef20883f38854e8cefeee0f790")))
DRUMSEP_16 = Peso("drumsep-mdx23c/mdx23c_fwd.bin", _hf("Intel/drumsep_mdx23c_jarredou_openvino", "b32597607f3289ed95fcb68e7b85786a451feb73", "mdx23c_fwd.bin"),
                  "682f8616845a9f31bb21df38198df2d36ef79e96182d0ac7671d332afc80270e", 218_753_348, "CC BY-NC-SA 4.0")

_TESTE = (
    _ss2("heads/beat-v7u.safetensors", "52e60b821924a3100ffd523c12d5851dd445f1f92356da4ed6c969daf5f3ab07", 7_974_664),
    _ss2("heads/melody-m4.safetensors", "0e5ddc07e8322a23667db266d35527a86ff28210d553503fe8cbcc71a9fa65ef", 8_100_640),
    _ss2("heads/section-s3.safetensors", "41d5d2aecc223f84f049ce841805910dad8ea287eeeeb78aacdcad28bcfc6bb4", 18_082_956),
    _ss2("heads/key-k10.safetensors", "af7985790665922da185ab20dab719ebd6c449f3793fa4f597fd4dd48f360d15", 19_602_336),
    _ss2("heads/chord-detail-c3.safetensors", "301048eaedcafa65d871cc822dedbaa29efddd9d7fae59c35349b0b91934c60a", 34_995_676),
    _tsu("chord-model.safetensors", "6b62daef6d164ca433486abdda1b74a5e513c48297a4f57e0e19fdf536c0ee0a", 67_647_992),
    _tsu("chord_lm.npz", "a801c54a78401a464d8546ae5ffade6d59fcf9f51f3e2c83d939e9ebdf34ab0f", 929_808),
    _tsu("semi_tables.npz", "c3d3fc2f38d79b617d27cc77f876792900b33f00d5e1741dd67f895450d3c1b9", 2_156),
)
ENCODER = _ss2("sheetsage2/model.safetensors", "68ea331558421117c5cdffe7f26c80ed1296fca3780508b7262810915e90ff26", 2_708_194_940)
# The same encoder in two halves: what somebody else already rounded to 16 bits just as the conversion does, and the rest (the first stages, and the
# matrices of the attention, which differ there in the last bit) from the original. The converted file is the same, bit by bit.
ENCODER_16 = (
    Peso("sheetsage2-refined/encoder-16.tratti", _hf("VincentGOURBIN/sheetsage2-mlx-fp16", "a5a2a0c93098ab8acf98d00bedf028e167970dbf", "model.safetensors"),
         "f7a99a0e2cda6fa18c90ecff69a205ea9b49c2033ebef9f9261e6cc32a8ba2e3", 959_222_960, _NC, _tratti("strati")),
    Peso("sheetsage2-refined/encoder-32.tratti", ENCODER.url, "58e8066cd43e729dbb11ce2553cda33598987d2b4d53c2786e8ed6353e39d5e8", 611_622_424, _NC, _tratti("resto")))
ANALISI, ANALISI_16 = (ENCODER, *_TESTE), (*ENCODER_16, *_TESTE)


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


def posto(p: Peso) -> Path:
    return paths.models_dir() / p.base / p.file


def presente(p: Peso) -> bool:
    """Il file col nome definitivo esiste solo dopo la verifica dello sha256."""
    f = posto(p)
    return f.exists() and f.stat().st_size == p.size


def mancano(pesi) -> int:
    """Byte ancora da scaricare."""
    return sum(p.size for p in pesi if not presente(p))


class Ritaglio(io.RawIOBase):
    """A file of which only some stretches were kept, read as if it were whole. What was not kept cannot be read."""

    def __init__(self, path: Path, tratti: tuple[tuple[int, int], ...]):
        self._f, self._tratti, self._qui = open(path, "rb"), tratti, 0
        self._inizi = [a for a, _ in tratti]
        self._posti = [sum(b - a for a, b in tratti[:i]) for i in range(len(tratti))]

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._qui

    def seek(self, dove: int, da: int = io.SEEK_SET) -> int:
        self._qui = dove + (0 if da == io.SEEK_SET else self._qui if da == io.SEEK_CUR else self._tratti[-1][1])
        return self._qui

    def readinto(self, dentro) -> int:
        i = bisect.bisect_right(self._inizi, self._qui) - 1
        if self._qui >= self._tratti[-1][1]:
            return 0
        if i < 0 or self._qui >= self._tratti[i][1]:
            raise ValueError(f"byte {self._qui} was not downloaded")
        self._f.seek(self._posti[i] + self._qui - self._inizi[i])
        n = self._f.readinto(memoryview(dentro)[:self._tratti[i][1] - self._qui])
        self._qui += n
        return n

    def close(self) -> None:
        self._f.close()
        super().close()


class _Rete:
    """One connection for many short requests, sent straight to the address the first one was sent on to."""

    def __init__(self, client):
        self._client, self._dove = client, {}

    @contextmanager
    def __call__(self, url: str, da: int = 0, a: int | None = None, tratto: bool = True):
        import httpx

        headers = {"Range": f"bytes={da}-{'' if a is None else a - 1}"} if da or tratto else {}
        while True:
            dove = self._dove.get(url, url)
            with self._client.stream("GET", dove, headers=headers) as r:
                if r.is_client_error and dove != url:      # the second address expires
                    del self._dove[url]
                    continue
                if r.status_code in (401, 403, 404, 410, 451):
                    raise Sparito(lang.t("The model cannot be downloaded: check the connection and try again. It resumes where it stopped."))
                r.raise_for_status()
                if tratto and r.status_code != 206:
                    raise httpx.RemoteProtocolError("ranges are not supported")
                if tratto:
                    self._dove[url] = str(r.url)
                yield r
                return

    def leggi(self, url: str, da: int, a: int) -> bytes:
        with self(url, da, a) as r:
            return r.read()


def _arriva(p: Peso, part: Path, arrivati: Callable[[int], None] | None, cancelled: Cancelled | None) -> None:
    """Writes what `part` lacks."""
    import httpx

    done = part.stat().st_size if part.exists() else 0

    def scrivi(blocchi) -> None:
        nonlocal done
        with open(part, "ab" if done else "wb") as f:
            for block in blocchi:
                if cancelled and cancelled():
                    raise Annullato()
                f.write(block)
                done += len(block)
                if arrivati:
                    arrivati(done)

    with httpx.Client(follow_redirects=True, timeout=10) as client:
        rete = _Rete(client)
        if not p.pezzi and not p.tratti:
            with rete(p.url, done, tratto=False) as r:
                if done and r.status_code != 206:
                    done = 0
                scrivi(r.iter_bytes(1 << 20))
            if done < p.size:
                raise httpx.RemoteProtocolError("the answer stopped early")
            return
        inizio = 0                      # where the piece begins inside `part`
        for lungo, cosa in p.pezzi(rete.leggi) if p.pezzi else [(b - a, (p.url, a, b)) for a, b in p.tratti]:
            fine = inizio + lungo
            if done < fine:
                if isinstance(cosa, tuple):
                    url, a, b = cosa
                    with rete(url, a + done - inizio, b) as r:
                        scrivi(r.iter_bytes(1 << 20))
                else:
                    scrivi([(cosa if isinstance(cosa, bytes) else cosa())[done - inizio:]])
                if done != fine:
                    raise httpx.RemoteProtocolError("the answer stopped early")
            inizio = fine


def scarica(p: Peso, arrivati: Callable[[int], None] | None = None, cancelled: Cancelled | None = None) -> Path:
    """Scarica, verifica lo sha256 e solo allora dà al file il suo nome. Riprende da dov'era rimasto."""
    dest = posto(p)
    if presente(p):
        return dest
    import httpx

    dest.parent.mkdir(parents=True, exist_ok=True)
    with lucchetto(dest.name):
        if presente(p):
            return dest
        part = dest.with_name(dest.name + ".part")
        if part.exists() and part.stat().st_size > p.size:
            part.unlink()
        while True:
            prima = part.stat().st_size if part.exists() else 0
            try:
                _arriva(p, part, arrivati, cancelled)
                break
            except (httpx.HTTPError, httpx.InvalidURL) as e:
                if part.exists() and part.stat().st_size > prima:       # it was going: a long download is dropped now and then
                    time.sleep(1)
                    continue
                raise ErroreModello(lang.t("The model cannot be downloaded: check the connection and try again. It resumes where it stopped.")) from e
        if sha256(part) != p.sha256:
            part.unlink()
            raise ErroreModello(lang.t("The downloaded file {name} does not match the expected one. Try again.", name=dest.name))
        part.rename(dest)
        _arrivati.add(dest)
    return dest


_arrivati: set[Path] = set()        # what this process downloaded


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


def scarica_una(fonti: tuple[tuple[Peso, ...], ...], *come, **altro) -> tuple[Peso, ...]:
    """The same model from several sources, the lightest first: goes to the next only if one no longer exists. Says which one it took."""
    for fonte in fonti:
        try:
            scarica_tutti(fonte, *come, **altro)
            return fonte
        except Sparito:
            if fonte is fonti[-1]:
                raise
    raise AssertionError("no source")


def butta(*fonti: tuple[Peso, ...]) -> None:
    """The downloads, whole or halfway, once the model is ready. In a folder that is not Plak's own, only what was downloaded just now."""
    for p in {p for fonte in fonti for p in fonte}:
        f = posto(p)
        if not paths.ours(f) and f not in _arrivati:
            continue
        f.unlink(missing_ok=True)
        f.with_name(f.name + ".part").unlink(missing_ok=True)
