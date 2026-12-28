"""Il protocollo MCP su stdio, solo la parte che serve a Plak: strumenti, un messaggio JSON per riga.

Il pacchetto ufficiale carica anche un client, un server web e OpenTelemetry: a ogni richiesta erano 45 MB e mezzo secondo di CPU,
e altrettanta memoria nel demone, che da qui prende solo tempi e tracce. Le prove parlano a questo server col client ufficiale."""
from __future__ import annotations

import asyncio
import base64
import inspect
import json
import logging
import os
import signal
import sys
import threading
import typing
from collections.abc import Callable
from typing import Any

log = logging.getLogger("plak.mcp")
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


# Le chat di prima del passaggio all'inglese contengono chiamate con questi nomi: chi li riusa va corretto, non ignorato.
FORMER = {"progetto", "traccia", "da", "a", "cerca", "strumento", "famiglia", "accordi", "azione", "immagini", "confronta_con", "punto", "secondi", "argomento", "parte", "spazio", "quanti", "rifai"}  # it


class ToolError(Exception):
    """Un errore previsto: il testo lo legge Claude."""


class Image:
    def __init__(self, data: bytes, format: str = "png") -> None:
        self.block = {"type": "image", "data": base64.b64encode(data).decode(), "mimeType": f"image/{format}"}


class Context:
    """Ciò che uno strumento sa della chiamata in corso: come dire a che punto è."""

    def __init__(self, send: Callable[[dict[str, Any]], None], token: Any) -> None:
        self._send, self._token = send, token

    async def report_progress(self, progress: float, total: float | None = None, message: str | None = None) -> None:
        if self._token is not None:
            given = {"progressToken": self._token, "progress": progress, "total": total, "message": message}
            self._send({"method": "notifications/progress", "params": {k: v for k, v in given.items() if v is not None}})


class Tool:
    def __init__(self, fn: Callable[..., Any], name: str, description: str, *, read: bool, destructive: bool, strict: bool | None) -> None:
        from pydantic import create_model

        hints = typing.get_type_hints(fn, include_extras=True)
        params = inspect.signature(fn).parameters.values()
        self.fn, self.name, self.asked, self.strict = fn, name, "ctx" in hints, not read if strict is None else strict
        self.args = create_model(name, **{p.name: (hints[p.name], ... if p.default is p.empty else p.default) for p in params if p.name != "ctx"})
        self.texts = {k for k, f in self.args.model_fields.items() if "str" in str(f.annotation) and "[" not in str(f.annotation)}
        self.card = {"name": name, "description": description, "inputSchema": slim(self.args.model_json_schema()),
                     "annotations": {"readOnlyHint": read, "destructiveHint": destructive, "openWorldHint": False}}

    async def run(self, given: dict[str, Any], ctx: Context) -> list[dict[str, Any]]:
        from pydantic import ValidationError

        if not isinstance(given, dict):
            raise ToolError("Arguments go in an object.")
        extra = given.keys() - self.args.model_fields
        if extra and (self.strict or extra & FORMER):     # ignorato, farebbe un'altra cosa: tutto il brano invece di un tratto
            raise ToolError(f"Unknown arguments: {', '.join(sorted(extra))}. Available: {', '.join(self.args.model_fields)}.")
        try:
            checked = self.args.model_validate({k: v if k in self.texts else _opened(v) for k, v in given.items()})
        except ValidationError as exc:
            raise ToolError("Wrong arguments. " + "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:6])) from None
        args = {k: getattr(checked, k) for k in self.args.model_fields} | ({"ctx": ctx} if self.asked else {})
        out = await self.fn(**args) if inspect.iscoroutinefunction(self.fn) else await asyncio.to_thread(self.fn, **args)
        return [b.block if isinstance(b, Image) else {"type": "text", "text": str(b)} for b in (out if isinstance(out, list) else [out])]


def _opened(value: Any) -> Any:
    """Claude a volte manda un elenco o un oggetto scritto dentro a una stringa."""
    try:
        found = json.loads(value) if isinstance(value, str) else None
    except (ValueError, RecursionError):
        return value
    return found if isinstance(found, (list, dict)) else value


def slim(schema: Any, defs: dict[str, Any] | None = None) -> Any:
    """Lo schema degli argomenti senza ciò che Claude paga a ogni richiesta e non gli serve: titoli, `null`, valori iniziali vuoti."""
    if isinstance(schema, list):
        return [slim(v, defs) for v in schema]
    if not isinstance(schema, dict):
        return schema
    defs = schema.get("$defs", defs)
    if "$ref" in schema:
        return slim(defs[schema["$ref"].rsplit("/", 1)[-1]], defs)
    out = {k: slim(v, defs) for k, v in schema.items() if k != "$defs" and not (k == "title" and isinstance(v, str))}
    if isinstance(options := out.get("anyOf"), list):
        kept = [o for o in options if o != {"type": "null"}]
        if len(kept) == 1:
            del out["anyOf"]
            out = {**kept[0], **out}
        elif all(o.keys() == {"type"} for o in kept):
            out = {"type": [o["type"] for o in kept], **{k: v for k, v in out.items() if k != "anyOf"}}
    if "default" in out and out["default"] in (None, "", 0, False) and not isinstance(out["default"], dict):
        del out["default"]
    if out.get("additionalProperties") is True:
        del out["additionalProperties"]
    return out


class Server:
    def __init__(self, name: str, instructions: str) -> None:
        self.name, self.instructions = name, instructions
        self.tools: dict[str, Tool] = {}
        self._running: dict[Any, asyncio.Task] = {}

    def add(self, fn: Callable[..., Any], name: str, description: str, *, read: bool = False, destructive: bool = False,
            strict: bool | None = None) -> None:
        """`strict`: rifiuta gli argomenti che non conosce; se non lo si dice, lo fa chi non è di sola lettura."""
        self.tools[name] = Tool(fn, name, description, read=read, destructive=destructive, strict=strict)

    def receive(self, message: dict[str, Any], send: Callable[[dict[str, Any]], None]) -> None:
        """Un messaggio dal client. `send` riceve le risposte, quando ci sono; si chiama dentro al ciclo di asyncio."""
        method, params, number = message.get("method"), message.get("params"), message.get("id")
        params = params if isinstance(params, dict) else {}
        if method == "notifications/cancelled":
            if task := self._running.get(params.get("requestId")):
                task.cancel()
        if number is None or method is None:
            return
        if method == "tools/call":
            task = self._running[number] = asyncio.get_running_loop().create_task(self._call(number, params, send))
            task.add_done_callback(lambda _: self._running.pop(number, None))
        elif method == "initialize":
            asked = params.get("protocolVersion")
            send({"id": number, "result": {"protocolVersion": asked if asked in VERSIONS else VERSIONS[0], "capabilities": {"tools": {}},
                                           "serverInfo": {"name": self.name, "version": "1"}, "instructions": self.instructions}})
        elif method == "tools/list":
            send({"id": number, "result": {"tools": [t.card for t in self.tools.values()]}})
        elif method == "ping":
            send({"id": number, "result": {}})
        else:
            send({"id": number, "error": {"code": -32601, "message": f"Method not found: {method}"}})

    async def _call(self, number: Any, params: dict[str, Any], send: Callable[[dict[str, Any]], None]) -> None:
        name, wrong = str(params.get("name")), False
        try:
            if not (tool := self.tools.get(name)):
                raise ToolError(f"There is no tool “{name}”.")
            content = await tool.run(params.get("arguments") or {}, Context(send, (params.get("_meta") or {}).get("progressToken")))
        except ToolError as exc:
            wrong, content = True, [{"type": "text", "text": str(exc)}]
        except Exception as exc:
            log.exception("%s", name)
            wrong, content = True, [{"type": "text", "text": f"`{name}` broke ({type(exc).__name__}): what you asked for is not the cause."}]
        send({"id": number, "result": {"content": content, "isError": wrong}})

    def run(self) -> None:
        """Serve chi ci ha avviato, finché non chiude."""
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        out = os.fdopen(os.dup(1), "wb")
        os.dup2(2, 1)       # un `print` di troppo non finisce in mezzo ai messaggi

        def send(message: dict[str, Any]) -> None:
            out.write(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False).encode(errors="replace") + b"\n")     # mezza emoji in un nome non lascia Claude ad aspettare
            out.flush()

        def take(line: bytes) -> None:
            try:
                message = json.loads(line)
            except (ValueError, RecursionError):
                return send({"id": None, "error": {"code": -32700, "message": "Parse error"}})
            if isinstance(message, dict):
                self.receive(message, send)

        def read(loop: asyncio.AbstractEventLoop) -> None:
            for line in sys.stdin.buffer:
                loop.call_soon_threadsafe(take, line)
            loop.call_soon_threadsafe(os._exit, 0)      # chi ascoltava non c'è più: non si aspetta chi sta ancora lavorando

        async def serve() -> None:
            threading.Thread(target=read, args=(asyncio.get_running_loop(),), daemon=True).start()
            await asyncio.Event().wait()

        asyncio.run(serve())
