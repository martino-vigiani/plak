"""Le prove non toccano mai i progetti veri: chi non sceglie una casa sua ne trova una temporanea.

Vale da prima che si importi `plak`. Modelli e strumenti, che sono grandi e si leggono soltanto, restano quelli installati."""
import atexit
import os
import shutil
import tempfile
from pathlib import Path

_real = Path(os.environ.get("PLAK_HOME") or Path.home() / "Library/Application Support/Plak")
os.environ.setdefault("PLAK_MODELS", str(_real / "models"))
os.environ.setdefault("PLAK_INSTRUMENTS", str(_real / "instruments"))
# «Si leggono soltanto»: numba e Python invece scrivono accanto ai sorgenti, e i processi dei modelli hanno l'ambiente dentro a `models`.
os.environ["NUMBA_CACHE_DIR"] = os.path.join(tempfile.gettempdir(), "plak-prove-numba")      # resta fra una volta e l'altra: ricompilare è lungo
os.environ.setdefault("PLAK_LANG", "it")        # le prove leggono i testi dell'utente in italiano; quelle in inglese lo dicono (`monkeypatch.setenv`)
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["PLAK_HOME"] = _home = tempfile.mkdtemp(prefix="plak-prove-")
atexit.register(shutil.rmtree, _home, ignore_errors=True)
