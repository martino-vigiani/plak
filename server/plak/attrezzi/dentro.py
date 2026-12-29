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
# azione → il nome della funzione: quello italiano di prima vale ancora, e se c'è è il suo
FUNZIONI = {"esegui": ("esegui", "run"), "prova": ("prova", "test")}  # it


class ErrorePlak(Exception):
    """Plak ha detto di no a una richiesta del Banco."""


def _semplice(v):
    """Numeri e liste di numpy dentro alle operazioni."""
    if hasattr(v, "tolist"):
        return v.tolist()
    if isinstance(v, (set, tuple)):
        return list(v)
    from plak.core.lang import t

    raise TypeError(t("{type} can’t be sent to Plak: use numbers, text, lists and dictionaries", type=type(v).__name__))


def _said(v):
    """What a program answers, as text: any key will do, a table by (bar, track) included."""
    if isinstance(v, dict):
        return {k if isinstance(k, str) else " ".join(map(str, k)) if isinstance(k, tuple) else str(k): _said(x) for k, x in v.items()}
    return [_said(x) for x in v] if isinstance(v, (list, tuple)) else v


def _limiti(secondi: int) -> None:
    for quale, quanto in (("CPU", secondi + 5), ("FSIZE", 500 << 20), ("NOFILE", 64), ("NPROC", 1), ("CORE", 0)):
        resource.setrlimit(getattr(resource, f"RLIMIT_{quale}"), (quanto, quanto))
    signal.alarm(secondi * 6 + 60)      # se il demone sparisce, qui non resta nessuno


def _chiuso() -> bool:
    import ctypes

    return ctypes.CDLL(None).sandbox_check(os.getpid(), None, 0) == 1


def _guasto(exc: BaseException, code: str) -> dict:
    """Cosa è andato storto e dove, contando solo le righe dell'attrezzo."""
    righe, tb, frame = [], exc.__traceback__, None
    while tb:
        if tb.tb_frame.f_code.co_filename == FILE:
            righe.append(tb.tb_lineno)
            frame = tb.tb_frame
        tb = tb.tb_next
    if isinstance(exc, SyntaxError) and exc.filename == FILE and exc.lineno:
        righe.append(exc.lineno)
    tipo = "" if isinstance(exc, ErrorePlak) else type(exc).__name__
    return {"tipo": tipo, "messaggio": str(exc)[:1500], "righe": righe[-4:], "values": _values(code, frame, righe[-1]) if frame else ""}


def _values(code: str, frame, line: int) -> str:
    """What the names on the line that stopped were worth: finding out otherwise costs another run."""
    import re
    from reprlib import Repr

    few = Repr()        # a big list is never written out whole: it can take seconds
    few.maxlevel, few.maxlist, few.maxtuple, few.maxdict, few.maxset, few.maxstring, few.maxother = 3, 12, 12, 12, 12, 80, 80
    brief = few.repr

    def short(v) -> str:
        if hasattr(v, "shape") and getattr(v, "size", 1) > 6:
            return f"array {list(v.shape)}"
        if isinstance(v, (list, tuple, dict, set)) and (len(v) > 12 or len(brief(v)) > 80):
            return f"{type(v).__name__} of {len(v)}" + (f", keys {brief([k for k, _ in zip(v, range(8))])}"[:90] if isinstance(v, dict) else f", first {brief(next(iter(v)))}"[:70])
        return brief(v)[:80]

    known, out = {**frame.f_globals, **frame.f_locals}, []
    source = code.splitlines()[line - 1:line]
    for name in dict.fromkeys(re.findall(r"(?<![.\w\"'])[A-Za-z_]\w*", source[0] if source else "")):
        if name in known and name not in ("o", "np", "SR", "sounds", "suoni") and not callable(known[name]) and not isinstance(known[name], types.ModuleType):  # it
            try:
                out.append(f"{name} = {short(known[name])}")
            except Exception:
                continue
    return "; ".join(out[:8])[:500]


def _lingua(file: str) -> None:
    """`plak.core.lang` è l'unico pezzo di Plak che c'è anche qui: serve alle scritte che restano (storico, nomi di tracce, errori).
    La lingua arriva nell'ambiente (`PLAK_LANG`), quindi le impostazioni non si leggono."""
    for nome in ("plak", "plak.core", "plak.core.paths"):
        sys.modules[nome] = modulo = types.ModuleType(nome)
        modulo.__path__ = []
    core = sys.modules["plak.core"]
    sys.modules["plak"].core, core.paths = core, sys.modules["plak.core.paths"]
    spec = importlib.util.spec_from_file_location("plak.core.lang", file)
    core.lang = sys.modules["plak.core.lang"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(core.lang)


def _pronti(file: str) -> None:
    """`sounds` (o `suoni`) c'è sempre, ma si carica (con scipy) solo quando qualcuno lo usa."""
    spec = importlib.util.spec_from_file_location("suoni", file, loader=importlib.util.LazyLoader(importlib.machinery.SourceFileLoader("suoni", file)))  # it
    sys.modules["sounds"] = sys.modules["suoni"] = importlib.util.module_from_spec(spec)  # it
    spec.loader.exec_module(sys.modules["suoni"])  # it


def _al_volo(codice: str, o, np):
    """Uno script senza `run`: ha già `o`, `np`, `SR` e `sounds`, e vale ciò che vale la sua ultima riga."""
    suoni = sys.modules["suoni"]  # it
    albero, casa = ast.parse(codice, FILE), {"o": o, "np": np, "SR": 48_000, "sounds": suoni, "suoni": suoni, "__name__": "codice"}  # it
    ultima = albero.body.pop() if albero.body and isinstance(albero.body[-1], ast.Expr) else None
    exec(compile(albero, FILE, "exec"), casa)
    if ultima:
        return eval(compile(ast.Expression(ultima.value), FILE, "eval"), casa)
    if callable(casa.get("esegui")):
        return casa["esegui"](o)
    # `run` è un nome comune: è il programma solo se prende `o`
    run = casa.get("run")
    return run(o) if getattr(getattr(run, "__code__", None), "co_varnames", ())[:1] == ("o",) else None


def _use(running: list[str]):
    """How `o.tool` runs another tool: in this same process, so with the same limits and nothing more to reach."""
    def use(o, name: str, code: str, params: dict) -> str:
        from plak.core.lang import t

        if name in running:
            raise ValueError(t("“{name}” ends up using itself", name=name))
        if len(running) > 3:
            raise ValueError(t("Too many tools inside one another"))
        running.append(name)
        file = f"{name}.py"
        try:
            module = types.ModuleType(name)
            exec(compile(code, file, "exec"), module.__dict__)
            said = next(f for n in FUNZIONI["esegui"] if callable(f := module.__dict__.get(n)))(o, **params)  # it
            return said if isinstance(said, str) else "" if said is None else json.dumps(said, ensure_ascii=False, default=str)
        except (ValueError, ErrorePlak) as exc:
            raise ErrorePlak(f"“{name}”: {exc}") from exc
        except Exception as exc:
            tb, line = exc.__traceback__, 0
            while tb:
                line, tb = tb.tb_lineno if tb.tb_frame.f_code.co_filename == file else line, tb.tb_next
            raise RuntimeError(t("“{name}” stopped at line {line}: {error}", name=name, line=line, error=f"{type(exc).__name__}: {exc}")) from exc
        finally:
            running.pop()
    return use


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
        sys.exit("the sandbox is not active")
    _limiti(secondi)
    _lingua(os.path.join(os.path.dirname(qui), "core", "lang.py"))
    spec = importlib.util.spec_from_file_location("banco", os.path.join(qui, "banco.py"))
    banco = importlib.util.module_from_spec(spec)
    sys.modules["banco"] = banco
    spec.loader.exec_module(banco)
    _pronti(os.path.join(qui, "suoni.py"))  # it
    uno, conto = threading.Lock(), iter(range(1, 1 << 40))

    def scrivi(cosa: dict) -> None:
        fuori.write(json.dumps(cosa, ensure_ascii=False, allow_nan=False, default=_semplice).encode("utf-8", "replace") + b"\n")
        fuori.flush()

    def leggi() -> dict:
        riga = dentro.readline()
        if not riga:
            os._exit(3)     # il demone non c'è più
        cosa = json.loads(riga)
        if "suono" in cosa:  # it
            cosa["vale"] = np.empty(cosa["suono"], np.float32)  # it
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
        if "errore" in risposta:  # it
            raise ErrorePlak(risposta["errore"])  # it
        return risposta["vale"]

    ordine = leggi()
    try:
        o = banco.Banco(chiama, ordine["progetto"], _use([ordine["name"]]), ordine["person"])  # it
        if ordine["azione"] == "codice":
            detto = _al_volo(ordine["codice"], o, np)
        else:
            attrezzo = types.ModuleType("attrezzo")
            sys.modules["attrezzo"] = attrezzo
            exec(compile(ordine["codice"], FILE, "exec"), attrezzo.__dict__)
            nomi = FUNZIONI[ordine["azione"]]
            funzione = next((f for n in nomi if callable(f := attrezzo.__dict__.get(n))), None) or getattr(attrezzo, nomi[-1])
            detto = funzione(o, **ordine["parametri"])
        if detto is not None and not isinstance(detto, str):
            detto = json.dumps(_said(detto), ensure_ascii=False, default=lambda v: v.tolist() if hasattr(v, "tolist") and getattr(v, "size", 0) <= 2000 else str(v))
        esito = {"fine": (detto or "")[:20_000]}
    except BaseException as exc:
        esito = {"guasto": _guasto(exc, ordine["codice"])}
    try:
        sys.stdout.flush()
        scrivi(esito)
    finally:
        os._exit(0)


if __name__ == "__main__":
    main()
