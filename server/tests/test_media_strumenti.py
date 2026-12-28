"""Dare un nome a uno strumento: si fa solo se due ascolti indipendenti concordano, e la somma non cambia mai."""
import numpy as np
import pytest

from plak.media import nets, orecchio, sep_worker, strumenti

SR = nets.SR


def onda(freq, seconds=30, on=None, amp=0.2):
    t = np.arange(SR * seconds) / SR
    x = amp * np.sin(2 * np.pi * freq * t)
    if on:
        x = x * ((t >= on[0]) & (t < on[1]))
    return np.stack([x, x]).astype(np.float32)


def reti(**suoni):
    muto = np.zeros((2, SR * 30), np.float32)
    return {n: suoni.get(n.replace("-", "_"), muto) for f, _ in strumenti.FAMIGLIE.values() for n in f}


def test_si_prende_cio_che_spiega_il_suono():
    a, b = onda(300), onda(700, on=(10, 28), amp=0.05)
    muto = np.zeros_like(a)
    parti = {"synth": a, "brass": b, "piano": muto, "strings": onda(1500, amp=0.01)}
    scegli = lambda pool, parti: strumenti.scegli(list(parti), strumenti.energie(pool, parti))  # noqa: E731
    prese, oscuro = scegli(a + b, parti)
    assert prese[0] == "synth" and "piano" not in prese and "strings" not in prese and oscuro < 0.1
    # uno strumento che suona da solo per poco conta lo stesso
    c = onda(700, on=(15, 30))
    assert set(scegli(onda(300, on=(0, 15), amp=0.9) + c, {"synth": onda(300, on=(0, 15), amp=0.9), "winds": c})[0]) == {"synth", "winds"}


@pytest.mark.parametrize("sente, famiglia, esito", [
    ({"trumpet": 0.72}, "brass", ("brass", "Tromba")),
    ({"trumpet": 0.3}, "brass", ("brass", "Ottoni")),                          # lo sente, ma non abbastanza da dire quale
    ({"synthesizer": 0.6}, "synth", ("synth", "Synth")),
    ({"organ": 0.6}, "brass", ("organ", "Organo")),                            # la rete sbaglia, l'orecchio è sicuro
    ({"flute": 0.6}, "wind", ("winds", "Flauto")),
    ({"piano": 0.7}, "synth", None),                                           # un pianoforte lo devono sentire tutti e due
    ({"piano": 0.3}, "piano", None),
    ({"piano": 0.7}, "piano", ("piano", "Pianoforte")),
    ({"synthesizer": 0.1}, "strings", None),
    ({}, "synth", None),                                                       # senza secondo parere, niente nome
])
def test_due_pareri(sente, famiglia, esito):
    assert strumenti.battezza(sente, famiglia) == esito


def _voci(**dentro):
    import soxr
    n = 48_000 * 30
    out = {p: np.zeros((n, 2), np.float32) for p in strumenti.POSTI}
    for k, x in dentro.items():
        out[k][:] = soxr.resample(x.T, SR, 48_000, "VHQ")[:n]
    return out


def test_un_pianoforte_finto_finisce_in_altro(monkeypatch):
    voci = _voci(piano=onda(300), guitar=onda(200), other=onda(500))
    prima = sum(voci.values())
    monkeypatch.setattr(orecchio, "ascolta", lambda x, *a: {"synthesizer": 0.5, "piano": 0.3, "electric_guitar": 0.3})
    assert strumenti.conferma(voci) == {"guitar": "Chitarra"}
    assert not voci["piano"].any() and voci["guitar"].any()
    np.testing.assert_allclose(sum(voci.values()), prima, atol=1e-6)


def test_dividere_non_cambia_la_somma(monkeypatch):
    a, b = onda(300), onda(900, amp=0.15)
    pool = a + b
    voci = _voci(other=pool)
    prima = sum(voci.values())
    monkeypatch.setattr(orecchio, "ascolta", lambda x, *k: {"synthesizer": 0.6} if abs(np.abs(np.fft.rfft(x[:48_000, 0])).argmax() - 300) < 5 else {"trumpet": 0.7})
    nomi = strumenti.assegna(voci, pool, reti(synth=a, brass=b * 0.9))
    assert nomi == {"synth": "Synth", "brass": "Tromba"}
    np.testing.assert_allclose(sum(voci.values()), prima, atol=1e-5)
    # se la rete non spiega abbastanza di ciò che c'è, «Altro» resta intero
    voci = _voci(other=pool)
    assert strumenti.assegna(voci, pool, reti(brass=b)) == {} and np.array_equal(voci["other"], _voci(other=pool)["other"])


class Sente:
    """Rete finta: il synth è ciò che sta sotto 600 Hz, gli ottoni il resto. Conta i blocchi che le si chiedono."""
    stems, chunk = nets.Mega.stems, SR * 4

    def __init__(self):
        self.volte = 0

    def __call__(self, x):
        import mlx.core as mx
        self.volte += 1
        f = np.fft.rfft(np.array(x))
        basso = np.arange(f.shape[1]) * SR / x.shape[1] < 600
        out = np.zeros((len(self.stems), *x.shape), np.float32)
        out[self.stems.index("synth")], out[self.stems.index("brass")] = np.fft.irfft(f * basso, x.shape[1]), np.fft.irfft(f * ~basso, x.shape[1])
        return mx.array(out)


@pytest.mark.parametrize("acuto, a_fondo, tutti, nomi", [
    (None, False, False, {"synth": "Synth"}),                            # uno solo: basta un pezzo del brano
    (None, True, True, {"synth": "Synth"}),                              # chiesto apposta: si ascolta tutto
    ((8, 22), False, True, {"synth": "Synth", "brass": "Tromba"}),       # ce n'è un altro: si va fino in fondo
    ((4, 6.5), False, True, {"synth": "Synth", "brass": "Tromba"}),      # breve, e tutto dove la rete non ha ascoltato: lo sente l'orecchio
])
def test_si_ascolta_tutto_solo_se_serve(monkeypatch, acuto, a_fondo, tutti, nomi):
    class Ctx:
        avanza = staticmethod(lambda *a: None)
        controlla = staticmethod(lambda: None)

    rete, voci = Sente(), _voci(other=onda(300) + (onda(900, on=acuto) if acuto else 0))
    banco = np.stack([voci[p] for p in strumenti.POSTI])
    prima = banco.sum(0)
    monkeypatch.setattr(sep_worker, "condivisa", lambda *a: banco)
    monkeypatch.setattr(sep_worker, "_modello", lambda *a: rete)
    monkeypatch.setitem(sep_worker._TIPI, "mega", (None, SR * 3, "other", ""))

    def ascolta(x, *_):
        f = np.abs(np.fft.rfft(x[:, 0]))
        taglio = 600 * len(x) // 48_000
        return {n: 0.7 for n, suona in (("synthesizer", f[:taglio].max()), ("trumpet", f[taglio:].max())) if suona > 0.3 * f.max()}

    monkeypatch.setattr(orecchio, "ascolta", ascolta)
    assert sep_worker.riconosci(Ctx, "", banco.shape[1], list(strumenti.POSTI), "", a_fondo) == nomi
    assert rete.volte == (11 if tutti else 4)
    np.testing.assert_allclose(banco.sum(0), prima, atol=1e-3)
