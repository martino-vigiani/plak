"""Catalogo e ricerca: non servono le librerie installate."""
from __future__ import annotations

import numpy as np
import pytest

from plak.instruments import catalog
from plak.instruments.elenco import TABELLA
from plak.instruments.organo import REGISTRAZIONI
from plak.instruments.suoni import CORDE, PATCH

FAMIGLIE = {"Tastiere", "Organi", "Archi", "Fiati", "Ottoni", "Chitarre", "Bassi", "Percussioni", "Batterie", "Voci", "Synth", "Dal mondo"}


@pytest.fixture
def vuoto(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    monkeypatch.delenv("PLAK_INSTRUMENTS", raising=False)


@pytest.fixture
def tutto(vuoto, monkeypatch):
    """Finge installati i file: la ricerca si prova sull'elenco intero, senza campioni."""
    veri = catalog._tabella()
    pieni = {k: catalog.Strumento(s.info.model_copy(update={"low": s.info.low or 36, "high": s.info.high or 96}), s.motore, s.dove, s.gm, s.kit) for k, s in veri.items()}
    monkeypatch.setattr(catalog, "_estesi", lambda *_: (pieni, frozenset(pieni)))
    catalog._indice.cache_clear()
    yield
    catalog._indice.cache_clear()


def test_tabella_coerente():
    righe = [r for r in TABELLA if not isinstance(r, str)]
    tutti = catalog._tabella()
    assert len(righe) == len(tutti) > 180  # nessun id doppio
    assert {s.info.family for s in tutti.values()} == FAMIGLIE
    assert len({s.info.name for s in tutti.values()}) == len(tutti)
    for sid, s in tutti.items():
        assert 0 <= s.info.low <= s.info.high <= 127, sid
        assert s.motore in "pogsct" and 1 <= s.info.quality <= 3
        if s.motore == "s":
            assert s.dove[0] in PATCH, sid
        if s.motore == "c":
            assert s.dove[0] in CORDE, sid
        if s.motore == "o":
            assert s.dove[0] in REGISTRAZIONI, sid
        for k, p in s.info.params.items():
            assert p["default"] in p["options"] if "options" in p else p["min"] <= p["default"] <= p["max"], (sid, k)


def test_id_del_contratto():
    s = catalog.get("organ.church.plenum")
    assert s.name == "Organo a canne, pieno" and s.family == "Organi" and "chiesa" in s.params and "registrazione" in s.params
    with pytest.raises(KeyError):
        catalog.get("non.esiste")


def test_senza_librerie_restano_i_sintetici(vuoto):
    ids = {i.id for i in catalog.list_instruments()}
    assert "bass.808" in ids and "piano.grand" not in ids
    assert not catalog.installato("piano.grand")


@pytest.mark.parametrize("testo,atteso", [
    ("organo da chiesa", "organ.church.plenum"), ("church organ", "organ.church.plenum"), ("pipe organ", "organ.church.plenum"), ("orgno da chiesa", "organ.church.plenum"),
    ("pianoforte", "piano.grand"), ("paino", "piano.grand"), ("violoncelo", "strings.cello"), ("chitara classica", "guitar.classical"), ("sitar", "world.sitar"),
    ("koto giapponese", "world.koto"), ("handpan", "world.hang"), ("tamburo giapponese", "world.taiko"), ("batteria trap", "drums.trap"), ("basso 808", "bass.808"),
    ("duduk", "world.duduk"), ("coro", "choir.ah"), ("tromba con sordina", "brass.trumpet.muted"), ("Fisarmonica", "accordion.button"), ("thumb piano", "world.kalimba"),
    ("lo-fi drums", "drums.lofi"), ("sassofono", "winds.sax.alto"), ("tabla", "world.tabla"), ("archi", "strings.ensemble"), ("un suono di arpa", "strings.harp"),
    ("violin", "strings.violin"), ("grand piano", "piano.grand"), ("French horn", "brass.horn"), ("corno francese", "brass.horn"), ("winds", "winds.ensemble"), ("church bell", "perc.churchbell"),
])
def test_ricerca(tutto, testo, atteso):
    assert catalog.search(testo)[0].id == atteso


def test_the_language_is_looked_up_at_every_call(tutto, monkeypatch):
    """The caches hold English: the same search gives the names of whoever is asking."""
    for language, name, family, label in (("en", "Pipe organ, full", "Organs", "Registration"), ("it", "Organo a canne, pieno", "Organi", "Registrazione"),
                                          ("en", "Pipe organ, full", "Organs", "Registration")):
        monkeypatch.setenv("PLAK_LANG", language)
        found = catalog.search("organo da chiesa")[0]
        assert found == catalog.get("organ.church.plenum") and found in catalog.list_instruments()
        assert (found.name, found.family, found.family_name, found.params["registrazione"]["label"]) == (name, "Organi", family, label)
        assert found.english_name == "Pipe organ, full" and {"organo a canne, pieno", "pipe organ, full"} <= set(found.tags)


def test_ricerca_senza_senso(tutto):
    assert catalog.search("qwxzk") == []


def test_mappa_batterie():
    assert catalog.DRUM_MAP[36] == "Cassa" and catalog.DRUM_MAP[38] == "Rullante"
    assert "chiuso" in catalog.DRUM_MAP[42] and "aperto" in catalog.DRUM_MAP[46]


def test_ciclo_di_una_canna_si_salda():
    """La fine del ciclo ricampionato cadeva fuori fase fino a qualche frame: a ogni giro si sentiva uno scatto."""
    from plak.instruments.organo import pareggia, rifinisci_ciclo, spiana

    t = np.arange(48_000 * 3) / 48_000
    canna = np.stack([np.sin(2 * np.pi * 480 * t) + .3 * np.sin(2 * np.pi * 1440 * t)] * 2, 1).astype(np.float32)
    ls, le = rifinisci_ciclo(canna, 48_000, 48_000 + 100 * 700 + 4)       # 4 frame oltre il periodo di 100
    assert (ls, le) == (48_000, 48_000 + 100 * 700)
    assert np.abs(canna[le - 64:le] - canna[ls - 64:ls]).max() < 1e-3
    # un vuoto lento di 6 dB nel ciclo tornerebbe come un tremolo: si riempie quasi tutto
    dip = 1 - .5 * np.exp(-((t - 1.8) / .12) ** 2)
    piana, _ = spiana((canna * dip[:, None]).astype(np.float32), ls, le)
    level = [20 * np.log10(np.sqrt((piana[int(a * 48000):int(a * 48000) + 2400] ** 2).mean())) for a in (1.2, 1.8, 2.3)]
    assert max(level) - min(level) < 3
    # una canna 10 dB sotto le vicine si riavvicina, le altre restano dov'erano
    g = pareggia({k: -30.0 - (10 if k == 48 else 0) for k in range(36, 61)})
    assert g[48] > 1.8 and abs(g[40] - 1) < .12


def test_si_cerca_per_famiglia_in_due_lingue():
    from plak.mcp.instruments import in_family

    for wanted, family in (("organs", "Organi"), ("strings", "Archi"), ("archi", "Archi"), ("drums", "Batterie"), ("bass", "Bassi"), ("Bassi", "Bassi"), ("choir", "Voci"),
                           ("Drum kits", "Batterie"), ("percussion", "Percussioni"), ("world", "Dal mondo"), ("keys", "Tastiere"), ("brass", "Ottoni")):
        assert [f for f in sorted(FAMIGLIE) if in_family({"family": f}, wanted)] == [family], wanted
