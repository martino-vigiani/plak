"""Claude's arrow on the page: steps go to the window the user is looking at, and what came of them comes back.

Every window hears the request; only one in front of the eyes takes it (`claim`), the others say why they can't. The request ends when
that window answers, time runs out or whoever asked is gone (Claude was stopped): then the arrow leaves.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from .errors import PlakError
from .lang import t
from .models import new_id

CLAIM = 1.5     # a window in front answers at once
WAIT = 110.0    # less than the MCP client's patience (mcp/daemon.py)


class Busy(PlakError):
    status = 409


class Screen:
    def __init__(self) -> None:
        self._now: tuple[str, asyncio.Future[None], asyncio.Future[dict[str, Any]], set[str]] | None = None

    async def run(self, push: Callable[[dict[str, Any]], None], body: dict[str, Any], gone: Callable[[], Awaitable[None]]) -> dict[str, Any]:
        """`{"lines": [...]}` from the window, or `{"why": "hidden" | "elsewhere" | "off" | "none" | "slow"}`."""
        if self._now:
            raise Busy(t("Claude’s arrow is already moving: one request at a time"))
        loop = asyncio.get_running_loop()
        ident, taken, result = new_id("scr"), loop.create_future(), loop.create_future()
        why: set[str] = set()
        self._now = ident, taken, result, why
        leaving = asyncio.ensure_future(gone())
        try:
            push({**body, "type": "screen", "id": ident})
            await asyncio.wait({taken, leaving}, timeout=CLAIM, return_when=asyncio.FIRST_COMPLETED)
            if not taken.done():
                return {"why": next((x for x in ("off", "elsewhere", "hidden") if x in why), "none")}
            await asyncio.wait({result, leaving}, timeout=WAIT, return_when=asyncio.FIRST_COMPLETED)
            return result.result() if result.done() else {"why": "slow"}
        finally:
            leaving.cancel()
            self._now = None
            push({"type": "screen", "id": ident, "stop": True})

    def claim(self, ident: str, why: str | None) -> bool:
        """True for the one window that moves the arrow."""
        if not self._now or self._now[0] != ident or self._now[1].done():
            return False
        if why:
            self._now[3].add(why)
            return False
        self._now[1].set_result(None)
        return True

    def answer(self, ident: str, result: dict[str, Any]) -> bool:
        if not self._now or self._now[0] != ident or self._now[2].done():
            return False
        self._now[2].set_result(result)
        return True
