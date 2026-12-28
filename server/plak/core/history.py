"""Il giornale delle modifiche di un progetto: `history.jsonl`, una riga per evento.

Righe: `{"k":"do", revision, label, author, time, undo, redo}`, `{"k":"undo", revision, time}`, `{"k":"redo", …}`,
`{"k":"at", revision, position, time}` (più passi in uno), `{"k":"rev", revision}` (è cambiato solo ciò che si ricalcola).
La riga è il salvataggio: poche centinaia di byte, sul disco prima di rispondere. `project.json` pesa centinaia di volte
tanto e si riscrive ogni tanto (Store.flush). Al caricamento le righe con revisione più alta della sua si riapplicano.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Literal

from .delta import diff, patch
from .files import append_line, json_line, write_atomic
from .models import Project

log = logging.getLogger("plak.history")
LIMIT = 200
SLACK = 200  # righe in più tollerate prima di riscrivere il file: ogni voce si riscrive in media una volta sola


class _Step(dict):
    """Una modifica. `undo` e `redo` possono pesare mezzo megabyte: restano come scritti nel file e si leggono quando servono."""

    raw: bytes

    def __missing__(self, key: str) -> Any:
        if key not in ("undo", "redo"):
            raise KeyError(key)
        return json.loads(self.raw)[key]


def _step(item: dict[str, Any], raw: bytes) -> _Step:
    step = _Step({k: v for k, v in item.items() if k not in ("undo", "redo")})
    step.raw = raw
    return step


def patched(project: Project, deltas: list[dict[str, Any]]) -> Project:
    for delta in deltas:
        project = patch(project, delta)
    new = project.model_copy()
    new.duration = round(max((c.start + c.duration for t in new.tracks for c in t.clips), default=0.0), 6)
    return new


class History:
    def __init__(self, path: Path):
        self.path = path
        self.entries: list[_Step] = []
        self.position = 0     # quante voci sono applicate
        self.lines = 0
        self.broken = False   # nel file c'è una riga che non si legge
        self.dropped = False  # nel file ci sono voci oltre il limite, qui già scartate…
        self.skewed = False   # …e dopo di loro una riga «at», che non le conta: chi le conta (il codice di prima) sbaglia posto

    def load(self, project: Project) -> Project:
        """Legge il giornale e restituisce il progetto con le modifiche che `project.json` non ha ancora."""
        self.entries, self.position, self.lines, self.dropped, self.skewed = [], 0, 0, False, False
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return project
        self.broken = not raw.endswith(b"\n") and bool(raw)
        for line in raw.split(b"\n"):
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                self.broken = True  # riga scritta a metà
                continue
            if item["revision"] > project.revision:
                try:
                    project = self._again(project, item)
                except Exception:
                    log.exception("%s: da qui il giornale non si può riapplicare", self.path)
                    self.broken = True
                    break
            self._replay(item, line)
        return project

    def _again(self, project: Project, item: dict[str, Any]) -> Project:
        kind, now = item["k"], self.position
        if kind == "do":
            new = patched(project, [item["redo"]])
        elif kind == "rev":
            new = project.model_copy()
        else:
            to = {"undo": max(0, now - 1), "redo": now + 1}.get(kind, item.get("position"))
            new = patched(project, [e["undo"] for e in reversed(self.entries[to:now])] or [e["redo"] for e in self.entries[now:to]])
        new.revision, new.updated = item["revision"], item.get("time", project.updated)
        return new

    def _replay(self, item: dict[str, Any], line: bytes) -> None:
        kind = item["k"]
        if kind == "do":
            del self.entries[self.position:]
            self.entries.append(_step(item, line))
            self.position += 1
            self._trim()    # qui e non a fine lettura: le righe «at» contano le voci di quel momento
        elif kind == "undo":
            self.position = max(0, self.position - 1)
        elif kind == "redo":
            self.position = min(len(self.entries), self.position + 1)
        elif kind == "at":
            self.position = min(len(self.entries), item["position"])
            self.skewed = self.dropped
        self.lines += 1

    def append(self, old: Project, new: Project, *, label: str, author: str) -> None:
        self._write({
            "k": "do", "revision": new.revision, "label": label, "author": author, "time": new.updated,
            "undo": diff(new, old), "redo": diff(old, new),
        })

    def move(self, way: Literal["undo", "redo"], new: Project) -> None:
        self._write({"k": way, "revision": new.revision, "time": new.updated})

    def jump(self, position: int, new: Project) -> None:
        """Come tanti annullamenti (o ripetizioni) in fila, con una riga sola."""
        self._write({"k": "at", "revision": new.revision, "position": position, "time": new.updated})

    def mark(self, new: Project) -> None:
        """Solo il numero: chi l'ha già visto non deve ritrovarne uno più basso dopo una chiusura brusca."""
        self._write({"k": "rev", "revision": new.revision}, sync=False)

    def find(self, revision: int) -> int | None:
        """Il posto della modifica `revision` nell'elenco."""
        return next((i for i, e in enumerate(self.entries) if e["revision"] == revision), None)

    def renumbered(self, first: int, last: int) -> bytes:
        """Le voci da `first` a `last` (esclusa) come giornale di un progetto nuovo: revisioni da 1 in su."""
        return b"".join(json_line({**json.loads(e.raw), "revision": n}) for n, e in enumerate(self.entries[first:last], 1))

    def peek(self, way: Literal["undo", "redo"]) -> dict[str, Any] | None:
        index = self.position - 1 if way == "undo" else self.position
        return self.entries[index] if 0 <= index < len(self.entries) else None

    def public(self) -> list[dict[str, Any]]:
        """Dalla più vecchia alla più recente; `undone` segna quelle annullate e ancora ripetibili."""
        return [
            {"revision": e["revision"], "label": e["label"], "author": e["author"], "time": e["time"], "undone": i >= self.position}
            for i, e in enumerate(self.entries)
        ]

    def refs(self, pattern: re.Pattern[bytes]) -> set[str]:
        return {m.decode() for e in self.entries for m in pattern.findall(e.raw)}

    def _write(self, item: dict[str, Any], *, sync: bool = True) -> None:
        self._replay(item, append_line(self.path, item, sync=sync, fresh=self.broken)[:-1])

    def _trim(self) -> None:
        if (extra := len(self.entries) - LIMIT) > 0:
            extra = min(extra, self.position)
            del self.entries[:extra]
            self.position -= extra
            self.dropped = True

    def full(self) -> bool:
        return self.lines > LIMIT + SLACK

    def compact(self, revision: int) -> None:
        """Tiene solo le voci che servono. Si chiama quando `project.json` è alla `revision` di adesso."""
        if not (self.full() or self.broken or self.skewed):
            return
        lines = [e.raw + b"\n" for e in self.entries]
        if self.position < len(self.entries):
            lines.append(json_line({"k": "at", "revision": revision, "position": self.position}))
        write_atomic(self.path, b"".join(lines), sync=True)
        self.lines, self.broken, self.dropped, self.skewed = len(lines), False, False, False
