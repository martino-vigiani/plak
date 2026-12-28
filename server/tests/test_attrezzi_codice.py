"""I programmini al volo: si provano su una copia, e solo se lo si chiede toccano il progetto."""
from types import SimpleNamespace

import numpy as np
import pytest

from plak.attrezzi import finto, recinto
from plak.attrezzi.banco import innesta
from plak.attrezzi.handlers import codice_job
from plak.core.draft import draft
from plak.core.jobs import JobError
from plak.core.store import HIDDEN
from plak.core import paths
from plak.music import lyrics
from test_core_support import home, store  # noqa: F401


@pytest.fixture
def brano(store):  # noqa: F811
    with finto.progetto(store) as pid:
        yield pid


def corri(store, pid, codice, **altro):  # noqa: F811
    ctx = SimpleNamespace(store=store, project_id=pid, progress=lambda *_: None, check=lambda: None, cancelled=lambda: False)
    return codice_job(ctx, codice, **altro)


def test_ultima_riga_copia_e_applica(store, brano):  # noqa: F811
    prima = store.get_json(brano)
    fatto = corri(store, brano, "x = o.livello('batteria', 0, 4)\nprint('misurato')\n{'db': x, 'n': len(o.tracce()), 'v': np.arange(3)}")
    assert '"n": 4' in fatto["testo"] and "[0, 1, 2]" in fatto["testo"] and "misurato" in fatto["stampe"] and fatto["passi"] == 0
    codice = "o.applica([{'op':'track.update','trackId':'Batteria','patch':{'gainDb':-9}}], 'Batteria giù')\no.traccia('batteria')['gainDb']"
    fatto = corri(store, brano, codice)
    assert fatto == {"testo": "-9", "stampe": "", "passi": 1, "applicato": False} or fatto["testo"].startswith("-9")
    assert store.get_json(brano) == prima
    assert len([p for p in paths.projects_dir().iterdir() if p.name.startswith(HIDDEN) and p.name != brano]) == 0
    assert corri(store, brano, codice, applica=True)["applicato"]
    assert next(t for t in store.get(brano).tracks if t.name == "Batteria").gain_db == -9


def test_errore_a_meta_rimette_a_posto(store, brano):  # noqa: F811
    prima = [t.gain_db for t in store.get(brano).tracks]
    with pytest.raises(JobError, match="riga 2.*tornato com'era"):
        corri(store, brano, "o.applica([{'op':'track.update','trackId':'Basso','patch':{'gainDb':-20}}], 'giù')\n1/0", applica=True)
    assert [t.gain_db for t in store.get(brano).tracks] == prima
    with pytest.raises(JobError, match="Il programma si è fermato"):
        corri(store, brano, "import requests")


def test_intona_e_curva(store, brano):  # noqa: F811
    fatto = corri(store, brano, "v = o.audio('Voce' and o.traccia('voce')['id'], 0, 2)\ns = o.intona(v, 12, 0.5)\nop = o.curva('Basso', [(4, -30), (6, -30)])\no.applica([op], 'giù')\n[len(v), len(s), o.livello(o.traccia('basso')['id'], 4.2, 5.8) < -40, o.livello(o.traccia('basso')['id'], 8, 10) > -40]")
    assert fatto["testo"] == "[96000, 48000, true, true]"


def test_innesta_lascia_il_resto():
    vecchi = [{"time": 0.0, "value": 0.0}, {"time": 10.0, "value": -10.0}]
    curva = innesta(vecchi, [{"time": 4.0, "value": -50.0}, {"time": 6.0, "value": -50.0}], 0.0)
    vale = lambda t: np.interp(t, [p["time"] for p in curva], [p["value"] for p in curva])
    assert vale(2) == pytest.approx(-2, abs=0.05) and vale(5) == -50 and vale(8) == pytest.approx(-8, abs=0.05)
    assert innesta([], [{"time": 0.0, "value": -5.0}, {"time": 1.0, "value": -5.0}], -1.0)[-1]["value"] == -1.0


def test_brutta_copia_di_prima(store, brano):  # noqa: F811
    r = store.get(brano).revision
    store.apply(brano, [{"op": "project.update", "patch": {"name": "Dopo"}}], label="x")
    with draft(store, brano, r) as pid:
        assert store.get(pid).name != "Dopo"
    with draft(store, brano) as pid:
        assert store.get(pid).name == "Dopo"


def test_frase_e_ascolta(store, brano, monkeypatch):  # noqa: F811
    inizi = [2.5, 3.8]       # da dove comincia ciò che si fa ascoltare: `frase` parte 1,5 s prima delle parole

    def finge(audio, language="", hint="", progress=None, cancelled=None):
        zero = inizi.pop(0)
        dette = [w for v in lyrics.sheet(store.get(brano)) for w in v["words"] if v["text"] == finto.VERSI[1]]
        return {"language": "it", "words": [{"text": w["text"], "start": w["start"] - zero, "end": w["end"] - zero, "sure": 0.9} for w in dette], "lines": []}

    monkeypatch.setattr(lyrics, "exact", lambda audio, *a: finge(audio)["words"])
    fatto = corri(store, brano, "f = o.frase('il tempo')\n[f['text'], round(f['start'], 2), f['exact']]")
    assert fatto["testo"] == '["il tempo", 4.0, true]'
    fatto = corri(store, brano, "' '.join(w['text'] for w in o.ascolta(3.8, 7.2))")
    assert fatto["testo"] == finto.VERSI[1]
    assert recinto.FORME.keys() == set(recinto.Ospite.RICHIESTE)
