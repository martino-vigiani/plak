"""Gli attrezzi di serie: forma del file, prova propria, casi scomodi."""
import importlib.util
import inspect
from pathlib import Path

import numpy as np
import pytest

from plak.attrezzi import finto, recinto, scaffale
from plak.attrezzi.banco import SR, Banco
from plak.attrezzi.ospite import Ospite
from plak.core import assets
from plak.core.renderer import Renderer
from plak.core.store import Store, renders_dir

SERIE = Path(__file__).resolve().parents[1] / "plak" / "attrezzi" / "serie"
NOMI = sorted(f.stem for f in SERIE.glob("*.py") if f.name != "__init__.py")


def carica(nome):
    spec = importlib.util.spec_from_file_location(f"attrezzo_{nome}", SERIE / f"{nome}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture
def banco(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAK_HOME", str(tmp_path / "casa"))
    store = Store()
    p = store.create("Prova", bpm=120)
    b = Banco(Ospite(store, p.id), p.id)
    b.store = store
    return b


@pytest.mark.parametrize("nome", NOMI)
def test_forma(nome):
    modulo = carica(nome)
    riga = modulo.__doc__.strip().splitlines()[0]
    assert 10 < len(riga) <= 90, riga
    for chiave, voce in modulo.PARAMETERS.items():
        assert chiave.isidentifier() and isinstance(voce, tuple) and len(voce) in (2, 3), chiave
        assert isinstance(voce[0], (str, int, float, bool)) and isinstance(voce[1], str) and voce[1], chiave
    scheda = scaffale.leggi(nome)["parametri"]
    scaffale.valori(scheda, {k: v["valore"] for k, v in scheda.items()})      # the starting values are inside their own limits
    assert list(inspect.signature(modulo.run).parameters) == ["o", *modulo.PARAMETERS]
    assert set(getattr(modulo, "ALIASES", {}).values()) <= set(modulo.PARAMETERS)      # i nomi di prima portano a uno che c'è
    testo = (SERIE / f"{nome}.py").read_text()
    importati = {r.split()[1].split(".")[0] for r in testo.splitlines() if r.startswith(("import ", "from "))}
    assert importati <= {"numpy", "scipy", "difflib", "math", "re", "unicodedata", "plak"}, importati
    assert [r for r in testo.splitlines() if r.startswith("from plak")] in ([], ["from plak.core import lang"])   # nel recinto c'è solo quello


@pytest.mark.parametrize("nome", NOMI)
def test_prova_nel_recinto(nome, banco):
    """La prova di ognuno gira come in Plak: nel recinto, sul brano a 120 bpm (vuoto, se si fa le sue tracce)."""
    scheda = scaffale.leggi(nome)
    assert scheda["serie"]
    with finto.progetto(banco.store, vuoto=scaffale.da_vuoto(scheda["codice"])) as pid:
        recinto.esegui(scheda["codice"], "prova", {}, Ospite(banco.store, pid))


@pytest.mark.parametrize("nome", NOMI)
def test_brano_finto(nome, banco):
    """Coi valori iniziali sul brano finto (voce con parole, batteria, basso, una traccia a note): testo breve o rifiuto chiaro."""
    modulo = carica(nome)
    with finto.progetto(banco.store) as pid:
        codice = (SERIE / f"{nome}.py").read_text()
        try:
            testo = recinto.esegui(codice, "esegui", _valori(modulo, banco), Ospite(banco.store, pid))["testo"]
        except recinto.AttrezzoError as e:
            assert "ValueError" in str(e) or "No track" in str(e), f"{e} {e.detail}"
        else:
            assert 10 < len(testo) < 2500, testo


def _valori(modulo, banco):
    """I valori iniziali; dove un attrezzo vuole per forza un punto o un testo, uno plausibile."""
    valori = {k: v for k, (v, *_) in modulo.PARAMETERS.items()}
    for chiave, finto in (("at", "bar 3"), ("duration", "10"), ("other", "Prova")):
        if valori.get(chiave) == "":
            valori[chiave] = finto
    return valori


def _spiega(modulo, banco):
    """Con ciò che c'è deve rispondere, o dire a parole cosa fare: mai rompersi."""
    try:
        testo = modulo.run(banco, **_valori(modulo, banco))
    except Exception as e:
        assert type(e).__name__ in ("ValueError", "ToolError", "PlakError") and len(str(e)) > 15, repr(e)
    else:
        assert isinstance(testo, str) and testo


@pytest.mark.parametrize("nome", NOMI)
def test_progetto_vuoto(nome, banco):
    _spiega(carica(nome), banco)


@pytest.mark.parametrize("nome", NOMI)
def test_traccia_muta_e_breve(nome, banco):
    """Voce senza suono né parole, senza beats, più corta di una battuta."""
    banco.nuova_traccia("Voce", np.zeros((SR, 2), np.float32), ruolo="vocals")
    _spiega(carica(nome), banco)


def test_parole_note(banco):
    """Cercare per parole: la frase si stacca e l'eco va sull'ultima parola del verso."""
    with finto.progetto(banco.store) as pid:
        b = Banco(Ospite(banco.store, pid), pid)
        voce = b.traccia("voce")["id"]
        testo = carica("word_echo").run(b, "bar 3", "", "1/4", 3, 0.6, "voce")
        assert "“fermo”" in testo and "repeats every 0.50" in testo, testo
        testo = carica("isolate_phrase").run(b, "adesso sale il coro", "", "", "voce", True)
        assert "“adesso sale il coro”" in testo, testo
        nuova = next(t for t in b.tracce() if t["name"].startswith("Frase"))
        inizio, lunga = nuova["clips"][0]["start"], nuova["clips"][0]["duration"]
        assert abs(inizio - 8.0) < 0.15 and abs(lunga - 2.95) < 0.3, (inizio, lunga)
        assert np.abs(b.audio(voce, 8.2, 10.6)).max() < 1e-3 and np.abs(b.audio(nuova["id"], 8.1, 10.6)).max() > 0.1
        assert "in the middle of" in carica("find_cut_points").run(b, "bar 3", 5) or "voice" in carica("find_cut_points").run(b, "", 5)


def test_tracce_a_note(banco):
    """Sul brano finto (tastiera a note): stutter la zittisce e mette il suono a parte, la durata sposta note e parole."""
    def resa(spec, source, low):        # al posto degli strumenti: un suono qualsiasi, abbastanza lungo
        suono = (0.1 * np.sin(np.arange(16 * SR) * 0.03)).astype(np.float32)
        assets.write_asset(renders_dir(), spec.asset_id, np.stack([suono, suono], 1))

    banco.store.renderer = Renderer(banco.store, run=resa)
    with finto.progetto(banco.store) as pid:
        banco.store.renderer.wait(pid, 30)
        b = Banco(Ospite(banco.store, pid), pid)
        assert "Tastiera" in carica("stutter_repeat").run(b, "bar 5", "1/8", 4, "all")
        tastiera = b.traccia("Tastiera")
        assert min(q["value"] for q in tastiera["automation"]["gainDb"]) <= -99
        assert any(t["name"] == "Stutter" and abs(t["clips"][0]["start"] - 7.0) < 0.01 for t in b.tracce())
        testo = carica("fit_duration").run(b, "12", False)
        assert abs(b.progetto["duration"] - 12) < 0.1, (testo, b.progetto["duration"])
        attacchi = [c["start"] + n["start"] for c in b.traccia("Tastiera")["clips"] for n in c["notes"]]
        assert len(attacchi) == 18 and {round(s / 2) for s in attacchi} == set(range(6)), attacchi    # un accordo a battuta
        assert max(abs(s - 2 * round(s / 2)) for s in attacchi) < 0.02, attacchi
        assert len(b.progetto["downbeats"]) == 6 and b.parole()[-1]["end"] <= 12.1
    banco.store.renderer.close()
