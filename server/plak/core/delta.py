"""Differenze tra due versioni di un progetto, nei due versi, come JSON.

Gli stati sono immutabili e condividono i pezzi non toccati, quindi il confronto salta tutto ciò che
è lo stesso oggetto. I campi derivati (render*, duration, revision, updated) restano fuori: così una resa
finita in background non può rompere l'annullamento.
"""
from __future__ import annotations

from typing import Any

from pydantic_core import to_jsonable_python

from .models import Clip, Note, Project, Track

_DERIVED = {
    Project: {"id", "parent", "created", "updated", "revision", "duration"},
    Track: set(),
    Clip: {"render_asset_id", "render_status"},
}
# campi che sono liste di oggetti con id, confrontate elemento per elemento
_CHILDREN = {Project: ("tracks", Track), Track: ("clips", Clip), Clip: ("notes", Note)}


def _dump(obj: Any) -> Any:
    if isinstance(obj, Clip):
        return obj.model_dump(by_alias=True, mode="json", exclude=_DERIVED[Clip])
    if isinstance(obj, Track):
        out = obj.model_dump(by_alias=True, mode="json", exclude={"clips"})
        out["clips"] = [_dump(c) for c in obj.clips]
        return out
    if hasattr(obj, "model_dump"):
        return obj.model_dump(by_alias=True, mode="json")
    return to_jsonable_python(obj, by_alias=True)


def diff(a: Any, b: Any) -> dict[str, Any]:
    """Quello che serve per passare da `a` a `b` (stesso tipo). Vuoto se sono uguali."""
    if a is b:
        return {}
    cls = type(a)
    child, _ = _CHILDREN[cls]
    out: dict[str, Any] = {}
    fields: dict[str, Any] = {}
    for name in cls.model_fields:
        if name == child or name in _DERIVED[cls]:
            continue
        x, y = getattr(a, name), getattr(b, name)
        if x is not y and x != y:
            fields[name] = _dump(y)
    if fields:
        out["fields"] = fields
    x, y = getattr(a, child), getattr(b, child)
    if x is not y:
        if x is None or y is None:
            out["all"] = None if y is None else [_dump(i) for i in y]
        elif items := _diff_list(x, y):
            out["items"] = items
    return out


def _diff_list(a: list, b: list) -> dict[str, Any]:
    before, after = {i.id: i for i in a}, {i.id: i for i in b}
    out: dict[str, Any] = {}
    if gone := [i for i in before if i not in after]:
        out["remove"] = gone
    put: dict[str, Any] = {}
    change: dict[str, Any] = {}
    for key, item in after.items():
        old = before.get(key)
        if old is item:
            continue
        if old is None:
            put[key] = _dump(item)
        elif isinstance(item, Note):
            if old != item:
                put[key] = _dump(item)
        elif delta := diff(old, item):
            change[key] = delta
    if put:
        out["put"] = put
    if change:
        out["change"] = change
    natural = [i for i in before if i in after] + [i for i in after if i not in before]
    if natural != list(after) and not (b and isinstance(b[0], Note)):
        out["order"] = list(after)
    return out


def _ordered(current: dict[str, Any], order: list[str]) -> list:
    """Gli elementi nell'ordine salvato. Quelli che l'ordine non conosce (aggiunti senza registrarli, come le
    tracce di un'importazione) restano, ciascuno dopo il vicino che aveva."""
    keys = [i for i in order if i in current]
    known, previous = set(order), None
    for key in current:
        if key not in known:
            keys.insert(keys.index(previous) + 1 if previous is not None else 0, key)
        previous = key
    return [current[i] for i in keys]


def sort_notes(notes: list[Note]) -> list[Note]:
    return sorted(notes, key=lambda n: (n.start, n.pitch, n.id))


def patch(obj: Any, delta: dict[str, Any]) -> Any:
    """Applica una differenza e restituisce un oggetto nuovo; l'originale non cambia."""
    if not delta:
        return obj
    cls = type(obj)
    child, item_cls = _CHILDREN[cls]
    new = obj.model_copy()
    for name, value in delta.get("fields", {}).items():
        cls.__pydantic_validator__.validate_assignment(new, name, value)
    if "all" in delta:
        value = delta["all"]
        setattr(new, child, None if value is None else [item_cls.model_validate(i) for i in value])
    if items := delta.get("items"):
        current = {i.id: i for i in getattr(new, child)}
        for key in items.get("remove", ()):
            current.pop(key, None)
        for key, value in items.get("put", {}).items():
            current[key] = item_cls.model_validate(value)
        for key, sub in items.get("change", {}).items():
            if key in current:
                current[key] = patch(current[key], sub)
        if order := items.get("order"):
            result = _ordered(current, order)
        else:
            result = list(current.values())
        setattr(new, child, sort_notes(result) if item_cls is Note else result)
    return new
