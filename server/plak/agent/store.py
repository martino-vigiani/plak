"""La conversazione di ogni brano: id della sessione di claude e messaggi da rimostrare.

Un brano e le sue varianti ne hanno una sola: passando dall'una all'altra non si torna mai a una conversazione più vecchia."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from ..core.errors import PlakError
from ..core.lang import t
from ..core.store import store as projects
from .claude import agent_dir

KEEP = 200
NONE = "_nessuno"  # chat dalla schermata iniziale, senza un progetto aperto # it


def key(project_id: str | None) -> str:
    pid = project_id or NONE
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", pid):
        raise ValueError(t("Invalid project id."))
    return pid


def _file(name: str) -> Path:
    folder = agent_dir() / "chat"
    folder.mkdir(exist_ok=True)
    return folder / f"{name}.json"


def _read(name: str) -> dict[str, Any]:
    try:
        data = json.loads(_file(name).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(name: str, data: dict[str, Any]) -> None:
    path = _file(name)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False))
    os.replace(temp, path)


def room(project_id: str | None) -> str:
    """Il nome della conversazione: quello del brano capostipite. Ogni variante se lo segna in un file suo (`{"room": …}`),
    così vale anche quando la madre viene eliminata."""
    name = key(project_id)
    if project_id is None:
        return name
    if isinstance(known := _read(name).get("room"), str):
        return known
    try:
        family = projects.family(name)
    except PlakError:
        return name
    for p in family:  # dalla più vecchia: chi viene prima ha già il suo posto
        own, parent = _read(p["id"]), (p.get("parent") or {}).get("id")
        if isinstance(own.get("room"), str) or not parent:
            continue
        home = _read(parent).get("room") or parent
        if isinstance(own.get("messages"), list):
            _write(home, _joined(_read(home), own))
        _write(p["id"], {"room": home})
    return _read(name).get("room") or name


def _joined(one: dict[str, Any], two: dict[str, Any]) -> dict[str, Any]:
    """Due copie della stessa conversazione, andate avanti ognuna per conto suo, in ordine di tempo. Si riprende la sessione
    usata per ultima; ciò che lei non sa lo riceve a parole."""
    if not one.get("messages"):
        return two
    if not two["messages"]:
        return one
    # a pari ora `two` ha solo ricevuto l'ultimo scambio (`adopt`): il lavoro lo sa la sessione di `one`
    old, new = sorted((two, one), key=lambda d: d["messages"][-1].get("time", 0))
    turns: dict[tuple[str, float], list[dict[str, Any]]] = {}
    for turn in (*_turns(new), *_turns(old)):  # domanda e risposta restano vicine, anche se intanto si parlava di là
        start = (turn[0]["role"], turn[0].get("time", 0))
        if len(turn) > len(turns.get(start, [])):
            turns[start] = turn
    known = {(m["role"], m.get("time", 0)) for m in new["messages"]}
    missing = [m for m in old["messages"] if (m["role"], m.get("time", 0)) not in known]
    return {**new, "messages": [m for _, turn in sorted(turns.items(), key=lambda t: t[0][1]) for m in turn],
            **({"carry": [*(new.get("carry") or []), *map(_spoken, missing)][-6:]} if missing else {})}


def _turns(data: dict[str, Any]) -> list[list[dict[str, Any]]]:
    out: list[list[dict[str, Any]]] = []
    for m in data["messages"]:
        if m["role"] == "user" or not out:
            out.append([])
        out[-1].append(m)
    return out


def _spoken(message: dict[str, Any]) -> dict[str, str]:
    return {"role": message["role"], "text": message["text"] or "(an image)"}


def load(project_id: str | None) -> dict[str, Any]:
    data = _read(room(project_id))
    return data if isinstance(data.get("messages"), list) else {"sessionId": None, "messages": []}


def save(project_id: str | None, data: dict[str, Any]) -> None:
    data["messages"] = data["messages"][-KEEP:]
    _write(room(project_id), data)


def reset(project_id: str | None) -> None:
    _file(room(project_id)).unlink(missing_ok=True)


def adopt(project_id: str, source_id: str | None = None) -> None:
    """La conversazione segue l'utente nel progetto che Claude ha creato o aperto: in una variante è già la stessa.
    In un brano diverso quella di partenza resta anche dov'era: la copia prosegue in una sessione sua (`fork`), così le due non si mescolano.

    Se di là c'era già una conversazione: quando questa ne è il seguito la sostituisce; se no vi si aggiunge
    l'ultimo scambio, che al prossimo messaggio Claude riceve anche a parole (`carry`)."""
    source, target = _file(room(source_id)), _file(room(project_id))
    if source == target or not source.exists():
        return
    if source_id is None:
        if not target.exists():
            os.replace(source, target)
        return
    here, there = load(source_id), load(project_id)
    said, known = here["messages"], there["messages"]
    if said[:len(known)] == known:
        save(project_id, {**here, "fork": True})
        return
    last = said[-2:]
    there["messages"] = known + last
    there["carry"] = [*(there.get("carry") or []), *map(_spoken, last)][-6:]
    there["seen"] = (here.get("seen") or [])[-1:]
    save(project_id, there)
