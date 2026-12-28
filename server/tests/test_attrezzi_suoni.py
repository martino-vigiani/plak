"""I suoni calcolati: intonati, a tempo, al volume giusto, e usabili da dentro il recinto."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plak/attrezzi"))
import suoni  # noqa: E402
from test_attrezzi_codice import brano, corri, home, store  # noqa: E402, F401

SR = 48_000


class Finto:
    project = {"duration": 40.0, "bpm": 120, "timeSignature": [4, 4], "key": "A minor",
                "chords": [{"start": i * 2.0, "end": i * 2.0 + 2, "name": n} for i, n in enumerate(["Am", "F", "C", "G", "E7"] * 4)]}

    def beats(self):
        return np.arange(0, 40, 0.5)

    def seconds(self, q):
        return (int(q.split()[1]) - 1) * 2.0

    def bar(self, t):
        return str(int(t / 2) + 1)


def intonazione(x, da, a):
    y = x[int(da * SR):int(a * SR)].mean(1)
    s = np.abs(np.fft.rfft(y * np.hanning(len(y)), 1 << 19))
    f = np.fft.rfftfreq(1 << 19, 1 / SR)
    prod = np.interp(f, f, s) * np.interp(f * 2, f, s) * np.interp(f * 3, f, s)
    dentro = (f > 60) & (f < 1500)
    return f[dentro][prod[dentro].argmax()]


def test_note():
    assert suoni.notes("F#4:2 -:1 | C4+Eb4:1.5!") == [(0, 2, 66, 1), (3, 1.5, 60, 1.25), (3, 1.5, 63, 1.25)]
    for sbagliata in ("H4:2", "C4", "C4:x", "C4:0"):
        with pytest.raises(ValueError):
            suoni.notes(sbagliata)


@pytest.mark.parametrize("nome", suoni.INSTRUMENTS)
def test_ogni_strumento_e_intonato(nome):
    nota, hz = ("A1:4", 55.0) if nome == "808" else ("A4:4", 440.0)
    x = suoni.play(Finto(), nome, suoni.notes(nota), "bar 3", players=3, room=0, registration="soft")
    assert x.ndim == 2 and np.isfinite(x).all() and 0.1 < np.abs(x).max() <= 0.6
    if nome == "808":
        s = np.abs(np.fft.rfft(x[SR // 2:SR * 3 // 2].mean(1), 1 << 19))
        trovata = np.fft.rfftfreq(1 << 19, 1 / SR)[s.argmax()]
    else:
        trovata = intonazione(x, 0.5, 1.6)
    if nome == "synth" and trovata < hz * 0.75:
        trovata *= 2        # ha una voce un'ottava sotto, che a volte è la più forte
    assert abs(1200 * np.log2(trovata / hz)) < (25 if nome in ("synth", "flute") else 12), trovata  # il vibrato allarga il picco


def test_a_tempo_e_accordi():
    o = Finto()
    x = suoni.drums(o, {"kick": "x......."}, "bar 2", bars=1)
    f = np.abs(x).max(1)
    assert np.flatnonzero(f > 0.1)[0] < SR * 0.005 and f[int(0.99 * SR):int(1.01 * SR)].max() > 0.3 and f[int(0.6 * SR):int(0.95 * SR)].max() < 0.1
    assert suoni.chords(o, "bar 2", "bar 4") == [(0, 4, "F"), (4, 4, "C")]
    assert suoni.off_key(o, suoni.notes("A4:4 F4:4 F#4:4")) == ["F#4 at bar 3"]
    assert suoni.off_key(o, suoni.notes("G#4:4"), "bar 5") == []      # sta nell'E7 anche se non nella scala naturale
    salita, inizio = suoni.riser(o, "bar 5", 8, "A3")
    assert inizio == 4.0 and abs(inizio + len(salita) / SR - 8.0) < 0.06
    with pytest.raises(ValueError, match="charlestn"):
        suoni.drums(o, {"charlestn": "x."})


def test_dinamica_cresce():
    x = suoni.play(Finto(), "strings", suoni.notes("C4+E4+A4:16"), dynamics=[(0, 0.2), (16, 1.0)], players=3, room=0)
    assert np.std(x[6 * SR:7 * SR]) > 2 * np.std(x[SR:2 * SR])


def test_i_nomi_di_prima_danno_lo_stesso_suono():
    """I nomi italiani (funzioni, argomenti, strumenti, pezzi, registri) valgono ancora, e il suono è identico campione per campione."""
    o = Finto()
    assert suoni.note("A4:2", da=1, forza=0.5) == suoni.notes("A4:2", start=1, velocity=0.5)
    assert suoni.altezza(nome="Bb3") == suoni.pitch("Bb3") == 58
    parte = suoni.notes("C4+E4+A4:2 B3+D4+G4:2")
    for prima, ora in (("archi", "strings"), ("organo", "organ"), ("chitarra", "guitar"), ("flauto", "flute")):
        a = suoni.suona(o, prima, parte, da="battuta 2", dinamica=[(0, 0.5)], sala=0.2, quanti=2, registro="chiaro")
        b = suoni.play(o, ora, parte, start="bar 2", dynamics=[(0, 0.5)], room=0.2, players=2, registration="bright")
        assert np.array_equal(a, b), ora
    assert np.array_equal(suoni.batteria(o, {"cassa": "x.x.", "rullante": "..x.", "charleston": "xxxx", "aperto": "...x"}, "battuta 2", battute=1),
                          suoni.drums(o, {"kick": "x.x.", "snare": "..x.", "hihat": "xxxx", "open": "...x"}, "bar 2", bars=1))
    for (a, x), (b, y) in ((suoni.salita(o, "battuta 5", movimenti=4, nota="A3"), suoni.riser(o, "bar 5", beats=4, note="A3")),
                           (suoni.botto(o, "battuta 5", nota="A1"), suoni.impact(o, "bar 5", note="A1"))):
        assert x == y and np.array_equal(a, b)
    assert np.array_equal(suoni.filtra(a, "low", 800, ordine=3), suoni.filter(a, "low", 800, order=3))
    assert np.array_equal(suoni.stanza(a, secondi=1.0, quanto=0.5), suoni.room(a, seconds=1.0, amount=0.5))
    assert suoni.forte(a) == suoni.loudness(a)


def test_da_dentro_il_recinto(store, brano):  # noqa: F811
    codice = """
parte = sounds.notes("C4+E4+A4:4 C4+F4+A4:4 C4+E4+G4:4 B3+D4+G4:4", 0) + sounds.notes("A5:4 C6:4 G5:4 B5:4")
x = sounds.play(o, "strings", parte, "bar 1", players=3)
[sounds.off_key(o, parte), sounds.place(o, "Archi", x, "bar 1", below=6)]
"""
    prima = store.get_json(brano)
    fatto = corri(store, brano, codice)
    assert "Archi" in fatto["testo"] and "6.0 below the rest" in fatto["testo"] and '[[]' in fatto["testo"], fatto
    assert store.get_json(brano) == prima
    corri(store, brano, codice, applica=True)
    nuova = store.get(brano).tracks[-1]
    assert nuova.name == "Archi" and nuova.kind == "audio" and nuova.clips[0].start == 0


@pytest.mark.parametrize("modulo", ["sounds", "suoni"])
def test_un_attrezzo_li_importa(store, brano, modulo):  # noqa: F811
    from plak.attrezzi import recinto
    from plak.attrezzi.ospite import Ospite

    codice = f'"""x"""\nimport {modulo} as m\ndef run(o):\n    return str(len(m.notes("A4:1")) + len(m.note("A4:1")))\n'
    assert recinto.esegui(codice, "esegui", {}, Ospite(store, brano))["testo"] == "2"
