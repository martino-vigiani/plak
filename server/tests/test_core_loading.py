"""Two jobs starting together right after launch: each loads its part of scipy from its own thread."""
import subprocess
import sys

RACE = """
import importlib, threading
import plak.core.assets
gate, bad = threading.Barrier(2), []
def load(name):
    gate.wait()
    try:
        importlib.import_module(name)
    except BaseException as exc:
        bad.append(f"{name}: {exc!r}")
both = [threading.Thread(target=load, args=(n,)) for n in ("scipy.fft", "scipy.signal")]
[t.start() for t in both]; [t.join() for t in both]
raise SystemExit("; ".join(bad) or 0)
"""


def test_two_threads_load_scipy_together():
    runs = [subprocess.Popen([sys.executable, "-c", RACE], stderr=subprocess.PIPE, text=True) for _ in range(4)]
    assert [r.communicate()[1] for r in runs] == [""] * 4
