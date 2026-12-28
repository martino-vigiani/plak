"""Il processo di lavoro: riceve (funzione, argomenti), risponde con il risultato. Vedi workers.py."""
from __future__ import annotations

import ctypes
import importlib
import logging
import resource
import signal
import sys
from multiprocessing.connection import Connection


QOS_DEFAULT, QOS_UTILITY = 0x15, 0x11


def set_priority(low: bool) -> None:
    """QoS del thread che calcola. A differenza di `nice`, si può abbassare e poi rialzare."""
    try:
        ctypes.CDLL(None).pthread_set_qos_class_self_np(QOS_UTILITY if low else QOS_DEFAULT, 0)
    except (OSError, AttributeError):
        pass  # solo macOS


def main() -> None:
    # Ctrl-C e la chiusura li gestisce il demone; qui conta solo il canale.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    from .errors import detail_of, readable

    pipe = Connection(int(sys.argv[1]))
    while True:
        try:
            target, arguments, wants_progress, low = pipe.recv()
        except (EOFError, ConnectionError):
            return
        set_priority(low)
        try:
            module, _, name = target.partition(":")
            fn = getattr(importlib.import_module(module), name)
            if wants_progress:
                arguments["progress"] = lambda value, message=None: pipe.send(("progress", (value, message)))
            answer = ("done", {"result": fn(**arguments)})
        except (BrokenPipeError, ConnectionError):
            return
        except Exception as exc:
            logging.getLogger("plak.worker").exception("%s non riuscita", target)
            answer = ("error", {"message": readable(exc), "detail": detail_of(exc)})
        answer[1]["rss"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss  # byte su macOS
        try:
            pipe.send(answer)
        except (BrokenPipeError, ConnectionError):
            return


if __name__ == "__main__":
    main()
