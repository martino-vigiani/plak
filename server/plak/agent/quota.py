"""Quanto resta delle quote di Claude, e quanta ne ha usata un brano.

Le due finestre (5 ore e settimana) le dice Claude a ogni richiesta: sono del conto intero, qualunque programma lo usi, e un conto che
non ha una delle due non la manda. La parte di un brano invece non la dice nessuno: si stima dal consumo delle sue richieste a listino."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from plak.core.files import write_atomic

from . import claude, trace

WINDOWS = {"five_hour": 5 * 3600, "seven_day": 7 * 86400}
# Percento di quota per ogni dollaro a listino, con un piano «5x». Misurato il 27/12/2026 su due conti uguali: 44% di una settimana per
# 1217 $, 65% delle 5 ore per 550 $. È una stima: Claude non pubblica il conto esatto.
WORTH = {"five_hour": 0.12, "seven_day": 0.036}
PRICES = {"opus": (5, 25), "sonnet": (3, 15), "haiku": (1, 5)}      # $ per milione di token, entrata e uscita
_lock = threading.Lock()


def _file() -> Path:
    return claude.agent_dir() / "quote.json"  # it


def account() -> str:
    """Di chi è la quota: se si passa a un altro conto si riparte da zero."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").name


def cost(model: str, u: dict[str, Any]) -> float:
    price = next((v for k, v in PRICES.items() if k in model), None)
    if not price:
        return 0.0
    made = u.get("cache_creation_input_tokens") or 0
    hour = (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0
    tokens = (u.get("input_tokens") or 0) + 0.1 * (u.get("cache_read_input_tokens") or 0) + 2 * hour + 1.25 * max(0, made - hour)
    return (tokens * price[0] + (u.get("output_tokens") or 0) * price[1]) / 1e6


class Meter:
    """Il contatore di una richiesta: guarda passare gli eventi."""

    def __init__(self) -> None:
        self.windows: dict[str, dict[str, float]] = {}
        self._used: dict[str, float] = {}

    def event(self, event: dict[str, Any]) -> bool:
        """Vero se le quote sono cambiate."""
        if event.get("type") == "assistant" and isinstance(m := event.get("message"), dict) and isinstance(m.get("usage"), dict):
            self._used[str(m.get("id"))] = cost(str(m.get("model")), m["usage"])
        if event.get("type") != "rate_limit_event":
            return False
        found = (event.get("rate_limit_info") or {}).get("unifiedWindows") or {}
        now = {k: {"used": round(100 * float(w["utilization"]), 1), "resetsAt": float(w["resetsAt"])} for k, w in found.items()
               if k in WINDOWS and isinstance(w, dict) and isinstance(w.get("utilization"), (int, float)) and isinstance(w.get("resetsAt"), (int, float))}
        fresh, self.windows = bool(now) and now != self.windows, now or self.windows
        return fresh

    @property
    def spent(self) -> float:
        return sum(self._used.values())


def _load() -> dict[str, Any]:
    try:
        data = json.loads(_file().read_text())
        if data.get("account") == account():
            return data
    except (OSError, ValueError):
        data = _past()
        write_atomic(_file(), json.dumps(data).encode())
        return data
    return {"account": account(), "windows": {}, "at": 0, "spend": []}


def _past() -> dict[str, Any]:
    """La prima volta: ciò che dicono i registri delle richieste già fatte."""
    data: dict[str, Any] = {"account": account(), "windows": {}, "at": 0, "spend": []}
    for d in sorted(trace.folder().glob("*/")):
        try:
            asked, meter = json.loads((d / "richiesta.json").read_text()), Meter()  # it
            for line in (d / "eventi.jsonl").read_text().splitlines():  # it
                meter.event(json.loads(line))
            data["spend"].append([asked["time"], asked.get("projectId"), round(meter.spent, 5)])
            if meter.windows:
                data["windows"], data["at"] = meter.windows, asked["time"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return data


def note(meter: Meter, project_id: str | None = None, *, closed: bool = False) -> None:
    """Tiene le quote appena lette e, a richiesta finita, quanto è costata."""
    with _lock:
        data, now = _load(), time.time()
        if meter.windows:
            data["windows"], data["at"] = meter.windows, now
        if closed and meter.spent:
            data["spend"].append([now, project_id, round(meter.spent, 5)])
        data["spend"] = [s for s in data["spend"] if s[0] > now - WINDOWS["seven_day"]]
        write_atomic(_file(), json.dumps(data).encode())


def read(projects: set[str]) -> dict[str, Any]:
    """{at, windows: [{id, used, here, resetsAt}]}: percentuali. `here`: la parte di questi progetti, stimata."""
    with _lock:
        data = _load()
    out, now = [], time.time()
    for key, length in WINDOWS.items():
        if not (w := data["windows"].get(key)):
            continue
        gone = w["resetsAt"] <= now         # ripartita da quando l'abbiamo letta
        spent = sum(s[2] for s in data["spend"] if s[1] in projects and s[0] >= w["resetsAt"] - length)
        used = 0.0 if gone else w["used"]
        out.append({"id": key, "used": used, "here": round(min(used, spent * WORTH[key]), 2), "resetsAt": None if gone else w["resetsAt"]})
    return {"at": data["at"] or None, "windows": out}
