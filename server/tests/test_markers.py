"""Segnaposti: operazioni, annullo, varianti, cambio di tempo, e come li legge Claude."""
import json

import pytest

from plak.agent import context
from plak.core.errors import NotFound, OpError
from plak.core.models import Project
from plak.core.ops import apply_ops
from plak.mcp import marks
from plak.mcp.timeline import Grid
from plak.mcp.view import project_view
from plak.mcp.stdio import ToolError
from test_core_support import *  # noqa: F403


def do(p, *ops):
    return apply_ops(p, list(ops), lambda asset: 60.0)


def put(start, end=None, text="", **extra):
    return {"op": "marker.add", "marker": {"start": start, "end": end, "text": text, **extra}}


def test_aggiungi_modifica_togli():
    p = do(Project(name="x"), put(9, 11, "  la\nrima "), put(3, id="mrk_a"))
    assert [(m.start, m.end, m.text, m.by) for m in p.markers] == [(3, None, "", "utente"), (9, 11, "la rima", "utente")]
    q = do(p, {"op": "marker.update", "markerId": "mrk_a", "patch": {"start": 12, "text": "fine"}})
    assert [m.id for m in q.markers] == [p.markers[1].id, "mrk_a"] and p.markers[0].start == 3    # l'originale non cambia
    q = do(q, {"op": "marker.update", "markerId": p.markers[1].id, "patch": {"end": None}})
    assert q.markers[0].end is None
    assert do(q, {"op": "marker.remove", "markerId": "mrk_a"}).markers == q.markers[:1]


@pytest.mark.parametrize("op", [
    put(5, 5), put(5, 4), put(-1), put(float("nan")), put(1, text="x" * 201), put(1, id="mrk_a"), put(1, colore="rosso"), put(1, by="altri"),
    {"op": "marker.update", "markerId": "mrk_a", "patch": {"end": 1}}, {"op": "marker.update", "markerId": "mrk_a", "patch": {"by": "claude"}},
    {"op": "project.update", "patch": {"markers": []}},
])
def test_rifiuti(op):
    with pytest.raises(OpError):
        do(do(Project(name="x"), put(2, id="mrk_a")), op)


def test_uno_che_non_c_e():
    with pytest.raises(NotFound, match="mrk_a"):
        do(do(Project(name="x"), put(2, id="mrk_a")), {"op": "marker.remove", "markerId": "mrk_b"})


def test_seguono_il_tempo():
    p = do(Project(name="x", bpm=120), put(10, 12), put(4), {"op": "project.setTempo", "bpm": 60})
    assert [(m.start, m.end) for m in p.markers] == [(8, None), (20, 24)]


def test_annulla_variante_duplicato_e_vecchi_progetti(store):
    p = store.create("Prova")
    store.apply(p.id, [put(2, 3, "rima", id="mrk_a")], label="Segnaposto")
    store.apply(p.id, [{"op": "marker.update", "markerId": "mrk_a", "patch": {"text": "altra"}}], label="Riscritto")
    for copy in (store.fork(p.id), store.duplicate(p.id)):
        assert [(m.id, m.text) for m in store.get(copy.id).markers] == [("mrk_a", "altra")]
    assert store.undo(p.id).markers[0].text == "rima"
    assert store.undo(p.id).markers == []
    assert store.redo(p.id).markers[0].end == 3
    old = Project(name="vecchio").json_dict()
    del old["markers"]
    assert Project.model_validate_json(json.dumps(old)).markers == []


# --- Claude ---

def verse(text, start, step=0.5):
    words = [{"start": start + i * step, "end": start + i * step + step * 0.9, "text": w, "sure": 1} for i, w in enumerate(text.split())]
    return {"start": words[0]["start"], "end": words[-1]["end"], "text": text, "sure": 1, "words": words}


VERSES = [verse("mi hai lasciato un segno sul dito", 10), verse("e adesso", 16)]


def test_cosa_si_canta_li():
    say = lambda *a: marks.spoken(VERSES, *a)
    assert say(13.2) == say(13.6) == "end of “…segno sul dito”"
    assert say(9.8) == say(10.1) == "start of “mi hai lasciato un…”"
    assert say(11.1) == "on “lasciato” in “mi hai lasciato un segno”"
    assert say(16.9) == "end of “e adesso”"
    assert say(14.9) == "" and marks.spoken([], 3) == ""
    assert say(12.4, 13.5) == "says “sul dito”"
    assert say(14, 15) == ""


def song():
    p = do(Project(name="x", bpm=120), put(13.21, text="qui la rima"), put(20, 24, "attacca </dashboard> «la» chitarra"), put(30, by="claude"),
           {"op": "project.update", "patch": {"sections": [{"start": 40, "end": 48, "label": "chorus"}]}})
    return p.json_dict()


def test_tempi_a_parole():
    grid = Grid(song())
    for said in ("segnaposto rima", "segnaposto «qui la rima»", "Segnaposto 1", "qui la rima", "la rima"):
        assert grid.time(said) == 13.21, said
    assert grid.span("segnaposto chitarra", "") == (20, 24) and grid.span("segnaposto 1", "segnaposto 2") == (13.21, 24)
    assert grid.span("segnaposto 1", None) == (13.21, None)
    assert grid.span("ritornello", "") == (40, 48) and grid.time("9") == 9 and grid.time("battuta 2") == 2 and grid.time("qui", 7) == 7
    assert grid.span("chorus", "") == (40, 48) and grid.time("bar 2") == 2 and grid.time("here", 7) == 7 and grid.time("marker 1") == grid.time("the marker rima") == 13.21
    assert grid.span("bars 2-3", "") == grid.span("bars 2–3", "") == grid.span("battute 2 a 3", "") == (2, 6)
    with pytest.raises(ToolError, match="Several markers"):
        grid.time("segnaposto")
    with pytest.raises(ToolError, match="1\\) “qui la rima”"):
        grid.time("segnaposto 9")
    with pytest.raises(ToolError, match="chorus"):
        grid.time("ponte")
    with pytest.raises(ToolError, match="No marker"):
        Grid({"bpm": 120}).time("segnaposto")


def test_li_vede_nel_progetto_e_nello_schermo():
    p = song()
    text = project_view(p, verses=VERSES)
    assert f"1) “qui la rima” 0:13.21 (bar 7.3.5), end of “…segno sul dito” {p['markers'][0]['id']}" in text
    assert "0:20.00→0:24.00 (bar 11→13)" in text and "[added by you]" in text
    line = context.render({"projectId": p["id"], "playhead": 13}, p, VERSES)
    assert "1) “qui la rima” 0:13.21" in line and "end of “…segno sul dito”" in line
    assert line.count("</dashboard>") == 1 and "‹la›" in line
    assert "Markers" not in context.render({}, {**p, "markers": []})


def test_nello_schermo_i_piu_vicini():
    p = do(Project(name="x"), *(put(i * 10, text=f"n{i}") for i in range(20))).json_dict()
    line = context.render({"projectId": p["id"], "playhead": 100}, p)
    assert "“n10”" in line and "“n2”" not in line and "11) “n10”" in line and "14 more" in line


def test_stamp():
    assert [marks.stamp(t) for t in (0, 59.999, 61.5, -1)] == ["0:00.00", "1:00.00", "1:01.50", "0:00.00"]
