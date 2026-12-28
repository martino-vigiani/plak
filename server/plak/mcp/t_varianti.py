"""Varianti: strade che partono da un punto del progetto, come i rami di git."""
from __future__ import annotations

from typing import Any, Literal

from . import fmt, helper
from .app import tool
from .stdio import ToolError
from .studio import studio
from .t_modifica import _groups
from .view import header

_WHO = {"claude": "Claude", "utente": "user", "sistema": "Plak"}     # it


@tool("manage_forks")
def varianti(action: Literal["create", "move", "tree"] = "tree", name: str = "", changes: int = 1,
             point: int = -1, project: str = "") -> str:
    """The project's forks (“fork”, “branch”, “another version”): paths that start from a point and leave the original one untouched.

    create: a fork from how it is now, and from then on you work on it.
    move: the last `changes` already made go into a new fork, and the starting path goes back to how it was before (“put this change in a fork”).
    tree: all the paths with their numbered changes.
    `name`: short, what it tries (“Moodier”). `point`: number of a change in the tree; create starts from how it was after that one (0 = from the beginning), move takes that one and the later ones.
    To go back to a path: `manage_projects` “open”."""
    pid = studio.project_id(project)
    if action == "tree":
        return _tree(pid)
    body: dict[str, Any] = {"name": name.strip(), "move": action == "move", "author": "claude"}
    moved: list[dict[str, Any]] = []
    if point >= 0:
        body["revision"] = point
    elif action == "move":
        done = _groups([e for e in studio.demone.get(f"/api/projects/{pid}/history") if not e.get("undone")])
        if not done:
            raise ToolError("There is no change to move. To start from now: action “create”.")
        moved = [e for group in done[-max(1, min(changes, len(done))):] for e in group]
        body["revision"] = moved[0]["revision"]
        if len(moved) > 1 and not name and changes == 1:
            body["name"] = str(moved[0]["label"])[:60]
    origin = studio.demone.get(f"/api/projects/{pid}")
    fresh = studio.demone.post(f"/api/projects/{pid}/fork", body)
    studio.open(fresh["id"])
    where = f"Fork {header(fresh)}, born from {fmt.quote(origin['name'], 60)} ({pid})"
    if action == "create":
        now = f"Yours to change: pass project=\"{fresh['id']}\" on every call" if helper.MODE else "You now work on the fork"
        return f"{where}. The starting path stays as it is. {now}."
    what = f" ({', '.join(fmt.quote(e['label'], 60) for e in moved[:6])})" if moved else ""
    return f"{where}. The changes{what} are here now; the starting path went back to how it was before. You now work on the fork."


def _tree(pid: str) -> str:
    roads = studio.demone.get(f"/api/projects/{pid}/tree")
    known = {r["id"]: r for r in roads}
    lines: list[str] = []

    def draw(road: dict[str, Any], depth: int) -> None:
        pad, parent = "  " * depth, road.get("parent") or {}
        after = ""
        if parent.get("id") in known:
            after = f" · born from {fmt.quote(known[parent['id']]['name'], 40)} " + (
                f"after {parent['revision']} {fmt.quote(parent['label'], 50)}" if parent.get("revision") else "at the beginning")
        lines.append(f"{pad}{fmt.quote(road['name'], 60)} {road['id']}{after}{' ← current' if road['id'] == pid else ''}")
        done = [s for s in road["steps"] if not s.get("undone")]
        if len(done) > 12:
            lines.append(f"{pad}  … {len(done) - 12} earlier")
        lines.extend(f"{pad}  {s['revision']} {fmt.quote(s['label'], 60)} ({_WHO.get(s['author'], s['author'])})" for s in done[-12:])
        for child in roads:
            if (child.get("parent") or {}).get("id") == road["id"]:
                draw(child, depth + 1)

    draw(roads[0], 0)
    if len(roads) == 1:
        lines.append("No forks yet.")
    return "\n".join(lines)
