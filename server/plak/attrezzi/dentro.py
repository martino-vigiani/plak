"""Il lato chiuso del recinto: qui gira l'attrezzo, senza rete, file o altri programmi. Lo avvia solo `recinto.py`.

Con il demone si parla a righe di JSON: le richieste escono da stdout, le risposte entrano da stdin. L'audio che arriva segue la
sua riga in byte grezzi (float32); quello che parte è un .npy nella cartella `tuo`. Di là non si fidano di niente che arrivi da qui."""
import os
import sys

# Il recinto nega i nomi del sistema, che numpy e ctypes chiedono appena partono: qui basta dire che è un Mac.
os.uname = lambda: os.uname_result(("Darwin", "plak", "27.0.0", "", "arm64"))

import ast
import importlib.machinery
import importlib.util
import json
import resource
import signal
import threading
import types

FILE = "attrezzo.py"


class ErrorePlak(Exception):
    """Plak ha detto di no a una richiesta del Banco."""


def _semplice(v):
    """Numeri e liste di numpy dentro alle operazioni."""
    if hasattr(v, "tolist"):
        return v.tolist()
    if isinstance(v, (set, tuple)):
        return list(v)
    raise TypeError(f"{type(v).__name__} non si può mandare a Plak: servono numeri, testi, liste e dizionari")


def _limiti(secondi: int) -> None:
    for quale, quanto in (("CPU", secondi + 5), ("FSIZE", 500 << 20), ("NOFILE", 64), ("NPROC", 1), ("CORE", 0)):
        resource.setrlimit(getattr(resource, f"RLIMIT_{quale}"), (quanto, quanto))
    signal.alarm(secondi * 6 + 60)      # se il demone sparisce, qui non resta nessuno


def _chiuso() -> bool:
    import ctypes

    return ctypes.CDLL(None).sandbox_check(os.getpid(), None, 0) == 1


def _guasto(exc: BaseException) -> dict:
    """Cosa è andato storto e dove, contando solo le righe dell'attrezzo."""
    righe, tb = [], exc.__traceback__
    while tb:
        if tb.tb_frame.f_code.co_filename == FILE:
            righe.append(tb.tb_lineno)
        tb = tb.tb_next
    if isinstance(exc, SyntaxError) and exc.filename == FILE and exc.lineno:
        righe.append(exc.lineno)
    tipo = "" if isinstance(exc, ErrorePlak) else type(exc).__name__
    return {"tipo": tipo, "messaggio": str(exc)[:1500], "righe": righe[-4:]}


def _pronti(file: str) -> None:
    """`suoni` c'è sempre, ma si carica (con scipy) solo quando qualcuno lo usa."""
    spec = importlib.util.spec_from_file_location("suoni", file, loader=importlib.util.LazyLoader(importlib.machinery.SourceFileLoader("suoni", file)))
    sys.modules["suoni"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sys.modules["suoni"])


def _al_volo(codice: str, o, np):
    """Uno script senza `esegui`: ha già `o`, `np`, `SR` e `suoni`, e vale ciò che vale la sua ultima riga."""
    albero, casa = ast.parse(codice, FILE), {"o": o, "np": np, "SR": 48_000, "suoni": sys.modules["suoni"], "__name__": "codice"}
    ultima = albero.body.pop() if albero.body and isinstance(albero.body[-1], ast.Expr) else None
    exec(compile(albero, FILE, "exec"), casa)
    if ultima:
        return eval(compile(ast.Expression(ultima.value), FILE, "eval"), casa)
    return casa["esegui"](o) if callable(casa.get("esegui")) else None


def main() -> None:
    qui, pacchetti, tuo, secondi = os.path.dirname(__file__), *sys.argv[1:3], int(sys.argv[3])
    sys.path.insert(0, pacchetti)
    # Ciò che l'attrezzo stampa va con gli errori: su stdout restano solo le righe del protocollo.
    fuori, dentro = os.fdopen(os.dup(1), "wb"), sys.stdin.buffer
    os.dup2(2, 1)
    sys.stdout = sys.stderr = open(2, "w", encoding="utf-8", errors="backslashreplace", buffering=1, closefd=False)
    sys.stdin = open(os.devnull)

    import numpy as np

    if not _chiuso():
        sys.exit("il recinto non è attivo")
    _limiti(secondi)
    spec = importlib.util.spec_from_file_location("banco", os.path.join(qui, "banco.py"))
    banco = importlib.util.module_from_spec(spec)
    sys.modules["banco"] = banco
    spec.loader.exec_module(banco)
    _pronti(os.path.join(qui, "suoni.py"))
    uno, conto = threading.Lock(), iter(range(1, 1 << 40))

    def scrivi(cosa: dict) -> None:
        fuori.write(json.dumps(cosa, ensure_ascii=False, allow_nan=False, default=_semplice).encode("utf-8", "replace") + b"\n")
        fuori.flush()

    def leggi() -> dict:
        riga = dentro.readline()
        if not riga:
            os._exit(3)     # il demone non c'è più
        cosa = json.loads(riga)
        if "suono" in cosa:
            cosa["vale"] = np.empty(cosa["suono"], np.float32)
            if cosa["vale"].size and dentro.readinto(cosa["vale"]) != cosa["vale"].nbytes:
                os._exit(3)
        return cosa

    def chiama(nome: str, **dati):
        with uno:
            if "audio" in dati:
                file = f"a{next(conto)}.npy"
                np.save(os.path.join(tuo, file), np.ascontiguousarray(dati["audio"], np.float32), allow_pickle=False)
                dati["audio"] = {"npy": file}
            scrivi({"chiama": nome, "dati": dati})
            risposta = leggi()
        if "errore" in risposta:
            raise ErrorePlak(risposta["errore"])
        return risposta["vale"]

    ordine = leggi()
    try:
        o = banco.Banco(chiama, ordine["progetto"])
        if ordine["azione"] == "codice":
            detto = _al_volo(ordine["codice"], o, np)
        else:
            attrezzo = types.ModuleType("attrezzo")
            sys.modules["attrezzo"] = attrezzo
            exec(compile(ordine["codice"], FILE, "exec"), attrezzo.__dict__)
            detto = getattr(attrezzo, ordine["azione"])(o, **ordine["parametri"])
        if detto is not None and not isinstance(detto, str):
            detto = json.dumps(detto, ensure_ascii=False, default=lambda v: v.tolist() if hasattr(v, "tolist") and getattr(v, "size", 0) <= 2000 else str(v))
        esito = {"fine": (detto or "")[:20_000]}
    except BaseException as exc:
        esito = {"guasto": _guasto(exc)}
    try:
        sys.stdout.flush()
        scrivi(esito)
    finally:
        os._exit(0)


if __name__ == "__main__":
    main()
