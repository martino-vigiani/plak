"""Una brutta copia di un progetto: ci si lavora, si misura, e dopo sparisce. Nessuno la vede nell'elenco."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from . import files, paths
from .history import patched
from .models import new_id
from .store import HIDDEN, trash_dir


@contextmanager
def draft(store: Any, project_id: str, revision: int | None = None) -> Iterator[str]:
    """`revision`: com'era a quel punto dello storico; se quel punto è stato annullato, il più vicino prima."""
    with store._open(project_id) as e:
        state, h = e.project, e.history
        if revision is not None:
            state = patched(state, [x["undo"] for x in reversed(h.entries[:h.position]) if x["revision"] > revision])
        fresh = state.model_copy(update={"id": new_id(HIDDEN.rstrip("_")), "revision": 0, "parent": None})
        store._branch(e, fresh)         # l'audio è collegato, non copiato
    try:
        yield fresh.id
    finally:
        if (paths.projects_dir() / fresh.id / "project.json").exists():
            store.delete(fresh.id)
            files.remove(trash_dir() / fresh.id, paths.projects_dir())
        else:
            files.remove(paths.projects_dir() / fresh.id, paths.projects_dir())
