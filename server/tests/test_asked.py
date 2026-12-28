"""La richiesta fissata e controllata, e i lavori che uniscono due brani: di punta a punta sul progetto."""
from types import SimpleNamespace

import numpy as np
import pytest

from plak.core import mixdown
from plak.core.jobs import JobError
from plak.music import lyrics
from plak.remix import asked, moves
from test_blend import by, ear, rms, sung, two  # noqa: F401
from test_core_support import home, store  # noqa: F401


def go(fn, store, pid, **params):  # noqa: F811
    ctx = SimpleNamespace(store=store, project_id=pid, progress=lambda *_: None, check=lambda: None, cancelled=lambda: False)
    return fn(ctx, **params)


def test_attese_scritte_male():
    for bad, why in (([], "da 1 a"), ([{"tipo": "boh"}], "`tipo`"), ([{"tipo": "segue", "prima": "x"}], "manca poi"), ([{"tipo": "si_sente", "testo": "x", "db": 3}], "db"),
                     ([{"tipo": "livello", "cosa": "x", "da": 0, "a": 1, "come": "forte"}], "cresce")):
        with pytest.raises(asked.AskedError, match=why):
            asked.valid(bad)


def test_attese_scritte_in_inglese(monkeypatch):
    english = [{"type": "follows", "after": "tutti che", "then": "escort", "within": 1}, {"type": "not_heard", "text": "x", "start": 4, "end": 9},
               {"type": "level", "what": "Uno", "from": 8, "to": 16, "how": "falls", "at_least": 3}, {"type": "together", "one": "Uno", "other": "Due", "start": 9, "end": 14},
               {"type": "same", "tracks": "Voce"}, {"type": "unchanged"}, {"type": "code", "text": "x", "code": "True"}]
    italian = [{"tipo": "segue", "prima": "tutti che", "poi": "escort", "entro": 1}, {"tipo": "non_si_sente", "testo": "x", "da": 4, "a": 9},
               {"tipo": "livello", "cosa": "Uno", "da": 8, "a": 16, "come": "cala", "almeno": 3}, {"tipo": "insieme", "uno": "Uno", "altro": "Due", "da": 9, "a": 14},
               {"tipo": "uguale", "tracce": "Voce"}, {"tipo": "uguale"}, {"tipo": "codice", "testo": "x", "codice": "True"}]
    assert asked.valid(english) == italian and asked.valid([{"type": "follows", "first": "a", "then": "b"}]) == [{"tipo": "segue", "prima": "a", "poi": "b"}]
    monkeypatch.setenv("PLAK_LANG", "en")
    for bad, why in (([], "Between 1 and"), ([{"type": "boh"}], "one of follows, heard, not_heard, level, together, same, code"), ([{"type": "follows", "after": "x"}], "missing then"),
                     ([{"type": "heard", "text": "x", "db": 3}], "unknown db"), ([{"type": "level", "what": "x", "start": 0, "end": 1, "how": "loud"}], "rises, falls, silent")):
        with pytest.raises(asked.AskedError, match=why):
            asked.valid(bad)
    assert asked.tell(italian[2]) == "Uno falls from 8 to 16" and asked.tell(italian[5]) == "stays as it was: everything"


def test_richiesta_con_le_azioni_in_inglese(store, two):  # noqa: F811
    seen = go(moves.check_job, store, two.p.id, action="set", request="keep it", expects=[{"type": "same", "start": 0, "end": 4, "tracks": "everything"}])
    assert seen["action"] == "fissa" and seen["ok"]
    seen = go(moves.check_job, store, two.p.id, action="check")
    assert seen["action"] == "controlla" and seen["ok"], seen["rows"]


def test_dissolvenza_dalla_richiesta_al_controllo(store, two):  # noqa: F811
    pid = two.p.id
    wants = [{"tipo": "livello", "cosa": "Uno", "da": 8, "a": 16, "come": "cala"}, {"tipo": "livello", "cosa": "Due", "da": 8, "a": 16, "come": "cresce"},
             {"tipo": "insieme", "uno": "Melodia · Uno", "altro": "Melodia · Due", "da": 9.5, "a": 14.5}, {"tipo": "livello", "cosa": "Uno", "da": 17, "a": 30, "come": "tace"},
             {"tipo": "uguale", "tracce": "Voce · Uno"}, {"tipo": "codice", "testo": "quattro basi", "codice": "len(o.tracce()) == 5"}]
    seen = go(moves.check_job, store, pid, action="fissa", request="sciogli  Uno in Due", expects=wants)
    assert [r["ok"] for r in seen["rows"]] == [False, False, True, False, True, True] and seen["request"] == "sciogli Uno in Due"
    made = go(moves.dissolve_job, store, pid, first="Uno", second="Due", start=8, full=16)
    assert made["together"] >= 2 and not made["again"]
    seen = go(moves.check_job, store, pid)
    assert seen["ok"], seen["rows"]
    once = [rms(store.get(pid), [by(store.get(pid), "Melodia · Uno").id], t, t + 0.5) for t in (9, 12, 14)]
    again = go(moves.dissolve_job, store, pid, first="Uno", second="Due", start=8, full=16)      # rifatta non si somma a quella di prima
    assert again["again"] and [rms(store.get(pid), [by(store.get(pid), "Melodia · Uno").id], t, t + 0.5) for t in (9, 12, 14)] == pytest.approx(once, abs=0.05)
    with pytest.raises(Exception, match="dentro al brano"):
        go(moves.dissolve_job, store, pid, first="Uno", second="Due", start=8, full=90)
    assert len(store.get(pid).tracks[0].automation["gainDb"]) > 2       # la richiesta sbagliata non toglie quella buona
    store.apply(pid, [{"op": "track.update", "trackId": by(store.get(pid), "Voce · Uno").id, "patch": {"gainDb": -6}}], label="x")
    seen = go(moves.check_job, store, pid)
    assert [r["text"] for r in seen["rows"] if not r["ok"]] == ["resta com'era: Voce · Uno"]


def test_la_variante_eredita_la_richiesta(store, two):  # noqa: F811
    go(moves.check_job, store, two.p.id, action="fissa", request="x", expects=[{"tipo": "uguale", "da": 0, "a": 4}])
    fork = store.fork(two.p.id)
    assert asked.load(store, fork.id)["request"] == "x" and go(moves.check_job, store, fork.id)["ok"]
    from plak.agent import context
    assert "“x”" in context.asked(fork.id) and "all expectations were met (1)" in context.asked(fork.id) and context.asked(None) == ""
    with pytest.raises(JobError, match="fissa"):
        go(moves.check_job, store, store.create("Vuoto").id)


def test_aggancio_dalla_richiesta_al_controllo(store, sung, monkeypatch):  # noqa: F811
    b, listen = sung
    monkeypatch.setattr(lyrics, "recognise", listen)
    pid = b.p.id
    wants = [{"tipo": "segue", "prima": "tutti che", "poi": "escort trappando"}, {"tipo": "non_si_sente", "testo": "la tua tipa", "da": 4, "a": 9}, {"tipo": "si_sente", "testo": "come pablo"}]
    seen = go(moves.check_job, store, pid, action="fissa", request="dopo tutti che attacca escort", expects=wants)
    assert not seen["rows"][0]["ok"] and "esco" in seen["rows"][0]["saw"]
    before = store.get(pid).revision
    made = go(moves.join_job, store, pid, first="tutti che", then="escort trappando")
    assert made["applied"] and store.get(pid).revision == before + 1
    seen = go(moves.check_job, store, pid)
    assert seen["ok"], seen["rows"]
    # un aggancio che riascoltato non si capisce non arriva sul progetto
    monkeypatch.setattr("plak.remix.joined.check", lambda *a, **k: {"ok": False, "heard": "boh", "why": "non si capisce", "gap": None})
    made = go(moves.join_job, store, pid, first="non dico", then="come pablo")
    assert not made["applied"] and store.get(pid).revision == before + 1
    assert np.isfinite(mixdown.render(store.get(pid), 0, 5)).all()
