"""Dalle righe stream-json di claude agli eventi del WebSocket (`text`, `tool`, `toolResult`)."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable
from typing import Any

from plak.core.lang import mark, t
from plak.mcp.fmt import clean

from .claude import PREFIX, WEB, unsafe
from .helpers import AGENT, DESK
from .labels import action, arg, label

log = logging.getLogger("plak.agent")

_PROJECT = re.compile(r"\bprj_[0-9a-f]{10}\b")
_LOGIN = re.compile(r"not logged in|please run /login|invalid api key|authentication_error|oauth token .*expired", re.I)
_OLD = re.compile(r"error: unknown option '--")
_LIMIT = re.compile(r"usage limit|hit your .{0,30}limit|limit (reached|exceeded)|rate.?limit|out of .{0,20}usage", re.I)
# Ciò che rispondono gli strumenti e che la chat deve riconoscere.
_QUOTED = re.compile(r"«[^»]*»|“[^”]*”")                                  # nomi: li sceglie chiunque
_NAMED = re.compile(r"[«“]([^«»“”]+)[»”][\s(]{1,2}(prj_\w+)")
_CHOSEN = re.compile(r"The user chose “(.*?)”(?: \([^()]*\))?\.")             # `ask_user`
_STAYS = re.compile(r"\bYou still work on\b|\bnot the one you are working on\b")     # an import that leaves the work, and so the chat, where it was
_ENDED = re.compile(r"Job finished \((remix|import)\b")                          # `wait_for_job`

MESSAGES = {
    "login": mark("Claude isn’t signed in on this Mac. In Terminal, type “claude”, sign in with /login and try again."),
    "limit": mark("You’ve reached your Claude usage limit."),
    "overloaded": mark("Claude is overloaded right now: try again in a bit."),
    "unsafe": mark("Chat stopped: claude started with tools that aren’t Plak’s."),
    "timeout": mark("It’s taking too long, so I stopped the request. What’s already done stays (you can undo it)."),
    "missing": mark("Can’t find the “claude” program on this Mac: install Claude Code and try again."),
    "old": mark("Claude Code on this Mac is too old for Plak. In Terminal, type “claude update”, then try again."),
}


PACE = 0.04     # secondi: le parole arrivano a raffiche, e ogni evento ridisegna la chat a tutte le finestre aperte


SAID = 6000     # characters of a helper's report kept in the conversation


def _plain(name: Any) -> str:
    """A tool's name as it is read in Plak: `mcp__plak__read_notes` → `read_notes`."""
    name = str(name or "").removeprefix(PREFIX).removeprefix(f"mcp__{DESK}__")
    return WEB.get(name, name)


def _text(block: dict[str, Any]) -> str:
    raw = block.get("content")
    return raw if isinstance(raw, str) else "\n".join(b.get("text", "") for b in raw or [] if isinstance(b, dict) and b.get("type") == "text")


class Unsafe(Exception):
    pass


_MADE = {"manage_forks": mark("Created a fork “{name}”"), "manage_projects": mark("Created the project “{name}”"),
         "create_beat": mark("Created the beat “{name}”"), "remix_songs": mark("Created the remix “{name}”"), "import_song": mark("Imported “{name}”")}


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
        self.settings: dict[str, str] | None = None     # what this conversation has been told with the message
        self.compacted = False
        self.heard: Callable[[str], None] | None = None    # un messaggio arrivato a metà lavoro è stato letto
        self.returned: Callable[[dict[str, Any], str], None] | None = None     # a tool has answered
        self.draft = ""     # an answer sent back to be looked at again
        self._again = 0     # its place among the steps
        self.restored = False       # the draft is the answer after all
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
        if by := event.get("parent_tool_use_id"):
            if helper := next((i for i in self.tools if i["id"] == by), None):
                self._inside(helper, event)
            return
        handler = getattr(self, f"_on_{event.get('type')}", None)
        if handler:
            handler(event)

    @property
    def helping(self) -> bool:
        return any(i["ok"] is None and "helper" in i for i in self.tools)

    def _inside(self, helper: dict[str, Any], event: dict[str, Any]) -> None:
        """What a helper does: its steps stay under its own."""
        blocks = (event.get("message") or {}).get("content")
        for block in blocks if isinstance(blocks, list) else []:
            if event.get("type") == "assistant" and block.get("type") == "text":
                helper["last"] = block.get("text", "")      # its last words are the report
            elif event.get("type") == "assistant" and block.get("type") == "tool_use":
                name = _plain(block.get("name"))
                item = {"id": block.get("id"), "name": name, "label": label(name, block.get("input"), self.names), "ok": None, "args": block.get("input") or {}}
                helper["inside"].append(item)
                self.emit({"kind": "tool", "by": helper["id"], "id": item["id"], "name": name, "label": item["label"]})
            elif event.get("type") == "user" and block.get("type") == "tool_result" and (
                    item := next((i for i in helper["inside"] if i["id"] == block.get("tool_use_id")), None)):
                item["ok"] = not block.get("is_error")
                out = {"kind": "toolResult", "by": helper["id"], "id": item["id"], "ok": item["ok"]}
                if item["ok"] and (made := self._made(item, _text(block))):
                    out["made"], out["label"] = item["made"], item["label"] = made
                self.emit(out)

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
        self.text = self.answer = self.draft = ""       # the draft answered the message before
        self.tools = [t for t in self.tools if t["ok"] is None]     # quelli ancora in corso finiscono di là
        for item in self.tools:
            item["at"] = 0
        return before[0], [t for t in before[1] if t["ok"] is not None]

    def again(self, why: str) -> None:
        """What looked like the answer goes among the steps: the next one takes its place."""
        self.draft, self.answer, self.finished, self._new_block = self.answer, "", False, True
        self._again = len(self.tools)
        item = {"id": f"again-{len(self.tools)}", "name": "", "label": why, "ok": True, "at": len(self.text), "args": {}}
        self.tools.append(item)
        self.emit({"kind": "tool", "id": item["id"], "name": item["name"], "label": why})
        self.emit({"kind": "toolResult", "id": item["id"], "ok": True, "text": ""})

    def settle(self) -> None:
        """If the second answer didn't come whole, the first one was good: it goes back after the steps, where the answer is read."""
        if self.draft and (self.error or not self.finished or not self.answer.strip()):
            self._held = ""
            said = self.tools[self._again]["at"]
            for item in self.tools[self._again:]:
                item["at"] = said - len(self.draft)
            self.text, self.answer, self.error, self.finished, self.restored = self.text[:said], self.draft, None, True, True

    def _on_command_lifecycle(self, event: dict[str, Any]) -> None:
        if event.get("state") == "started" and self.heard:
            self.heard(str(event.get("command_uuid")))

    def _on_system(self, event: dict[str, Any]) -> None:
        if event.get("subtype") == "compact_boundary":
            self.compacted = True
        if event.get("subtype") != "init":
            return
        if extra := unsafe(event, self.web):
            self.error = ("unsafe", f"{t(MESSAGES['unsafe'])} ({', '.join(extra[:5])})")
            raise Unsafe(self.error[1])
        self.session_id = event.get("session_id")
        log.info("claude: model %s, session %s, %d tools: %s", event.get("model"), self.session_id,
                 len(event.get("tools", [])), " ".join(n.removeprefix(PREFIX) for n in event.get("tools", [])))
        if any(s.get("status") == "failed" for s in event.get("mcp_servers", [])):
            self.error = ("error", t("Plak’s tools didn’t start. Try again."))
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
                name = _plain(block.get("name"))
                item = {"id": block.get("id"), "name": name, "label": label(name, block.get("input"), self.names), "ok": None,
                        "at": len(self.text),  # quanto aveva già detto: ciò che viene prima dell'ultimo passo non è la risposta
                        "args": block.get("input") or {}}
                if name in AGENT:
                    given = item["args"]
                    item |= {"name": "helper", "helper": clean(given.get("subagent_type"), 40), "label": clean(given.get("description"), 90), "inside": [], "began": time.monotonic()}
                self.tools.append(item)
                self.answer = ""
                self.emit({"kind": "tool", "id": item["id"], "name": item["name"], "label": item["label"], **({"helper": item["helper"]} if "helper" in item else {})})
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
            text = _text(block)
            ok = not block.get("is_error")
            item = next((i for i in self.tools if i["id"] == block.get("tool_use_id")), None)
            if item and "helper" in item:
                item["ok"], item["seconds"] = ok, round(time.monotonic() - item["began"])
                item["said"] = (item.pop("last", "") if ok else "").strip()[:SAID]
                self.emit({"kind": "toolResult", "id": item["id"], "ok": ok, "said": item["said"], "seconds": item["seconds"]})
                continue
            if item:
                item["ok"] = ok
                done = action(item["name"], item["args"])
                creating = item["name"] in ("create_beat", "import_song", "remix_songs") or (
                    item["name"] == "manage_projects" and done in ("create", "duplicate", "open")) or (
                    item["name"] == "manage_forks" and done in ("create", "move")) or (
                    item["name"] == "wait_for_job" and _ENDED.match(text) is not None)
                # i nomi fra virgolette li sceglie chiunque: un id scritto in un titolo non conta
                plain = _QUOTED.sub("", text)
                if ok and creating and not _STAYS.search(plain) and (found := _PROJECT.search(plain)):
                    self.created_project = found.group(0)
                if self.returned and ok:
                    self.returned(item, text)
            made = self._made(item, text) if item and ok else None
            short = text.strip().split("\n")[0][:160]
            event = {"kind": "toolResult", "id": block.get("tool_use_id"), "ok": ok, "text": short}
            if item and ok and item["name"] == "ask_user" and (chosen := _CHOSEN.fullmatch(text.strip())):
                # nella conversazione resta cosa si è chiesto e cosa si è risposto
                question = clean(arg(item["args"], "question", "domanda"), 200, quotes=True)  # it
                event["label"] = item["label"] = f"{question} {chosen[1]}"
            elif made:
                event["made"], event["label"] = item["made"], item["label"] = made
            self.emit(event)

    @staticmethod
    def _made(item: dict[str, Any], text: str) -> tuple[str, str] | None:
        """Cosa è nato, col suo nome: «Creato un fork «Più notturna»». Il nome si prende da dove sta accanto al suo id."""
        name, done = item["name"], action(item["name"], item["args"])
        if name == "manage_forks":
            said = _MADE[name] if done in ("create", "move") else None
        elif name == "manage_projects":
            said = _MADE[name] if done in ("create", "duplicate") else None
        elif name == "wait_for_job":
            ended = _ENDED.match(text)
            said = _MADE["remix_songs" if ended[1].lower() == "remix" else "import_song"] if ended else None
        else:
            said = _MADE.get(name)
        found = _NAMED.search(text) if said else None
        return (found[2], t(said, name=clean(found[1], 60, quotes=True))) if found else None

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
        return "login", t(MESSAGES["login"])
    if _OLD.search(detail):
        return "old", t(MESSAGES["old"])
    if _LIMIT.search(detail) or " 429 " in f" {detail} ":
        message = t(MESSAGES["limit"])
        if resets:
            when = time.localtime(resets)
            message += " " + t("It resets at {time} on {date}.", time=time.strftime("%H:%M", when), date=time.strftime(t("%b %d"), when))
        elif found := re.search(r"resets? (at )?([^·|\n.]{2,30})", detail):
            message += " " + t("It resets: {when}.", when=found.group(2).strip())
        return "limit", message
    if "overloaded" in detail.lower() or " 529 " in f" {detail} ":
        return "overloaded", t(MESSAGES["overloaded"])
    short = " ".join(detail.split())[:200]
    return "error", t("Claude stopped with an error: {error}", error=short) if short else t("Claude stopped with an error.")
