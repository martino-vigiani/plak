"""Claude's arrow: from the tool to the page and back, with the real daemon and a window that answers like the page."""
import asyncio
import threading

import httpx
import pytest
from mcp import Client

from mcp_client import linked
from plak.core import screen
from plak.mcp.server import mcp
from test_conferma import live  # noqa: F401
from test_core_support import home, store  # noqa: F401


def use(**args):
    async def go():
        async with Client(linked(mcp)) as client:
            r = await client.call_tool("use_screen", args)
            return bool(r.is_error), "\n".join(b.text for b in r.content if b.type == "text")

    box = {}        # in another thread, like Claude's process
    thread = threading.Thread(target=lambda: box.update(out=asyncio.run(go())), daemon=True)
    thread.start()
    thread.join(30)
    return box["out"]


def answering(live, window, why=None, lines=("1. Pointing at “Voce”.",)):  # noqa: F811
    seen = []

    def work():
        m = window.next("screen")
        seen.append(m)
        go = httpx.post(f"{live.base}/api/ui/screen/{m['id']}/claim", json={"why": why}).json()["go"]
        seen.append(go)
        if go:
            httpx.post(f"{live.base}/api/ui/screen/{m['id']}", json={"lines": list(lines)})
        seen.append(window.next("screen"))

    t = threading.Thread(target=work, daemon=True)
    t.start()
    return seen, t


def test_steps_reach_the_page_and_come_back(live):  # noqa: F811
    pid = live.song()
    seen, t = answering(live, live.window(pid))
    error, said = use(steps=[{"track": "Mix", "time": "0:04", "until": "0:06", "note": "qui"}])
    t.join(5)
    assert not error and said == "1. Pointing at ‹Voce›."
    step = seen[0]["steps"][0]
    assert (step["do"], step["time"], step["until"], step["note"]) == ("point", 4.0, 6.0, "qui") and step["trackId"].startswith("trk_")
    assert seen[0]["projectId"] == pid and seen[1] is True and seen[2]["stop"] is True


@pytest.mark.parametrize("why, words", [("hidden", "not in front"), ("elsewhere", "another song"), ("off", "turned your arrow off")])
def test_no_window_can(live, why, words, monkeypatch):  # noqa: F811
    monkeypatch.setattr(screen, "CLAIM", 0.4)
    _, t = answering(live, live.window(live.song()), why)
    error, said = use()
    t.join(5)
    assert not error and words in said


def test_closed_dashboard_and_wrong_steps(live):  # noqa: F811
    pid = live.song()
    assert "not open" in (use())[1]
    live.window(pid)
    assert (use(steps=[{"do": "click"}]))[0]
    assert (use(steps=[{"target": "Play"}] * 13))[0]
    assert (use(steps=[{"track": "Nobody"}]))[0]


def test_one_window_only(live):  # noqa: F811
    s = screen.Screen()
    assert s.claim("scr_x", None) is False and s.answer("scr_x", {}) is False


def test_helpers_have_no_arrow(monkeypatch):
    from plak.mcp import helper

    for mode in ("listen", "make", "tools"):
        monkeypatch.setattr(helper, "MODE", mode)
        assert not helper.has("use_screen")
        with pytest.raises(Exception):
            helper.check("POST", "/api/ui/screen", {"steps": []})
