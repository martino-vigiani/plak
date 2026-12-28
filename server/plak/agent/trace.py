"""Il registro di ogni richiesta a Claude, per capire dopo che cosa ha fatto e perché. Resta sul Mac, in `logs/claude/`.

Una cartella a richiesta: `richiesta.json` (cosa gli è stato detto, istruzioni comprese), `eventi.jsonl` (tutto ciò che è passato, con
l'istante), `prima.json` e `dopo/` (i progetti), `immagini/` (ciò che ha guardato), `leggi.md` (lo stesso, da leggere in fila)."""
from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Any

from ..core import paths
from ..core.store import store as projects
from .helpers import AGENT, DESK

log = logging.getLogger("plak.agent")
KEEP = 300          # richieste: le più vecchie se ne vanno
NOISE = ("thinking_tokens", "status", "task_progress")       # conteggi che claude manda di continuo


def _copy(source: Path, to: Path) -> None:
    """Il progetto si riscrive sempre in un file nuovo: basta tenersi quello vecchio, senza scriverne un altro."""
    try:
        os.link(source, to)
    except OSError:
        shutil.copyfile(source, to)


def folder() -> Path:
    return paths.home() / "logs" / "claude"


class Trace:
    """Non fa mai fallire una richiesta: se non riesce a scrivere, smette."""

    def __init__(self, project_id: str | None, request: dict[str, Any]) -> None:
        self.at = time.time()
        self.project_id = project_id
        self.dir: Path | None = None
        self._file = None
        self._shots = 0
        self._before: dict[str, float] = {}
        try:
            root = folder()
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            for old in sorted(p for p in root.iterdir() if p.is_dir())[:-KEEP]:
                shutil.rmtree(old, ignore_errors=True)
            stamp = time.strftime("%Y-%m-%d_%H.%M.%S", time.localtime(self.at)) + f".{int(self.at % 1 * 1000):03d}"
            self.dir = root / f"{stamp}_{project_id or 'inizio'}"  # it
            self.dir.mkdir(mode=0o700)
            self._write("richiesta.json", {"time": self.at, "projectId": project_id, **request})  # it
            self._before = self._projects()
            if project_id and (source := paths.projects_dir() / project_id / "project.json").exists():
                _copy(source, self.dir / "prima.json")  # it
            self._file = (self.dir / "eventi.jsonl").open("a", encoding="utf-8")  # it
        except OSError as exc:
            self._stop(exc)

    def event(self, event: dict[str, Any]) -> None:
        # I pezzetti mentre scrive non servono: il blocco intero arriva subito dopo.
        if self._file is None or event.get("type") == "stream_event" or event.get("subtype") in NOISE:
            return
        try:
            self._file.write(json.dumps({"t": round(time.time() - self.at, 3), **self._light(event)}, ensure_ascii=False) + "\n")
            self._file.flush()
        except OSError as exc:
            self._stop(exc)

    def close(self, message: dict[str, Any], stderr: str = "") -> None:
        if self._file is None or self.dir is None:
            return
        try:
            self._file.close()
            self._file = None
            self._write("fine.json", {"seconds": round(time.time() - self.at, 1), "message": message, **({"stderr": stderr} if stderr else {})})  # it
            for name, when in self._projects().items():
                if when != self._before.get(name):
                    (self.dir / "dopo").mkdir(exist_ok=True)  # it
                    _copy(paths.projects_dir() / name / "project.json", self.dir / "dopo" / f"{name}.json")  # it
            (self.dir / "leggi.md").write_text(readable(self.dir), encoding="utf-8")  # it
        except (OSError, ValueError, KeyError) as exc:
            self._stop(exc)

    def _projects(self) -> dict[str, float]:
        projects.flush()        # `project.json` può essere indietro di un minuto rispetto al giornale
        return {p.parent.name: p.stat().st_mtime for p in paths.projects_dir().glob("prj_*/project.json")}

    def _write(self, name: str, data: dict[str, Any]) -> None:
        assert self.dir
        (self.dir / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    def _light(self, value: Any) -> Any:
        """Le immagini diventano file: nel registro resta dove sono. Le firme dei pensieri non le legge nessuno."""
        if isinstance(value, list):
            return [self._light(x) for x in value]
        if not isinstance(value, dict):
            return value
        data = value.get("data")
        if isinstance(data, str) and len(data) > 2000 and self.dir:
            self._shots += 1
            kind = str(value.get("media_type") or value.get("mimeType") or "image/png").rsplit("/", 1)[-1]
            path = self.dir / "immagini" / f"{self._shots:02d}.{kind if kind.isalnum() else 'bin'}"  # it
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(base64.b64decode(data))
            return {**{k: v for k, v in value.items() if k != "data"}, "file": f"immagini/{path.name}"}  # it
        return {k: self._light(v) for k, v in value.items() if k != "signature"}

    def _stop(self, exc: Exception) -> None:
        log.warning("trace: stopped writing, %s", exc)
        if self._file:
            self._file.close()
        self._file = None


def readable(where: Path) -> str:
    asked = json.loads((where / "richiesta.json").read_text(encoding="utf-8"))  # it
    rows = [json.loads(line) for line in (where / "eventi.jsonl").read_text(encoding="utf-8").splitlines()]  # it
    end = json.loads((where / "fine.json").read_text(encoding="utf-8"))  # it
    head = [f"# {asked.get('text', '')}", "", f"{asked.get('model')} · effort {asked.get('effort')} · {end['seconds']} s · project {asked.get('projectId')}", "",
            "## What it saw", "", asked.get("context") or "nothing", ""]
    tail = ["## Answer", "", end["message"].get("answer") or end["message"].get("text") or "none", *([f"\nError: {end['message']['error']}"] if end["message"].get("error") else [])]
    return "\n".join([*head, "## Step by step", "", *steps(rows), *tail]) + "\n"


def steps(rows: list[dict[str, Any]]) -> list[str]:
    """Pensieri, parole, strumenti con ciò che hanno ricevuto e restituito, e quanto ci hanno messo. `t`: secondi dall'inizio."""
    out: list[str] = []
    began: dict[str, tuple[float, str]] = {}
    crew: dict[str, str] = {}       # the helpers, by the call that started them
    last = 0.0
    for r in rows:
        if r.get("type") in ("steer", "again"):
            out += [f"### {r['t']:.0f}s · {'Plak sends it back' if r['type'] == 'again' else 'the user adds'}", "", r.get("text") or "", ""]
            continue
        content = (r.get("message") or {}).get("content") if isinstance(r.get("message"), dict) else None
        if not isinstance(content, list):
            continue
        t = r["t"]
        who = f"{crew.get(r['parent_tool_use_id'], 'helper')} " if r.get("parent_tool_use_id") else ""
        for b in content:
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in AGENT:
                crew[b["id"]] = str((b.get("input") or {}).get("subagent_type"))
            kind = b.get("type")
            if kind == "thinking":
                out += [f"### {t:.0f}s · {who}thinks ({t - last:.0f} s)", "", b.get("thinking") or "(text not available)", ""]
            elif kind == "text" and r.get("type") == "assistant":
                out += [f"### {t:.0f}s · {who}says", "", b["text"], ""]
            elif kind == "tool_use":
                began[b["id"]] = (t, b["name"].removeprefix("mcp__plak__").removeprefix(f"mcp__{DESK}__"))
                given = b["input"]
                code = given.get("code") or given.get("codice")  # it
                shown = {k: v for k, v in given.items() if k not in ("code", "codice")}  # it
                out += [f"### {t:.0f}s · {who}calls {began[b['id']][1]}", "", "```json", json.dumps(shown, ensure_ascii=False, indent=1), "```", ""]
                if code:
                    out += ["```python", str(code), "```", ""]
            elif kind == "tool_result":
                start, name = began.get(b.get("tool_use_id", ""), (t, "?"))
                body = b.get("content")
                parts = [body] if isinstance(body, str) else [x.get("text") or f"[image {x.get('file') or (x.get('source') or {}).get('file', '')}]" for x in body or []]
                out += [f"### {t:.0f}s · {who}{name} answers (in {t - start:.1f} s){' · ERROR' if b.get('is_error') else ''}", "", "\n".join(parts), ""]
        last = t
    return out
