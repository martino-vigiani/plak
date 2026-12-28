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


def ours(path: Path) -> bool:
    """Whether Plak may change what is already in there: only inside its own home, reached without links.

    With PLAK_MODELS or PLAK_INSTRUMENTS, or behind a link, the files may belong to another Plak, or to someone else: they are read as they are.
    Whoever renews, converts, compresses, installs or cleans on its own asks here first."""
    root = home()
    try:
        inside = Path(os.path.abspath(path)).relative_to(os.path.abspath(root))
    except ValueError:
        return False
    return path.resolve() == root.resolve() / inside
