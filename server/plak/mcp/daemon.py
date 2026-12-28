"""Il demone di Plak visto dal server MCP: HTTP su loopback, avvio automatico se è spento."""
from __future__ import annotations

import os
import threading
from typing import Any

from . import helper
from .stdio import ToolError


def port() -> int:
    return int(os.environ.get("PLAK_PORT") or 4888)


class Demone:
    def __init__(self) -> None:
        self.base = f"http://127.0.0.1:{port()}"
        self._client: Any = None
        self._lock = threading.Lock()

    def _http(self):
        # httpx si importa alla prima chiamata: l'avvio del server MCP resta leggero.
        if self._client is None:
            import httpx

            # trust_env=False: un proxy nell'ambiente non deve intercettare il loopback.
            self._client = httpx.Client(base_url=self.base, trust_env=False,
                                        timeout=httpx.Timeout(120.0, connect=2.0))
        return self._client

    def request(self, method: str, path: str, body: Any = None, *, params: dict | None = None,
                timeout: float | None = None) -> Any:
        import httpx

        helper.check(method, path, body)
        kwargs: dict[str, Any] = {"params": params}
        if body is not None:
            kwargs["json"] = body
        if timeout is not None:
            kwargs["timeout"] = timeout
        for attempt in (1, 2):
            try:
                response = self._http().request(method, path, **kwargs)
                break
            except httpx.ConnectError:
                if attempt == 2:
                    raise ToolError(f"The Plak daemon does not answer on {self.base}.") from None
                self.ensure()
            except httpx.TimeoutException:
                raise ToolError("The Plak daemon did not answer in time. The operation may still be "
                                "running: check with `get_status`.") from None
            except httpx.HTTPError as exc:
                raise ToolError(f"The connection to the daemon dropped ({type(exc).__name__}). Try again.") from None
        if response.status_code >= 400:
            raise ToolError(_message(response))
        if not response.content:
            return {}
        answer = response.json()
        helper.done(path, answer)
        return answer

    def get(self, path: str, **kw) -> Any:
        return self.request("GET", path, **kw)

    def post(self, path: str, body: Any = None, **kw) -> Any:
        return self.request("POST", path, {} if body is None else body, **kw)

    # --- avvio ---

    def alive(self) -> bool:
        import httpx

        try:
            response = self._http().get("/api/health", timeout=2.0)
            ok = response.status_code == 200 and bool(response.json().get("ok"))
        except httpx.ConnectError:
            return False
        except (httpx.HTTPError, ValueError):
            ok = False
        if not ok:
            raise ToolError(f"Something that is not Plak answers on port {port()} (or the daemon is "
                            "stuck). Set PLAK_PORT to a free port or close that process.")
        return True

    def ensure(self) -> None:
        with self._lock:
            if self.alive():
                return
            if os.environ.get("PLAK_AUTOSTART") == "0":
                raise ToolError(f"The Plak daemon is off (port {port()}).")
            self._start()

    def _start(self) -> None:
        # `cli.start` fa partire `plak.cli serve` staccato e aspetta /api/health; il lock del demone
        # evita i doppioni. Scrive solo su stderr: stdout è il canale MCP.
        from plak import cli

        if cli.start() and self.alive():
            return
        owner = cli.running() or {}
        if owner.get("port", port()) != port():
            raise ToolError(f"Plak is already running on port {owner['port']}: PLAK_PORT={owner['port']} is needed.")
        log_path = cli.log_path()
        tail = log_path.read_text(errors="replace")[-600:] if log_path.exists() else ""
        raise ToolError(f"I cannot start the Plak daemon. Last lines of {log_path}:\n{tail}")


def _message(response) -> str:
    try:
        data = response.json()
        text = data.get("error") or data.get("detail")
        if text:
            return str(text)
    except ValueError:
        pass
    return f"The daemon answered with error {response.status_code}."
