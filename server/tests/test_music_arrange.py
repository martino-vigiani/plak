"""Teoria, condotta delle voci, accompagnamento, conversione e decodifica. Senza modelli."""
import numpy as np
import pytest

from plak.core.models import SAMPLE_RATE, Chord, InstrumentInfo, Note, Project, Section
from plak.music import accompany, convert, decode, transcribe
from plak.music.theory import loose_chord, note_name, parse_chord, parse_key, scale_pcs
from plak.music.timegrid import Grid
from plak.music.voicing import lead, parallels

ORGAN = InstrumentInfo(id="organ.church.principals", name="Organo", family="Organi", low=36, high=96)
STRINGS = InstrumentInfo(id="strings.ensemble", name="Archi", family="Archi", low=24, high=96)
VIOLIN = InstrumentInfo(id="strings.violin", name="Violino", family="Archi", low=55, high=96, polyphonic=False)
BASS = InstrumentInfo(id="bass.electric.finger", name="Basso", family="Bassi", low=21, high=72, polyphonic=False)
KIT = InstrumentInfo(id="drums.standard", name="Batteria", family="Batterie", low=35, high=81)
PIZZ = InstrumentInfo(id="strings.pizzicato", name="Pizzicato", family="Archi", low=24, high=96)
PIANO = InstrumentInfo(id="piano.grand", name="Pianoforte", family="Tastiere", low=21, high=108)
GUITAR = InstrumentInfo(id="guitar.acoustic", name="Chitarra", family="Chitarre", low=33, high=91)

NAMES = "Am F C G Dm Am E7 Am C G Am F Dm G7 C E7".split()
BEAT = 0.5


def song(names=NAMES, drift=0.0, **more) -> Project:
    bar = 4 * BEAT
    beats = []
    if drift:  # un brano che accelera e parte tardi, come quelli veri
        t = 0.37
        for i in range(len(names) * 4 + 1):
            beats.append(t)
            t += BEAT * (1 - drift * i / (len(names) * 4))
    at = (lambda i: beats[4 * i]) if drift else (lambda i: i * bar)
    end = at(len(names))
    return Project(id="prj_prova", name="Prova", bpm=60 / BEAT, key="A minor", duration=end, beats=beats, downbeats=beats[::4],
                   chords=[Chord(start=at(i), end=at(i + 1), name=n) for i, n in enumerate(names)],
                   sections=[Section(start=0, end=at(4), label="Strofa"), Section(start=at(4), end=at(12), label="Ritornello"), Section(start=at(12), end=end, label="Finale")], **more)


def polyphony(notes, slack=0.02):
    marks = sorted([(n.start + slack, 1) for n in notes if n.duration > 2 * slack] + [(n.start + n.duration - slack, -1) for n in notes if n.duration > 2 * slack])
    top = now = 0
    for _, d in marks:
        now += d
        top = max(top, now)
    return top


# --- teoria --------------------------------------------------------------------------

@pytest.mark.parametrize("name,pcs", [("Am7", {9, 0, 4, 7}), ("F#m7b5/E", {6, 9, 0, 4}), ("Bbmaj7", {10, 2, 5, 9}), ("Gsus4", {7, 0, 2}), ("C6/9", {0, 4, 7, 9, 2})])
def test_accordi(name, pcs):
    assert set(parse_chord(name).pcs) == pcs


def test_accordi_strani():
    assert parse_chord("N") is None and parse_chord("H7") is None and parse_chord("Cboh") is None
    assert loose_chord("Am7(boh)").minor and not loose_chord("Cboh").minor
    assert parse_chord("Am/G").bass == 7
    assert parse_key("F# minor") == (6, "minor") and scale_pcs("C major") == (0, 2, 4, 5, 7, 9, 11)
    assert note_name(60) == "C4"


def test_condotta_delle_voci():
    chords = [parse_chord(n) for n in NAMES]
    for voices in (3, 4):
        shapes = lead(chords, voices, 52, 76)
        moves = [abs(a - b) for x, y in zip(shapes, shapes[1:]) for a, b in zip(x, y)]
        assert np.mean(moves) < 2.6
        assert sum(parallels(a, b) for a, b in zip(shapes, shapes[1:])) == 0
        assert all(52 <= p <= 76 and p % 12 in c.pcs for s, c in zip(shapes, chords) for p in s)
    # le stesse triadi in posizione fondamentale ne sono piene: il controllo sa contare
    blocks = [[48 + c.root, 48 + c.root + (3 if c.minor else 4), 48 + c.root + 7] for c in chords]
    assert sum(parallels(a, b) for a, b in zip(blocks, blocks[1:])) > 5


def test_griglia_segue_il_tempo_vero():
    p = song(drift=0.2)
    g = Grid.of(p)
    assert g.time(8) == pytest.approx(p.beats[8]) and g.beat(p.beats[13]) == pytest.approx(13)
    assert g.beat(g.time(500.25)) == pytest.approx(500.25) and g.time(-1) < p.beats[0]
    assert Grid(120).time(3) == pytest.approx(1.5)


# --- accompagnamento -------------------------------------------------------------------

@pytest.mark.parametrize("drift", [0.0, 0.15])
@pytest.mark.parametrize("info,style", [(ORGAN, "sostenuto"), (ORGAN, "corale"), (STRINGS, "archi"), (STRINGS, "pad"), (PIANO, "ballad"),
                                        (PIANO, "arpeggio"), (GUITAR, "pennate"), (BASS, "basso"), (VIOLIN, "contrappunto"), (PIZZ, "pizzicato")])
def test_accompagna_sugli_accordi(info, style, drift):
    p = song(drift=drift)
    grid = Grid.of(p)
    for density in (0.15, 0.5, 0.95):
        notes, chosen = accompany.write(p, info, style, density=density)
        assert chosen.name == style and notes
        wrong = strong = 0
        for n in notes:
            assert info.low <= n.pitch <= info.high and n.start >= 0 and n.start + n.duration <= p.duration + 0.01
            beat = grid.beat(n.start)
            if abs(beat / 2 - round(beat / 2)) < 0.04:
                strong += 1
                wrong += n.pitch % 12 not in parse_chord(NAMES[min(15, int(beat / 4 + 0.05))]).pcs
        assert strong >= 8 and wrong == 0
        if not info.polyphonic:
            assert polyphony(notes) == 1


def test_accompagna_tace_dove_non_ci_sono_accordi():
    names = ["Am", "F", "N", "N", "C", "G"]
    notes, _ = accompany.write(song(names), ORGAN)
    bar = 4 * BEAT
    assert not [n for n in notes if n.start < 4 * bar - 0.1 and n.start + n.duration > 2 * bar + 0.1]
    with pytest.raises(accompany.AccompanyError, match="accordi"):
        accompany.write(song(["N"] * 4), ORGAN)


def test_accompagna_solo_il_tratto_e_ripetibile():
    p = song()
    a, _ = accompany.write(p, PIANO, "ballad", start=8.0, end=16.0)
    b, _ = accompany.write(p, PIANO, "ballad", start=8.0, end=16.0)
    assert all(8.0 <= n.start and n.start + n.duration <= 16.01 for n in a)
    assert [(n.pitch, n.start, n.velocity) for n in a] == [(n.pitch, n.start, n.velocity) for n in b]


def test_organo_tiene_le_note_comuni():
    notes, _ = accompany.write(song(), ORGAN, "sostenuto")
    assert sum(n.duration > 4 * BEAT + 0.2 for n in notes) >= 6


def test_basso_segue_la_cassa():
    p = song()
    kicks = [b * 4 * BEAT + x * BEAT for b in range(16) for x in (0, 1.75, 2.5)]
    notes, _ = accompany.write(p, BASS, "basso", kicks=kicks, density=0.6)
    near = [min(abs(n.start - k) for k in kicks) for n in notes]
    assert np.mean(np.array(near) < 0.03) > 0.95 and len(notes) >= 40
    free, _ = accompany.write(p, BASS, "basso", density=0.6)
    assert np.mean([min(abs(n.start - k) for k in kicks) < 0.03 for n in free]) < 0.7


def test_contrappunto_non_urta_la_voce():
    p = song()
    tune = [Note(pitch=69 + [0, 3, 2, 5][i % 4], start=i * BEAT * 2, duration=BEAT * 1.9) for i in range(32)]
    notes, _ = accompany.write(p, VIOLIN, "contrappunto", melody=tune)
    clash = sum(abs(n.pitch - t.pitch) % 12 in (1, 11) for n in notes for t in tune if t.start - 0.02 <= n.start < t.start + t.duration)
    assert clash <= 1
    low, high = accompany.register(STRINGS, "pad", 60.0, 0)
    assert (low + high) / 2 < sum(accompany.register(STRINGS, "pad", None, 0)) / 2 - 2  # voce grave: il tappeto scende


def test_batteria_sulla_forma_e_sui_movimenti():
    p = song(drift=0.15)
    notes, _ = accompany.write(p, KIT, "house", seed=3)
    kicks = [n.start for n in notes if n.pitch in (35, 36)]
    assert np.mean([min(abs(k - b) for b in p.beats) < 0.02 for k in kicks]) > 0.8
    with pytest.raises(accompany.AccompanyError, match="4/4"):
        accompany.write(song(time_signature=(3, 4)), KIT, "house")


def test_stili_sbagliati_si_spiegano():
    with pytest.raises(accompany.AccompanyError, match="sostenuto"):
        accompany.pick_style("boh", ORGAN)
    with pytest.raises(accompany.AccompanyError, match="kit"):
        accompany.pick_style("batteria", ORGAN)
    assert accompany.pick_style("tappeto", STRINGS) == ("pad", None)
    assert accompany.pick_style("lo-fi", KIT) == ("batteria", "lofi")
    assert accompany.pick_style("pad", VIOLIN)[0] == "contrappunto"


# --- conversione -------------------------------------------------------------------------

def strummed():
    return [Note(pitch=p + 2 * (b % 3), start=b * 1.0 + 0.012 * i, duration=0.55, velocity=0.4 + 0.1 * (i % 4)) for b in range(12) for i, p in enumerate((40, 47, 52, 56, 59, 64))]


def test_organo_lega_e_mette_il_pedale():
    out = convert.adapt(strummed(), ORGAN, source_role="guitar", grid=Grid(120))
    assert polyphony([n for n in out if n.pitch >= 43]) <= 6
    upper = [n for n in out if n.pitch > 50]
    assert np.median([n.duration for n in upper]) > 0.85          # prima duravano 0,55: ora arrivano all'accordo dopo
    assert len({round(n.start, 3) for n in out}) <= 26            # strimpellata → accordi
    assert np.std([n.velocity for n in out]) < 0.5 * np.std([n.velocity for n in strummed()])


def test_solista_una_voce_con_respiri():
    notes = [Note(pitch=60 + i % 5, start=i * 0.5, duration=0.48) for i in range(40)] + [Note(pitch=48, start=i * 2.0, duration=1.9) for i in range(10)]
    out = convert.adapt(notes, VIOLIN)
    assert polyphony(out) == 1 and min(n.pitch for n in out) >= 55
    gaps = [b.start - a.start - a.duration for a, b in zip(out, out[1:])]
    assert 2 <= sum(g > 0.05 for g in gaps) <= 5 and sum(abs(g) < 1e-3 for g in gaps) > 25


def test_tessitura_a_ottave_intere():
    notes = [Note(pitch=p, start=i * 0.5, duration=0.4) for i, p in enumerate((40, 43, 45, 47, 50))]
    out = convert.adapt(notes, VIOLIN)
    assert [n.pitch - m.pitch for n, m in zip(out, notes)] == [out[0].pitch - 40] * 5 and (out[0].pitch - 40) % 12 == 0
    up = convert.adapt(notes, VIOLIN, octave=1)
    assert up[0].pitch == out[0].pitch + 12


def test_semplifica_sempre_di_piu():
    rng = np.random.default_rng(1)
    notes = [Note(pitch=int(48 + rng.integers(30)), start=float(i * 0.125 + rng.normal(0, 0.008) + 0.1), duration=float(rng.uniform(0.05, 0.5)), velocity=float(rng.uniform(0.2, 1))) for i in range(160)]
    counts = [len(convert.adapt(notes, PIANO, simplify=s, grid=Grid(120))) for s in (0, 0.4, 0.8, 1)]
    assert counts[0] > counts[1] > counts[2] >= counts[3] > 10


def test_pizzicato_e_pianoforte():
    long = [Note(pitch=60, start=0, duration=8), Note(pitch=64, start=0, duration=8)]
    assert max(n.duration for n in convert.adapt(long, PIZZ, grid=Grid(120))) < 0.3
    again = convert.adapt(long, PIANO, source_role="strings", grid=Grid(120))
    assert len(again) == 8 and again[-1].velocity < again[0].velocity
    assert convert.refusal("Batteria", "drums", PIANO) and convert.refusal("Voce", "vocals", KIT) and not convert.refusal("Voce", "vocals", PIANO)


# --- decodifica -----------------------------------------------------------------------------

def tone(freqs, seconds=0.5, gap=0.06, vibrato=0.0):
    out = []
    for f in freqs:
        t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
        phase = 2 * np.pi * f * t + vibrato * np.sin(2 * np.pi * 5.5 * t)
        env = np.minimum(1, t / 0.01) * np.minimum(1, (seconds - gap - t).clip(0) / 0.02) * np.exp(-1.5 * t)
        out.append(env * (np.sin(phase) + 0.4 * np.sin(2 * phase)))
    x = 0.3 * np.concatenate(out).astype(np.float32)
    return np.stack([x, x], 1)


def test_linea_monofonica_dalle_altezze():
    pitches = [57, 60, 60, 64, 62]
    hz = [440 * 2 ** ((p - 69 + 0.2) / 12) for p in pitches]     # tutto crescente di 20 centesimi
    audio = tone(hz)
    times = np.arange(int(len(audio) / 768)) * 0.016
    which = np.minimum((times / 0.5).astype(int), 4)
    on = (times % 0.5) < 0.44
    raw = {"times": times, "hz": np.array(hz)[which] * 2 ** (0.4 * np.sin(2 * np.pi * 5.5 * times) / 12),
           "confidence": np.where(on, 0.95, 0.1), "db": np.where(on, -12.0, -80.0)}
    rows = decode.mono(audio, raw, low=36, high=90, plucked=False)
    assert [int(r[2]) for r in rows] == pitches
    assert np.abs(rows[:, 0] - np.arange(5) * 0.5).max() < 0.05


def test_voto_a_due():
    a = np.array([[0.0, 0.3, 60, 0.8], [1.0, 1.3, 64, 0.8], [2.0, 2.3, 67, 0.8]])
    b = np.array([[0.02, 0.9, 60, 0.7], [1.0, 1.8, 76, 0.7]])
    c = np.array([[2.03, 2.9, 67, 0.5]])
    raw = {"times": np.arange(300) / 100, "note": np.zeros((300, 88)), "onset": np.zeros((300, 88))}
    rows = decode.fuse(a, b, c, raw)
    assert [int(r[2]) for r in rows] == [60, 67] and rows[0, 1] == 0.9 and rows[0, 0] == 0.0


def test_pulizia():
    audio = tone([220, 220, 220, 220])
    audio[3 * SAMPLE_RATE // 2:] *= 1e-4
    rows = np.array([[0.0, 0.4, 57, 0.8], [0.01, 0.35, 69, 0.2], [0.5, 0.9, 57, 0.8], [0.5, 0.9, 69, 0.75], [1.52, 1.9, 57, 0.8], [1.0, 1.04, 58, 0.2]])
    clean = transcribe.tidy(rows, audio, key="A minor")
    assert [(round(r[0], 2), int(r[2])) for r in clean] == [(0.0, 57), (0.5, 57), (0.5, 69)]


def test_aggancio_morbido():
    rows = np.array([[0.52, 0.9, 60, 0.8], [0.98, 1.2, 62, 0.8], [1.69, 1.9, 64, 0.8]])
    grid = Grid(120)
    full, half = transcribe.to_grid(rows, grid, 1.0), transcribe.to_grid(rows, grid, 0.5)
    assert full[0, 0] == pytest.approx(0.5) and half[0, 0] == pytest.approx(0.51)
    assert full[2, 0] == pytest.approx(1.69)  # troppo lontano dalla griglia: è voluto


def test_prima_installazione_annunciata(monkeypatch):
    """La prima volta la barra dice cosa si sta scaricando, poi riparte da lì con l'ascolto."""
    from plak.core.models import Track
    from plak.music import handlers, transcribe_env

    class Ctx:
        said: list = []
        cancelled = staticmethod(lambda: False)

        def progress(self, value, message=None):
            self.said.append((value, message))

    ctx, track = Ctx(), Track(name="Chitarra", kind="audio", role="guitar")
    monkeypatch.setattr(transcribe_env, "ready", lambda: False)
    monkeypatch.setattr(transcribe_env, "prepare", lambda say, cancelled: say(0.5, "Scarico, solo la prima volta"))
    begin = handlers._listen(ctx, track)
    assert [m for _, m in ctx.said] == ["Scarico, solo la prima volta", "Analisi di «Chitarra»"]
    assert ctx.said[0][0] < ctx.said[1][0] == begin < 0.6
    monkeypatch.setattr(transcribe_env, "ready", lambda: True)
    assert handlers._listen(ctx, track) < 0.05


# --- una traccia di note cambia strumento ------------------------------------------

def test_conversione_di_note_non_riascolta(monkeypatch):
    """Le note ci sono già: si adattano al nuovo strumento, senza trascrivere niente."""
    from plak.core.models import Clip, Track
    from plak.music import work

    monkeypatch.setattr(transcribe, "transcribe", lambda *a, **k: pytest.fail("ha trascritto una traccia di note"))
    # clip spostata di 2 s, tagliata di 0,5 s e alzata di un tono
    notes = [Note(pitch=60 + p, start=0.5 + 0.5 * i, duration=0.45, velocity=0.7) for i, p in enumerate((0, 4, 7, 12))]
    clip = Clip(name="riff", start=2.0, duration=2.0, offset=0.5, transpose=2, notes=notes)
    track = Track(id="trk_note", name="Riff", kind="midi", role="keys", instrument="keys.rhodes", gain_db=-5.0, clips=[clip])
    p = song()
    p.tracks = [track]
    made = work.convert_track(p.json_dict(), "trk_note", "piano.grand")
    assert [n["pitch"] for n in made["notes"]] == [62, 66, 69, 74]
    assert [n["start"] for n in made["notes"]] == pytest.approx([0, 0.5, 1.0, 1.5], abs=0.02)
    assert (made["start"], made["gainDb"]) == (2.0, -5.0)


def test_follows_the_chords_somebody_wrote_not_a_coarse_list():
    """The list says Am for two bars, the piano plays Am, then F and G half a bar each: the new organ goes with the piano."""
    from plak.core.models import Clip, Track

    p = song(["Am"] * 4)
    grid = Grid.of(p)
    spans = accompany.timeline(p, grid, 0, p.duration)
    assert accompany.as_played(spans, p, grid) is spans          # nobody plays chords yet: the list is all there is
    played = [(0, 4, "Am"), (4, 6, "F"), (6, 8, "G"), (8, 16, "Am")]
    p.tracks = [Track(id="trk_piano", name="Piano", kind="midi", instrument="piano.grand", clips=[Clip(id="clp_1", start=0, duration=p.duration, notes=[
        Note(start=a * BEAT, duration=(b - a) * BEAT, pitch=48 + (pc - 48 % 12) % 12 + 12 * (i == 0), velocity=0.6) for a, b, name in played for i, pc in enumerate(parse_chord(name).pcs)])])]
    heard = accompany.as_played(spans, p, grid)
    assert [(s.beat, s.beat + s.beats, s.chord.root) for s in heard] == [(0, 4, 9), (4, 6, 5), (6, 8, 7), (8, 16, 9)]
    organ, _ = accompany.write(p, ORGAN)
    assert {n.pitch % 12 for n in organ if n.start < 6 * BEAT - 0.05 and n.start + n.duration > 4 * BEAT + 0.05} <= {5, 9, 0}
