"""Beat per genere: metrica, tonalità, estensioni, densità, swing, basso, forma e differenza tra semi."""
import os
from pathlib import Path

import numpy as np
import pytest

from plak.core.models import Project
from plak.core.ops import apply_ops
from plak.music import patterns
from plak.music.patterns import genre_id, make, normalize_key, plan
from plak.music.patterns_genres import GENRES
from plak.music.patterns_harmony import allowed
from plak.music.theory import parse_chord

_REAL = Path.home() / "Library/Application Support/Plak/instruments"
ALL = list(GENRES)


@pytest.fixture(autouse=True, scope="module")
def instruments():
    """Gli strumenti veri in sola lettura: le estensioni dei campioni vengono da lì."""
    patch = pytest.MonkeyPatch()
    if "PLAK_INSTRUMENTS" not in os.environ and _REAL.exists():
        patch.setenv("PLAK_INSTRUMENTS", str(_REAL))
    yield
    patch.undo()


def beat_of(beat, note):
    return note.start * beat.bpm / 60


def bar_hits(beat, part, pitch, bar):
    """Sedicesimi suonati da un pezzo in una battuta (swing e microtiming non cambiano casella)."""
    track = beat.track(part)
    notes = track.notes() if track else []
    steps = [int(np.floor(beat_of(beat, n) * 4 + 0.22)) for n in notes if pitch is None or n.pitch == pitch]
    return {s - 16 * bar for s in steps if 16 * bar <= s < 16 * (bar + 1)}


def content(beat):
    return [(t.part, t.instrument, [(n.pitch, n.start, n.duration, n.velocity) for n in t.notes()]) for t in beat.tracks]


@pytest.mark.parametrize("genre", ALL)
def test_le_operazioni_passano_dallo_store(genre):
    beat = make(genre, bars=16, seed=11)
    project = apply_ops(Project(name="x", bpm=beat.bpm), beat.ops(), lambda _: None)
    assert [t.name for t in project.tracks] == [t.name for t in beat.tracks]
    assert project.key == beat.key and project.bpm == beat.bpm and len(project.sections) == 3
    assert project.duration == pytest.approx(16 * 240 / beat.bpm, abs=1e-3)
    ids = {t.id for t in project.tracks}
    for track in project.tracks:
        assert all(e.params["source"] in ids - {track.id} for e in track.effects if e.type == "duck")


@pytest.mark.parametrize("genre", ALL)
def test_metrica_e_velocity(genre):
    g = GENRES[genre]
    beat = make(genre, bars=32, seed=2)
    assert g.bpm[0] <= beat.bpm <= g.bpm[1] and beat.duration == pytest.approx(32 * 240 / beat.bpm)
    assert beat.sections[0].start == 0 and beat.sections[-1].end == pytest.approx(beat.duration)
    assert all(a.end == b.start for a, b in zip(beat.sections, beat.sections[1:]))
    assert all(a.end == pytest.approx(b.start) for a, b in zip(beat.chords, beat.chords[1:]))
    for track in beat.tracks:
        for clip in track.clips:
            assert clip.notes and clip.start + clip.duration <= beat.duration + 1e-3
            assert all(0 <= n.start < clip.duration and n.duration > 0 for n in clip.notes)
            if track.part not in ("kick", "drums", "perc"):
                assert all(n.start + n.duration <= clip.duration + 1e-6 for n in clip.notes)
        velocities = [n.velocity for n in track.notes()]
        if track.part not in ("arp", "texture"):
            assert np.std(velocities) > 0.01, f"{track.part}: velocity tutte uguali"


@pytest.mark.parametrize("genre", ALL)
def test_densita(genre):
    beat = make(genre, bars=32, seed=4)
    limits = {"kick": (0.5, 6), "drums": (1, 40), "perc": (1, 40), "bass": (0.3, 16), "chords": (0.4, 40),
              "pad": (0.3, 8), "arp": (4, 16), "melody": (0.2, 10), "texture": (0.05, 1)}
    for track in beat.tracks:
        spans = sum(c.duration for c in track.clips) * beat.bpm / 240
        per_bar = len(track.notes()) / spans
        low, high = limits[track.part]
        assert low <= per_bar <= high, f"{track.part}: {per_bar:.1f} note a battuta"
    assert {"chords", "bass", "melody"} <= {t.part for t in beat.tracks}
    assert (beat.track("drums") is None) == (genre == "ambient")


@pytest.mark.parametrize("genre", ALL)
@pytest.mark.parametrize("key, seed", [("", 1), ("F# minor", 5), ("Bb major", 8)])
def test_tonalita(genre, key, seed):
    beat = make(genre, key=key, bars=16, seed=seed)
    assert beat.key == (key or beat.key)
    spb = 60 / beat.bpm
    chords = [(c.start, c.end, parse_chord(c.name)) for c in beat.chords]

    def fits(note):
        # il microtiming può anticipare di poco, e le spinte suonano l'accordo successivo
        around = [h for a, b, h in chords if a - spb / 2 - 0.05 <= note.start < b]
        return any(note.pitch % 12 in allowed(beat.key, h) for h in around)

    for track in beat.tracks:
        if track.part in ("kick", "drums", "perc", "texture"):
            continue
        wrong = [n for n in track.notes() if not fits(n)]
        if genre == "jazz" and track.part == "bass":  # l'avvicinamento cromatico sul quarto movimento
            wrong = [n for n in wrong if round(n.start / spb) % 4 != 3]
        assert not wrong, f"{track.part}: {[(n.pitch, round(n.start / spb, 2)) for n in wrong][:5]}"


@pytest.mark.parametrize("genre", ALL)
def test_estensioni_e_strumenti_veri(genre):
    from plak.instruments import catalog
    from plak.instruments.render import SOSTITUTI

    for seed in range(5):
        beat = make(genre, bars=16, seed=seed)
        for track in beat.tracks:
            info = catalog.get(track.instrument)
            pitches = [n.pitch for n in track.notes()]
            if track.part in ("kick", "drums", "perc"):
                assert all(info.low <= p <= info.high or p in SOSTITUTI for p in pitches)
            else:
                assert info.low <= min(pitches) and max(pitches) <= info.high, \
                    f"{track.instrument} {min(pitches)}-{max(pitches)} fuori da {info.low}-{info.high}"


@pytest.mark.parametrize("genre", ALL)
def test_il_basso_non_si_accavalla(genre):
    for seed in range(12):
        beat = make(genre, bars=16, seed=seed)
        notes = beat.track("bass").notes()
        assert all(a.start + a.duration <= b.start + 2e-6 for a, b in zip(notes, notes[1:])), seed
        assert max(n.pitch for n in notes) <= 60 and min(n.pitch for n in notes) >= 24


@pytest.mark.parametrize("genre", [g for g in ALL if GENRES[g].bass_link != "free"])
def test_il_basso_e_legato_alla_cassa(genre):
    for seed in range(4):
        beat = make(genre, bars=16, seed=seed)
        kick_part = "kick" if beat.track("kick") else "drums"
        bars = range(4, 12)  # la sezione A
        kicks = {16 * b + s for b in bars for s in bar_hits(beat, kick_part, patterns.kick_pitch(beat.track(kick_part).instrument), b)}
        bass = {16 * b + s for b in bars for s in bar_hits(beat, "bass", None, b)}
        if GENRES[genre].bass_link == "off":  # a incastro: mai sopra la cassa
            assert not (bass & {s for s in kicks if s % 4 == 0}), seed
        else:  # sull'uno di ogni battuta insieme, poi in diversi altri colpi della cassa
            ones = [b for b in bars if 16 * b in kicks]
            assert sum(16 * b in bass for b in ones) >= 0.9 * len(ones), seed
            assert len(bass & kicks) >= 0.25 * min(len(bass), len(kicks)), seed
        if GENRES[genre].bass in (("kick",), ("808",)):  # qui il basso nasce dalla cassa
            assert len(bass & kicks) >= 0.7 * len(bass), seed


def offsets(beat, part, pitch, step_of_beat, grid):
    """Ritardo medio (in movimenti) delle note che cadono su una certa frazione di movimento."""
    notes = [n for n in beat.track(part).notes() if pitch is None or n.pitch == pitch]
    found = []
    for n in notes:
        at = beat_of(beat, n)
        nearest = round((at - step_of_beat) / grid) * grid + step_of_beat
        if abs(at - nearest) < 0.17:
            found.append(at - nearest)
    return float(np.median(found)) if found else 0.0, len(found)


@pytest.mark.parametrize("genre", ["boombap", "lofi", "house", "funk", "afrobeat"])
def test_swing_misurato_sui_sedicesimi(genre):
    for seed in (1, 3, 9):
        beat = make(genre, bars=16, seed=seed)
        part = "perc" if genre == "afrobeat" else "drums"
        pitch = 82 if genre == "afrobeat" else 42 if genre != "house" else None
        on, a = offsets(beat, part, pitch, 0.0, 1.0)
        off, b = offsets(beat, part, pitch, 0.25, 0.5)
        if a < 4 or b < 4:  # in questo seme il charleston suona solo gli ottavi
            continue
        expected = (beat.swing - 50) / 100 * 0.5
        assert off - on == pytest.approx(expected, abs=0.012), (seed, beat.swing)
        assert off > on + 0.01


def test_swing_dritto_e_terzinato():
    trap = make("trap", bars=16, seed=1)
    on, _ = offsets(trap, "drums", 42, 0.0, 1.0)
    off, _ = offsets(trap, "drums", 42, 0.5, 1.0)
    assert abs(off - on) < 0.01
    jazz = make("jazz", bars=16, seed=1)
    on, _ = offsets(jazz, "drums", 51, 0.0, 1.0)
    notes = [beat_of(jazz, n) % 1 for n in jazz.track("drums").notes() if n.pitch == 51]
    skip = [x for x in notes if 0.45 < x < 0.8]
    assert len(skip) > 8 and np.mean(skip) - on == pytest.approx(jazz.swing / 100, abs=0.02) and jazz.swing >= 61


def test_note_fantasma_e_microtiming():
    beat = make("funk", bars=16, seed=3)
    snare = [n for n in beat.track("drums").notes() if n.pitch == 38]
    assert any(n.velocity < 0.4 for n in snare) and any(n.velocity > 0.85 for n in snare)
    lofi = make("lofi", bars=16, seed=3)
    backbeat = [beat_of(lofi, n) for n in lofi.track("drums").notes() if n.pitch == 38 and n.velocity > 0.6]
    late = [(x - round(x)) * 60 / lofi.bpm * 1000 for x in backbeat if abs(x - round(x)) < 0.2]
    assert 9 < np.mean(late) < 26  # il rullante pigro del lo-fi


@pytest.mark.parametrize("genre", [g for g in ALL if g != "ambient"])
def test_variazioni_e_fill(genre):
    for seed in range(4):
        beat = make(genre, bars=16, seed=seed)

        def bar(number):
            return frozenset((step, pitch) for part in ("kick", "drums", "perc") for pitch in range(35, 83)
                             for step in bar_hits(beat, part, pitch, number))

        section_a = [bar(n) for n in range(4, 12)]
        assert section_a[7] not in section_a[:3], f"seme {seed}: la battuta 8 non ha un fill"
        assert section_a[3] != section_a[1] or section_a[3] != section_a[0], f"seme {seed}: la battuta 4 è uguale"


def test_forma_in_sezioni():
    assert plan(8) == [("A", 8)] and plan(16) == [("intro", 4), ("A", 8), ("finale", 4)]
    assert plan(32) == [("intro", 4), ("A", 8), ("B", 8), ("break", 4), ("A", 4), ("finale", 4)]
    for bars in (9, 13, 20, 27, 48, 64):
        assert sum(n for _, n in plan(bars)) == bars
    beat = make("house", bars=32, seed=6)
    assert [s.label for s in beat.sections] == ["intro", "A", "B", "break", "A", "finale"]
    clips = {t.part: [c.name for c in t.clips] for t in beat.tracks}
    assert "intro" not in clips["bass"] and "break" not in clips["bass"]
    assert "intro" in clips["kick"] and "break" not in clips["kick"]  # lo stacco senza cassa
    assert "B" in clips["melody"] and "intro" not in clips["melody"]
    last = beat.duration - 240 / beat.bpm
    ending = [n for t in beat.tracks if t.part in ("kick", "drums") for n in t.notes() if n.start >= last - 0.02]
    assert sorted(n.pitch for n in ending) == [36, 49]  # chiusura: cassa e piatto
    custom = make("pop", sections=[("A", 4), ("B", 4)], seed=1)
    assert [s.label for s in custom.sections] == ["A", "B"] and custom.bars == 8


@pytest.mark.parametrize("genre", ALL)
def test_semi_riproducibili_e_diversi(genre):
    assert content(make(genre, seed=5)) == content(make(genre, seed=5))
    made = [make(genre, bars=8, seed=s) for s in range(6)]
    assert len({str(content(b)) for b in made}) == 6
    traits = {(b.key, b.bpm, tuple(c.name for c in b.chords), tuple(t.instrument for t in b.tracks)) for b in made}
    assert len(traits) >= 5
    same = [make(genre, bars=8, seed=s, bpm=100, key="A minor") for s in range(6)]
    for part in ("melody", "bass" if genre != "ambient" else "melody"):
        lines = {tuple((n.pitch, round(n.start, 1)) for n in b.track(part).notes()) for b in same}
        assert len(lines) >= 4, part


def test_il_motivo_si_ripete():
    beat = make("pop", bars=8, seed=2)
    notes = beat.track("melody").notes()

    def rhythm(bar):
        return tuple(sorted(bar_hits(beat, "melody", None, bar)))

    assert rhythm(0) == rhythm(1) == rhythm(2) == rhythm(4) and len(notes) >= 8


def test_richieste_come_le_fa_claude():
    beat = make("house", bpm=124, key="la minore", bars=8, seed=1)
    assert beat.key == "A minor" and "124 bpm" in beat.summary()
    assert genre_id("Lo-Fi") == genre_id("un beat lofi") == "lofi"
    assert genre_id("drum & bass") == "dnb" and genre_id("Bossa Nova") == "bossanova" and genre_id("trap") == "trap"
    assert normalize_key("F#m") == "F# minor" and normalize_key("sib maggiore") == "Bb major"
    assert normalize_key("Gb") == "Gb major" and normalize_key("do diesis minore") == "C# minor"
    assert set(patterns.genres()) >= {"boombap", "lofi", "trap", "drill", "house", "techno", "dnb", "reggaeton",
                                      "afrobeat", "pop", "rock", "jazz", "bossanova", "funk", "disco", "synthwave",
                                      "ambient"}
    for bad, word in ((dict(genre="polka"), "polka"), (dict(genre="pop", key="H moll"), "Tonalità"),
                      (dict(genre="pop", bpm=900), "bpm"), (dict(genre="pop", bars=0), "battute")):
        with pytest.raises(ValueError, match=word):
            make(**bad)


@pytest.mark.parametrize("genre", list(GENRES))
def test_ogni_parte_ha_il_suo_volume_misurato(genre):
    from plak.music.patterns_levels import LEVELS

    beat = make(genre, bars=32, seed=5)
    assert {t.part for t in beat.tracks} <= set(LEVELS[genre])
    assert all(t.gain_db == LEVELS[genre][t.part] for t in beat.tracks)


@pytest.mark.parametrize("genre", list(GENRES))
def test_il_finale_chiude_sulla_tonica(genre):
    from plak.music.theory import parse_key

    for seed in range(4):
        beat = make(genre, bars=16, seed=seed)
        tonic = parse_key(beat.key)[0]
        assert parse_chord(beat.chords[-1].name).root == tonic, (seed, beat.key, beat.chords[-1].name)
        low = [n for n in beat.track("bass").notes() if n.start >= beat.duration - 240 / beat.bpm - 0.05]
        assert {n.pitch % 12 for n in low} == {tonic}


def test_umore_e_strumenti_scelti():
    for seed in range(6):
        dark, plain = make("trap scuro", bars=16, seed=seed), make("trap", bars=16, seed=seed)
        assert dark.genre == "trap" and dark.key.endswith("minor")
        assert dark.track("chords").instrument in ("pad.dark", "piano.grand", "strings.ensemble", "choir.oo")
        assert max(n.pitch for n in dark.track("melody").notes()) <= max(n.pitch for n in plain.track("melody").notes()) + 1
        assert make("house solare", bars=8, seed=seed).key.endswith("major")
    beat = make("boom bap", bars=16, seed=1, instruments={"melody": "winds.sax.tenor", "texture": "fx.vinyl"})
    assert beat.track("melody").instrument == "winds.sax.tenor" and beat.track("texture").role == "fx"
    with pytest.raises(ValueError, match="sconosciute"):
        make("trap", instruments={"voce": "choir.ah"})
