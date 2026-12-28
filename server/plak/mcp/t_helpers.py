"""Claude leaves a personal helper ready for the next times, when the user asks for one."""
from __future__ import annotations

from typing import Literal

from . import fmt
from .app import tool
from .stdio import ToolError
from .studio import studio


@tool("manage_helpers")
def helpers(action: Literal["list", "save"] = "list", name: str = "", description: str = "", instructions: str = "",
            can: Literal["listen", "make"] = "listen", model: Literal["", "opus", "sonnet", "haiku"] = "") -> str:
    """The user's own helpers, which you then start with `Agent`. Save one only if they ask for it.

    save: `name` in English, lowercase with `_`; `description`: when to call it; `instructions`: its character and method, what it looks at, what it reports (the rest it already knows). `can`: listen (gives opinions) or make (works on its own fork). The same name replaces it. It is ready from the user's next message. They edit and delete them in Tools, Helpers tab."""
    if action == "list":
        rows = [h for h in studio.demone.get("/api/helpers") if not h["builtin"]]
        return "\n".join(f"- {h['name']} ({h['can']}): {fmt.clean(h['description'], 300)}\n  {fmt.clean(h['instructions'], 1000)}" for h in rows) or "No personal helpers yet."
    if not (name and description and instructions):
        raise ToolError("“save” needs `name`, `description` and `instructions`.")
    made = studio.demone.post("/api/helpers", {"name": name, "description": description, "instructions": instructions, "can": can, "model": model})
    return f"Helper “{made['name']}” saved. It can be called from the user's next message."
