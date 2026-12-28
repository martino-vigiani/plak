"""Dalle righe stream-json di claude agli eventi del WebSocket (`text`, `tool`, `toolResult`)."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable
from typing import Any

from plak.mcp.fmt import clean

from .claude import PREFIX, WEB, unsafe
from .labels import label

log = logging.getLogger("plak.agent")

_PROJECT = re.compile(r"\bprj_[0-9a-f]{10}\b")
_LOGIN = re.compile(r"not logged in|please run /login|invalid api key|authentication_error|oauth token .*expired", re.I)
_LIMIT = re.compile(r"usage limit|hit your .{0,30}limit|limit (reached|exceeded)|rate.?limit|out of .{0,20}usage", re.I)

MESSAGES = {
    "login": "Claude non è collegato su questo Mac. Nel Terminale scrivi «claude», fai l'accesso con /login e riprova.",
    "limit": "Hai raggiunto il limite d'uso di Claude.",
    "overloaded": "Claude in questo momento è sovraccarico: riprova tra poco.",
    "unsafe": "Chat fermata: claude è partito con strumenti che non sono di Plak.",
    "timeout": "Ci sta mettendo troppo: ho fermato la richiesta. Quello già fatto resta (si può annullare).",
    "missing": "Non trovo il programma «claude» su questo Mac: installa Claude Code e riprova.",
}


PACE = 0.04     # secondi: le parole arrivano a raffiche, e ogni evento ridisegna la chat a tutte le finestre aperte


class Unsafe(Exception):
    pass


_MADE = {"manage_forks": "Creato un fork", "manage_projects": "Creato il progetto", "create_beat": "Creato il beat", "remix_songs": "Creato il remix", "import_song": "Importato"}


class Translator:
    def __init__(self, emit: Callable[[dict[str, Any]], None], names: dict[str, str] | None = None, web: bool = True) -> None:
        self._emit, self.web = emit, web
        self._held, self._timer = "", None    # parole non ancora mandate
        self.names = names or {}
        self.text = ""
        self.answer = ""  # ciò che dice dopo l'ultimo strumento: la risposta vera
        self.tools: list[dict[str, Any]] = []
        self.session_id: str | None = None
        self.created_project: str | None = None
        self.error: tuple[str, str] | None = None  # (codice, messaggio)
        self.finished = False
        self.stale_session = False
        self.heard: Callable[[str], None] | None = None    # un messaggio arrivato a metà lavoro è stato letto
        self._new_block = False
        self._streamed: set[str] = set()
        self._message_id = ""
        self._resets: float | None = None

    def emit(self, event: dict[str, Any]) -> None:
        self.flush()        # l'ordine resta quello in cui è successo
        self._emit(event)

    def flush(self) -> None:
        if self._timer:
            self._timer.cancel()
        held, self._held, self._timer = self._held, "", None
        if held:
            self._emit({"kind": "text", "text": held})

    def feed(self, event: dict[str, Any]) -> None:
        if event.get("parent_tool_use_id"):
            return
        handler = getattr(self, f"_on_{event.get('type')}", None)
        if handler:
            handler(event)

    def _say(self, text: str) -> None:
        if not text:
            return
        if self._new_block and self.text:
            text = "\n\n" + text
        self._new_block = False
        self.text += text
        self.answer += text
        self._held += text
        if self._timer is None:
            try:
                self._timer = asyncio.get_running_loop().call_later(PACE, self.flush)
            except RuntimeError:    # fuori da un ciclo (le prove): subito
                self.flush()

    def cut(self) -> tuple[str, list[dict[str, Any]]]:
        """Ciò che ha detto e fatto fin qui; da adesso si riempie un'altra risposta."""
        self.flush()
        before = self.text, self.tools
        self.text = self.answer = ""
        self.tools = [t for t in self.tools if t["ok"] is None]     # quelli ancora in corso finiscono di là
        for t in self.tools:
            t["at"] = 0
        return before[0], [t for t in before[1] if t["ok"] is not None]

    def _on_command_lifecycle(self, event: dict[str, Any]) -> None:
        if event.get("state") == "started" and self.heard:
            self.heard(str(event.get("command_uuid")))

    def _on_system(self, event: dict[str, Any]) -> None:
        if event.get("subtype") != "init":
            return
        if extra := unsafe(event, self.web):
            self.error = ("unsafe", f"{MESSAGES['unsafe']} ({', '.join(extra[:5])})")
            raise Unsafe(self.error[1])
        self.session_id = event.get("session_id")
        log.info("claude: modello %s, sessione %s, %d strumenti: %s", event.get("model"), self.session_id,
                 len(event.get("tools", [])), " ".join(t.removeprefix(PREFIX) for t in event.get("tools", [])))
        if any(s.get("status") == "failed" for s in event.get("mcp_servers", [])):
            self.error = ("error", "Gli strumenti di Plak non si sono avviati. Riprova.")
            raise Unsafe(self.error[1])

    def _on_stream_event(self, event: dict[str, Any]) -> None:
        inner = event.get("event") or {}
        kind = inner.get("type")
        if kind == "message_start":
            self._message_id = (inner.get("message") or {}).get("id", "")
        elif kind == "content_block_start" and (inner.get("content_block") or {}).get("type") == "text":
            self._new_block = True
        elif kind == "content_block_delta" and (inner.get("delta") or {}).get("type") == "text_delta":
            self._streamed.add(self._message_id)
            self._say(inner["delta"].get("text", ""))

    def _on_assistant(self, event: dict[str, Any]) -> None:
        message = event.get("message") or {}
        blocks = message.get("content") or []
        if failure := event.get("error"):
            text = " ".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            self._fail(f"{failure} {event.get('api_error') or ''} {text}")
            return
        for block in blocks:
            if block.get("type") == "tool_use":
                name = str(block.get("name", "")).removeprefix(PREFIX)
                name = WEB.get(name, name)
                item = {"id": block.get("id"), "name": name, "label": label(name, block.get("input"), self.names), "ok": None,
                        "at": len(self.text),  # quanto aveva già detto: ciò che viene prima dell'ultimo passo non è la risposta
                        "args": block.get("input") or {}}
                self.tools.append(item)
                self.answer = ""
                self.emit({"kind": "tool", "id": item["id"], "name": name, "label": item["label"]})
            elif block.get("type") == "text" and message.get("id") not in self._streamed:
                self._new_block = True
                self._say(block.get("text", ""))

    def _on_user(self, event: dict[str, Any]) -> None:
        content = (event.get("message") or {}).get("content")
        if not isinstance(content, list):
            return
        for block in content:
            if block.get("type") != "tool_result":
                continue
            raw = block.get("content")
            text = raw if isinstance(raw, str) else "\n".join(
                b.get("text", "") for b in raw or [] if isinstance(b, dict) and b.get("type") == "text")
            ok = not block.get("is_error")
            item = next((t for t in self.tools if t["id"] == block.get("tool_use_id")), None)
            if item:
                item["ok"] = ok
                creating = item["name"] in ("create_beat", "import_song", "remix_songs") or (
                    item["name"] == "manage_projects" and item["args"].get("azione") in ("crea", "duplica", "apri")) or (
                    item["name"] == "manage_forks" and item["args"].get("azione") in ("crea", "sposta")) or (
                    item["name"] == "wait_for_job" and text.startswith(("Lavoro finito (remix", "Lavoro finito (import.")))
                # i nomi fra «» li sceglie chiunque: un id scritto in un titolo non conta
                if ok and creating and (found := _PROJECT.search(re.sub("«[^»]*»", "", text))):
                    self.created_project = found.group(0)
            made = self._made(item, text) if item and ok else None
            short = text.strip().split("\n")[0][:160]
            event = {"kind": "toolResult", "id": block.get("tool_use_id"), "ok": ok, "text": short}
            if item and ok and item["name"] == "ask_user" and (chosen := re.fullmatch(r"Ha scelto «([^»]*)»\.", text.strip())):
                # nella conversazione resta cosa si è chiesto e cosa si è risposto
                event["label"] = item["label"] = f"{clean(item['args'].get('domanda'), 200, quotes=True)} {chosen[1]}"
            elif made:
                event["made"], event["label"] = item["made"], item["label"] = made
            self.emit(event)

    @staticmethod
    def _made(item: dict[str, Any], text: str) -> tuple[str, str] | None:
        """Cosa è nato, col suo nome: «Creato un fork «Più notturna»». Il nome si prende da dove sta accanto al suo id."""
        name, action = item["name"], item["args"].get("azione")
        said = (_MADE["manage_forks"] if name == "manage_forks" and action in ("crea", "sposta") else _MADE["manage_projects"] if name == "manage_projects" and action in ("crea", "duplica")
                else _MADE.get(name) if name in ("create_beat", "import_song", "remix_songs") else _MADE["remix_songs"] if name == "wait_for_job" and text.startswith("Lavoro finito (remix")
                else _MADE["import_song"] if name == "wait_for_job" and text.startswith("Lavoro finito (import.") else None)
        found = re.search(r"«([^«»]+)»[\s(]{1,2}(prj_\w+)", text) if said else None
        return (found[2], f"{said} «{clean(found[1], 60, quotes=True)}»") if found else None

    def _on_rate_limit_event(self, event: dict[str, Any]) -> None:
        info = event.get("rate_limit_info") or {}
        if info.get("status") == "rejected":
            self._resets = info.get("resetsAt")

    def _on_result(self, event: dict[str, Any]) -> None:
        self.flush()
        self.finished = True
        self.session_id = event.get("session_id") or self.session_id
        if not event.get("is_error") and event.get("subtype") == "success":
            return
        errors = " ".join(str(e) for e in event.get("errors") or [])
        self._fail(f"{event.get('api_error') or ''} {event.get('api_error_status') or ''} "
                   f"{event.get('result') or ''} {errors} {event.get('subtype')}")

    def _fail(self, detail: str) -> None:
        if "No conversation found" in detail:
            self.stale_session = True
        code, message = classify(detail, self._resets)
        if self.error is None or self.error[0] == "error":
            self.error = (code, message)


def classify(detail: str, resets: float | None = None) -> tuple[str, str]:
    if _LOGIN.search(detail) or "no_credential" in detail or "authentication_failed" in detail:
        return "login", MESSAGES["login"]
    if _LIMIT.search(detail) or " 429 " in f" {detail} ":
        message = MESSAGES["limit"]
        if resets:
            message += f" Riparte alle {time.strftime('%H:%M del %d/%m', time.localtime(resets))}."
        elif found := re.search(r"resets? (at )?([^·|\n.]{2,30})", detail):
            message += f" Riparte: {found.group(2).strip()}."
        return "limit", message
    if "overloaded" in detail.lower() or " 529 " in f" {detail} ":
        return "overloaded", MESSAGES["overloaded"]
    short = " ".join(detail.split())[:200]
    return "error", f"Claude si è fermato per un errore: {short}" if short else "Claude si è fermato per un errore."
