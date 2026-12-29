"""La pulizia del disco: un posto solo che dice cosa Plak può buttare da sé, quando, e quanto ne tiene.

Chi crea un file di lavoro lo toglie appena ha finito, anche se il lavoro fallisce o si annulla (`with`, `finally`). Qui si passa a
prendere ciò che resta lo stesso, per esempio dopo un arresto a metà, e si tengono a misura le cache, che si rifanno.

Tutto il resto non si tocca: progetti, audio che un progetto o il suo «annulla» possono ancora raggiungere, versioni, salvati, attrezzi,
conversazioni, registri, modelli, strumenti, esportazioni. Nei cestini si toglie solo ciò che ha passato i suoi giorni.
"""
from __future__ import annotations

import fcntl
import logging
import os
import shutil
import stat
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import _posixshmem

from . import assets, compact, events, files, paths
from .store import HIDDEN, Store, renders_dir

log = logging.getLogger("plak.pulizia")
ORA, GIORNO, MB = 3600, 86400, 1 << 20
RESE = 1 << 30          # renders no project uses, in FLAC: 3 hours of audio. They only spare «undo» a wait: 0.3 s for notes, 10 s for a stretched song…
RESE_POCHE = 256 << 20  # …and this many stay when someone asks for the cleanup
QUOTA = 20              # on a small disk, at most a twentieth of what is free
FERMO = 3 * GIORNO      # nobody has opened it since then: its played notes go, and come back by themselves at the next opening
QUIETE = 120            # secondi di calma dopo un lavoro o una risposta di Claude…
RIPOSO = 900            # …e almeno tanti fra un giro e l'altro
ACCESA = time.time(), time.clock_gettime(time.CLOCK_MONOTONIC)      # il secondo conta anche il sonno del Mac, e nessuno lo sposta

# I nomi come li fa Plak, per intero: se PLAK_HOME sta su una cartella con roba d'altri, un «prova_sito» non è nostro.
H = "[0-9a-f]"
CASO = "[0-9a-z_]" * 8                  # tempfile
META = f".*.[0-9]*-{H * 6}.tmp"         # files.temp_name
PROVA = HIDDEN + H * 10


@dataclass(frozen=True)
class Regola:
    voce: str
    dove: str               # cartella della casa: da lì non si esce
    quali: tuple[str, ...]
    eta: float              # secondi dall'ultima scrittura, anche dentro la cartella
    tieni: int = 0          # byte che restano comunque, i più recenti
    lavoro: bool = False    # può servire a un lavoro in corso: si tocca solo se non ce ne sono
    avvio: bool = False     # all'accensione non serve più a nessuno, per quanto recente


# Il primo campo è la chiave di /api/disk: resta com'è, a Claude la traduce il server MCP.
REGOLE = (
    Regola("file di lavoro", "cache", (f"media-tmp/{H * 32}*", *(f"{chi}-{CASO}" for chi in ("attrezzo", "neural", "trascrivi", "parole")), f"export-job_{H * 10}", f"export-{H * 16}.wav"), ORA, lavoro=True, avvio=True),     # it
    Regola("file di lavoro", "projects", (PROVA, f".trash/{PROVA}"), ORA, lavoro=True, avvio=True),     # it
    Regola("scritture a metà", "cache", (f"*/{META}", f"transcribe/{H * 32}.*.part.npz", f"instruments/tmp{CASO}*"), ORA, lavoro=True, avvio=True),     # it
    Regola("scritture a metà", "projects", (f"*/{META}", f"*/assets/{META}"), ORA, lavoro=True),     # it
    Regola("scritture a metà", "agent", ("testo-*.tmp", "chat/*.tmp", "immagini/*.tmp", META, f"*/{META}"), ORA),     # it
    Regola("scritture a metà", "salvati", (f"*/{META}", f"*/assets/{META}"), ORA),     # it
    Regola("scritture a metà", "attrezzi", (META, f"*/{META}"), ORA),     # it
    Regola("scritture a metà", ".", (META.replace("*", "jobs.jsonl", 1),), ORA),     # it
    Regola("file caricati", "cache/uploads", (H * 16,), ORA, lavoro=True),     # it
    Regola("biglietti per Claude", "agent", tuple(f"{cosa}-{chi}.json" for cosa in ("mcp", "testo") for chi in ("prj_*", "_nessuno")), GIORNO),     # it
    Regola("anteprime", "cache/previews", ("*.wav",), ORA, tieni=100 * MB),     # it
    Regola("anteprime", "cache/instruments/anteprime", ("*.npy",), ORA),       # fino a dicembre 2026 ogni anteprima si scriveva due volte     # it
    Regola("trascrizioni", "cache/transcribe", ("*.npz",), ORA, tieni=60 * MB),     # it
    Regola("trascrizioni", "cache/listen", ("*.npz",), ORA, tieni=60 * MB),     # it
    Regola("cestino", "projects/.trash", ("prj_*",), 7 * GIORNO),     # it
    Regola("cestino", "salvati/.cestino", ("sav_*",), 30 * GIORNO),     # it
    Regola("cestino", "attrezzi/.cestino", ("*",), 30 * GIORNO),     # it
)


# --- che cosa si può togliere --------------------------------------------------------------

def _vero(path: Path) -> bool:
    """Nessun collegamento fra la casa e `path`: ciò che sta dietro un collegamento non è affare nostro."""
    casa = paths.home()
    return path.parent.resolve() == casa.resolve() / path.parent.relative_to(casa)


def _adesso() -> float:
    """L'ora, ma mai più avanti del tempo passato davvero: un orologio spostato di mesi non deve svuotare il cestino."""
    return min(time.time(), ACCESA[0] + time.clock_gettime(time.CLOCK_MONOTONIC) - ACCESA[1])


def _dentro(path: Path) -> Iterator[os.stat_result]:
    yield path.lstat()
    if path.is_dir() and not path.is_symlink():
        for radice, cartelle, nomi in os.walk(path):
            for nome in (*cartelle, *nomi):
                yield os.lstat(os.path.join(radice, nome))


class _Conto:
    """I byte che si liberano togliendo dei file: quelli che stanno anche altrove no, finché non se ne va l'ultimo collegamento.
    `finta`: i file restano al loro posto, e i collegamenti che sarebbero spariti si tengono a mente (per inode)."""

    def __init__(self, finta: bool = False):
        self.finta, self.sciolti = finta, Counter()

    def restano(self, s: os.stat_result) -> int:
        return s.st_nlink - self.sciolti[s.st_ino]

    def via(self, tolti: Iterable[os.stat_result]) -> int:
        byte = 0
        for s in tolti:
            if not stat.S_ISDIR(s.st_mode):
                byte += s.st_blocks * 512 if self.restano(s) == 1 else 0
                self.sciolti[s.st_ino] += self.finta
        return byte


def _aperti() -> set[str]:
    """I file che il demone sta leggendo o scrivendo adesso. Gli altri processi li aprono solo durante un lavoro."""
    out = set()
    for n in os.listdir("/dev/fd"):
        try:
            out.add(os.fsdecode(fcntl.fcntl(int(n), 50, bytes(1024)).split(b"\0", 1)[0]))    # F_GETPATH
        except (OSError, ValueError):
            continue
    return out


def _in_uso(path: Path, aperti: set[str]) -> bool:
    vero = os.path.realpath(path)
    return any(a == vero or a.startswith(vero + "/") for a in aperti)


def _scelti(r: Regola, ora: float, aperti: set[str]) -> Iterator[list[Path]]:
    found = []
    for path in {p for quale in r.quali for p in (paths.home() / r.dove).glob(quale)}:
        try:
            if path.suffix != ".log" and _vero(path):
                tutti = list(_dentro(path))
                found.append((max(s.st_mtime for s in tutti), sum(s.st_blocks * 512 for s in tutti), path))
        except OSError:
            continue        # tolto da qualcun altro proprio adesso
    tenuti = 0
    for quando, byte, path in sorted(found, key=lambda f: -f[0]):
        tenuti += byte
        if (not r.tieni or tenuti > r.tieni) and ora - quando >= r.eta and not _in_uso(path, aperti):
            yield [path]


def _rese(tieni: int, ora: float, aperti: set[str], conto: _Conto) -> Iterator[list[Path]]:
    """Quelle in uso stanno anche nella cartella del loro progetto (collegate, non copiate): non contano e non si toccano."""
    folder, sole = renders_dir(), []
    if not _vero(folder / "x"):
        return
    for path in [p for s in assets.AUDIO for p in folder.glob(f"*{s}")]:
        try:
            if conto.restano(s := path.lstat()) == 1:
                sole.append((s.st_mtime, s.st_blocks * 512, path))
        except OSError:
            continue
    tieni, tenuti = min(tieni, shutil.disk_usage(folder).free // QUOTA), 0
    for quando, byte, path in sorted(sole, reverse=True):
        tenuti += byte
        if ora - quando >= (ORA if tenuti > tieni else FERMO) and not _in_uso(path, aperti):
            yield [path.with_suffix(s) for s in (".json", ".peaks", *assets.AUDIO)]


def _comune() -> None:
    """La memoria in comune (`media.processo.scambio`) di chi è morto prima che l'altro l'aprisse: resterebbe occupata fino al riavvio del Mac."""
    for segno in (paths.cache_dir() / "comune").glob(f"ott-*-{H * 16}"):
        try:
            os.kill(int(segno.name.split("-")[1], 16), 0)
        except ProcessLookupError:
            with suppress(FileNotFoundError):
                _posixshmem.shm_unlink(f"/{segno.name}")
            files.remove(segno, paths.cache_dir())
        except (ValueError, OverflowError, PermissionError):
            continue


# --- farla -----------------------------------------------------------------------------------

def giro(store: Store | None = None, *, tieni: int = RESE, occupato: bool = False, conta: bool = False, ora: float | None = None) -> dict[str, int]:
    """Un passaggio su tutte le regole: byte liberati, voce per voce. `occupato`: c'è un lavoro in corso. `conta`: dice solo quanto si può togliere."""
    ora, aperti, conto, out = ora or _adesso(), _aperti(), _Conto(conta), {}

    def via(voce: str, dove: str, scelti: Iterator[list[Path]]) -> None:
        for quali in scelti:
            try:
                byte = conto.via([s for p in quali if os.path.lexists(p) for s in _dentro(p)])
            except OSError:
                continue        # lo sta togliendo qualcun altro
            if conta or all([files.remove(p, paths.home() / dove) for p in quali]):
                out[voce] = out.get(voce, 0) + byte

    if not conta:
        _comune()
    for r in REGOLE:
        if not (r.lavoro and occupato):
            via(r.voce, r.dove, _scelti(r, ora, aperti))
    orfani = store.sweep_closed(ora, dry=conta) if store and not occupato else []
    if byte := conto.via(orfani):
        out["audio che nessun progetto usa più"] = byte     # it
    if store and not occupato and compact.allowed() and (byte := conto.via(store.rest(ora, FERMO, dry=conta))):
        out["rese dei progetti fermi"] = byte     # it
    via("rese non usate", "cache/renders", _rese(tieni, ora, aperti, conto))     # it
    if out and not conta:
        log.info("cleanup: %s", ", ".join(f"{voce} {byte / MB:.1f} MB" for voce, byte in out.items()))
    return out


def svuota(store: Store) -> int:
    """The trash emptied by the user, without waiting for its days: projects, saved items and tools. Bytes freed."""
    conto, byte = _Conto(), 0
    for r in REGOLE:
        if r.voce == "cestino":     # it
            for (path,) in _scelti(replace(r, eta=float("-inf")), _adesso(), _aperti()):
                try:
                    quanti = conto.via(_dentro(path))
                except OSError:
                    continue
                byte += quanti if files.remove(path, paths.home() / r.dove) else 0
    return byte


def rese() -> None:
    """Solo la cache delle rese: dopo tante modifiche a mano, senza che finisca nessun lavoro."""
    for quali in _rese(RESE, _adesso(), _aperti(), _Conto()):
        for path in quali:
            files.remove(path, renders_dir())


def avvio() -> None:
    """Ciò che ha lasciato un demone chiuso di colpo (un'importazione anche 600 MB). Prima di accettare richieste: un lavoro nuovo
    non se lo vede togliere sotto."""
    _comune()
    for r in REGOLE:
        if r.avvio:
            for (path,) in _scelti(r, float("inf"), set()):
                files.remove(path, paths.home() / r.dove)


def caricato(path: Path) -> None:
    """Un file arrivato dal browser è una copia: letto quello, non serve più. Un file dell'utente, che sta altrove, non si tocca."""
    uploads = paths.cache_dir() / "uploads"
    if path.parent.parent == uploads and _vero(path.parent):
        files.remove(path.parent, uploads)


# --- quanto occupa -----------------------------------------------------------------------------

def spazio(store: Store, *, occupato: bool = False) -> dict[str, Any]:
    """Byte veri sul disco, voce per voce: un audio che sta in più progetti conta una volta, nel primo che lo tiene."""
    casa, visti = paths.home(), set()
    voci = {voce: _quanto(casa / dove, visti) for voce, dove in (
        ("progetti", "projects"), ("salvati", "salvati"), ("cestino dei progetti", "projects/.trash"), ("esportazioni", "exports"),     # it
        ("rese non usate", "cache/renders"), ("altre cache", "cache"), ("conversazioni e registri", "agent"), ("registri", "logs"), ("attrezzi", "attrezzi"))}   # it
    voci["conversazioni e registri"] += voci.pop("registri")    # it
    voci |= {"modelli": fermi(paths.models_dir()), "strumenti": fermi(paths.instruments_dir())}     # it
    return {"voci": voci, "liberabili": giro(store, tieni=RESE_POCHE, occupato=occupato, conta=True), "liberi": shutil.disk_usage(casa).free}   # nomi dei campi JSON: # it


def _quanto(cartella: Path, visti: set[int]) -> int:
    tot = 0
    for radice, cartelle, nomi in os.walk(cartella):
        if ".trash" in cartelle:
            cartelle.remove(".trash")       # voce a parte
        for nome in nomi:
            try:
                s = os.lstat(os.path.join(radice, nome))
            except OSError:
                continue
            if s.st_ino not in visti:
                visti.add(s.st_ino)
                tot += s.st_blocks * 512
    return tot


def fermi(cartella: Path) -> int:
    return _contati(cartella, cartella.stat().st_mtime)


def cambiati() -> None:
    """A model has arrived or gone: the sizes are counted again."""
    _contati.cache_clear()


@lru_cache(32)
def _contati(cartella: Path, _: float) -> int:
    """Modelli e strumenti: centomila file che non cambiano quasi mai, si contano una volta."""
    return _quanto(cartella, set())


# --- quando ---------------------------------------------------------------------------------------

class Pulizia:
    """Il giro a demone fermo. Lo mettono in moto la fine di un lavoro e quella di una risposta di Claude; se non succede niente se ne
    fa uno al giorno, per ciò che invecchia. After it, the audio still in the old format is converted (`compact`)."""

    def __init__(self, store: Store, occupato: Callable[[], bool], suona: Callable[[], bool] = lambda: False, dopo: Callable[[], bool] = lambda: False):
        """`dopo`: other work for quiet moments, after the audio. It says whether some is left, and then it is called again."""
        self.store, self.occupato, self.suona, self.dopo = store, occupato, suona, dopo
        self._fermo = False         # Plak is closing
        self.al_lavoro = False      # rewriting audio or models right now
        self._resta = True          # there may be audio to convert, or work for `dopo`
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._ultimo = -1e9
        self._smetti = events.subscribe(self._sente)

    def _sente(self, message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "job" and message["job"]["status"] in ("done", "error", "cancelled") or kind == "agent" and message["event"].get("kind") in ("done", "error"):
            self.fra_poco()

    def fra_poco(self) -> None:
        with self._lock:
            if self._timer:
                self._timer.cancel()
            self._arma(QUIETE if self._resta else max(QUIETE, self._ultimo + RIPOSO - time.monotonic()))

    def _arma(self, attesa: float) -> None:
        if not self._fermo:
            self._timer = threading.Timer(attesa, self._passa)
            self._timer.daemon = True
            self._timer.start()

    def _passa(self) -> None:
        with self._lock:
            self._timer = None
        fatto = False
        if not compact.allowed():
            return
        if not self.occupato():     # se no ci ripensa chi sta lavorando, quando finisce
            if fatto := time.monotonic() - self._ultimo >= RIPOSO:
                self.fai()
            self.compatta()
        with self._lock:
            if self._timer is None:
                self._arma(QUIETE if self._resta else GIORNO if fatto else RIPOSO)

    def compatta(self) -> None:
        resta, self.al_lavoro = False, True
        try:
            _, resta = compact.run(lambda: self._fermo or self.occupato() or self.suona())
        except Exception:
            log.exception("audio not converted")
        try:
            resta = self.dopo() or resta
        except Exception:
            log.exception("the work after the audio stopped")
        self.al_lavoro = False
        self._resta = resta

    def avvia(self) -> None:
        """At startup: a cleanup right away, the conversion once the user has had time to open the project. Nothing on its own in a
        trial server that was pointed at real data (`compact.allowed`)."""
        if not compact.allowed():
            return
        self.fai()
        self.fra_poco()

    def fai(self, **come: Any) -> dict[str, int]:
        self._ultimo = time.monotonic()
        try:
            return giro(self.store, **come)
        except Exception:
            log.exception("cleanup failed")
            return {}

    def ferma(self) -> None:
        self._smetti()
        with self._lock:
            self._fermo = True
            if self._timer:
                self._timer.cancel()
                self._timer = None
