"""Il comando `plak`: accende il demone se serve e apre la dashboard.

    plak            accende (se spento) e apre la dashboard
    plak start      accende senza aprire nulla
    plak serve      esegue il demone in primo piano
    plak stop | restart | status | logs [-f]
    plak language [en|it]   the language of what you read; works with the daemon off too
"""
from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import logging
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .core import lang, paths
from .core.lang import t

START_TIMEOUT = 40.0
LOG_LIMIT = 5 << 20
# Dal Finder o da launchd il PATH non ha Homebrew né ~/.local/bin, dove stanno ffmpeg, deno, uv e claude.
EXTRA_PATH = ("/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local/bin"))
# Senza, libmalloc tiene da parte l'audio appena liberato: dopo un'importazione il demone resta a 700-800 MB.
MALLOC = {"MallocLargeCache": "0"}


def port() -> int:
    wanted = os.environ.get("PLAK_PORT") or "4888"
    if not (wanted.isdigit() and 0 < int(wanted) < 65536):
        raise SystemExit(t("PLAK_PORT must be a number from 1 to 65535, not “{value}”", value=wanted))
    return int(wanted)


def environment() -> dict[str, str]:
    """L'ambiente in cui deve girare il demone."""
    found = [p for p in (os.environ.get("PATH") or os.defpath).split(os.pathsep) if p]
    return {**os.environ, **MALLOC, "PATH": os.pathsep.join([*found, *(p for p in EXTRA_PATH if p not in found)])}


def base() -> str:
    return f"http://127.0.0.1:{port()}"


def log_path() -> Path:
    folder = paths.home() / "logs"
    folder.mkdir(exist_ok=True)
    return folder / "demone.log"


def lock_path() -> Path:
    return paths.home() / "demone.lock"


def health(timeout: float = 1.5) -> dict | None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"{base()}/api/health", timeout=timeout) as r:
            data = json.load(r)
        return data if isinstance(data, dict) and data.get("ok") else None
    except (OSError, ValueError):
        return None


def running() -> dict | None:
    """Chi tiene il lock: {pid, port}. None se nessun demone usa questa PLAK_HOME.

    Fa fede il lock, non il file: dopo una chiusura brusca il pid scritto può essere di un altro programma.
    """
    try:
        with open(lock_path()) as f:
            try:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
                return None
            except BlockingIOError:
                try:
                    return json.loads(f.read())
                except ValueError:
                    return {}
    except FileNotFoundError:
        return None


def serve() -> int:
    if any(os.environ.get(k) != v for k, v in MALLOC.items()):  # libmalloc la legge solo all'avvio del processo
        os.execve(sys.executable, [sys.executable, "-m", "plak.cli", "serve"], environment())   # nome del comando: # it
    os.environ["PATH"] = environment()["PATH"]
    lock = open(lock_path(), "a+")
    for attempt in range(10):
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            time.sleep(0.05)  # può essere solo uno `status` che guarda
    else:
        print(t("Plak is already running (pid {pid})", pid=(running() or {}).get("pid", "?")), file=sys.stderr)
        return 3
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind(("127.0.0.1", port()))
    except OSError as exc:
        print(t("Port {port} is not free ({error}). Pick another one with PLAK_PORT", port=port(), error=exc.strerror), file=sys.stderr)
        return 4
    lock.truncate(0)
    lock.write(json.dumps({"pid": os.getpid(), "port": port(), "started": time.time()}))
    lock.flush()

    from .app import create_app
    from .core import compact

    compact.serving = port()        # with the lock: this is the daemon of this home, not a trial server
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s", handlers=_handlers())
    server = _server(create_app(port=port()))
    try:
        server.run(sockets=[listener])
    finally:
        lock.truncate(0)
    # I lavori in corso stanno in thread che non si possono fermare: si esce comunque.
    # Quelli rimasti a metà al prossimo avvio risultano interrotti.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if server.started else 1)


def _server(app):
    import uvicorn

    class Quiet(uvicorn.Server):
        """uvicorn si sveglia dieci volte al secondo per guardare se deve uscire e rifare l'ora delle risposte: qui aspetta il segnale."""

        loop: asyncio.AbstractEventLoop | None = None
        leave = asyncio.Event()

        async def main_loop(self) -> None:
            self.loop = asyncio.get_running_loop()
            await self.on_tick(0)
            if not self.should_exit:
                await self.leave.wait()

        def handle_exit(self, sig, frame) -> None:
            super().handle_exit(sig, frame)
            if self.loop:
                self.loop.call_soon_threadsafe(self.leave.set)

    return Quiet(uvicorn.Config(
        app, host="127.0.0.1", port=port(), log_config=None, access_log=False, date_header=False,
        ws_per_message_deflate=False, timeout_graceful_shutdown=2, server_header=False,
    ))


class _LogFile(RotatingFileHandler):
    """Il log ruota anche a demone acceso; ciò che scrivono librerie e processi figli lo segue."""

    def doRollover(self) -> None:
        super().doRollover()
        for descriptor in (1, 2):
            os.dup2(self.stream.fileno(), descriptor)


def _handlers() -> list[logging.Handler] | None:
    """Il file che ruota, se il demone è staccato e scrive già lì; in primo piano, il terminale."""
    try:
        detached = os.path.samestat(os.fstat(2), os.stat(log_path()))
    except OSError:
        return None
    return [_LogFile(log_path(), maxBytes=LOG_LIMIT, backupCount=1, encoding="utf-8")] if detached else None


def _is_ours(state: dict | None) -> bool:
    """Risponde proprio il demone che usa questa PLAK_HOME."""
    return bool(state) and (running() or {}).get("pid") == state.get("pid")


def start() -> bool:
    owner, state = running(), health()
    if _is_ours(state):  # il lock si rilegge: con due avvii insieme può essersi acceso proprio adesso
        return True
    if state:
        print(t("Port {port} has another Plak on it, with other data (pid {pid}). Pick another one with PLAK_PORT",
                port=port(), pid=state.get("pid")), file=sys.stderr)
        return False
    if owner is None:
        _rotate(log_path())
        with open(log_path(), "ab") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", "plak.cli", "serve"], cwd=Path(__file__).resolve().parents[1],    # nome del comando: # it
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True, env=environment(),
            )
    elif owner.get("port", port()) != port():
        print(t("Plak is already running on port {port}: use PLAK_PORT={port}", port=owner["port"]), file=sys.stderr)
        return False
    end = time.monotonic() + START_TIMEOUT
    while time.monotonic() < end:
        if health():
            return True
        if owner is None and process.poll() not in (None, 3):
            break
        time.sleep(0.1)
    print(t("Plak did not start. Last lines of {path}:", path=log_path()), file=sys.stderr)
    print("\n".join(log_path().read_text(errors="replace").splitlines()[-15:]), file=sys.stderr)
    return False


def _rotate(path: Path, limit: int = LOG_LIMIT) -> None:
    if path.exists() and path.stat().st_size > limit:
        path.replace(path.with_suffix(".log.1"))


def stop() -> int:
    owner = running()
    if owner is None:
        print(t("Plak is off"))
        return 0
    pid = owner.get("pid")
    if not isinstance(pid, int) or not _ours(pid):
        print(t("Plak is running but its process is not recognized: not stopping it"), file=sys.stderr)
        return 1
    os.kill(pid, signal.SIGTERM)
    for attempt in range(120):
        if running() is None:
            print(t("Plak stopped"))
            return 0
        if attempt == 100 and _ours(pid):
            os.kill(pid, signal.SIGKILL)
        time.sleep(0.1)
    print(t("Plak will not stop (pid {pid})", pid=pid), file=sys.stderr)
    return 1


def _ours(pid: int) -> bool:
    """Il processo è davvero il demone di Plak, non uno che ne ha ereditato il numero."""
    out = subprocess.run(["/bin/ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    return "plak.cli" in out and "serve" in out     # nome del comando: # it


def status() -> int:
    owner, state = running(), health()
    if owner is None:
        print(t("Plak is off"))
        return 1
    pid = owner.get("pid", "?")
    print(t("Plak is running: {url} (pid {pid})", url=base(), pid=pid) if state else t("Plak is starting or stuck (pid {pid})", pid=pid))
    if state:
        rss = subprocess.run(["/bin/ps", "-o", "rss=", "-p", str(state["pid"])], capture_output=True, text=True).stdout.strip()
        print(t("Memory: {mb} MB", mb=int(rss or 0) // 1024))
        for name, reason in state.get("missing", {}).items():
            print(f"{reason} ({name}: {state.get('detail', {}).get(name)})")
    print(t("Data: {path}", path=paths.home()))
    return 0


def logs(follow: bool) -> int:
    path = log_path()
    if not path.exists():
        print(t("No log"))
        return 0
    command = ["/usr/bin/tail", "-n", "100", *(["-F"] if follow else []), str(path)]
    try:
        return subprocess.run(command).returncode
    except KeyboardInterrupt:
        return 0


def language(wanted: str | None) -> int:
    """Without `wanted` prints the language in use; with it, saves it. No daemon needed: a running one reads the file again."""
    if wanted is None:
        print(lang.language())
    else:
        lang.choose(wanted)
        print(t("Language: {name}", name=lang.LANGUAGES[wanted]))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="plak", description=t("Local music studio"))
    parser.add_argument("command", nargs="?", default="open", choices=["open", "start", "serve", "stop", "restart", "status", "logs", "language"])    # nomi dei comandi: # it
    parser.add_argument("value", nargs="?", choices=list(lang.LANGUAGES), help=t("with language: the one to use"))
    parser.add_argument("-f", "--follow", action="store_true", help=t("with logs: keep following"))
    args = parser.parse_args(argv)
    if args.value and args.command != "language":
        parser.error(t("Only “language” takes a value"))
    match args.command:
        case "language":
            return language(args.value)
        case "serve":     # nome del comando: # it
            return serve()
        case "stop":
            return stop()
        case "status":
            return status()
        case "logs":
            return logs(args.follow)
        case "restart":
            return stop() or (0 if start() else 1)
    if not start():
        return 1
    if args.command == "open":
        subprocess.run(["/usr/bin/open", base()], check=False)
    else:
        print(t("Plak is running: {url}", url=base()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
