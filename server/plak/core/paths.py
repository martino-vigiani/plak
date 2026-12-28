"""Tutti i percorsi di Plak passano da qui."""
import os
from pathlib import Path


def _dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p


def threads() -> int:
    """Quanti core può usare Plak tra tutti i suoi calcoli (PLAK_THREADS, di norma 4)."""
    try:
        return max(1, min(int(os.environ.get("PLAK_THREADS") or 4), os.cpu_count() or 4))
    except ValueError:
        return 4


def home() -> Path:
    return _dir(Path(os.environ.get("PLAK_HOME") or Path.home() / "Library/Application Support/Plak"))


def projects_dir() -> Path:
    return _dir(home() / "projects")


def models_dir() -> Path:
    return _dir(Path(os.environ.get("PLAK_MODELS") or home() / "models"))


def instruments_dir() -> Path:
    return _dir(Path(os.environ.get("PLAK_INSTRUMENTS") or home() / "instruments"))


def cache_dir() -> Path:
    return _dir(home() / "cache")


def exports_dir() -> Path:
    return _dir(home() / "exports")
