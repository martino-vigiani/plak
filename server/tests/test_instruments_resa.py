"""Resa: intonazione, determinismo, code, limiti. I campioni veri si leggono in sola lettura; se mancano, quei test si saltano."""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from plak.core.models import Note
from plak.instruments import catalog
from plak.instruments.campioni import misura_cent
from plak.instruments.preview import frase, preview
from plak.instruments.render import render_notes

SR = 48_000
VERI = Path(os.environ.get("PLAK_INSTRUMENTS") or Path.home() / "Library/Application Support/Plak/instruments")


@pytest.fixture(scope="module", autouse=True)
def casa(tmp_path_factory):
    with pytest.MonkeyPatch.context() as m:
        m.setenv("PLAK_HOME", str(tmp_path_factory.mktemp("casa")))
        if VERI.exists():
            m.setenv("PLAK_INSTRUMENTS", str(VERI))
        yield


def serve(sid: str) -> None:
    if not catalog.installato(sid) or catalog.strumento(sid).info.quality < catalog._tabella()[sid].info.quality:
        pytest.skip(f"«{sid}» non è installato: scripts/install-instruments.py")


def nota(p, start=0.0, dur=1.0, v=.8):
    return Note(pitch=p, start=start, duration=dur, velocity=v)


@pytest.mark.parametrize("sid", ["bass.sub", "lead.square", "world.oud", "keys.dx", "piano.grand", "organ.church.principal8", "strings.violin", "winds.flute", "guitar.classical", "world.sitar"])
@pytest.mark.parametrize("ottava", [-12, 0, 12])
def test_intonazione(sid, ottava):
    serve(sid)
    i = catalog.get(sid)
    k = min(max(60, i.low + 12), i.high - 12) + ottava
    spenti = {n: 0.0 for n in ("chiesa", "spazio", "pedale") if n in i.params}
    dev, fid = misura_cent(render_notes(sid, [nota(k, dur=2.4)], 2.4, spenti), SR, 440 * 2 ** ((k - 69) / 12))
    assert fid > .3 and abs(dev) < 3, f"{sid} nota {k}: {dev:+.2f} cent"


@pytest.mark.parametrize("sid", ["bass.808", "pad.warm", "world.saz", "organ.church.plenum", "drums.trap", "choir.ah", "perc.vibraphone", "accordion.bandoneon"])
def test_deterministico_e_ben_formato(sid):
    serve(sid)
    note, dur = frase(sid)
    a, b = render_notes(sid, note, dur), render_notes(sid, note, dur)
    assert a.dtype == np.float32 and a.ndim == 2 and a.shape[1] == 2 and len(a) >= round(dur * SR)
    assert np.array_equal(a, b)
    assert np.isfinite(a).all() and .05 < np.abs(a).max() < 4
    assert np.abs(a[-1]).max() < 1e-4  # la coda finisce a zero


def test_durata_e_note_vuote():
    assert render_notes("bass.sub", [], 1.5).shape == (72000, 2)
    assert not render_notes("bass.sub", [], 1.5).any()


def test_fuori_estensione_non_tace():
    i = catalog.get("bass.808")
    assert np.abs(render_notes("bass.808", [nota(i.high + 24)], 1)).max() > .05


def test_parametri():
    n = [nota(48, dur=1.5)]
    scuro, chiaro = (render_notes("lead.saw", n, 1.5, {"brillantezza": b}) for b in (-1, 1))
    def acuti(x):
        s = np.abs(np.fft.rfft(x.mean(1))) ** 2
        return s[int(len(s) / 6):].sum() / s.sum()  # sopra i 4 kHz
    assert acuti(chiaro) > 4 * acuti(scuro)
    with pytest.raises(ValueError):
        render_notes("lead.saw", n, 1, {"brillantezza": "molto"})
    assert not np.array_equal(render_notes("lead.saw", n, 1, {"umanizza": 1}), render_notes("lead.saw", n, 1))


def test_chiesa_allunga_la_coda():
    serve("organ.church.plenum")
    n = [nota(p, dur=1) for p in (43, 55, 59, 62)]
    secco, grande = (render_notes("organ.church.plenum", n, 1, {"chiesa": c}) for c in (0, 1))
    def dopo(x, s):
        return float(np.sqrt((x[int((1 + s) * SR): int((1.5 + s) * SR)] ** 2).mean())) if len(x) > int((1.5 + s) * SR) else 0.0
    assert dopo(grande, 2.5) > 10 * max(dopo(secco, 2.5), 1e-6)
    with pytest.raises(ValueError):
        render_notes("organ.church.plenum", n, 1, {"registrazione": "inventata"})


def test_batteria_senza_buchi():
    for sid in ("drums.808", "drums.rock", "drums.jazz", "drums.standard", "drums.percussion"):
        if not catalog.installato(sid):
            continue
        x = render_notes(sid, [nota(k, i * .6, .2) for i, k in enumerate(range(35, 82))], 47 * .6)
        for i, k in enumerate(range(35, 82)):
            assert np.abs(x[int(i * .6 * SR): int((i * .6 + .3) * SR)]).max() > .003, f"{sid}: la nota {k} è muta"


def test_non_installato(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAK_INSTRUMENTS", str(tmp_path))
    with pytest.raises(RuntimeError, match="install-instruments"):
        render_notes("world.sitar", [nota(60)], 1)


def test_anteprima_in_cache():
    a = preview("bass.808", 40, True)
    assert np.array_equal(a, preview("bass.808", 40, True)) and .05 < np.abs(a).max() <= .9


def test_rumori_d_ambiente():
    """Vinile e pioggia: durano quanto la nota, sempre uguali, e nessuno schiocco arriva al livello della cassa."""
    serve("piano.grand")
    note = [Note(pitch=60, start=0, duration=6, velocity=.8)]
    for sid in ("fx.vinyl", "fx.rain"):
        x = render_notes(sid, note, 6)
        assert np.array_equal(x, render_notes(sid, note, 6))
        level = np.sqrt((x ** 2).mean())
        assert abs(len(x) / 48000 - 6) < 1.1 and level > 1e-3 and np.abs(x).max() < .5
        fitto = render_notes(sid, [note[0].model_copy(update={"pitch": 72})], 6)
        assert not np.array_equal(x[:len(fitto)], fitto[:len(x)])


def test_steel_drum_senza_tasti_stonati():
    """Do#4 e Re4 della libreria hanno la fondamentale 63 e 43 cent sopra: suona il vicino."""
    serve("perc.steeldrum")
    for k in (61, 62):
        x = render_notes("perc.steeldrum", [Note(pitch=k, start=0, duration=1.5, velocity=.8)], 1.5, {"spazio": 0}).mean(1)[4800:67200]
        f0 = 440 * 2 ** ((k - 69) / 12)
        s, f = np.abs(np.fft.rfft(x * np.hanning(len(x)), 2 ** 19)), np.fft.rfftfreq(2 ** 19, 1 / 48000)
        near = (f > f0 * 2 ** (-90 / 1200)) & (f < f0 * 2 ** (90 / 1200))
        assert abs(1200 * np.log2(f[near][s[near].argmax()] / f0)) < 6


def test_il_pezzo_corretto_pesa_come_deve():
    """`PEZZI`: il charleston di drums.rock usciva 13 dB sotto; il rullante non si tocca."""
    serve("drums.rock")
    from plak.instruments import render
    def peak(k):
        return np.abs(render_notes("drums.rock", [Note(pitch=k, start=0, duration=.2, velocity=.8)], .5)).max()
    hat, snare = peak(42), peak(38)
    saved = dict(render.PEZZI["drums.rock"])
    try:
        render.PEZZI["drums.rock"].clear()
        assert abs(20 * np.log10(hat / peak(42)) - saved[42]) < .3 and abs(snare - peak(38)) < 1e-6
    finally:
        render.PEZZI["drums.rock"].update(saved)
