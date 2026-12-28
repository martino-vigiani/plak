"""Il recinto: un attrezzo gira in un processo chiuso da `sandbox-exec` e parla solo col Banco.

Il codice lo scrive un modello che può aver letto testi ostili, quindi qui dentro è considerato ostile. Il profilo nega tutto e
concede l'interprete, numpy, scipy, le librerie di sistema e una cartella temporanea. Il demone controlla ogni riga che arriva:
forma, misure, nomi dei file, quantità. Senza `sandbox-exec` non si esegue niente."""
from __future__ import annotations

import ctypes
import importlib.util
import json
import logging
import math
import os
import re
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import time
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np

from plak.core import files, paths
from plak.core.errors import PlakError, readable
from plak.core.jobs import JobCancelled
from plak.core.workers import ONE_CORE

from .ospite import LONGEST, Ospite

log = logging.getLogger("plak.attrezzi")
CHIUDI = "/usr/bin/sandbox-exec"
QUI = Path(__file__).resolve().parent
SECONDI = 120
AL_MASSIMO = 600            # anche contando il tempo che ci mette Plak a rispondere
MEMORIA = 3 << 30
DISCO = 1500 << 20
RIGA = 8 << 20              # una richiesta più lunga di così non è una richiesta
RICHIESTE, CAMBI, SUONI = 20_000, 60, 64
SUONO_IN_TUTTO = 60 * 60 * 48_000
STAMPE = 32_000

# Il profilo si scrive in «version 1», dove alcune operazioni nate dopo restano aperte se non si nominano: si negano una per una.
PROFILO = """(version 1)
(deny default)
(deny process-info* process-codesigning* signal network* system-socket socket-ioctl socket-option* necp-client-open
  system-necp-client-action mach-bootstrap mach-lookup mach-cross-domain-lookup mach-register iokit* nvram* ipc*
  darwin-notification-post distributed-notification-post dynamic-code-generation system-privilege
  system-memorystatus-control asr-parser-enter file-clone file-link file-test-existence)
(allow process-info* (target self))
(allow process-exec (literal {python}))
(allow file-read* file-test-existence (literal "/") (literal "/dev/null") (literal "/dev/urandom")
  (subpath "/usr/lib") (subpath "/System/Library") (subpath "/System/Volumes/Preboot/Cryptexes")
  (subpath {base}) (literal {pacchetti}) (subpath {numpy}) (subpath {scipy})
  (literal {dentro}) (literal {banco}) (literal {suoni}) (subpath {tuo}))
(allow file-write-create (require-all (subpath {tuo}) (vnode-type REGULAR-FILE)))
(allow file-write-data file-write-unlink (subpath {tuo}))
(allow file-write-data (literal "/dev/null"))
(deny file-map-executable (subpath {tuo}))
(allow sysctl-read (sysctl-name-prefix "hw."))
"""


class AttrezzoError(PlakError):
    """L'attrezzo si è fermato. Il messaggio dice dove e perché, `detail` ha anche ciò che aveva stampato."""


def esegui(codice: str, azione: str, parametri: dict[str, Any], ospite: Ospite, *, secondi: int = SECONDI,
           memoria: int = MEMORIA, annullato: Callable[[], bool] = lambda: False) -> dict[str, str]:
    """Fa girare `esegui` o `prova` dell'attrezzo, o uno script così com'è (`codice`), e restituisce {testo, stampe}."""
    if not os.access(CHIUDI, os.X_OK):
        raise AttrezzoError("Su questo Mac manca il recinto per gli attrezzi, quindi non si possono usare")
    casa = Path(tempfile.mkdtemp(prefix="attrezzo-", dir=paths.cache_dir()))
    giro = None
    try:
        giro = _Giro(codice, casa.resolve(), ospite, secondi, memoria, annullato)
        giro.chi = "Il programma" if azione == "codice" else "L'attrezzo"
        return giro.corri({"codice": codice, "azione": azione, "parametri": parametri, "progetto": ospite.lavoro})
    finally:
        if giro:
            giro.chiudi()
        files.remove(casa, paths.cache_dir())


def _comando(casa: Path, secondi: int) -> list[str]:
    python = os.path.realpath(sys.executable)
    numpy, scipy = (os.path.realpath(importlib.util.find_spec(n).submodule_search_locations[0]) for n in ("numpy", "scipy"))
    pacchetti = os.path.dirname(numpy)
    luoghi = {"python": python, "base": os.path.realpath(sys.base_prefix), "pacchetti": pacchetti, "numpy": numpy, "scipy": scipy,
              "dentro": QUI / "dentro.py", "banco": QUI / "banco.py", "suoni": QUI / "suoni.py", "tuo": casa / "tuo"}
    profilo = PROFILO.format(**{k: '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"' for k, v in luoghi.items()})
    return [CHIUDI, "-p", profilo, python, "-I", "-S", "-B", "-X", "utf8", "-W", "ignore", str(QUI / "dentro.py"),
            pacchetti, str(casa / "tuo"), str(secondi)]


class _Giro:
    """Una esecuzione: il processo, i suoi canali, i conti di ciò che ha chiesto."""
    chi = "L'attrezzo"

    def __init__(self, codice: str, casa: Path, ospite: Ospite, secondi: int, memoria: int, annullato: Callable[[], bool]) -> None:
        self.righe_codice, self.ospite, self.secondi, self.memoria, self.annullato = codice.splitlines(), ospite, secondi, memoria, annullato
        (casa / "tuo").mkdir()
        # La cartella si tiene aperta: anche se di là la scambiassero, qui si guarda sempre questa.
        self.tuo = os.open(casa / "tuo", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        self.proc: subprocess.Popen[bytes] | None = None
        try:
            self.proc = subprocess.Popen(
                _comando(casa, secondi), cwd=casa / "tuo", stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
                start_new_session=True, env={"HOME": str(casa / "tuo"), "TMPDIR": str(casa / "tuo"), "PATH": "", "LC_ALL": "C.UTF-8", **ONE_CORE})
        except BaseException:
            self.chiudi()
            raise
        self.guarda = selectors.DefaultSelector()
        for canale, nome in ((self.proc.stdout, "richieste"), (self.proc.stderr, "stampe")):
            os.set_blocking(canale.fileno(), False)
            self.guarda.register(canale, selectors.EVENT_READ, nome)
        os.set_blocking(self.proc.stdin.fileno(), False)
        self.via: deque[memoryview] = deque()       # ciò che resta da mandare
        self.arrivo, self.stampe = bytearray(), bytearray()
        self.righe: deque[bytes] = deque()
        self.nato = self.scade = time.monotonic()
        self.scade += secondi
        self.pesato = 0.0
        self.richieste = self.cambi = self.suoni = self.suonato = 0

    def corri(self, ordine: dict[str, Any]) -> dict[str, str]:
        self._manda(ordine)
        while True:
            try:
                messaggio = json.loads(self._riga(), parse_constant=_no)
            except (ValueError, RecursionError):
                raise self._errore("ha mandato qualcosa che non si capisce") from None
            if not isinstance(messaggio, dict):
                raise self._errore("ha mandato qualcosa che non si capisce")
            if isinstance(messaggio.get("fine"), str):
                return {"testo": _pulito(messaggio["fine"], 20_000), "stampe": self._detto()}
            if isinstance(messaggio.get("guasto"), dict):
                raise self._guasto(messaggio["guasto"])
            if self.via:        # le risposte non lette si accumulerebbero qui, in memoria
                raise self._errore("ha chiesto altro senza leggere la risposta")
            prima = time.monotonic()
            self._manda(*self._rispondi(messaggio))
            # il tempo speso da Plak (un mix lungo da calcolare) non si toglie all'attrezzo
            self.scade = min(self.scade + time.monotonic() - prima, self.nato + max(AL_MASSIMO, self.secondi))

    def chiudi(self) -> None:
        """Il processo non sopravvive mai: qualunque cosa stia facendo, si uccide lui e il suo gruppo."""
        if self.proc:
            for uccidi in (os.killpg, os.kill):
                with suppress(ProcessLookupError, PermissionError):
                    uccidi(self.proc.pid, signal.SIGKILL)
            self.proc.wait()
            for canale in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
                with suppress(OSError):
                    canale.close()
            if hasattr(self, "guarda"):
                self.guarda.close()
        os.close(self.tuo)

    # --- canali -------------------------------------------------------------------

    def _manda(self, cosa: dict[str, Any], suono: np.ndarray | None = None) -> None:
        """Una riga di JSON e, se c'è, il suono in coda: byte grezzi nel tubo, senza passare dal disco."""
        self.via.append(memoryview(json.dumps(cosa, ensure_ascii=False).encode("utf-8", "replace") + b"\n"))
        if suono is not None and suono.size:
            self.via.append(memoryview(suono).cast("B"))
        with suppress(KeyError):
            self.guarda.unregister(self.proc.stdin)
        self.guarda.register(self.proc.stdin, selectors.EVENT_WRITE, "risposte")

    def _riga(self) -> bytes:
        while not self.righe:
            self._controlla()
            for chiave, _ in self.guarda.select(0.05):
                getattr(self, f"_{chiave.data}")()
        return self.righe.popleft()

    def _risposte(self) -> None:
        try:
            self.via[0] = self.via[0][os.write(self.proc.stdin.fileno(), self.via[0][:1 << 16]):]
            if not self.via[0]:
                self.via.popleft()
        except BlockingIOError:
            return
        except OSError:
            self.via.clear()        # si è chiuso: lo dirà la fine di stdout
        if not self.via:
            self.guarda.unregister(self.proc.stdin)

    def _richieste(self) -> None:
        pezzo = os.read(self.proc.stdout.fileno(), 1 << 16)
        if not pezzo:
            self._morto()
        *intere, resto = pezzo.split(b"\n")
        for riga in intere:
            self.righe.append(bytes(self.arrivo + riga))
            self.arrivo.clear()
        self.arrivo += resto
        if len(self.arrivo) > RIGA or len(self.righe) > 100:
            raise self._errore("ha mandato troppi dati in una volta")

    def _stampe(self) -> None:
        pezzo = os.read(self.proc.stderr.fileno(), 1 << 16)
        if not pezzo:
            self.guarda.unregister(self.proc.stderr)
        self.stampe += pezzo[:max(0, STAMPE - len(self.stampe))]

    def _morto(self) -> None:
        with suppress(OSError):         # le ultime parole
            while len(self.stampe) < STAMPE and (pezzo := os.read(self.proc.stderr.fileno(), 1 << 16)):
                self.stampe += pezzo
        try:
            codice = self.proc.wait(2)
        except subprocess.TimeoutExpired:
            codice = None
        if codice == -signal.SIGXCPU:
            raise self._errore(f"ha calcolato per più di {self.secondi} secondi")
        raise self._errore("si è chiuso all'improvviso", detail=f"codice {codice}")

    def _controlla(self) -> None:
        adesso = time.monotonic()
        if self.annullato():
            raise JobCancelled
        if adesso > self.scade:
            raise self._errore(f"non ha finito in {self.secondi} secondi: forse gira a vuoto, o fa troppi conti per volta")
        if adesso - self.pesato > 0.05:
            self.pesato = adesso
            if _memoria(self.proc.pid) > self.memoria:
                raise self._errore(f"ha usato più di {self.memoria / (1 << 30):.2g} GB di memoria: conviene lavorare a pezzi")
            if _disco(self.tuo) > DISCO:
                raise self._errore("ha scritto troppi dati")

    # --- richieste ------------------------------------------------------------------

    def _rispondi(self, messaggio: dict[str, Any]) -> tuple[dict[str, Any], np.ndarray | None]:
        self.richieste += 1
        if self.richieste > RICHIESTE:
            raise self._errore(f"ha fatto più di {RICHIESTE} richieste")
        try:
            nome, dati = messaggio.get("chiama"), self._dati(messaggio)
            vale = self.ospite(nome, **dati)
        except JobCancelled:
            raise
        except PlakError as exc:
            return {"errore": str(exc)[:1500]}, None
        except Exception as exc:
            log.exception("richiesta di un attrezzo non riuscita")
            return {"errore": readable(exc)}, None
        if isinstance(vale, np.ndarray):
            vale = np.ascontiguousarray(vale, np.float32)
            return {"suono": vale.shape}, vale
        return {"vale": vale}, None

    def _dati(self, messaggio: dict[str, Any]) -> dict[str, Any]:
        """Gli argomenti, solo se sono esattamente quelli previsti."""
        nome, dati = messaggio.get("chiama"), messaggio.get("dati")
        forma = FORME.get(nome) if isinstance(nome, str) else None
        if forma is None or not isinstance(dati, dict) or set(dati) != set(forma):
            raise PlakError(f"Richiesta non valida al Banco: {str(nome)[:40]!r}")
        for chiave, va in forma.items():
            if not va(dati[chiave]):
                raise PlakError(f"«{chiave}» non va bene per «{nome}»")
        if nome == "applica":
            self.cambi += 1
            if self.cambi > CAMBI:
                raise PlakError(f"Troppi passi nello storico (al massimo {CAMBI}): le operazioni vanno date tutte insieme ad «applica»")
        if nome in ("nuovo_audio", "intona"):
            self.suoni += 1
            suono = self._prendi(dati["audio"]["npy"])
            self.suonato += len(suono)
            if self.suoni > SUONI or self.suonato > SUONO_IN_TUTTO:
                raise PlakError("Troppi suoni nuovi per un attrezzo solo")
            return {**dati, "audio": suono}
        return dati

    def _prendi(self, nome: str) -> np.ndarray:
        """Un suono scritto di là: un file vero, piccolo quanto dice, di soli float32."""
        try:
            fd = os.open(nome, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.tuo)
        except OSError:
            raise PlakError("Il suono da salvare non si legge") from None
        che = os.fstat(fd)
        if not stat.S_ISREG(che.st_mode) or che.st_nlink != 1 or che.st_size > LONGEST * 8 + 4096:
            os.close(fd)
            raise PlakError("Il suono da salvare non va bene: al massimo 20 minuti")
        with os.fdopen(fd, "rb") as f:
            grezzo = f.read(LONGEST * 8 + 4097)
        with suppress(OSError):
            os.unlink(nome, dir_fd=self.tuo)
        testa = BytesIO(grezzo[:4096])
        try:
            if np.lib.format.read_magic(testa) != (1, 0):
                raise ValueError
            forma, colonne, tipo = np.lib.format.read_array_header_1_0(testa)
        except Exception:
            raise PlakError("Il suono da salvare non è un audio") from None
        inizio = testa.tell()
        if tipo != np.dtype("<f4") or colonne or len(forma) not in (1, 2) or forma[1:] not in ((), (2,)) or math.prod(forma) * 4 != len(grezzo) - inizio:
            raise PlakError("Il suono deve essere stereo ([n, 2]), di numeri float32")
        return np.frombuffer(grezzo, "<f4", offset=inizio).reshape(forma)

    # --- errori -----------------------------------------------------------------------

    def _detto(self) -> str:
        testo = _pulito(self.stampe.decode("utf-8", "replace"), STAMPE).strip()
        return testo if len(testo) <= 4000 else f"{testo[:2500]}\n…\n{testo[-1500:]}"

    def _errore(self, cosa: str, detail: str = "") -> AttrezzoError:
        stampe = self._detto()
        return AttrezzoError(f"{self.chi} {cosa}", detail="\n".join(x for x in (detail, stampe and f"Aveva stampato:\n{stampe}") if x) or None)

    def _guasto(self, g: dict[str, Any]) -> AttrezzoError:
        tipo, messaggio = (_pulito(g.get(k), 1500).strip() if isinstance(g.get(k), str) else "" for k in ("tipo", "messaggio"))
        dove = [n for n in (g.get("righe") if isinstance(g.get("righe"), list) else [])[-4:] if type(n) is int and 0 < n <= len(self.righe_codice)]
        perche = f"{tipo[:60]}: {messaggio}" if tipo and messaggio else messaggio or tipo[:60] or "errore sconosciuto"
        if tipo == "ModuleNotFoundError":
            perche += " (negli attrezzi ci sono solo numpy, scipy e la libreria standard)"
        if not dove:
            return self._errore(f"si è fermato: {perche}")
        righe = " → ".join(f"riga {n} «{self.righe_codice[n - 1].strip()[:160]}»" for n in dove)
        return self._errore(f"si è fermato alla {righe}: {perche}")


# --- controlli su ciò che arriva -----------------------------------------------------------

def _no(_: str) -> None:
    raise ValueError("numero non finito")


def _testo(v: Any) -> bool:
    return isinstance(v, str) and len(v) <= 300


def _numero(v: Any) -> bool:
    return type(v) in (int, float) and abs(v) < 1e7


def _file(v: Any) -> bool:
    return isinstance(v, dict) and set(v) == {"npy"} and isinstance(v["npy"], str) and bool(re.fullmatch(r"[a-z0-9]{1,24}\.npy", v["npy"], re.A))


FORME: dict[str, dict[str, Callable[[Any], bool]]] = {
    "progetto": {"progetto": _testo},
    "trova": {"progetto": _testo, "quale": _testo},
    "secondi": {"progetto": _testo, "quando": lambda v: _testo(v) or _numero(v)},
    "battuta": {"progetto": _testo, "secondi": _numero},
    "movimenti": {"progetto": _testo},
    "audio": {"progetto": _testo, "traccia": lambda v: v is None or _testo(v), "da": _numero, "a": lambda v: v is None or _numero(v), "asciutta": lambda v: type(v) is bool},
    "parole": {"progetto": _testo, "traccia": lambda v: v is None or _testo(v)},
    "frase": {"progetto": _testo, "parole": _testo, "traccia": lambda v: v is None or _testo(v)},
    "ascolta": {"progetto": _testo, "traccia": lambda v: v is None or _testo(v), "da": _numero, "a": _numero},
    "intona": {"audio": _file, "semitoni": _numero, "durata": _numero, "voce": lambda v: type(v) is bool},
    "altro": {"quale": _testo},
    "applica": {"progetto": _testo, "etichetta": _testo, "operazioni": lambda v: isinstance(v, list) and 0 < len(v) <= 5000 and all(isinstance(o, dict) for o in v)},
    "nuovo_audio": {"progetto": _testo, "audio": _file},
    "avanza": {"quanto": _numero, "testo": _testo},
}


def _pulito(testo: Any, limite: int) -> str:
    """Testo di là: niente caratteri di controllo, a parte gli a capo."""
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202f\u2066-\u2069]", "", str(testo)[:limite])


def _disco(cartella: int) -> int:
    with os.scandir(cartella) as voci:
        return sum(v.stat(follow_symlinks=False).st_size for v, _ in zip(voci, range(5000)) if v.is_file(follow_symlinks=False))


_libc = ctypes.CDLL(None)


def _memoria(pid: int) -> int:
    """La memoria che il processo occupa adesso (`ri_phys_footprint`): macOS non fa rispettare RLIMIT_AS, quindi la si guarda da qui."""
    dati = (ctypes.c_uint64 * 40)()
    return dati[9] if _libc.proc_pid_rusage(pid, 2, dati) == 0 else 0
