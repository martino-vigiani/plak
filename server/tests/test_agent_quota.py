"""Le quote di Claude: si leggono dagli eventi, e la parte di un brano si stima dal suo consumo."""
import json
import time

import pytest

from plak.agent import quota
from test_core_support import home  # noqa: F401


def limits(five=0.36, week=0.15, left=3600, **more):
    windows = {"five_hour": {"utilization": five, "resetsAt": time.time() + left}, "seven_day": {"utilization": week, "resetsAt": time.time() + 86400}, **more}
    return {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {k: v for k, v in windows.items() if v}, "usageScopes": {"others": {"x": {"utilization": 0.9}}}}}


def said(key="m1", model="claude-opus-5-6", out=100_000):
    return {"type": "assistant", "message": {"id": key, "model": model, "usage": {"input_tokens": 0, "output_tokens": out}}}


def test_quote_e_parte_del_brano(home):  # noqa: F811
    assert quota.read({"prj_a"}) == {"at": None, "windows": []}
    m = quota.Meter()
    assert m.event(limits()) and not m.event(said(out=5)) and not m.event(said())       # lo stesso messaggio che cresce conta una volta
    assert m.spent == pytest.approx(2.5)
    quota.note(m)
    assert [w["here"] for w in quota.read({"prj_a"})["windows"]] == [0, 0]
    quota.note(m, "prj_a", closed=True)
    five, week = quota.read({"prj_a", "prj_variante"})["windows"]
    assert (five["id"], five["used"], five["here"]) == ("five_hour", 36, 0.3) and (week["used"], week["here"]) == (15, 0.09)
    assert [w["here"] for w in quota.read({"prj_b"})["windows"]] == [0, 0]


def test_conto_senza_le_cinque_ore_e_finestra_ripartita(home, monkeypatch):  # noqa: F811
    m = quota.Meter()
    m.event(limits(five_hour=None, seven_day_opus={"utilization": 0.9, "resetsAt": 1}))
    quota.note(m, "prj_a", closed=True)
    assert [w["id"] for w in quota.read(set())["windows"]] == ["seven_day"]
    m.event(limits(left=-5))
    quota.note(m)
    assert quota.read(set())["windows"][0] == {"id": "five_hour", "used": 0, "here": 0, "resetsAt": None}
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/x/altro")     # un altro conto non eredita le quote di questo
    assert quota.read(set())["windows"] == []


def test_la_prima_volta_si_leggono_i_registri(home):  # noqa: F811
    from plak.agent import trace

    d = trace.folder() / "2026-12-27_21.00.00.000_prj_a"
    d.mkdir(parents=True)
    (d / "richiesta.json").write_text(json.dumps({"time": time.time() - 60, "projectId": "prj_a"}))
    (d / "eventi.jsonl").write_text("\n".join(json.dumps(e) for e in (limits(), said())))
    assert quota.read({"prj_a"})["windows"][0]["here"] == 0.3
