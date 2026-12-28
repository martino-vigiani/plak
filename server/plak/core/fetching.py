"""The models being downloaded right now, whoever asked for them: an import, or the user from “Disk space”."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from . import pulizia

_now: dict[str, tuple[int, int]] = {}


@contextmanager
def fetching(model: str) -> Iterator[Callable[[int, int], None]]:
    """Gives the function that says how many bytes have arrived, out of how many. Until it is called the total is not known (0)."""
    def tell(got: int, total: int) -> None:
        _now[model] = (got, total)

    tell(0, 0)
    try:
        yield tell
    finally:
        _now.pop(model, None)
        pulizia.cambiati()


def now(model: str) -> tuple[int, int] | None:
    return _now.get(model)
