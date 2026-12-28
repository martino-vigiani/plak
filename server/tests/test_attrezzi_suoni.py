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
    progetto = {"duration": 40.0, "bpm": 120, "timeSignature": [4, 4], "key": "A minor",
                "chords": [{"start": i * 2.0, "end": i * 2.0 + 2, "name": n} for i, n in enumerate(["Am", "F", "C", "G", "E7"] * 4)]}

    def movimenti(self):
        return np.arange(0, 40, 0.5)

    def secondi(self, q):
        return (int(q.split()[1]) - 1) * 2.0

    def battuta(self, t):
        return str(int(t / 2) + 1)


def altezza(x, da, a):
    y = x[int(da * SR):int(a * SR)].mean(1)
    s = np.abs(np.fft.rfft(y * np.hanning(len(y)), 1 << 19))
    f = np.fft.rfftfreq(1 << 19, 1 / SR)
    prod = np.interp(f, f, s) * np.interp(f * 2, f, s) * np.interp(f * 3, f, s)
    dentro = (f > 60) & (f < 1500)
    return f[dentro][prod[dentro].argmax()]


def test_note():
    assert suoni.note("F#4:2 -:1 | C4+Eb4:1.5!") == [(0, 2, 66, 1), (3, 1.5, 60, 1.25), (3, 1.5, 63, 1.25)]
    for sbagliata in ("H4:2", "C4", "C4:x", "C4:0"):
        with pytest.raises(ValueError):
            suoni.note(sbagliata)


@pytest.mark.parametrize("nome", suoni.STRUMENTI)
def test_ogni_strumento_e_intonato(nome):
    nota, hz = ("A1:4", 55.0) if nome == "808" else ("A4:4", 440.0)
    x = suoni.suona(Finto(), nome, suoni.note(nota), "battuta 3", quanti=3, sala=0, registro="raccolto")
    assert x.ndim == 2 and np.isfinite(x).all() and 0.1 < np.abs(x).max() <= 0.6
    if nome == "808":
        s = np.abs(np.fft.rfft(x[SR // 2:SR * 3 // 2].mean(1), 1 << 19))
        trovata = np.fft.rfftfreq(1 << 19, 1 / SR)[s.argmax()]
    else:
        trovata = altezza(x, 0.5, 1.6)
    if nome == "synth" and trovata < hz * 0.75:
        trovata *= 2        # ha una voce un'ottava sotto, che a volte è la più forte
    assert abs(1200 * np.log2(trovata / hz)) < (25 if nome in ("synth", "flauto") else 12), trovata  # il vibrato allarga il picco


def test_a_tempo_e_accordi():
    o = Finto()
    x = suoni.batteria(o, {"cassa": "x......."}, "battuta 2", battute=1)
    f = np.abs(x).max(1)
    assert np.flatnonzero(f > 0.1)[0] < SR * 0.005 and f[int(0.99 * SR):int(1.01 * SR)].max() > 0.3 and f[int(0.6 * SR):int(0.95 * SR)].max() < 0.1
    assert suoni.accordi(o, "battuta 2", "battuta 4") == [(0, 4, "F"), (4, 4, "C")]
    assert suoni.stonate(o, suoni.note("A4:4 F4:4 F#4:4")) == ["F#4 a battuta 3"]
    assert suoni.stonate(o, suoni.note("G#4:4"), "battuta 5") == []      # sta nell'E7 anche se non nella scala naturale
    salita, inizio = suoni.salita(o, "battuta 5", 8, "A3")
    assert inizio == 4.0 and abs(inizio + len(salita) / SR - 8.0) < 0.06
    with pytest.raises(ValueError, match="charlestn"):
        suoni.batteria(o, {"charlestn": "x."})


def test_dinamica_cresce():
    x = suoni.suona(Finto(), "archi", suoni.note("C4+E4+A4:16"), dinamica=[(0, 0.2), (16, 1.0)], quanti=3, sala=0)
    assert np.std(x[6 * SR:7 * SR]) > 2 * np.std(x[SR:2 * SR])


def test_da_dentro_il_recinto(store, brano):  # noqa: F811
    codice = """
parte = suoni.note("C4+E4+A4:4 C4+F4+A4:4 C4+E4+G4:4 B3+D4+G4:4", 0) + suoni.note("A5:4 C6:4 G5:4 B5:4")
x = suoni.suona(o, "archi", parte, "battuta 1", quanti=3)
[suoni.stonate(o, parte), suoni.metti(o, "Archi", x, "battuta 1", sotto=6)]
"""
    prima = store.get_json(brano)
    fatto = corri(store, brano, codice)
    assert "Archi" in fatto["testo"] and "6.0 sotto al resto" in fatto["testo"] and '[[]' in fatto["testo"], fatto
    assert store.get_json(brano) == prima
    corri(store, brano, codice, applica=True)
    nuova = store.get(brano).tracks[-1]
    assert nuova.name == "Archi" and nuova.kind == "audio" and nuova.clips[0].start == 0
