"""Sends the cases to Claude, each one in a Plak of its own, and keeps everything.

    python -m bench.run OUT [--code PATH] [--only a,b*] [--split dev|held|all] [--times 2] [--jobs 3] [--model sonnet] [--effort medium] [--also DIR]

OUT/<case>/<n>/ holds `home` (the whole Plak after the request), `before.json`, `run.json` (answers, tools, time, cost).
--code: root of the Plak to test (default: this one). --also: folder with other cases, and optionally `home/` with the projects they use.
Nothing is played. Songs are written once in OUT/../songs."""
from __future__ import annotations

import argparse
import asyncio
import fnmatch
import importlib
import importlib.util
import json
import os
import pkgutil
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .kit import CASES, Case

ROOT = Path(__file__).resolve().parents[1]
REAL = Path.home() / "Library/Application Support/Plak"


def load(also: Path | None) -> None:
    from . import cases

    for m in pkgutil.iter_modules(cases.__path__):
        importlib.import_module(f"bench.cases.{m.name}")
    for f in sorted(also.glob("*.py")) if also else []:
        spec = importlib.util.spec_from_file_location(f.stem, f)
        spec.loader.exec_module(importlib.util.module_from_spec(spec))


def pick(only: str, split: str) -> list[Case]:
    names = [n for n in only.split(",") if n]
    return [c for c in CASES.values() if (any(fnmatch.fnmatch(c.id, n) or c.family == n for n in names) if names else split in ("all", c.split))]


def env(home: Path, code: Path = ROOT, port: int = 0) -> dict[str, str]:
    e = {k: v for k, v in os.environ.items() if not k.startswith("PLAK_")}
    return e | {"PLAK_HOME": str(home), "PLAK_MODELS": str(REAL / "models"), "PLAK_INSTRUMENTS": str(REAL / "instruments"), "PLAK_PORT": str(port), "PLAK_LANG": "it",
                "PYTHONPATH": f"{code / 'server'}:{ROOT}", "PYTHONDONTWRITEBYTECODE": "1", "PLAK_THREADS": "3"}


def clone(a: Path, b: Path) -> None:
    subprocess.run(["cp", "-Rc", str(a), str(b)], check=True)


def prepare_song(key: str, songs: Path, also: Path | None) -> Path:
    """The home a case starts from: written once, then cloned."""
    home = songs / key
    if (home / "ready").exists():
        return home
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    (home / "settings.json").write_text('{"language":"it"}')
    if key.startswith("prj_"):
        if not also:
            raise SystemExit(f"{key}: its project is in the --also folder")
        (home / "projects").mkdir()
        clone(also / "home/projects" / key, home / "projects" / key)
        for extra in ("attrezzi", "salvati", "cache"):
            if (also / "home" / extra).exists():
                clone(also / "home" / extra, home / extra)
    else:
        subprocess.run([sys.executable, "-m", "bench.songs", key], env=env(home), check=True)
    (home / "ready").touch()
    return home


def call(port: int, path: str, body: Any = None, method: str = "") -> Any:
    r = urllib.request.Request(f"http://127.0.0.1:{port}/api{path}", json.dumps(body).encode() if body is not None else None, {"content-type": "application/json"}, method=method or ("POST" if body is not None else "GET"))
    with urllib.request.urlopen(r, timeout=30) as a:
        return json.loads(a.read())


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def one(c: Case, n: int, out: Path, a: argparse.Namespace, songs: Path) -> dict[str, Any]:
    import websockets

    place = out / c.id / str(n)
    if (place / "run.json").exists():
        return json.loads((place / "run.json").read_text())
    shutil.rmtree(place, ignore_errors=True)
    place.mkdir(parents=True)
    home, pid = place / "home", c.song if c.song.startswith("prj_") else f"prj_{c.song}"
    clone(songs / c.song, home)
    if c.prepare:
        await asyncio.to_thread(subprocess.run, [sys.executable, "-m", "bench.run", "--prepare", c.id, str(home), pid, *(["--also", str(a.also)] if a.also else [])], env=env(home), check=True)
    shutil.copy(home / "projects" / pid / "project.json", place / "before.json")
    port = free_port()
    log = (place / "server.log").open("w")
    server = subprocess.Popen([sys.executable, "-m", "plak.cli", "serve"], env=env(home, a.code, port), stdout=log, stderr=log, cwd=home, start_new_session=True)
    meta: dict[str, Any] = {"case": c.id, "n": n, "model": a.model, "effort": a.effort, "answers": [], "asks": [], "seconds": 0.0, "ends": []}
    try:
        for _ in range(120):
            try:
                call(port, "/health")
                break
            except (urllib.error.URLError, OSError):
                await asyncio.sleep(0.25)
        async with websockets.connect(f"ws://127.0.0.1:{port}/ws?project={pid}", max_size=None) as ws:
            call(port, "/ui", {"projectId": pid, "trackId": None, "playhead": 0.0, "playing": False, "loop": None, **c.ui}, "PUT")
            for text in c.say:
                t0 = time.time()
                call(port, "/agent/message", {"projectId": pid, "text": text, "model": a.model, "effort": a.effort, "web": c.web})
                end = "cap"
                while time.time() - t0 < c.cap:
                    try:
                        m = json.loads(await asyncio.wait_for(ws.recv(), 3))
                    except TimeoutError:
                        ask = call(port, f"/ask?projectId={pid}").get("ask")
                        if ask and ask["id"] not in {x["id"] for x in meta["asks"]}:
                            choice = c.reply(ask) if c.reply else None
                            choice = choice or _first(ask)
                            meta["asks"].append({**ask, "reply": choice})
                            call(port, f"/ask/{ask['id']}", {"choice": ask["options"].index(choice) if choice in ask["options"] else 0})     # the app wants its place in the list
                        continue
                    if m.get("type") == "agent" and m.get("projectId") == pid and m["event"].get("kind") in ("done", "error"):
                        end = m["event"]["kind"]
                        meta["answers"].append(m["event"].get("answer") or m["event"].get("text") or "")
                        break
                else:
                    call(port, "/agent/cancel", {"projectId": pid})
                    await asyncio.sleep(2)
                meta["seconds"] += round(time.time() - t0, 1)
                meta["ends"].append(end)
                if end != "done":
                    break
    except Exception as e:  # noqa: BLE001 (a broken run is a result too)
        meta["ends"].append(f"broken: {e!r}")
    finally:
        server.terminate()
        try:
            server.wait(15)
        except subprocess.TimeoutExpired:
            server.kill()
    meta |= _trace(home)
    (place / "run.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    print(f"{c.id} #{n}: {meta['ends']} {meta['seconds']:.0f} s, {len(meta['tools'])} tools, ${meta['cost']:.2f}", flush=True)
    return meta


def _first(ask: dict[str, Any]) -> str:
    o = (ask.get("options") or [{}])[0]
    return o if isinstance(o, str) else o.get("id") or o.get("label") or o.get("name") or ""


def _trace(home: Path) -> dict[str, Any]:
    """Tools, tokens and list price, from the log Plak keeps of every request."""
    tools, results, usage, cost, refused = [], {}, {}, 0.0, 0
    for f in sorted(home.glob("logs/claude/*/eventi.jsonl")):  # it
        last = 0.0
        for line in f.read_text().splitlines():
            e = json.loads(line)
            if e.get("type") == "assistant":
                usage[e["message"]["id"]] = e["message"].get("usage") or {}
                tools += [{"id": b["id"], "t": e.get("t"), "name": b["name"].replace("mcp__plak__", ""), "input": b["input"], "helper": bool(e.get("parent_tool_use_id"))}
                          for b in e["message"]["content"] if b.get("type") == "tool_use"]
            elif e.get("type") == "user" and isinstance(e["message"].get("content"), list):
                for b in e["message"]["content"]:
                    if b.get("type") == "tool_result":
                        text = b["content"] if isinstance(b["content"], str) else " ".join(x.get("text", "") for x in b["content"] or [])
                        results[b["tool_use_id"]] = {"error": bool(b.get("is_error")), "size": len(text), "text": text[:1500]}
            elif e.get("type") == "result":
                last = e.get("total_cost_usd") or last
        cost += last
    for t in tools:
        t |= results.get(t.pop("id"), {"error": False, "size": 0, "text": ""})
    return {"tools": tools, "cost": round(cost, 4), "turns": len(usage), "out": sum(u.get("output_tokens") or 0 for u in usage.values()), "errors": sum(t["error"] for t in tools)}


async def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", type=Path)
    p.add_argument("--code", type=Path, default=ROOT)
    p.add_argument("--only", default="")
    p.add_argument("--split", default="dev")
    p.add_argument("--times", type=int, default=1)
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--model", default="sonnet")
    p.add_argument("--effort", default="medium")
    p.add_argument("--also", type=Path)
    a = p.parse_args()
    a.code, a.out, a.also = a.code.resolve(), a.out.resolve(), a.also.resolve() if a.also else None
    load(a.also)
    todo = pick(a.only, a.split)
    if not todo:
        raise SystemExit("no case like that")
    songs = a.out.parent / "songs"
    songs.mkdir(parents=True, exist_ok=True)
    for key in sorted({c.song for c in todo}):
        prepare_song(key, songs, a.also)
    gate = asyncio.Semaphore(a.jobs)

    async def held(c: Case, n: int) -> None:
        async with gate:
            await one(c, n, a.out, a, songs)

    await asyncio.gather(*(held(c, n) for n in range(1, a.times + 1) for c in todo))


if __name__ == "__main__":
    if "--prepare" in sys.argv:
        also = Path(sys.argv[sys.argv.index("--also") + 1]) if "--also" in sys.argv else None
        load(also)
        from plak.core.store import store

        CASES[sys.argv[2]].prepare(store, sys.argv[4])
        store.flush()       # changes reach project.json with a delay, and before.json is copied from it
    else:
        asyncio.run(main())
