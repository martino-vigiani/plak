"""Varianti: strade che partono da un punto del progetto, come i rami di git."""
from __future__ import annotations

from typing import Any, Literal

from . import fmt
from .app import tool
from .stdio import ToolError
from .studio import studio
from .t_modifica import _groups
from .view import header

_WHO = {"claude": "Claude", "utente": "utente", "sistema": "Plak"}


@tool("manage_forks")
def varianti(azione: Literal["crea", "sposta", "albero"] = "albero", nome: str = "", modifiche: int = 1,
             punto: int = -1, progetto: str = "") -> str:
    """Le varianti del progetto («fork», «ramo», «un'altra versione»): strade che nascono da un punto e non toccano quella di partenza.

    crea: una variante da com'è adesso, e da lì in poi lavori su quella.
    sposta: le ultime `modifiche` già fatte passano in una variante nuova, e la strada di partenza torna com'era prima («metti questa modifica in un fork»).
    albero: tutte le strade con le loro modifiche numerate.
    `nome`: breve, cosa prova («Più notturna»). `punto`: numero di una modifica dell'albero; crea parte da com'era dopo quella (0 = dall'inizio), sposta porta via quella e le successive.
    Per tornare su una strada: `manage_projects` «apri»."""
    pid = studio.project_id(progetto)
    if azione == "albero":
        return _tree(pid)
    body: dict[str, Any] = {"name": nome.strip(), "move": azione == "sposta", "author": "claude"}
    moved: list[dict[str, Any]] = []
    if punto >= 0:
        body["revision"] = punto
    elif azione == "sposta":
        done = _groups([e for e in studio.demone.get(f"/api/projects/{pid}/history") if not e.get("undone")])
        if not done:
            raise ToolError("Non c'è nessuna modifica da spostare. Per partire da adesso: azione «crea».")
        moved = [e for group in done[-max(1, min(modifiche, len(done))):] for e in group]
        body["revision"] = moved[0]["revision"]
        if len(moved) > 1 and not nome and modifiche == 1:
            body["name"] = str(moved[0]["label"])[:60]
    origin = studio.demone.get(f"/api/projects/{pid}")
    fresh = studio.demone.post(f"/api/projects/{pid}/fork", body)
    studio.open(fresh["id"])
    where = f"Variante {header(fresh)}, nata da {fmt.quote(origin['name'], 60)} ({pid})"
    if azione == "crea":
        return f"{where}. La strada di partenza resta com'è. Ora si lavora sulla variante."
    what = f" ({', '.join(fmt.quote(e['label'], 60) for e in moved[:6])})" if moved else ""
    return f"{where}. Le modifiche{what} ora stanno qui; la strada di partenza è tornata com'era prima. Ora si lavora sulla variante."


def _tree(pid: str) -> str:
    roads = studio.demone.get(f"/api/projects/{pid}/tree")
    known = {r["id"]: r for r in roads}
    lines: list[str] = []

    def draw(road: dict[str, Any], depth: int) -> None:
        pad, parent = "  " * depth, road.get("parent") or {}
        after = ""
        if parent.get("id") in known:
            after = f" · nasce da {fmt.quote(known[parent['id']]['name'], 40)} " + (
                f"dopo {parent['revision']} {fmt.quote(parent['label'], 50)}" if parent.get("revision") else "dall'inizio")
        lines.append(f"{pad}{fmt.quote(road['name'], 60)} {road['id']}{after}{' ← corrente' if road['id'] == pid else ''}")
        done = [s for s in road["steps"] if not s.get("undone")]
        if len(done) > 12:
            lines.append(f"{pad}  … {len(done) - 12} prima")
        lines.extend(f"{pad}  {s['revision']} {fmt.quote(s['label'], 60)} ({_WHO.get(s['author'], s['author'])})" for s in done[-12:])
        for child in roads:
            if (child.get("parent") or {}).get("id") == road["id"]:
                draw(child, depth + 1)

    draw(roads[0], 0)
    if len(roads) == 1:
        lines.append("Nessuna variante ancora.")
    return "\n".join(lines)
