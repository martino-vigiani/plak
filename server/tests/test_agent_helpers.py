"""Claude's helpers: who they are, what they may touch, how what they do reaches the chat."""
import json
from pathlib import Path

import pytest

from plak.agent import claude, helpers, runner
from plak.agent.translate import Translator
from plak.core.errors import PlakError
from plak.mcp import helper
from plak.mcp.stdio import ToolError
from test_core_support import *  # noqa: F403

OWN = {"name": "bass_player", "description": "When the bass has to be judged", "instructions": "You have played bass for thirty years."}


def test_personal_helpers_are_saved_replaced_and_given_back(home):
    assert [h["name"] for h in helpers.listing()] == list(helpers.BUILTIN)
    helpers.save(**OWN)
    helpers.save(**OWN | {"can": "make", "model": "haiku"})
    first = helpers.listing()[0]
    assert (first["name"], first["can"], first["model"], first["builtin"]) == ("bass_player", "make", "haiku", False) and len(helpers.own()) == 1
    assert helpers.save(**helpers.remove("bass_player"))["name"] == "bass_player"
    with pytest.raises(PlakError):
        helpers.remove("nobody")


@pytest.mark.parametrize("wrong", [{"name": "Bass Player"}, {"name": "fresh_ear"}, {"name": "x"}, {"can": "tools"}, {"can": "web"}, {"model": "gpt"},
                                   {"description": " "}, {"instructions": ""}, {"instructions": "x" * 5000}])
def test_a_personal_helper_cannot_ask_for_more(home, wrong):
    with pytest.raises(PlakError):
        helpers.save(**OWN | wrong)
    assert helpers.own() == []


def test_a_file_ruined_by_hand_gives_no_extra_hands(home):
    (home / "helpers.json").write_text(json.dumps([OWN | {"can": "tools", "model": ""}, "x", {"name": "a_b"}, OWN | {"can": "listen", "model": ""}]))
    assert [h["can"] for h in helpers.own()] == ["listen"]


def test_what_claude_receives(home):
    helpers.save(**OWN)
    claude.mcp_config("k", "prj_a", ["hi"], 4999, [])
    args = claude.command("claude", "opus", claude.agent_dir() / "mcp-k.json", None)
    file = Path(args[args.index("--agents") + 1])
    made = json.loads(file.read_text())
    assert set(made) == {"bass_player", *helpers.BUILTIN}
    for name, a in made.items():
        assert "Agent" not in a["tools"] and a["maxTurns"] <= 60, name
        if name == "researcher":
            assert a["tools"] == ["WebSearch", "WebFetch"] and "mcpServers" not in a
        else:
            env = a["mcpServers"][0]["desk"]["env"]
            assert a["tools"] == ["mcp__desk__*"] and env["PLAK_HELPER"] in helper.TOOLS and env["PLAK_CHAT_PROGETTO"] == "prj_a"
    assert OWN["instructions"] in made["bass_player"]["prompt"] and made["scout"]["model"] == claude.MODELS["sonnet"]
    assert args[args.index("--tools") + 1].split(",") == ["Agent", "WebSearch", "WebFetch"]
    claude.mcp_config("k", "prj_a", ["hi"], 4999, [], web=False)
    assert "researcher" not in json.loads(file.read_text())
    claude.forget("k")
    assert not file.exists()


def test_claude_never_writes_over_the_users_own(home):
    helpers.save(**OWN | {"name": "by_claude"}, author="claude")
    helpers.save(**OWN | {"name": "by_claude", "description": "Better"}, author="claude")
    helpers.save(**OWN)
    with pytest.raises(PlakError):
        helpers.save(**OWN | {"instructions": "Something else"}, author="claude")
    made = helpers.agents({}, True, {})
    assert "written by Claude for the user" in made["by_claude"]["prompt"] and "written by the user" in made["bass_player"]["prompt"]


def test_alone_or_only_when_asked():
    assert "helpers yours to start" in claude.system() and claude.news(claude.settings(True, True) | {"Interface": "English"}, None) == ""
    assert "Helpers: only when the user asks" in claude.news(claude.settings(True, auto=False), None)


def test_only_known_helpers_start(home):
    assert claude.unsafe({"tools": ["Task", "mcp__plak__get_status"], "agents": list(helpers.BUILTIN)}) == []
    assert claude.unsafe({"tools": ["Agent"], "agents": ["general-purpose"]}) == ["agent general-purpose"]


JOBS = "/api/jobs"


@pytest.mark.parametrize("mode", ["listen", "make", "tools"])
def test_the_users_song_is_never_changed(monkeypatch, mode):
    monkeypatch.setattr(helper, "MODE", mode)
    monkeypatch.setattr(helper, "_born", set())
    for method, path, body in [
        ("POST", "/api/projects/prj_a/ops", {"ops": []}), ("POST", "/api/projects/prj_a/undo", {}), ("DELETE", "/api/projects/prj_a", None), ("POST", "/api/projects", {}),
        ("POST", "/api/projects/prj_a/fork", {"move": True}), ("POST", "/api/projects/prj_a/fork/../ops", {}), ("POST", JOBS, {"type": "attrezzo.codice", "projectId": "prj_a", "params": {"applica": True}}),
        ("POST", JOBS, {"type": "attrezzo", "projectId": "prj_a", "params": {}}), ("POST", JOBS, {"type": "convert", "projectId": "prj_a"}), ("POST", JOBS, {"type": "remix"}),
        ("POST", "/api/disk/clean", None), ("DELETE", "/api/attrezzi/x", None), ("POST", "/api/saved/use", {"projectId": "prj_a"}), ("POST", "/api/ui/command", {}),
        ("POST", "/api/helpers", {}), ("POST", "/api/proposte", {}), ("PATCH", "/api/proposte/x", {}),
    ]:
        with pytest.raises(ToolError):
            helper.check(method, path, body)
    for method, path, body in [("GET", "/api/projects/prj_a", None), ("POST", "/api/projects/prj_a/listen", {}), ("POST", JOBS, {"type": "seam", "projectId": "prj_a"}),
                               ("POST", JOBS, {"type": "attrezzo.codice", "projectId": "prj_a", "params": {"applica": False}})]:
        helper.check(method, path, body)


def test_a_maker_changes_only_the_fork_it_made(monkeypatch):
    monkeypatch.setattr(helper, "MODE", "make")
    monkeypatch.setattr(helper, "_born", set())
    helper.check("POST", "/api/projects/prj_a/fork", {"name": "Darker", "move": False})
    helper.done("/api/projects/prj_a/fork", {"id": "prj_b"})
    helper.check("POST", "/api/projects/prj_b/ops", {"ops": []})
    helper.check("POST", JOBS, {"type": "convert", "projectId": "prj_b"})
    for body in ({"type": "convert", "projectId": "prj_a"}, {"type": "export", "projectId": "prj_b"}):
        with pytest.raises(ToolError):
            helper.check("POST", JOBS, body)
    with pytest.raises(ToolError):
        helper.check("DELETE", "/api/projects/prj_b", None)
    helper.done("/api/projects/prj_c/ops", {"id": "prj_c"})
    with pytest.raises(ToolError):
        helper.check("POST", "/api/projects/prj_c/ops", {})


def test_only_the_tool_builder_saves_tools(monkeypatch):
    for mode, fine in (("tools", True), ("make", False), ("listen", False)):
        monkeypatch.setattr(helper, "MODE", mode)
        assert helper.has("custom_tools") == (mode != "listen") and not helper.has("import_song") and not helper.has("ask_user")
        if fine:
            helper.check("POST", "/api/attrezzi", {"nome": "x"})
        else:
            with pytest.raises(ToolError):
                helper.check("POST", "/api/attrezzi", {"nome": "x"})
    monkeypatch.setattr(helper, "MODE", "")
    assert helper.has("import_song")
    helper.check("DELETE", "/api/projects/prj_a", None)      # the Claude in the chat keeps its own rules


def test_what_a_helper_does_stays_under_it():
    events = []
    t = Translator(events.append)

    def said(by, *blocks, kind="assistant"):
        t.feed({"type": kind, "parent_tool_use_id": by, "message": {"id": "m", "content": list(blocks)}})

    def call(id_, name, **given):
        return {"type": "tool_use", "id": id_, "name": name, "input": given}

    said(None, call("h1", "Agent", subagent_type="fresh_ear", description="Judge the drop", prompt="…"), call("h2", "Agent", subagent_type="variant_maker", description="Darker", prompt="…"))
    assert t.helping
    said("h1", call("a", "mcp__desk__listen_back"))
    said("h2", call("b", "mcp__desk__manage_forks", action="create"))
    said("h2", {"type": "tool_result", "tool_use_id": "b", "content": "Fork “Darker” (prj_bbbbbbbbbb), born from “Song” (prj_aaaaaaaaaa)."}, kind="user")
    said("h1", {"type": "tool_result", "tool_use_id": "a", "content": "no", "is_error": True}, kind="user")
    said("h1", {"type": "text", "text": "The drop is late."})
    said(None, {"type": "tool_result", "tool_use_id": "h1", "content": "[hand-back] wrapped"}, kind="user")
    assert t.helping
    said(None, {"type": "tool_result", "tool_use_id": "h2", "content": "boom", "is_error": True}, kind="user")
    assert not t.helping and t.created_project is None and t.text == ""       # a helper's fork doesn't move the chat, its words are not the answer
    one, two = runner._kept(t.tools)
    assert (one["helper"], one["label"], one["said"], one["ok"]) == ("fresh_ear", "Judge the drop", "The drop is late.", True)
    assert one["inside"][0]["ok"] is False and two["ok"] is False and two["said"] == "" and two["inside"][0]["made"] == "prj_bbbbbbbbbb"
    assert [e.get("by") for e in events] == [None, None, "h1", "h2", "h2", "h1", None, None] and "args" not in one["inside"][0]
    json.dumps([one, two])
