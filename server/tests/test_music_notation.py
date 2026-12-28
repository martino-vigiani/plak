"""Notazione: esempi della guida, tempi, errori, andata e ritorno."""
import re
from pathlib import Path

import pytest

from plak.music import notation
from plak.music.notation import NotationError, format_notes, parse, parse_part, swing_beat

GUIDE = Path(notation.__file__).with_name("NOTAZIONE.md")
EXAMPLES = re.findall(r"^```\n(.*?)^```", GUIDE.read_text(), re.M | re.S)


def tones(notes):
    return [(n.pitch, n.start, n.duration, n.velocity) for n in notes]


def test_la_guida_sta_in_una_pagina_e_ha_esempi():
    assert len(EXAMPLES) >= 10
    assert len(GUIDE.read_text().splitlines()) <= 110


@pytest.mark.parametrize("text", EXAMPLES, ids=[e.splitlines()[0][:30] for e in EXAMPLES])
def test_ogni_esempio_della_guida_si_legge(text):
    part = parse_part(text, 100)
    assert part.notes and part.duration > 0
    assert all(n.start >= 0 and n.start + n.duration <= part.duration + 1e-6 for n in part.notes)


def test_melodia_accordi_e_pause_in_secondi():
    part = parse_part("C4:1 E4:.5 [C3 E3 G3]:2 r:1", 120)
    assert part.kind == "note" and part.beats == 4.5 and part.duration == 2.25
    assert tones(part.notes) == [(60, 0, 0.5, 0.8), (64, 0.5, 0.25, 0.8), (48, 0.75, 1, 0.8), (52, 0.75, 1, 0.8),
                                 (55, 0.75, 1, 0.8)]


def test_durata_ereditata_legature_accenti_staccato():
    notes = parse("C4:2 D4~ | D4:1 E4> F4' G4:1 |", 60)
    assert [(n.pitch, n.start, n.duration) for n in notes] == [(60, 0, 2), (62, 2, 3), (64, 5, 1), (65, 6, 0.5), (67, 7, 1)]
    assert notes[2].velocity == 0.95


def test_terzine_frazioni_e_ripetizioni():
    assert [round(n.start, 4) for n in parse("{C4 D4 E4}:1 F4:1", 60)] == [0, 0.3333, 0.6667, 1]
    assert [round(n.start, 4) for n in parse("C4:1/3 D4 E4 F4:.5t", 60)] == [0, 0.3333, 0.6667, 1]
    assert len(parse("(C4:.5 D4)x4", 60)) == 8
    swung = parse("{C4:2 D4:1}:1", 60)
    assert round(swung[1].start, 4) == 0.6667
    assert [n.start for n in parse("C4:1 D4 E4 F4 | % |", 60)] == list(range(8))


def test_dinamiche_e_crescendo():
    notes = parse("p C4:1 < D4 E4 F4 f G4", 60)
    velocities = [n.velocity for n in notes]
    assert velocities[0] == 0.45 and velocities[-1] == 0.88
    assert velocities == sorted(velocities) and len(set(velocities)) >= 4


def test_seconda_voce_parte_da_capo():
    part = parse_part("C5:4 | D5 | & C3:8", 60)
    assert part.beats == 8 and [n.start for n in part.notes] == [0, 0, 4]


def test_bpm_e_griglia_dei_beat():
    assert [n.start for n in parse("C4:1 D4 E4", 90)] == [0, round(2 / 3, 6), round(4 / 3, 6)]
    beats = [1.0, 1.5, 2.1, 2.8, 3.4]  # il tempo vero respira
    notes = parse("C4:1 D4 E4 F4", 120, beats=beats, at=1.5)
    assert [n.start for n in notes] == pytest.approx([0, 0.6, 1.3, 1.9])
    assert [n.duration for n in notes] == pytest.approx([0.6, 0.7, 0.6, 0.6])


def test_batteria_nomi_italiani_inglesi_e_accenti():
    text = "cassa: X.......x.......\nrullante: ....x.......g...\ncharleston aperto: ..o.............\n38: ...............x"
    part = parse_part(text, 120)
    assert part.kind == "batteria" and part.beats == 4
    assert {(n.pitch, n.start, n.velocity) for n in part.notes} == {
        (36, 0, 1.0), (36, 1.0, 0.8), (38, 0.5, 0.8), (38, 1.5, 0.3), (46, 0.25, 0.6), (38, 1.875, 0.8)}
    for italian, english in (("cassa", "kick"), ("rullante", "snare"), ("charleston", "hat"), ("timpano", "floor tom"),
                             ("tom alto", "high tom"), ("piatto", "crash")):
        assert notation.drum_pitch(italian) == notation.drum_pitch(english)


def test_batteria_risoluzioni_rullatine_e_ripetizione_delle_righe():
    assert len(parse("hat: x.x.x.x.", 120)) == 4
    assert [n.start for n in parse("hat: xxxxxxxxxxxx", 60)][:4] == pytest.approx([0, 1 / 3, 2 / 3, 1])
    assert [n.start for n in parse("griglia: 32\nhat: xx" + "." * 30, 60)] == [0, 0.125]
    ratchet = parse("hat: 4...............", 60)
    assert [n.start for n in ratchet] == [0, 0.0625, 0.125, 0.1875]
    part = parse_part("kick: x...............|x...x...........\nsnare: ....x...........", 60, bars=4)
    assert [n.start for n in part.notes if n.pitch == 38] == [1, 5, 9, 13] and part.beats == 16
    assert len(parse("kick  x...x...x...x...", 120, bars=4)) == 16


def test_swing_misurato():
    assert swing_beat(0.25, 58) == pytest.approx(0.29) and swing_beat(0.5, 58) == 0.5
    straight = parse("hat: xxxxxxxxxxxxxxxx", 60)
    swung = parse("swing: 60\nhat: xxxxxxxxxxxxxxxx", 60)
    late = [b.start - a.start for a, b in zip(straight, swung)]
    assert late[1::2] == pytest.approx([0.05] * 8) and late[0::2] == pytest.approx([0] * 8)
    assert parse("swing8: 66\nC4:.5 D4", 60)[1].start == pytest.approx(0.66)


def test_giro_di_accordi_con_voci_legate():
    part = parse_part("| Am | F | C | G |", 120)
    assert part.kind == "accordi" and [c.name for c in part.chords] == ["Am", "F", "C", "G"]
    assert [c.start for c in part.chords] == [0, 2, 4, 6] and part.duration == 8
    shapes = [sorted(n.pitch for n in part.notes if n.start == t) for t in (0, 2, 4, 6)]
    assert {p % 12 for p in shapes[0]} == {9, 0, 4} and {p % 12 for p in shapes[3]} == {7, 11, 2}
    assert max(abs(sum(a) / len(a) - sum(b) / len(b)) for a, b in zip(shapes, shapes[1:])) < 5  # niente salti
    assert [c.name for c in parse_part("C7 | F7 | G7 | C7", 120).chords] == ["C7", "F7", "G7", "C7"]
    assert parse_part("Am:3 E7:1 | - | %", 120).beats == 12


def test_stili_di_accompagnamento():
    sustained = parse("Am | F", 120)
    for style in ("quarti", "ottavi", "levare", "stab", "charleston", "arpeggio", "ballad", "alberti", "basso"):
        notes = parse("Am | F", 120, style=style)
        assert notes and tones(notes) != tones(sustained), style
        assert all(n.start + n.duration <= 4 + 1e-6 for n in notes)
    bass = parse("stile: basso\nAm | C/E", 120)
    assert [n.pitch for n in bass] == [33, 28]
    assert all(n.start % 1 == 0.5 for n in parse("Am", 60, style="levare"))


def test_formato_di_leggi_note():
    header = "«Basso» · bass.sub · movimento:nota/durata in movimenti[@forza]"
    part = parse_part(f"{header}\nb3  1:A1/0.5 1.5:C4/1@0.9\nb4  2:E2/1", 120)
    assert part.first_bar == 3 and part.beats == 8
    assert tones(part.notes) == [(33, 0, 0.25, 0.8), (60, 0.25, 0.5, 0.9), (40, 2.5, 0.5, 0.8)]


@pytest.mark.parametrize("text, words", [
    ("C4 H4", ("Riga 1, colonna 4", "«H4»")),
    ("C4:1 D4 E4 | F4", ("battuta 1", "3 movimenti", "4")),
    ("C4:1\nD4:x", ("Riga 2, colonna 1",)),
    ("kik: x...x...x...x...", ("«kik»", "cassa")),
    ("kick: x...x..x.", ("9 caselle", "16")),
    ("kick: x..qx...x...x...", ("colonna 10", "«q»")),
    ("Am | Hm7 | C", ("colonna 6", "«Hm7»")),
    ("Am:3 F:3 | C", ("battuta 1", "6 movimenti")),
    ("[C4 E4", ("mai chiusa",)),
    ("C4~ D4", ("legatura",)),
    ("(C4 D4", ("mai chiusa",)),
    ("stile: tango\nAm | F", ("«tango»", "arpeggio")),
    ("", ("vuoto",)),
])
def test_errori_chiari(text, words):
    with pytest.raises(NotationError) as found:
        parse(text, 120)
    message = str(found.value)
    assert all(w in message for w in words), message
    assert "Esempio" in message and "\n" not in message


def test_andata_e_ritorno_delle_note():
    source = "C4:1 E4:.5 [C3@.5 E3 G3]:2 r:.5 {C4 D4 E4}:1 G4:3~ G4:1@.6 & C2:4 | F2:1/3"
    for bpm in (60, 93, 174):
        first = parse(source, bpm)
        text = format_notes(first, bpm)
        second = parse(text, bpm)
        assert format_notes(second, bpm) == text
        assert [(n.pitch, round(n.velocity, 2)) for n in second] == [(n.pitch, round(n.velocity, 2)) for n in first]
        assert [n.start for n in second] == pytest.approx([n.start for n in first], abs=1e-5)
        assert [n.duration for n in second] == pytest.approx([n.duration for n in first], abs=1e-5)


def test_andata_e_ritorno_di_note_fuori_griglia():
    from plak.core.models import Note

    rough = [Note(pitch=60, start=0.013, duration=0.9, velocity=0.531), Note(pitch=67, start=0.402, duration=2.77)]
    text = format_notes(rough, 97)
    assert format_notes(parse(text, 97), 97) == text
    assert [n.start for n in parse(text, 97)] == pytest.approx([0.013, 0.402], abs=0.022)


def test_il_testo_di_note_suonate_resta_leggibile():
    from plak.core.models import Note

    played = [Note(pitch=33, start=0.006, duration=0.455), Note(pitch=40, start=0.509, duration=0.21)]
    assert format_notes(played, 120) == "A1 E2:.5"


def test_andata_e_ritorno_della_batteria():
    source = ("kick: X...x...x..ox...|x.......x.......\nsnare: ....x..g....x..g\nhat: x.x.3.x.4.x.x.66\n"
              "clap/8t: ...x.....x..\nride/32: " + "x." * 15 + "xx")
    first = parse(source, 140)
    text = format_notes(first, 140, drums=True)
    second = parse(text, 140)
    assert format_notes(second, 140, drums=True) == text
    assert [(n.pitch, n.velocity) for n in second] == [(n.pitch, n.velocity) for n in first]
    assert [n.start for n in second] == pytest.approx([n.start for n in first], abs=1e-5)
    assert text.splitlines()[0].startswith("kick:") and format_notes([], 120) == ""
