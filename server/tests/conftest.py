"""Le prove non toccano mai i progetti veri: chi non sceglie una casa sua ne trova una temporanea.

Vale da prima che si importi `plak`. Modelli e strumenti, che sono grandi e si leggono soltanto, restano quelli installati."""
import atexit
import os
import shutil
import tempfile
from pathlib import Path

import pytest

_real = Path(os.environ.get("PLAK_HOME") or Path.home() / "Library/Application Support/Plak")
os.environ.setdefault("PLAK_MODELS", str(_real / "models"))
os.environ.setdefault("PLAK_INSTRUMENTS", str(_real / "instruments"))
# «Si leggono soltanto»: numba e Python invece scrivono accanto ai sorgenti, e i processi dei modelli hanno l'ambiente dentro a `models`.
os.environ["NUMBA_CACHE_DIR"] = os.path.join(tempfile.gettempdir(), "plak-prove-numba")      # resta fra una volta e l'altra: ricompilare è lungo
os.environ.setdefault("PLAK_LANG", "it")        # le prove leggono i testi dell'utente in italiano; quelle in inglese lo dicono (`monkeypatch.setenv`)
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["PLAK_HOME"] = _home = tempfile.mkdtemp(prefix="plak-prove-")
atexit.register(shutil.rmtree, _home, ignore_errors=True)

# A worker stays warm for a minute with the folders it was born with: a test with its own would find the ones of the test before.
from plak.core import workers  # noqa: E402

_take = workers.Workers._take


def _take_from_here(self, affinity):
    here = [os.environ.get(k) for k in ("PLAK_HOME", "PLAK_MODELS", "PLAK_INSTRUMENTS", "PLAK_LANG")]
    with self._cond:
        old = [w for w in self._free if w.born != here]
        for w in old:
            self._free.remove(w)
            self._count -= 1
    for w in old:
        w.close()
    worker = _take(self, affinity)
    worker.born = here
    return worker


workers.Workers._take = _take_from_here


@pytest.fixture(autouse=True)
def workers_open():
    """A test that starts the whole app closes them for good when it ends."""
    workers.workers._closed = False
